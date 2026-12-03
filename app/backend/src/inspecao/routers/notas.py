"""Codigos de ocorrencia (notas do leiturista): lista e carga da planilha pela tela."""

import io
from typing import Annotated

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from inspecao import trilha
from inspecao.auth.deps import Admin
from inspecao.db import get_db
from inspecao.enums import AcaoAdmin
from inspecao.ingest import notas as notas_mod
from inspecao.models import NotaOcorrencia
from inspecao.schemas import NotaOut, PreviaPlanilhaNotasOut

router = APIRouter(prefix="/notas", tags=["notas"])
DB = Annotated[Session, Depends(get_db)]

MAX_PLANILHA = 5 * 1024 * 1024  # a planilha real tem ~10 KB


@router.get("", response_model=list[NotaOut])
def listar(db: DB, _: Admin) -> list[NotaOcorrencia]:
    return db.scalars(select(NotaOcorrencia).order_by(NotaOcorrencia.codigo)).all()


@router.post(
    "/planilha",
    response_model=PreviaPlanilhaNotasOut,
    responses={422: {"description": "planilha recusada; `detail` diz o motivo"}},
)
def carregar_planilha(
    arquivo: Annotated[UploadFile, File()],
    db: DB,
    admin: Admin,
    confirmar: Annotated[bool, Query()] = False,
) -> PreviaPlanilhaNotasOut:
    """Planilha NOTA | DESCRICAO | NOTA EXIGE FOTO? (SIM/NAO). Sem `confirmar`: so a previa
    (novos, alterados, ausentes), nada e gravado. Com `confirmar=true`: o mesmo arquivo e
    aplicado (upsert; codigo ausente da planilha continua no banco) e a previa volta com
    `aplicado`. A ingestao passa a usar o que esta no banco."""
    dados = arquivo.file.read(MAX_PLANILHA + 1)
    if len(dados) > MAX_PLANILHA:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "a planilha passa de 5 MB")
    try:
        lidas = notas_mod.ler_planilha(io.BytesIO(dados))
    except notas_mod.PlanilhaInvalida as erro:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(erro)) from None
    if not lidas:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "a planilha nao tem codigos")
    previa = notas_mod.comparar(db, lidas)
    if confirmar:
        notas_mod.aplicar(db, lidas)
        trilha.registrar(
            db,
            admin.id,
            AcaoAdmin.PLANILHA_NOTAS_APLICADA,
            "planilha",
            arquivo.filename,
            {k: len(v) for k, v in previa.items() if isinstance(v, list)},
        )
        db.commit()
    return PreviaPlanilhaNotasOut(**previa, aplicado=confirmar)
