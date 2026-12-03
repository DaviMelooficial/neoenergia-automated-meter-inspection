"""Administracao do processamento (so admin): saude do sistema, reprocessar a triagem de um
lote, recalcular as sugestoes com uma politica, sortear a auditoria amostral, o prazo D+1 e a
retencao (so leitura). O status dos jobs vem de `GET /jobs`. Toda acao vai para a trilha."""

from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from inspecao import auditoria, configuracao, retencao, trilha
from inspecao.auth.deps import Admin
from inspecao.config import get_settings
from inspecao.db import get_db
from inspecao.enums import AcaoAdmin, StatusJob, TipoJob
from inspecao.inference.detector import DetectorMalConfigurado
from inspecao.jobs import fila
from inspecao.jobs.cli import payload_recalcular
from inspecao.models import Job, Lote
from inspecao.monitoramento import sinais
from inspecao.schemas import (
    JobOut,
    RecalcularIn,
    RegraPrazoIn,
    RegraPrazoOut,
    RetencaoOut,
    SaudeOut,
)
from inspecao.storage.local import LocalFileStorage

router = APIRouter(prefix="/processamento", tags=["processamento"])
DB = Annotated[Session, Depends(get_db)]

# Worker vivo: concluiu algum job nos ultimos 10 minutos, ou nao ha nada esperando.
LIMITE_WORKER = timedelta(minutes=10)


def _banco(db: Session) -> tuple[bool, str | None]:
    try:
        db.execute(text("SELECT 1"))
        return True, None
    except Exception as erro:  # pragma: no cover - depende do ambiente
        return False, str(erro)[:200]


def _storage() -> tuple[bool, str | None]:
    try:
        ok = LocalFileStorage().verificar_saude()
        return ok, None if ok else "nao foi possivel gravar e ler um arquivo de teste"
    except Exception as erro:  # pragma: no cover
        return False, str(erro)[:200]


def _modelo() -> tuple[bool, str | None, str | None]:
    """O detector configurado e a politica dele resolvem (e o mesmo que os workers carregam)."""
    try:
        ativa = sinais.politica_ativa()
    except DetectorMalConfigurado as erro:
        return False, str(erro)[:300], None
    s = get_settings()
    if s.detector_qualidade == "onnx":
        caminho = s.caminho_absoluto(s.modelo_qualidade_path)
        if not caminho.is_file():
            return False, f"arquivo do modelo ausente: {caminho.name}", ativa.versao
        return True, f"modelo {caminho.stem}", ativa.versao
    return True, f"detector {s.detector_qualidade}", ativa.versao


@router.get("/saude", response_model=SaudeOut)
def saude(db: DB, _: Admin) -> SaudeOut:
    """Banco, storage, modelo (detector e politica vigente) e worker (pelo ultimo job
    concluido e pela fila)."""
    banco_ok, banco_erro = _banco(db)
    storage_ok, storage_erro = _storage()
    modelo_ok, modelo_detalhe, politica = _modelo()
    agora = datetime.now(UTC)
    ultimo, pendentes, processando, erros = db.execute(
        select(
            func.max(Job.concluido_em).filter(Job.status == StatusJob.CONCLUIDO.value),
            func.count().filter(Job.status == StatusJob.PENDENTE.value),
            func.count().filter(Job.status == StatusJob.PROCESSANDO.value),
            func.count().filter(
                Job.status == StatusJob.ERRO.value, Job.criado_em >= agora - timedelta(days=1)
            ),
        )
    ).one()
    worker_ok = (not pendentes and not processando) or (
        ultimo is not None and agora - ultimo <= LIMITE_WORKER
    )
    tudo_ok = banco_ok and storage_ok and modelo_ok and worker_ok
    return SaudeOut(
        status="ok" if tudo_ok else "degradado",
        banco={"ok": banco_ok, "detalhe": banco_erro},
        storage={"ok": storage_ok, "detalhe": storage_erro},
        modelo={"ok": modelo_ok, "detalhe": modelo_detalhe},
        politica_vigente=politica,
        worker={
            "ok": worker_ok,
            "ultimo_concluido_em": ultimo,
            "pendentes": int(pendentes),
            "processando": int(processando),
            "com_erro_24h": int(erros),
            "limite_minutos": int(LIMITE_WORKER.total_seconds() // 60),
        },
    )


def _lote(db: Session, lote_id: int) -> Lote:
    lote = db.get(Lote, lote_id)
    if lote is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "lote nao encontrado")
    return lote


@router.post(
    "/lotes/{lote_id}/triagem", response_model=JobOut, status_code=status.HTTP_202_ACCEPTED
)
def reprocessar_triagem(lote_id: int, db: DB, admin: Admin) -> JobOut:
    """O `reprocessar` da CLI: enfileira a triagem das leituras do lote que ainda estao
    `recebida` ou sem resultado do detector atual. Nao reabre decisao humana."""
    lote = _lote(db, lote_id)
    job = fila.enfileirar(db, TipoJob.REPROCESSAR_LOTE, {"lote_id": lote.id})
    trilha.registrar(
        db, admin.id, AcaoAdmin.TRIAGEM_REPROCESSADA, "lote", lote.nome, {"job_id": job.id}
    )
    db.commit()
    return JobOut.model_validate(job)


@router.post(
    "/lotes/{lote_id}/recalcular",
    response_model=JobOut,
    status_code=status.HTTP_202_ACCEPTED,
    responses={422: {"description": "politica inexistente ou que nao casa com o detector"}},
)
def recalcular(lote_id: int, dados: RecalcularIn, db: DB, admin: Admin) -> JobOut:
    """Reaplica uma politica aos resultados gravados do lote, sem reabrir imagem: so muda a
    fila sugerida do que esta pendente. A politica e validada como na CLI
    (`jobs.cli.payload_recalcular`); vazia, vale a do worker que pegar o job."""
    lote = _lote(db, lote_id)
    try:
        payload = payload_recalcular(dados.politica or None)
    except LookupError as erro:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, str(erro.args[0] if erro.args else erro)
        ) from None
    job = fila.enfileirar(db, TipoJob.RECALCULAR_DECISAO, {"lote_id": lote.id, **payload})
    trilha.registrar(
        db,
        admin.id,
        AcaoAdmin.SUGESTOES_RECALCULADAS,
        "lote",
        lote.nome,
        {"job_id": job.id, "politica": payload.get("politica")},
    )
    db.commit()
    return JobOut.model_validate(job)


@router.post("/auditoria/sortear")
def sortear_auditoria(db: DB, admin: Admin) -> dict[str, int]:
    """O `auditoria-sortear` da CLI: sorteia para segundo revisor as decisoes ainda sem
    sorteio. Idempotente; contas de teste ficam de fora."""
    da_fila = auditoria.sortear_decididas(db, commit_por_item=True)
    automaticas = auditoria.sortear_automaticas(db, commit_por_item=True)
    contagem = {"fila": da_fila, **automaticas}
    trilha.registrar(db, admin.id, AcaoAdmin.AUDITORIA_SORTEADA, None, None, contagem)
    db.commit()
    return contagem


@router.get("/prazo", response_model=RegraPrazoOut)
def obter_prazo(db: DB, _: Admin) -> RegraPrazoOut:
    return RegraPrazoOut.model_validate(asdict(configuracao.regra_do_prazo(db)))


@router.put("/prazo", response_model=RegraPrazoOut)
def gravar_prazo(dados: RegraPrazoIn, db: DB, admin: Admin) -> RegraPrazoOut:
    """Muda a regra do prazo para todas as telas (Lotes, Operacao, aviso do menu)."""
    antes = asdict(configuracao.regra_do_prazo(db))
    regra = configuracao.RegraPrazo(**dados.model_dump())
    configuracao.gravar_prazo(db, regra, admin.id)
    trilha.registrar(
        db,
        admin.id,
        AcaoAdmin.CONFIGURACAO_ALTERADA,
        "configuracao",
        configuracao.CHAVE_PRAZO,
        {"antes": antes, "depois": asdict(regra)},
    )
    db.commit()
    return RegraPrazoOut.model_validate(asdict(regra))


@router.get("/retencao", response_model=RetencaoOut)
def obter_retencao(db: DB, _: Admin) -> RetencaoOut:
    """A configuracao da retencao (do servidor, nao da tela) e quanto ela alcancaria hoje."""
    s = get_settings()
    n = retencao.contar(db, s.retencao_dias, datetime.now(UTC))
    return RetencaoOut(
        ativa=s.retencao_ativa,
        dias=s.retencao_dias,
        lotes_elegiveis=n["lotes"],
        fotos_elegiveis=n["fotos"],
    )
