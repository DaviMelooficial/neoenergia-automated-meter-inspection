"""Painel de operacao para supervisor e admin: horas economizadas com a decisao em lote,
decididas, pendencias, prazo D+1, ritmo, reprovacoes por motivo e o acerto da fila
sugerida. Definicoes em `inspecao.monitoramento.operacao`."""

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from inspecao.auth.deps import Supervisor
from inspecao.db import get_db
from inspecao.monitoramento import operacao
from inspecao.schemas import PainelOperacaoOut

router = APIRouter(prefix="/painel", tags=["painel"])
DB = Annotated[Session, Depends(get_db)]


@router.get("/operacao", response_model=PainelOperacaoOut)
def painel_operacao(db: DB, _: Supervisor, periodo: operacao.Periodo = "7d") -> PainelOperacaoOut:
    """`periodo`: `hoje`, `7d` ou `30d` (dias de America/Recife, ate agora). Pendencias e
    prazo sao do momento, nao do periodo."""
    return PainelOperacaoOut.model_validate(operacao.painel(db, periodo, datetime.now(UTC)))
