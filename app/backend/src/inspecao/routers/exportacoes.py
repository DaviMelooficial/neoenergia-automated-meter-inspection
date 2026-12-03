"""Exportacao das decisoes para devolver a Neoenergia (CSV ou XLSX, em streaming).

Uma linha por leitura decidida. A chave de devolucao proposta e lote + linha do CSV + id da
foto (pendente de combinar com a Neoenergia). A decisao e o status final da leitura; analista,
motivo, observacao, se foi em lote e a fila sugerida saem da ULTIMA revisao humana dela. Data
e hora da decisao em America/Recife: a revisao (decisao humana) ou a transicao para o status
final (decisao automatica, anterior a solucao v2).

Auditoria amostral pendente (decisao do Davi, "exporta tudo, marcado"): a exportacao e a
entrega D+1 ao cliente, entao toda decisao sai, inclusive a que um segundo revisor ainda vai
conferir. A ultima coluna, "Em auditoria" (sim/nao), marca essas linhas; nelas o nome do
analista sai vazio para quem nao e admin (decisao, motivo e data continuam). A cegueira da
tela de Consulta nao muda.
"""

import csv
import io
import logging
import os
import tempfile
from collections.abc import Iterator
from datetime import date, datetime, time, timedelta
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from sqlalchemy import and_, case, exists, func, literal_column, select, true
from sqlalchemy.dialects.postgresql import aggregate_order_by
from sqlalchemy.orm import Session
from starlette.background import BackgroundTask

from inspecao import trilha
from inspecao.auditoria import RECIFE
from inspecao.auth.deps import Supervisor
from inspecao.consulta import auditoria_pendente
from inspecao.db import get_db
from inspecao.enums import (
    MOTIVO_REPROVACAO_PARA_ANALISTA,
    AcaoAdmin,
    FilaSugerida,
    MotivoAnalista,
    MotivoReprovacao,
    Severidade,
    StatusLeitura,
)
from inspecao.ingest.batch import STATUS_DECIDIDOS
from inspecao.models import (
    Foto,
    HistoricoStatus,
    Leitura,
    LeituraMedidor,
    Lote,
    Quarentena,
    RevisaoHumana,
    Usuario,
)
from inspecao.rotulagem.servico import eh_admin

log = logging.getLogger(__name__)
router = APIRouter(prefix="/exportacoes", tags=["exportacoes"])
DB = Annotated[Session, Depends(get_db)]

COLUNAS = [
    "Lote",
    "Linha do CSV",
    "Medidor(es)",
    "ID da foto",
    "Arquivo da foto",
    "Nota",
    "Decisão",
    "Motivo",
    "Observação",
    "Analista",
    "Decidido em (America/Recife)",
    "Decisão em lote",
    "Fila sugerida",
    "Quarentena bloqueante",
    # no fim, para nao deslocar as colunas que ja existiam
    "Em auditoria",
]

# Os mesmos rotulos da tela do analista (frontend `MOTIVOS`).
ROTULO_MOTIVO: dict[MotivoAnalista, str] = {
    MotivoAnalista.FOCO: "Foco",
    MotivoAnalista.REFLEXO: "Reflexo",
    MotivoAnalista.OBSTRUCAO: "Obstrução (tampa suja, objeto)",
    MotivoAnalista.DISTANCIA: "Distância ou enquadramento",
    MotivoAnalista.DISPLAY_APAGADO: "Display apagado",
    MotivoAnalista.OUTRO: "Outro",
}
ROTULO_FILA: dict[str, str] = {
    FilaSugerida.SUGERE_REPROVAR.value: "Sugere reprovar",
    FilaSugerida.ATENCAO.value: "Atenção",
    FilaSugerida.CONFIRMAR_LEITURA.value: "Confirmar leitura",
    FilaSugerida.SEM_FOTO.value: "Sem foto",
}
HUMANOS = (StatusLeitura.APROVADA_HUMANO.value, StatusLeitura.REPROVADA_HUMANO.value)
APROVADOS = (StatusLeitura.APROVADA_HUMANO.value, StatusLeitura.AUTO_APROVADA.value)
DECISAO_AUTOMATICA = "decisão automática"
FORMATO_DATA = "%d/%m/%Y %H:%M:%S"
LOTE_LEITURA = 1000
BARRA = literal_column("'/'")  # separador dos medidores, como no CSV de origem


def _seguro(valor: Any) -> Any:
    """Texto que comeca com = + - @ (ou tab/CR) vira formula no Excel: prefixa com '.
    Observacao e texto livre do analista."""
    if isinstance(valor, str) and valor[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + valor
    return valor


def _consulta(lote: str | None, de: date | None, ate: date | None, todas: bool):
    rev = (
        select(RevisaoHumana)
        .distinct(RevisaoHumana.leitura_id)
        .order_by(RevisaoHumana.leitura_id, RevisaoHumana.id.desc())
        .subquery()
    )
    hist = (
        select(HistoricoStatus.criado_em)
        .where(
            HistoricoStatus.leitura_id == Leitura.id,
            HistoricoStatus.status == Leitura.status_atual,
        )
        .order_by(HistoricoStatus.id.desc())
        .limit(1)
        .lateral()
    )
    medidores = (
        select(
            LeituraMedidor.leitura_id,
            func.string_agg(
                LeituraMedidor.numero, aggregate_order_by(BARRA, LeituraMedidor.ordem)
            ).label("numeros"),
        )
        .group_by(LeituraMedidor.leitura_id)
        .subquery()
    )
    decidida = Leitura.status_atual.in_(STATUS_DECIDIDOS)
    humana = Leitura.status_atual.in_(HUMANOS)
    decidido_em = case((humana, rev.c.criado_em), (decidida, hist.c.criado_em), else_=None).label(
        "decidido_em"
    )
    # So a bloqueante ainda pendente: a resolvida pelo supervisor ja foi tratada.
    bloqueante = exists().where(
        Quarentena.leitura_id == Leitura.id,
        Quarentena.severidade == Severidade.BLOQUEANTE.value,
        Quarentena.resolvido.is_(False),
    )
    consulta = (
        select(
            Lote.nome,
            Leitura.linha_csv,
            medidores.c.numeros,
            Foto.id_externo,
            Foto.nome_arquivo,
            Leitura.nota_codigo,
            Leitura.status_atual,
            case((humana, rev.c.motivo), else_=None).label("motivo"),
            case((humana, rev.c.observacao), else_=None).label("observacao"),
            case((humana, Usuario.nome), else_=None).label("analista"),
            decidido_em,
            case((humana, rev.c.em_lote), else_=None).label("em_lote"),
            func.coalesce(rev.c.fila_sugerida, Leitura.fila_sugerida).label("fila"),
            bloqueante.label("bloqueante"),
            and_(decidida, auditoria_pendente(Leitura.id)).label("em_auditoria"),
        )
        .select_from(Leitura)
        .join(Lote, Lote.id == Leitura.lote_id)
        .outerjoin(medidores, medidores.c.leitura_id == Leitura.id)
        .outerjoin(Foto, and_(Foto.leitura_id == Leitura.id, Foto.principal.is_(True)))
        .outerjoin(rev, rev.c.leitura_id == Leitura.id)
        .outerjoin(Usuario, Usuario.id == rev.c.usuario_id)
        .outerjoin(hist, true())
    )
    if lote:
        consulta = consulta.where(Lote.nome == lote)
    if not todas:
        consulta = consulta.where(decidida)
    # Periodo: pela data da decisao. Com status=todas, as pendentes (sem data) continuam.
    if de is not None:
        inicio = datetime.combine(de, time.min, tzinfo=RECIFE)
        cond = decidido_em >= inicio
        consulta = consulta.where(cond if not todas else (cond | ~decidida))
    if ate is not None:
        fim = datetime.combine(ate + timedelta(days=1), time.min, tzinfo=RECIFE)
        cond = decidido_em < fim
        consulta = consulta.where(cond if not todas else (cond | ~decidida))
    return consulta.order_by(Lote.data_extracao, Lote.nome, Leitura.linha_csv)


# Motivos fora do enum ja avisados no log (por processo): numa exportacao de milhares de
# linhas com o mesmo dado antigo, o aviso sai uma vez por valor, nao uma por linha.
_MOTIVOS_AVISADOS: set[str] = set()


def _rotulo_motivo(motivo: str | None) -> str:
    """Motivo no vocabulario do analista. Valor fora do enum (dado antigo) nao corta o
    arquivo no meio do streaming: sai cru, com aviso no log (uma vez por valor)."""
    if not motivo:
        return ""
    try:
        return ROTULO_MOTIVO[MOTIVO_REPROVACAO_PARA_ANALISTA[MotivoReprovacao(motivo)]]
    except (ValueError, KeyError):
        if motivo not in _MOTIVOS_AVISADOS:
            _MOTIVOS_AVISADOS.add(motivo)
            log.warning("exportacao: motivo fora do vocabulario: %r (sai o valor gravado)", motivo)
        return motivo


def _linha(r, ve_analista_em_auditoria: bool = True) -> list[Any]:
    (lote, linha, medidores, id_foto, arquivo, nota, st, motivo, obs, analista, quando,
     em_lote, fila, bloqueante, em_auditoria) = r  # fmt: skip
    decidida = st in STATUS_DECIDIDOS
    if em_auditoria and not ve_analista_em_auditoria:
        analista = None  # quem decidiu fica oculto ate a conferencia (so admin ve)
    rotulo_motivo = _rotulo_motivo(motivo)
    if decidida and st not in HUMANOS:
        analista = DECISAO_AUTOMATICA
    return [
        lote,
        linha,
        medidores or "",
        id_foto or "",
        arquivo or "",
        nota or "",
        ("aprovada" if st in APROVADOS else "reprovada") if decidida else "",
        rotulo_motivo,
        obs or "",
        analista or "",
        quando.astimezone(RECIFE).replace(tzinfo=None) if quando else None,
        ("sim" if em_lote else "não") if em_lote is not None else "",
        ROTULO_FILA.get(fila, "") if fila else "",
        "sim" if bloqueante else "não",
        "sim" if em_auditoria else "não",
    ]


def _linhas(db: Session, consulta, ve_tudo: bool = True) -> Iterator[list[Any]]:
    for r in db.execute(consulta.execution_options(yield_per=LOTE_LEITURA)):
        yield _linha(r, ve_tudo)


def _csv(linhas: Iterator[list[Any]]) -> Iterator[bytes]:
    """`;` e UTF-8 com BOM: o Excel em pt-BR abre direto, com acentos."""
    buffer = io.StringIO()
    escritor = csv.writer(buffer, delimiter=";", lineterminator="\r\n")
    escritor.writerow(COLUNAS)
    yield "﻿".encode() + buffer.getvalue().encode()
    buffer.seek(0)
    buffer.truncate()
    for i, linha in enumerate(linhas, start=1):
        linha = [_seguro(v) for v in linha]
        quando = linha[10]
        linha[10] = quando.strftime(FORMATO_DATA) if quando else ""
        escritor.writerow(linha)
        if i % LOTE_LEITURA == 0:
            yield buffer.getvalue().encode()
            buffer.seek(0)
            buffer.truncate()
    if buffer.tell():
        yield buffer.getvalue().encode()


def _xlsx(linhas: Iterator[list[Any]]) -> str:
    """Grava num temporario (write_only: uma linha por vez na memoria) e devolve o caminho.

    Sem o prefixo ' do CSV (no XLSX ele apareceria): texto que pareceria formula vai numa
    celula forcada como texto (`data_type = 's'`), que o Excel nao calcula."""
    livro = Workbook(write_only=True)
    aba = livro.create_sheet("Decisões")
    aba.append(COLUNAS)
    for linha in linhas:
        for i, valor in enumerate(linha):
            if isinstance(valor, str) and _seguro(valor) != valor:
                celula = WriteOnlyCell(aba, value=valor)
                celula.data_type = "s"
                linha[i] = celula
        quando = linha[10]
        if quando is not None:
            celula = WriteOnlyCell(aba, value=quando)
            celula.number_format = "dd/mm/yyyy hh:mm:ss"
            linha[10] = celula
        aba.append(linha)
    fd, caminho = tempfile.mkstemp(prefix="decisoes-", suffix=".xlsx")
    os.close(fd)
    livro.save(caminho)
    return caminho


def _arquivo(caminho: str) -> Iterator[bytes]:
    with open(caminho, "rb") as fh:
        while bloco := fh.read(1 << 16):
            yield bloco


@router.get(
    "/decisoes",
    response_class=StreamingResponse,
    responses={200: {"content": {"text/csv": {}, "application/vnd.ms-excel": {}}}},
)
def exportar_decisoes(
    db: DB,
    usuario: Supervisor,
    lote: str | None = None,
    de: date | None = None,
    ate: date | None = None,
    status_: Annotated[Literal["decididas", "todas"], Query(alias="status")] = "decididas",
    formato: Literal["csv", "xlsx"] = "csv",
) -> StreamingResponse:
    """Uma linha por leitura decidida (lote, linha do CSV, medidores, foto, nota, decisao,
    motivo no vocabulario do analista, observacao, analista, data/hora em America/Recife, se
    foi em lote, fila sugerida, quarentena bloqueante e "Em auditoria"). `de`/`ate` (dias de
    Recife) filtram pela data da decisao. `status=todas` inclui as pendentes, com a decisao
    vazia, e exige `lote`.

    Exporta tudo, marcado: a decisao com auditoria amostral pendente tambem sai (entrega D+1),
    com "Em auditoria" = sim na ultima coluna; nessas linhas o analista sai vazio para quem
    nao e admin, e decisao, motivo e data continuam."""
    todas = status_ == "todas"
    if todas and not lote:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "status=todas exige o lote: escolha um lote"
        )
    if de and ate and de > ate:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "o inicio vem depois do fim")
    if lote and db.scalar(select(Lote.id).where(Lote.nome == lote)) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "lote nao encontrado")

    trilha.registrar(
        db,
        usuario.id,
        AcaoAdmin.EXPORTACAO,
        "decisoes",
        lote,
        {
            k: str(v)
            for k, v in {"de": de, "ate": ate, "status": status_, "formato": formato}.items()
            if v is not None
        },
    )
    ve_tudo = eh_admin(usuario)  # antes do commit: depois dele o usuario expira
    db.commit()
    linhas = _linhas(db, _consulta(lote, de, ate, todas), ve_tudo)
    sufixo = lote or "_".join(x.isoformat() for x in (de, ate) if x) or "todas"
    nome = f"decisoes_{sufixo}.{formato}"
    cabecalho = {"Content-Disposition": f'attachment; filename="{nome}"'}
    if formato == "csv":
        return StreamingResponse(
            _csv(linhas), media_type="text/csv; charset=utf-8", headers=cabecalho
        )
    caminho = _xlsx(linhas)
    return StreamingResponse(
        _arquivo(caminho),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers=cabecalho,
        background=BackgroundTask(os.unlink, caminho),
    )
