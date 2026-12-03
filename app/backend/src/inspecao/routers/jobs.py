"""Jobs da fila: status, erro em texto para a tela e o progresso da triagem do lote."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from inspecao import lotes as lotes_mod
from inspecao.auth.deps import Supervisor
from inspecao.db import get_db
from inspecao.enums import StatusJob, TipoJob
from inspecao.models import Job, Lote
from inspecao.rotulagem.servico import eh_admin
from inspecao.schemas import JobDetalheOut

router = APIRouter(prefix="/jobs", tags=["jobs"])
DB = Annotated[Session, Depends(get_db)]


# Jobs do lote inteiro: o payload e so o lote (e a politica). Os de uma leitura (triagem,
# validacao) dizem qual leitura a maquina reabriu; para quem nao e admin o payload sai vazio,
# como a decisao alheia em `ocultar_decisao`, para nao virar pista de leitura em auditoria.
PAYLOAD_VISIVEL = {
    TipoJob.INGERIR_LOTE.value,
    TipoJob.REPROCESSAR_LOTE.value,
    TipoJob.RECALCULAR_DECISAO.value,
}


def job_detalhe(db: Session, job: Job, admin: bool = True) -> JobDetalheOut:
    lote = lotes_mod.lote_do_job(db, job)
    return JobDetalheOut.model_validate(
        JobDetalheOut.model_validate(job).model_dump()
        | ({} if admin or job.tipo in PAYLOAD_VISIVEL else {"payload": {}})
        | {
            "erro_resumido": lotes_mod.resumo_do_erro_do_job(job, lote),
            "lote": lote.nome if lote else job.payload.get("lote"),
            "progresso": (
                lotes_mod.progresso(db, lote.id)
                if lote is not None and job.tipo != TipoJob.TRIAGEM_QUALIDADE.value
                else None
            ),
        }
    )


@router.get("", response_model=list[JobDetalheOut])
def listar(
    db: DB,
    usuario: Supervisor,
    tipo: TipoJob | None = None,
    status_: Annotated[StatusJob | None, Query(alias="status")] = None,
    lote: str | None = None,
    limite: int = Query(50, ge=1, le=200),
) -> list[JobDetalheOut]:
    """Os jobs mais recentes primeiro. `lote` filtra os jobs do lote (ingestao, reprocessar
    e recalcular); triagem e validacao sao por leitura e ficam de fora desse filtro."""
    consulta = select(Job)
    if tipo:
        consulta = consulta.where(Job.tipo == tipo.value)
    if status_:
        consulta = consulta.where(Job.status == status_.value)
    if lote:
        lote_id = db.scalar(select(Lote.id).where(Lote.nome == lote))
        condicoes = [Job.payload["lote"].astext == lote]
        if lote_id is not None:
            condicoes.append(Job.payload["lote_id"].astext == str(lote_id))
        consulta = consulta.where(or_(*condicoes))
    jobs = db.scalars(consulta.order_by(Job.id.desc()).limit(limite)).all()
    return [job_detalhe(db, j, eh_admin(usuario)) for j in jobs]


@router.get("/{job_id}", response_model=JobDetalheOut)
def obter(job_id: int, db: DB, usuario: Supervisor) -> JobDetalheOut:
    job = db.get(Job, job_id)
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "job nao encontrado")
    return job_detalhe(db, job, eh_admin(usuario))
