"""Painel de operacao para supervisor e admin: horas economizadas com a decisao em lote,
decididas, pendencias, prazo D+1, ritmo, reprovacoes por motivo e o acerto da fila
sugerida. Definicoes em `inspecao.monitoramento.operacao`."""

from datetime import UTC, date, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from inspecao.auth.deps import Supervisor
from inspecao.db import get_db
from inspecao.monitoramento import operacao
from inspecao.schemas import PainelOperacaoOut, ResumoPrazoOut

router = APIRouter(prefix="/painel", tags=["painel"])
DB = Annotated[Session, Depends(get_db)]


@router.get(
    "/operacao",
    response_model=PainelOperacaoOut,
    responses={422: {"description": "periodo personalizado sem de/ate, invertido ou longo"}},
)
def painel_operacao(
    db: DB,
    _: Supervisor,
    periodo: operacao.Periodo = "7d",
    de: Annotated[date | None, Query(description="so com periodo=personalizado")] = None,
    ate: Annotated[date | None, Query(description="so com periodo=personalizado")] = None,
) -> PainelOperacaoOut:
    """`periodo`: `hoje`, `7d` ou `30d` (dias de America/Recife, ate agora), ou `personalizado`
    com `de` e `ate` (dias de Recife, inclusivos; ate 366 dias). Pendencias e prazo sao do
    momento, nao do periodo."""
    try:
        dados = operacao.painel(db, periodo, datetime.now(UTC), de, ate)
    except ValueError as erro:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(erro)) from None
    return PainelOperacaoOut.model_validate(dados)


@router.get("/prazo", response_model=ResumoPrazoOut)
def resumo_do_prazo(db: DB, _: Supervisor) -> ResumoPrazoOut:
    """Lotes com pendencia atrasados e em atencao pela regra vigente (aviso do menu Lotes)."""
    return ResumoPrazoOut.model_validate(operacao.resumo_do_prazo(db, datetime.now(UTC)))
