from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import JSONResponse
from sqlalchemy import case, cast, func, select, update
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Session

from inspecao.auth.deps import Supervisor
from inspecao.db import get_db
from inspecao.enums import Severidade, TipoInconsistencia
from inspecao.models import Lote, Quarentena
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


@router.get("", response_model=PaginaQuarentenaOut)
def listar(
    db: DB,
    _: Supervisor,
    tipo: TipoInconsistencia | None = None,
    severidade: Severidade | None = None,
    resolvido: bool | None = False,
    lote: str | None = None,
    pagina: int = Query(1, ge=1),
    por_pagina: int = Query(50, ge=1, le=200),
) -> PaginaQuarentenaOut:
    base = select(Quarentena)
    if tipo:
        base = base.where(Quarentena.tipo == tipo.value)
    if severidade:
        base = base.where(Quarentena.severidade == severidade.value)
    if resolvido is not None:
        base = base.where(Quarentena.resolvido.is_(resolvido))
    if lote:
        base = base.join(Lote).where(Lote.nome == lote)
    sub = base.subquery()
    total, ate_id = db.execute(select(func.count(), func.max(sub.c.id))).one()
    itens = db.scalars(
        base.order_by(Quarentena.id).offset((pagina - 1) * por_pagina).limit(por_pagina)
    ).all()
    return PaginaQuarentenaOut(
        itens=itens, total=total, pagina=pagina, por_pagina=por_pagina, ate_id=ate_id
    )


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
    db.commit()
    db.refresh(item)
    return QuarentenaOut.model_validate(item)
