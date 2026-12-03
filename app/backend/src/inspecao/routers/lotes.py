"""Tela Lotes: importar um lote pela tela (ZIP), detalhe, recalcular sugestoes e descartar
o lote cuja importacao falhou."""

import errno
import logging
import os
import shutil
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from inspecao import lotes as lotes_mod
from inspecao import trilha
from inspecao.auth.deps import Admin, Supervisor, origem_da_requisicao
from inspecao.auth.service import registrar_acesso
from inspecao.config import get_settings
from inspecao.db import get_db
from inspecao.enums import AcaoAdmin, EventoAcesso, StatusJob, StatusLote, TipoJob
from inspecao.ingest import notas as notas_mod
from inspecao.ingest import upload as upload_mod
from inspecao.ingest.batch import (
    LoteComDecisoes,
    _checksum,
    _data_do_lote,
    limpar_storage,
    perdas_do_reprocessamento,
    travar_lote,
)
from inspecao.jobs import fila
from inspecao.models import Foto, Job, Lote, Quarentena
from inspecao.routers.jobs import job_detalhe
from inspecao.routers.operacao import lote_out
from inspecao.schemas import JobOut, LoteDetalheOut, UploadLoteOut
from inspecao.storage.local import LocalFileStorage

log = logging.getLogger(__name__)
router = APIRouter(prefix="/lotes", tags=["lotes"])
DB = Annotated[Session, Depends(get_db)]

BLOCO = 1 << 20
# Sem espaco em disco (ou cota): 507 com mensagem para a tela, nunca 500.
SEM_ESPACO = (errno.ENOSPC, errno.EDQUOT)
MSG_SEM_ESPACO = "sem espaco no servidor para receber o lote; avise o administrador"


def _staging() -> Path:
    s = get_settings()
    return s.caminho_absoluto(s.ingest_staging_dir)


def _sem_espaco(erro: OSError) -> HTTPException | None:
    if erro.errno in SEM_ESPACO:
        return HTTPException(status.HTTP_507_INSUFFICIENT_STORAGE, MSG_SEM_ESPACO)
    return None


def _checar_antes(db: Session, lote_nome: str) -> None:
    if db.scalar(select(Lote.id).where(Lote.nome == lote_nome)) is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, f"o lote {lote_nome} ja foi importado")
    if not notas_mod.total_no_banco(db):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "os codigos de ocorrencia ainda nao foram carregados: um administrador envia a "
            "planilha em Codigos de ocorrencia antes da primeira importacao",
        )
    # Fecha a transacao da checagem: o upload pode levar minutos, e a conexao do pool nao
    # pode ficar "idle in transaction" esse tempo todo.
    db.rollback()


async def _receber_corpo(request: Request, pasta: Path) -> Path:
    """Le o corpo em streaming direto para um temporario em `pasta` (mesmo disco do
    staging, uma copia so), cortando com 413 no teto do ZIP, com ou sem nginx na frente."""
    declarado = request.headers.get("content-length")
    if declarado and declarado.isdigit() and int(declarado) > upload_mod.MAX_ZIP:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "o ZIP passa de 300 MB")
    await run_in_threadpool(pasta.mkdir, parents=True, exist_ok=True)
    fd, nome = tempfile.mkstemp(prefix=".zip-", suffix=".zip", dir=pasta)
    caminho = Path(nome)
    total = 0
    try:
        with os.fdopen(fd, "wb") as saida:
            async for bloco in request.stream():
                total += len(bloco)
                if total > upload_mod.MAX_ZIP:
                    raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "o ZIP passa de 300 MB")
                await run_in_threadpool(saida.write, bloco)
    except OSError as erro:
        caminho.unlink(missing_ok=True)
        raise (_sem_espaco(erro) or erro) from None
    except BaseException:
        caminho.unlink(missing_ok=True)
        raise
    if total == 0:
        caminho.unlink(missing_ok=True)
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "o arquivo enviado esta vazio")
    return caminho


def _registrar(db: Session, temporario: Path, lote_nome: str, usuario_id: int) -> UploadLoteOut:
    """Confere e extrai o ZIP, grava o lote `recebido` e enfileira a ingestao (sincrono: roda
    no threadpool)."""
    staging = _staging()
    try:
        recebido = upload_mod.receber_zip(temporario, lote_nome, staging)
    except upload_mod.UploadInvalido as erro:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(erro)) from None
    except upload_mod.LoteJaExiste:
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"os arquivos do lote {lote_nome} ja estao no servidor"
        ) from None
    except OSError as erro:
        raise (_sem_espaco(erro) or erro) from None
    finally:
        temporario.unlink(missing_ok=True)

    data_extracao, hora_extracao = _data_do_lote(lote_nome)
    try:
        lote = Lote(
            nome=lote_nome,
            data_extracao=data_extracao,
            hora_extracao=hora_extracao,
            csv_nome=recebido.csv_nome,
            checksum_csv=_checksum(recebido.pasta / recebido.csv_nome),
            status_processamento=StatusLote.RECEBIDO.value,
            importado_por=usuario_id,
            importado_em=datetime.now(UTC),
        )
        db.add(lote)
        db.flush()
        job = fila.enfileirar(
            db, TipoJob.INGERIR_LOTE, {"lote": lote_nome, "reprocessar": False}, max_tentativas=1
        )
        trilha.registrar(
            db,
            usuario_id,
            AcaoAdmin.LOTE_IMPORTADO,
            "lote",
            lote_nome,
            {"job_id": job.id, "leituras": recebido.leituras, "fotos": recebido.fotos},
        )
        db.commit()
    except BaseException:
        # Sem o registro no banco, a pasta extraida impediria um novo envio do mesmo lote.
        db.rollback()
        shutil.rmtree(recebido.pasta, ignore_errors=True)
        raise
    return UploadLoteOut(
        lote=lote_nome,
        lote_id=lote.id,
        job_id=job.id,
        leituras=recebido.leituras,
        fotos=recebido.fotos,
    )


@router.post(
    "/upload",
    response_model=UploadLoteOut,
    status_code=status.HTTP_202_ACCEPTED,
    responses={
        409: {"description": "o lote ja existe (no servidor ou no banco)"},
        413: {"description": "o ZIP passa de 300 MB"},
        422: {"description": "ZIP recusado; `detail` diz o motivo"},
        507: {"description": "sem espaco no servidor"},
    },
    openapi_extra={
        "requestBody": {
            "required": True,
            "description": "o ZIP da pasta do lote, como corpo bruto (nao multipart)",
            "content": {"application/zip": {"schema": {"type": "string", "format": "binary"}}},
        }
    },
)
async def importar_lote(
    request: Request,
    db: DB,
    usuario: Supervisor,
    nome: Annotated[str, Query(description="nome do arquivo: <lote>.zip", max_length=200)],
) -> UploadLoteOut:
    """Recebe o ZIP da pasta do lote (`<lote>.zip`: 1 CSV e as fotos JPG) como corpo bruto,
    em streaming (a autenticacao vem antes de qualquer byte do corpo), confere tudo
    (`ingest.upload`), extrai em `data/staging/<lote>` e enfileira a ingestao. O lote nasce
    `recebido`, com quem importou; a tela acompanha pelo job."""
    # O id antes de qualquer rollback: depois dele o objeto expira, e ler `usuario.id` faria um
    # SELECT aqui, no event loop.
    usuario_id = usuario.id
    try:
        lote_nome = upload_mod.validar_nome_lote(nome)
    except upload_mod.UploadInvalido as erro:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(erro)) from None
    await run_in_threadpool(_checar_antes, db, lote_nome)
    temporario = await _receber_corpo(request, _staging())
    return await run_in_threadpool(_registrar, db, temporario, lote_nome, usuario_id)


@router.get("/{lote_id}", response_model=LoteDetalheOut)
def detalhe(lote_id: int, db: DB, _: Supervisor) -> LoteDetalheOut:
    """O lote com a quarentena por tipo (pendentes e resolvidos), o que um reprocessamento
    apagaria, se os arquivos ainda estao no servidor e o ultimo job de ingestao."""
    lote = db.get(Lote, lote_id)
    if lote is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "lote nao encontrado")
    calculado = lotes_mod.resumir(db, [lote], datetime.now(UTC))[0]
    quarentena = [
        {"tipo": tipo, "severidade": sev, "pendentes": int(pend), "resolvidos": int(res)}
        for tipo, sev, pend, res in db.execute(
            select(
                Quarentena.tipo,
                Quarentena.severidade,
                func.count().filter(Quarentena.resolvido.is_(False)),
                func.count().filter(Quarentena.resolvido.is_(True)),
            )
            .where(Quarentena.lote_id == lote.id)
            .group_by(Quarentena.tipo, Quarentena.severidade)
            .order_by(Quarentena.severidade, func.count().desc())
        )
    ]
    perdas = perdas_do_reprocessamento(db, lote.id)
    job = lotes_mod.ultimos_jobs_de_ingestao(db, [lote.nome]).get(lote.nome)
    return lote_out(
        lote,
        calculado,
        LoteDetalheOut,
        quarentena=quarentena,
        perdas_reprocessamento=perdas,
        pode_reprocessar=not any(perdas.values()),
        arquivos_no_servidor=(_staging() / lote.nome).is_dir(),
        ultimo_job=job_detalhe(db, job) if job else None,
    )


@router.post("/{lote_id}/recalcular", response_model=JobOut, status_code=status.HTTP_202_ACCEPTED)
def recalcular_sugestoes(lote_id: int, db: DB, admin: Admin) -> JobOut:
    """Reaplica a politica do worker aos resultados gravados do lote (sem reabrir imagem):
    so muda a fila sugerida do que esta pendente; decisao humana nao e tocada."""
    lote = db.get(Lote, lote_id)
    if lote is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "lote nao encontrado")
    job = fila.enfileirar(db, TipoJob.RECALCULAR_DECISAO, {"lote_id": lote.id})
    trilha.registrar(
        db, admin.id, AcaoAdmin.SUGESTOES_RECALCULADAS, "lote", lote.nome, {"job_id": job.id}
    )
    db.commit()
    return JobOut.model_validate(job)


@router.delete("/{lote_id}", status_code=status.HTTP_204_NO_CONTENT)
def descartar(lote_id: int, db: DB, admin: Admin, request: Request) -> None:
    """Descarta um lote cuja importacao falhou: apaga o registro e a pasta do staging, para o
    mesmo lote poder ser enviado de novo, corrigido. So sem trabalho humano (decisao,
    auditoria, rotulo, quarentena resolvida) e sem importacao em andamento. Quem descartou
    fica em `log_acesso` (evento `lote_descartado`, identificador `lote:<nome>`) e na trilha de
    atividades (`eventos_admin`, acao `lote_descartado`)."""
    lote = db.scalar(select(Lote).where(Lote.id == lote_id).with_for_update())
    if lote is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "lote nao encontrado")
    job = lotes_mod.ultimos_jobs_de_ingestao(db, [lote.nome]).get(lote.nome)
    situacao, _ = lotes_mod.status_efetivo(lote, job)
    if situacao != StatusLote.FALHOU.value:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "so um lote cuja importacao falhou pode ser descartado"
        )
    em_andamento = db.scalar(
        select(Job.id).where(
            Job.tipo == TipoJob.INGERIR_LOTE.value,
            Job.payload["lote"].astext == lote.nome,
            Job.status.in_([StatusJob.PENDENTE.value, StatusJob.PROCESSANDO.value]),
        )
    )
    if em_andamento:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "ha uma importacao deste lote na fila ou em andamento; aguarde antes de descartar",
        )
    travar_lote(db, lote.id)
    perdas = perdas_do_reprocessamento(db, lote.id)
    if any(perdas.values()):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            {"codigo": "lote_com_decisoes", "mensagem": str(LoteComDecisoes(lote.nome, perdas))}
            | perdas,
        )
    nome = lote.nome
    chaves = list(db.scalars(select(Foto.caminho_storage).where(Foto.lote_id == lote.id)))
    db.delete(lote)
    registrar_acesso(
        db,
        EventoAcesso.LOTE_DESCARTADO,
        origem_da_requisicao(request),
        usuario_id=admin.id,
        identificador=f"lote:{nome}",
    )
    # Leva B: tambem na trilha de atividades (os descartes antigos ficam so em log_acesso).
    trilha.registrar(db, admin.id, AcaoAdmin.LOTE_DESCARTADO, "lote", nome)
    db.commit()
    log.warning("lote %s descartado por usuario:%s", nome, admin.id)
    # Depois do commit: so entao o mesmo lote pode ser enviado de novo.
    shutil.rmtree(_staging() / nome, ignore_errors=True)
    limpar_storage(LocalFileStorage(), chaves)
