"""Tela Lotes: importar um lote pela tela (ZIP), detalhe do lote e recalcular sugestoes."""

import os
import shutil
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from inspecao import lotes as lotes_mod
from inspecao import trilha
from inspecao.auth.deps import Admin, Supervisor
from inspecao.config import get_settings
from inspecao.db import get_db
from inspecao.enums import AcaoAdmin, StatusLote, TipoJob
from inspecao.ingest import notas as notas_mod
from inspecao.ingest import upload as upload_mod
from inspecao.ingest.batch import _checksum, _data_do_lote, perdas_do_reprocessamento
from inspecao.jobs import fila
from inspecao.models import Lote, Quarentena
from inspecao.routers.jobs import job_detalhe
from inspecao.routers.operacao import lote_out
from inspecao.schemas import JobOut, LoteDetalheOut, UploadLoteOut

router = APIRouter(prefix="/lotes", tags=["lotes"])
DB = Annotated[Session, Depends(get_db)]

BLOCO = 1 << 20


def _staging() -> Path:
    s = get_settings()
    return s.caminho_absoluto(s.ingest_staging_dir)


def _gravar_upload(arquivo: UploadFile, pasta: Path) -> Path:
    """Copia o corpo enviado, em blocos, para um temporario em `pasta` (mesmo disco do
    staging), parando no teto de tamanho do ZIP."""
    pasta.mkdir(parents=True, exist_ok=True)
    fd, nome = tempfile.mkstemp(prefix=".zip-", suffix=".zip", dir=pasta)
    caminho = Path(nome)
    total = 0
    try:
        with os.fdopen(fd, "wb") as saida:
            while bloco := arquivo.file.read(BLOCO):
                total += len(bloco)
                if total > upload_mod.MAX_ZIP:
                    raise upload_mod.UploadInvalido("o ZIP passa de 300 MB")
                saida.write(bloco)
    except BaseException:
        caminho.unlink(missing_ok=True)
        raise
    return caminho


@router.post(
    "/upload",
    response_model=UploadLoteOut,
    status_code=status.HTTP_202_ACCEPTED,
    responses={
        409: {"description": "o lote ja existe (no servidor ou no banco)"},
        422: {"description": "ZIP recusado; `detail` diz o motivo"},
    },
)
def importar_lote(arquivo: Annotated[UploadFile, File()], db: DB, usuario: Supervisor):
    """Recebe o ZIP da pasta do lote (`<lote>.zip`: 1 CSV e as fotos JPG), confere tudo
    (`ingest.upload`), extrai em `data/staging/<lote>` e enfileira a ingestao. O lote nasce
    `recebido`, com quem importou; a tela acompanha pelo job."""
    try:
        lote_nome = upload_mod.validar_nome_lote(arquivo.filename)
    except upload_mod.UploadInvalido as erro:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(erro)) from None
    if db.scalar(select(Lote.id).where(Lote.nome == lote_nome)) is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, f"o lote {lote_nome} ja foi importado")
    if not notas_mod.total_no_banco(db):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "os codigos de ocorrencia ainda nao foram carregados: um administrador envia a "
            "planilha em Codigos de ocorrencia antes da primeira importacao",
        )

    staging = _staging()
    try:
        temporario = _gravar_upload(arquivo, staging)
    except upload_mod.UploadInvalido as erro:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(erro)) from None
    try:
        recebido = upload_mod.receber_zip(temporario, lote_nome, staging)
    except upload_mod.UploadInvalido as erro:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(erro)) from None
    except upload_mod.LoteJaExiste:
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"os arquivos do lote {lote_nome} ja estao no servidor"
        ) from None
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
            importado_por=usuario.id,
            importado_em=datetime.now(UTC),
        )
        db.add(lote)
        db.flush()
        job = fila.enfileirar(
            db, TipoJob.INGERIR_LOTE, {"lote": lote_nome, "reprocessar": False}, max_tentativas=1
        )
        trilha.registrar(
            db,
            usuario.id,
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
