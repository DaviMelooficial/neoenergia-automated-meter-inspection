"""Consulta de leituras (supervisor e acima), linha do tempo, reabertura e divergencias da
auditoria amostral. Regras em `inspecao.consulta`.

Registrado antes de `routers.operacao`: `/leituras/exportar` precisa casar antes de
`/leituras/{leitura_id}`.
"""

import uuid
from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from inspecao import consulta, planilha_csv, trilha
from inspecao.auth.deps import Auditor, Supervisor
from inspecao.db import get_db
from inspecao.enums import AcaoAdmin, FilaSugerida, Papel
from inspecao.models import Leitura
from inspecao.rotulagem.servico import eh_admin
from inspecao.routers.exportacoes import ROTULO_FILA, ROTULO_MOTIVO
from inspecao.schemas import (
    DivergenciaOut,
    LeituraConsultaOut,
    LinhaDoTempoOut,
    ManterDivergenciaIn,
    Pagina,
    ReaberturaOut,
    ReabrirIn,
)

router = APIRouter(tags=["consulta"])
DB = Annotated[Session, Depends(get_db)]

DIVERGENCIA_INDISPONIVEL = "a divergência já foi tratada ou a decisão mudou; atualize a lista"
ROTULO_SITUACAO = {
    "pendente": "Pendente",
    "aprovada": "Aprovada",
    "reprovada": "Reprovada",
    "em_processamento": "Em processamento",
    "decidida": "Decidida (em conferência)",
}


def _filtro(
    medidor: Annotated[str | None, Query(max_length=60, description="numero exato")] = None,
    lote: str | None = None,
    nota: str | None = None,
    situacao: consulta.Situacao | None = None,
    fila_sugerida: FilaSugerida | None = None,
    de: Annotated[date | None, Query(description="dia de Recife, inclusivo")] = None,
    ate: Annotated[date | None, Query(description="dia de Recife, inclusivo")] = None,
    periodo_por: consulta.PeriodoPor = "ingestao",
    decidido_por: int | None = None,
    leitura: Annotated[int | None, Query(description="id da leitura")] = None,
) -> consulta.FiltroConsulta:
    if de and ate and de > ate:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "o inicio vem depois do fim")
    return consulta.FiltroConsulta(
        medidor=medidor or None,
        lote=lote or None,
        nota=nota or None,
        situacao=situacao,
        fila_sugerida=fila_sugerida,
        de=de,
        ate=ate,
        periodo_por=periodo_por,
        decidido_por=decidido_por,
        leitura_id=leitura,
    )


Filtro = Annotated[consulta.FiltroConsulta, Depends(_filtro)]
Direcao = Literal["asc", "desc"]


@router.get("/leituras", response_model=Pagina[LeituraConsultaOut])
def listar_leituras(
    db: DB,
    usuario: Supervisor,
    filtro: Filtro,
    ordenar: consulta.Ordem = "ingestao",
    direcao: Direcao = "desc",
    pagina: int = Query(1, ge=1),
    por_pagina: int = Query(50, ge=1, le=200),
) -> Pagina[LeituraConsultaOut]:
    """Consulta de leituras com filtros (medidor exato, lote, nota, situacao, fila sugerida,
    periodo pela ingestao ou pela decisao, quem decidiu) e ordenacao. Leitura com auditoria
    amostral pendente sai como `decidida`, sem a decisao, para quem nao e admin."""
    total, itens = consulta.listar(
        db, filtro, eh_admin(usuario), ordenar, direcao, pagina, por_pagina, usuario.id
    )
    return Pagina(itens=itens, total=total, pagina=pagina, por_pagina=por_pagina)


COLUNAS_CONSULTA = [
    "Leitura",
    "Lote",
    "Linha do CSV",
    "Medidor(es)",
    "Nota",
    "Situação",
    "Fila sugerida",
    "Analista",
    "Decidido em (America/Recife)",
    "Motivo",
    "Decisão em lote",
    "Reaberturas",
    "Recebida em (America/Recife)",
]


@router.get(
    "/leituras/exportar",
    response_class=StreamingResponse,
    responses={200: {"content": {"text/csv": {}}}},
)
def exportar_leituras(
    db: DB,
    usuario: Supervisor,
    filtro: Filtro,
    ordenar: consulta.Ordem = "ingestao",
    direcao: Direcao = "desc",
) -> StreamingResponse:
    """O resultado da consulta em CSV (`;`, UTF-8 com BOM, protecao de formula), com a mesma
    regra de visibilidade da tela. Fica na trilha de atividades com os filtros e a quantidade
    de linhas."""
    # antes do commit: depois dele o usuario expira
    ve_tudo, usuario_id = eh_admin(usuario), usuario.id
    # Quais filtros (so os NOMES: o valor do medidor e dado pessoal que a retencao anonimiza, e
    # a trilha e append-only) e quantas linhas sairam (contadas antes do streaming).
    linhas_exportadas = consulta.contar(db, filtro, ve_tudo, usuario_id)
    trilha.registrar(
        db,
        usuario.id,
        AcaoAdmin.EXPORTACAO,
        "consulta",
        None,
        {
            "filtros": sorted(
                k for k, v in vars(filtro).items() if v is not None and k != "periodo_por"
            ),
            "ordenar": ordenar,
            "direcao": direcao,
            "linhas": linhas_exportadas,
        },
    )
    db.commit()

    def linhas():
        for i in consulta.todas(db, filtro, ve_tudo, ordenar, direcao, usuario_id):
            yield [
                i["id"],
                i["lote"],
                i["linha_csv"],
                "/".join(i["medidores"]),
                i["nota_codigo"],
                ROTULO_SITUACAO[i["situacao"]],
                ROTULO_FILA.get(i["fila_sugerida"] or "", ""),
                i["decidido_por_nome"],
                i["decidido_em"],
                ROTULO_MOTIVO[i["motivo_analista"]] if i["motivo_analista"] else None,
                i["em_lote"],
                i["reaberturas"],
                i["ingerido_em"],
            ]

    return planilha_csv.resposta("consulta_leituras.csv", COLUNAS_CONSULTA, linhas())


def _leitura(db: Session, leitura_id: int) -> Leitura:
    leitura = db.get(Leitura, leitura_id)
    if leitura is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "leitura nao encontrada")
    return leitura


@router.get("/leituras/{leitura_id}/linha-do-tempo", response_model=LinhaDoTempoOut)
def linha_do_tempo(leitura_id: int, db: DB, usuario: Supervisor) -> LinhaDoTempoOut:
    """Quem fez o que e quando: historico de status, revisoes, auditorias e tratamentos de
    divergencia. Com auditoria pendente (e quem nao e admin), so os eventos sem decisao."""
    leitura = _leitura(db, leitura_id)
    return LinhaDoTempoOut.model_validate(
        consulta.linha_do_tempo(db, leitura, eh_admin(usuario), usuario.id)
    )


def _reabrir(
    db: Session, leitura_id: int, usuario, motivo: str, *, desfazer: bool, auditoria_id=None
) -> ReaberturaOut:
    try:
        leitura, registro = consulta.reabrir(
            db, leitura_id, usuario, motivo, desfazer=desfazer, auditoria_id=auditoria_id
        )
    except LookupError:
        db.rollback()
        raise HTTPException(status.HTTP_404_NOT_FOUND, "leitura nao encontrada") from None
    except consulta.RecusaReabertura as recusa:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, recusa.mensagem) from None
    except IntegrityError:  # dois supervisores tratando a mesma divergencia
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, DIVERGENCIA_INDISPONIVEL) from None
    db.commit()
    return ReaberturaOut(
        leitura_id=leitura.id,
        status_atual=leitura.status_atual,
        fila_sugerida=leitura.fila_sugerida,
        reaberta_em=registro.criado_em,
    )


@router.post(
    "/leituras/{leitura_id}/reabrir",
    response_model=ReaberturaOut,
    responses={409: {"description": "recusada; `detail` diz o motivo"}},
)
def reabrir(leitura_id: int, dados: ReabrirIn, db: DB, usuario: Auditor) -> ReaberturaOut:
    """Supervisor e acima: devolve a leitura decidida para a fila humana, com motivo. Recusa
    com auditoria pendente ou leitura reservada. O papel auditor so DESFAZ a propria decisao
    uma a uma, nos segundos seguintes a ela (`consulta.JANELA_DESFAZER`); qualquer recusa ao
    analista e o mesmo texto."""
    desfazer = Papel(usuario.papel) is Papel.AUDITOR
    return _reabrir(db, leitura_id, usuario, dados.motivo, desfazer=desfazer)


@router.get("/divergencias", response_model=Pagina[DivergenciaOut])
def listar_divergencias(
    db: DB,
    _: Supervisor,
    situacao: Annotated[
        Literal["pendente", "reaberta", "mantida", "superada", "todas"],
        Query(description="padrao: so as pendentes"),
    ] = "pendente",
    lote: str | None = None,
    pagina: int = Query(1, ge=1),
    por_pagina: int = Query(50, ge=1, le=200),
) -> Pagina[DivergenciaOut]:
    """Decisoes do analista em que o segundo revisor da auditoria amostral decidiu o outro lado.
    So depois da auditoria decidida: a pendente nao aparece."""
    total, itens = consulta.divergencias(
        db, None if situacao == "todas" else situacao, lote, pagina, por_pagina
    )
    return Pagina(itens=itens, total=total, pagina=pagina, por_pagina=por_pagina)


def _divergencia(db: Session, codigo: uuid.UUID) -> tuple[int, int]:
    achada = consulta.divergencia_pendente(db, codigo)
    if achada is None:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, DIVERGENCIA_INDISPONIVEL)
    return achada


@router.post("/divergencias/{codigo}/reabrir", response_model=ReaberturaOut)
def reabrir_divergencia(
    codigo: uuid.UUID, dados: ReabrirIn, db: DB, usuario: Supervisor
) -> ReaberturaOut:
    """Reabre a leitura da divergencia (como `/leituras/{id}/reabrir`) e registra o
    tratamento `reaberta`."""
    auditoria_id, leitura_id = _divergencia(db, codigo)
    return _reabrir(
        db, leitura_id, usuario, dados.motivo, desfazer=False, auditoria_id=auditoria_id
    )


@router.post("/divergencias/{codigo}/manter", status_code=status.HTTP_204_NO_CONTENT)
def manter_divergencia(
    codigo: uuid.UUID, dados: ManterDivergenciaIn, db: DB, usuario: Supervisor
) -> None:
    """A decisao do analista fica: registra o tratamento `mantida` (quem, quando e o motivo,
    se dado) e a trilha de atividades."""
    try:
        mantida = consulta.manter(db, codigo, usuario, dados.motivo)
    except IntegrityError:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, DIVERGENCIA_INDISPONIVEL) from None
    if not mantida:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, DIVERGENCIA_INDISPONIVEL)
    db.commit()
