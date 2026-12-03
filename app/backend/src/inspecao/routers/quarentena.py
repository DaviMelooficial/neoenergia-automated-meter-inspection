"""Quarentena: inconsistencias da ingestao, resolvidas pelo supervisor (uma a uma ou em lote).
Leva B: busca por medidor ou leitura, nome de quem resolveu, exportacao em CSV e trilha."""

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import JSONResponse, StreamingResponse
from sqlalchemy import case, cast, exists, func, select, update
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Session

from inspecao import planilha_csv, trilha
from inspecao.auth.deps import Supervisor
from inspecao.db import get_db
from inspecao.enums import AcaoAdmin, Severidade, TipoInconsistencia
from inspecao.models import LeituraMedidor, Lote, Quarentena, Usuario
from inspecao.schemas import (
    LIMITE_QUARENTENA_FILTRO,
    FiltroQuarentenaIn,
    PaginaQuarentenaOut,
    QuarentenaOut,
    ResolverLoteItemOut,
    ResolverLoteQuarentenaIn,
    ResolverLoteQuarentenaOut,
    ResolverQuarentenaIn,
)

router = APIRouter(prefix="/quarentena", tags=["quarentena"])
DB = Annotated[Session, Depends(get_db)]


def _filtrar(
    base,
    tipo: TipoInconsistencia | None,
    severidade: Severidade | None,
    resolvido: bool | None,
    lote: str | None,
    medidor: str | None,
    leitura: int | None,
):
    if tipo:
        base = base.where(Quarentena.tipo == tipo.value)
    if severidade:
        base = base.where(Quarentena.severidade == severidade.value)
    if resolvido is not None:
        base = base.where(Quarentena.resolvido.is_(resolvido))
    if lote:
        base = base.where(Quarentena.lote_id.in_(select(Lote.id).where(Lote.nome == lote)))
    if leitura is not None:
        base = base.where(Quarentena.leitura_id == leitura)
    if medidor and medidor.strip():
        base = base.where(
            exists().where(
                LeituraMedidor.leitura_id == Quarentena.leitura_id,
                LeituraMedidor.numero == medidor.strip(),
            )
        )
    return base


def _usuario_de(resolvido_por: str | None) -> int | None:
    """`resolvido_por` e texto (`usuario:<id>`): a coluna e anterior a tabela de usuarios."""
    if resolvido_por and resolvido_por.startswith("usuario:"):
        try:
            return int(resolvido_por.split(":", 1)[1])
        except ValueError:
            return None
    return None


def _enriquecer(db: Session, itens: list[Quarentena]) -> list[QuarentenaOut]:
    """Nome de quem resolveu, nome do lote e os medidores da leitura (a busca da tela)."""
    ids_usuario = {u for q in itens if (u := _usuario_de(q.resolvido_por)) is not None}
    nomes = (
        dict(db.execute(select(Usuario.id, Usuario.nome).where(Usuario.id.in_(ids_usuario))).all())
        if ids_usuario
        else {}
    )
    lotes = dict(
        db.execute(select(Lote.id, Lote.nome).where(Lote.id.in_({q.lote_id for q in itens}))).all()
    )
    medidores: dict[int, list[str]] = {}
    leituras = {q.leitura_id for q in itens if q.leitura_id is not None}
    if leituras:
        for lid, numero in db.execute(
            select(LeituraMedidor.leitura_id, LeituraMedidor.numero)
            .where(LeituraMedidor.leitura_id.in_(leituras))
            .order_by(LeituraMedidor.leitura_id, LeituraMedidor.ordem)
        ):
            medidores.setdefault(lid, []).append(numero)
    return [
        QuarentenaOut.model_validate(q).model_copy(
            update={
                "resolvido_por_nome": nomes.get(_usuario_de(q.resolvido_por)),
                "lote": lotes.get(q.lote_id),
                "medidores": medidores.get(q.leitura_id, []),
            }
        )
        for q in itens
    ]


MedidorQ = Annotated[str | None, Query(max_length=60, description="numero exato do medidor")]
LeituraQ = Annotated[int | None, Query(description="id da leitura")]


@router.get("", response_model=PaginaQuarentenaOut)
def listar(
    db: DB,
    _: Supervisor,
    tipo: TipoInconsistencia | None = None,
    severidade: Severidade | None = None,
    resolvido: bool | None = False,
    lote: str | None = None,
    medidor: MedidorQ = None,
    leitura: LeituraQ = None,
    pagina: int = Query(1, ge=1),
    por_pagina: int = Query(50, ge=1, le=200),
) -> PaginaQuarentenaOut:
    base = _filtrar(select(Quarentena), tipo, severidade, resolvido, lote, medidor, leitura)
    sub = base.subquery()
    total, ate_id = db.execute(select(func.count(), func.max(sub.c.id))).one()
    itens = db.scalars(
        base.order_by(Quarentena.id).offset((pagina - 1) * por_pagina).limit(por_pagina)
    ).all()
    return PaginaQuarentenaOut(
        itens=_enriquecer(db, list(itens)),
        total=total,
        pagina=pagina,
        por_pagina=por_pagina,
        ate_id=ate_id,
    )


COLUNAS_CSV = [
    "Registro",
    "Lote",
    "Leitura",
    "Medidor(es)",
    "Inconsistência",
    "Severidade",
    "Situação",
    "Resolvido por",
    "Resolvido em (America/Recife)",
    "Observação da resolução",
    "Registrado em (America/Recife)",
]
# O mesmo texto da tela (frontend `ROTULO_INCONSISTENCIA`).
ROTULO_TIPO = {
    "nota_exige_sem_foto": "nota exige foto e não há foto",
    "foto_referenciada_ausente": "foto citada no registro não chegou",
    "foto_sem_exigencia": "foto sem exigência da nota",
    "codigo_nao_mapeado": "código de nota desconhecido",
    "foto_orfa": "foto sem registro",
    "medidor_multiplo": "mais de um medidor",
    "posicao_invalida": "leitura declarada inválida",
    "posicao_ausente": "leitura declarada ausente",
}


@router.get(
    "/exportar",
    response_class=StreamingResponse,
    responses={200: {"content": {"text/csv": {}}}},
)
def exportar(
    db: DB,
    usuario: Supervisor,
    tipo: TipoInconsistencia | None = None,
    severidade: Severidade | None = None,
    resolvido: bool | None = False,
    lote: str | None = None,
    medidor: MedidorQ = None,
    leitura: LeituraQ = None,
) -> StreamingResponse:
    """Os registros do filtro da tela em CSV (`;`, UTF-8 com BOM, protecao de formula)."""
    filtro = {
        "tipo": tipo,
        "severidade": severidade,
        "resolvido": resolvido,
        "lote": lote,
        "medidor": medidor,
        "leitura": leitura,
    }
    trilha.registrar(
        db,
        usuario.id,
        AcaoAdmin.EXPORTACAO,
        "quarentena",
        None,
        {k: str(v) for k, v in filtro.items() if v is not None},
    )
    db.commit()
    base = _filtrar(select(Quarentena), **filtro).order_by(Quarentena.id)

    def linhas():
        for parte in db.scalars(base.execution_options(yield_per=500)).partitions():
            for q in _enriquecer(db, list(parte)):
                yield [
                    q.id,
                    q.lote,
                    q.leitura_id,
                    "/".join(q.medidores),
                    ROTULO_TIPO.get(q.tipo, q.tipo),
                    q.severidade,
                    "resolvido" if q.resolvido else "pendente",
                    q.resolvido_por_nome,
                    q.resolvido_em,
                    (q.detalhe or {}).get("resolucao"),
                    q.criado_em,
                ]

    return planilha_csv.resposta("quarentena.csv", COLUNAS_CSV, linhas())


@router.get("/resumo")
def resumo(db: DB, _: Supervisor) -> dict[str, dict[str, int]]:
    linhas = db.execute(
        select(Quarentena.tipo, Quarentena.resolvido, func.count()).group_by(
            Quarentena.tipo, Quarentena.resolvido
        )
    ).all()
    saida: dict[str, dict[str, int]] = {}
    for tipo, res, n in linhas:
        saida.setdefault(tipo, {"pendentes": 0, "resolvidos": 0})
        saida[tipo]["resolvidos" if res else "pendentes"] = n
    return saida


CONTAGEM_MUDOU = "a quantidade de pendentes do filtro mudou; confira antes de resolver"


def _pendentes_do_filtro(filtro: FiltroQuarentenaIn, ate_id: int):
    consulta = select(Quarentena.id).where(Quarentena.resolvido.is_(False), Quarentena.id <= ate_id)
    if filtro.tipo:
        consulta = consulta.where(Quarentena.tipo == filtro.tipo.value)
    if filtro.severidade:
        consulta = consulta.where(Quarentena.severidade == filtro.severidade.value)
    if filtro.lote:
        consulta = consulta.where(
            Quarentena.lote_id.in_(select(Lote.id).where(Lote.nome == filtro.lote))
        )
    return consulta


def _marcar_resolvidos(db: Session, ids: list[int], usuario_id: int, observacao: str | None):
    """UPDATE unico, como o unitario faria item a item: quem, quando e, no `detalhe`, a
    observacao (`resolucao`) e a marca `resolucao_em_lote`."""
    extra: dict = {"resolucao_em_lote": True}
    if observacao:
        extra["resolucao"] = observacao
    db.execute(
        update(Quarentena)
        .where(Quarentena.id.in_(ids))
        .values(
            resolvido=True,
            resolvido_por=f"usuario:{usuario_id}",
            resolvido_em=datetime.now(UTC),
            # detalhe nulo (SQL ou JSON `null`) vira so o extra; objeto ganha as chaves
            detalhe=case(
                (
                    func.jsonb_typeof(Quarentena.detalhe) == "object",
                    Quarentena.detalhe.op("||")(cast(extra, JSONB)),
                ),
                else_=cast(extra, JSONB),
            ),
        )
        .execution_options(synchronize_session=False)
    )


@router.post(
    "/resolver-lote",
    response_model=ResolverLoteQuarentenaOut,
    responses={409: {"description": "modo filtro: a contagem mudou; `atual` traz a nova"}},
)
def resolver_lote(
    dados: ResolverLoteQuarentenaIn, db: DB, usuario: Supervisor
) -> ResolverLoteQuarentenaOut | JSONResponse:
    """Resolve varios registros num commit so. Dois modos:

    - `ids` (1 a 500, sem repeticao): cada id volta `ok`, `nao_encontrado` ou `ja_resolvido`;
      um recusado nao derruba os outros. As linhas sao travadas em ordem de id (dois lotes
      concorrentes nao se travam em ciclo).
    - `filtro` (`tipo`, `severidade`, `lote`; so pendentes) + `ate_id` + `esperado`: trava os
      pendentes do filtro com id <= `ate_id` (o maior id da consulta que o supervisor viu:
      registro que chegou depois fica de fora) e so resolve se forem exatamente `esperado` (no
      maximo 20 mil); se a contagem do recorte mudou, 409 com `atual` e nada e resolvido. O
      supervisor nunca resolve mais do que viu.

    Grava `resolvido_por`, `resolvido_em` e, no `detalhe`, `resolucao` (observacao) e
    `resolucao_em_lote: true`."""
    if dados.ids is not None:
        travados = {
            q.id: q.resolvido
            for q in db.execute(
                select(Quarentena.id, Quarentena.resolvido)
                .where(Quarentena.id.in_(dados.ids))
                .order_by(Quarentena.id)
                .with_for_update()
            )
        }
        aceitos = [i for i in dados.ids if travados.get(i) is False]
        if aceitos:
            _marcar_resolvidos(db, aceitos, usuario.id, dados.observacao)
            trilha.registrar(
                db,
                usuario.id,
                AcaoAdmin.QUARENTENA_RESOLVIDA_EM_LOTE,
                "quarentena",
                None,
                {"modo": "ids", "resolvidos": len(aceitos), "ids": aceitos[:50]},
            )
        db.commit()
        itens = [
            ResolverLoteItemOut(id=i, ok=True)
            if travados.get(i) is False
            else ResolverLoteItemOut(
                id=i, ok=False, recusa="nao_encontrado" if i not in travados else "ja_resolvido"
            )
            for i in dados.ids
        ]
        return ResolverLoteQuarentenaOut(
            resolvidos=len(aceitos), recusados=len(itens) - len(aceitos), itens=itens
        )

    ids = list(
        db.scalars(
            _pendentes_do_filtro(dados.filtro, dados.ate_id)
            .order_by(Quarentena.id)
            .limit(LIMITE_QUARENTENA_FILTRO + 1)
            .with_for_update()
        )
    )
    if len(ids) != dados.esperado:
        db.rollback()
        atual = (
            len(ids)
            if len(ids) <= LIMITE_QUARENTENA_FILTRO
            else db.scalar(
                select(func.count()).select_from(
                    _pendentes_do_filtro(dados.filtro, dados.ate_id).subquery()
                )
            )
        )
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content={"detail": CONTAGEM_MUDOU, "atual": atual},
        )
    _marcar_resolvidos(db, ids, usuario.id, dados.observacao)
    trilha.registrar(
        db,
        usuario.id,
        AcaoAdmin.QUARENTENA_RESOLVIDA_EM_LOTE,
        "quarentena",
        None,
        {
            "modo": "filtro",
            "resolvidos": len(ids),
            "filtro": dados.filtro.model_dump(mode="json", exclude_none=True),
            "ate_id": dados.ate_id,
        },
    )
    db.commit()
    return ResolverLoteQuarentenaOut(resolvidos=len(ids), recusados=0, itens=[])


@router.post("/{quarentena_id}/resolver", response_model=QuarentenaOut)
def resolver(
    quarentena_id: int, dados: ResolverQuarentenaIn, db: DB, usuario: Supervisor
) -> QuarentenaOut:
    # Trava a linha e relê `resolvido` depois da trava: dois supervisores (ou o unitario e um
    # lote) ao mesmo tempo nao resolvem o mesmo registro duas vezes.
    item = db.scalar(
        select(Quarentena)
        .where(Quarentena.id == quarentena_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if item is None:
        db.rollback()
        raise HTTPException(status.HTTP_404_NOT_FOUND, "registro nao encontrado")
    if item.resolvido:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "ja resolvido")
    item.resolvido = True
    item.resolvido_por = f"usuario:{usuario.id}"
    item.resolvido_em = datetime.now(UTC)
    if dados.observacao:
        item.detalhe = {**(item.detalhe or {}), "resolucao": dados.observacao}
    trilha.registrar(db, usuario.id, AcaoAdmin.QUARENTENA_RESOLVIDA, "quarentena", item.id)
    db.commit()
    db.refresh(item)
    return _enriquecer(db, [item])[0]
