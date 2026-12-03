"""Situacao dos lotes para a tela Lotes: processamento da importacao, andamento da fila,
prazo D+1 e o ultimo job de ingestao. Usado por `GET /lotes`, `GET /lotes/{id}` e `/jobs`."""

from collections.abc import Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from inspecao.configuracao import regra_do_prazo
from inspecao.enums import StatusJob, StatusLeitura, StatusLote, TipoJob
from inspecao.ingest.batch import STATUS_DECIDIDOS, STATUS_EM_PROCESSAMENTO
from inspecao.models import Job, Leitura, Lote, Usuario
from inspecao.monitoramento.operacao import prazo_do_lote

# Pendentes sem fila sugerida (anteriores a sugestao), como a aba "Outras" da Fila.
SEM_FILA = "outras"
INTERROMPIDA = "a importacao foi interrompida antes de terminar; use Tentar de novo"
ERROS_COM_MENSAGEM = (
    "inspecao.ingest.batch.LoteComDecisoes",
    "inspecao.ingest.notas.NotasNaoCarregadas",
)


def ultimos_jobs_de_ingestao(db: Session, nomes: Sequence[str]) -> dict[str, Job]:
    """O job de ingestao mais recente de cada lote (por `payload.lote`)."""
    if not nomes:
        return {}
    chave = Job.payload["lote"].astext
    linhas = db.scalars(
        select(Job)
        .where(Job.tipo == TipoJob.INGERIR_LOTE.value, chave.in_(list(nomes)))
        .distinct(chave)
        .order_by(chave, Job.id.desc())
    ).all()
    return {j.payload["lote"]: j for j in linhas}


def status_efetivo(lote: Lote, job: Job | None) -> tuple[str, str | None]:
    """Status gravado no lote, corrigido pelo job: o job que morreu com o worker (orfao
    esgotado, marcado `erro` pela fila) nao passa pelo gancho de falha, e o lote ficaria
    `recebido` ou `processando` para sempre."""
    st, erro = lote.status_processamento, lote.erro_resumido
    if (
        st in (StatusLote.RECEBIDO.value, StatusLote.PROCESSANDO.value)
        and job is not None
        and job.status == StatusJob.ERRO.value
    ):
        return StatusLote.FALHOU.value, erro or INTERROMPIDA
    return st, erro


def _contagens_por_lote(db: Session, ids: list[int]) -> tuple[dict, dict]:
    por_status: dict[int, dict[str, int]] = {}
    for lote_id, st, n in db.execute(
        select(Leitura.lote_id, Leitura.status_atual, func.count())
        .where(Leitura.lote_id.in_(ids))
        .group_by(Leitura.lote_id, Leitura.status_atual)
    ):
        por_status.setdefault(lote_id, {})[st] = int(n)
    por_fila: dict[int, dict[str, int]] = {}
    for lote_id, fila, n in db.execute(
        select(Leitura.lote_id, Leitura.fila_sugerida, func.count())
        .where(Leitura.lote_id.in_(ids), Leitura.status_atual == StatusLeitura.FILA_HUMANA.value)
        .group_by(Leitura.lote_id, Leitura.fila_sugerida)
    ):
        por_fila.setdefault(lote_id, {})[fila or SEM_FILA] = int(n)
    return por_status, por_fila


def resumir(db: Session, lotes: Sequence[Lote], agora: datetime) -> list[dict[str, Any]]:
    """Os campos calculados de `LoteOut` para cada lote, na mesma ordem."""
    ids = [lt.id for lt in lotes]
    por_status, por_fila = _contagens_por_lote(db, ids)
    jobs = ultimos_jobs_de_ingestao(db, [lt.nome for lt in lotes])
    nomes = dict(
        db.execute(
            select(Usuario.id, Usuario.nome).where(
                Usuario.id.in_({lt.importado_por for lt in lotes if lt.importado_por})
            )
        ).all()
    )
    regra = regra_do_prazo(db)
    saida = []
    for lote in lotes:
        st = por_status.get(lote.id, {})
        total = sum(st.values())
        pendentes = st.get(StatusLeitura.FILA_HUMANA.value, 0)
        decididas = sum(st.get(s, 0) for s in STATUS_DECIDIDOS)
        em_processamento = sum(st.get(s, 0) for s in STATUS_EM_PROCESSAMENTO)
        status_proc, erro = status_efetivo(lote, jobs.get(lote.nome))
        if status_proc == StatusLote.CONCLUIDO.value and em_processamento:
            # Ingerido, mas com leituras ainda na triagem da maquina: para a tela o lote
            # continua processando (nem "sem pendencia" nem 0% de verdade).
            status_proc = StatusLote.PROCESSANDO.value
        saida.append(
            {
                "por_status": st,
                "status_processamento": status_proc,
                "erro_resumido": erro,
                "importado_por_nome": nomes.get(lote.importado_por),
                "total_leituras": total,
                "pendentes": pendentes,
                "pendentes_por_fila": por_fila.get(lote.id, {}),
                "em_processamento": em_processamento,
                "decididas": decididas,
                "pct_concluido": decididas / total if total else None,
                "prazo": prazo_do_lote(lote, pendentes, agora, regra),
            }
        )
    return saida


def progresso(db: Session, lote_id: int) -> dict[str, int]:
    """Triagem do lote: leituras ainda com a maquina e as que ja sairam dela."""
    total, pendente = db.execute(
        select(
            func.count(),
            func.count().filter(Leitura.status_atual.in_(STATUS_EM_PROCESSAMENTO)),
        ).where(Leitura.lote_id == lote_id)
    ).one()
    return {
        "total": int(total),
        "triagem_pendente": int(pendente),
        "triagem_concluida": int(total - pendente),
    }


def lote_do_job(db: Session, job: Job) -> Lote | None:
    """O lote a que o job se refere: `payload.lote` (ingestao) ou `payload.lote_id`
    (reprocessar, recalcular). Triagem e validacao sao por leitura: None."""
    if nome := job.payload.get("lote"):
        return db.scalar(select(Lote).where(Lote.nome == str(nome)))
    if (lote_id := job.payload.get("lote_id")) is not None:
        return db.get(Lote, int(lote_id))
    return None


def resumo_do_erro_do_job(job: Job, lote: Lote | None) -> str | None:
    """O erro do job em texto para a tela. O traceback (`jobs.erro`) nao sai daqui: na
    ingestao vale o motivo gravado no lote; nos demais, so que falhou."""
    if job.status != StatusJob.ERRO.value and not job.erro:
        return None
    if job.tipo == TipoJob.INGERIR_LOTE.value and lote is not None and lote.erro_resumido:
        return lote.erro_resumido
    # Recusas com mensagem para a tela (ex.: reprocessar lote com decisoes, que deixa o lote
    # concluido como estava e por isso nao grava erro nele): a ultima linha do traceback.
    ultima = (job.erro or "").strip().splitlines()[-1:] or [""]
    for classe in ERROS_COM_MENSAGEM:
        if ultima[0].startswith(classe + ": "):
            return ultima[0][len(classe) + 2 :]
    if job.status == StatusJob.ERRO.value:
        if job.erro and job.erro.startswith("orfao"):
            return INTERROMPIDA
        return f"falhou depois de {job.tentativas} tentativa(s); o detalhe tecnico fica no log"
    return f"tentativa {job.tentativas} falhou; nova tentativa agendada"
