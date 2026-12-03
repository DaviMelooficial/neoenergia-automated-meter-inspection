"""Registro de atividades (so admin): a trilha `eventos_admin` junto com os eventos de acesso
de `log_acesso`. Regras em `inspecao.trilha`."""

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from inspecao import trilha
from inspecao.auth.deps import Admin
from inspecao.db import get_db
from inspecao.schemas import AtividadeOut, Pagina

router = APIRouter(prefix="/registro-atividades", tags=["registro-atividades"])
DB = Annotated[Session, Depends(get_db)]


@router.get("", response_model=Pagina[AtividadeOut])
def listar(
    db: DB,
    _: Admin,
    usuario: Annotated[int | None, Query(description="id do usuario")] = None,
    acao: Annotated[str | None, Query(description="uma das acoes de `/acoes`")] = None,
    de: Annotated[date | None, Query(description="dia de Recife, inclusivo")] = None,
    ate: Annotated[date | None, Query(description="dia de Recife, inclusivo")] = None,
    pagina: int = Query(1, ge=1),
    por_pagina: int = Query(50, ge=1, le=200),
) -> Pagina[AtividadeOut]:
    """Do mais recente para o mais antigo. Inclui login, logout, falhas de login e troca de
    senha (de `log_acesso`); o refresh de token fica de fora."""
    if acao and acao not in trilha.ACOES:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "acao desconhecida")
    if de and ate and de > ate:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "o inicio vem depois do fim")
    total, itens = trilha.consultar(db, usuario, acao, de, ate, pagina, por_pagina)
    return Pagina(itens=itens, total=total, pagina=pagina, por_pagina=por_pagina)


@router.get("/acoes", response_model=list[str])
def acoes(_: Admin) -> list[str]:
    """As acoes que o filtro aceita."""
    return trilha.ACOES
