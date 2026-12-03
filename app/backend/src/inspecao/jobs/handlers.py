"""Handlers dos tipos de job. Cada um recebe (contexto, payload) e roda dentro
de uma transacao aberta pelo worker: excecao = rollback + backoff."""

import logging
import time
from collections import Counter
from dataclasses import dataclass
from typing import Any

from sqlalchemy import exists, func, or_, select
from sqlalchemy.orm import Session

from inspecao.config import Settings
from inspecao.enums import FilaSugerida, StatusLeitura, StatusLote, TipoJob
from inspecao.estados import ESTADOS_REDECIDIVEIS, transicionar
from inspecao.inference import politica as politica_mod
from inspecao.inference.detector import Detector, decodificar
from inspecao.inference.politica import POLITICA_ATUAL, Politica, Sugestao
from inspecao.jobs import fila
from inspecao.models import (
    AuditoriaAmostral,
    Foto,
    HistoricoStatus,
    Leitura,
    Lote,
    ResultadoInferencia,
)
from inspecao.storage.local import LocalFileStorage

log = logging.getLogger(__name__)


@dataclass(slots=True)
class Contexto:
    settings: Settings
    detector: Detector
    storage: LocalFileStorage
    politica: Politica = POLITICA_ATUAL


def _leitura(sessao: Session, leitura_id: int) -> Leitura:
    leitura = sessao.get(Leitura, leitura_id)
    if leitura is None:
        raise LookupError(f"leitura {leitura_id} nao existe")
    return leitura


def _foto_principal(sessao: Session, leitura: Leitura) -> Foto:
    foto = sessao.scalar(
        select(Foto).where(Foto.leitura_id == leitura.id, Foto.principal.is_(True))
    )
    if foto is None:
        raise LookupError(f"leitura {leitura.id} em {leitura.status_atual} sem foto principal")
    return foto


def _redecidivel():
    """Condicao SQL de leitura que a maquina pode reabrir: decidida pela maquina, sem
    reserva ativa de auditor e sem auditoria amostral pendente reservada por um segundo
    revisor (reabrir invalidaria a auditoria na mao dele, e o 404 que ele veria diria que
    o item era automatico). Relogio do banco (`now()`), o mesmo da fila humana."""
    auditoria_reservada = exists().where(
        AuditoriaAmostral.leitura_id == Leitura.id,
        AuditoriaAmostral.decisao.is_(None),
        AuditoriaAmostral.invalidada_em.is_(None),
        AuditoriaAmostral.reservado_ate > func.now(),
    )
    return (
        Leitura.status_atual.in_([s.value for s in ESTADOS_REDECIDIVEIS])
        & or_(Leitura.reservado_ate.is_(None), Leitura.reservado_ate < func.now())
        & ~auditoria_reservada
    )


def _travar_redecidiveis(sessao: Session, consulta):
    """Executa `consulta` (que seleciona Leitura) com FOR UPDATE OF leituras SKIP LOCKED.

    A condicao de `_redecidivel` vai no WHERE do proprio SELECT que trava: no Postgres
    a linha travada e reavaliada na versao mais recente, entao reserva ou decisao
    humana gravadas antes do lock tiram a leitura do resultado. Linha travada por
    outra transacao (auditor pegando o item agora) e pulada, nao esperada. Depois do
    lock, `/fila-humana/proxima` (tambem SKIP LOCKED) nao entrega esses itens e
    `/decisao` espera o commit, quando ja ve o status novo.
    """
    return sessao.execute(
        consulta.where(_redecidivel())
        .with_for_update(of=Leitura, skip_locked=True)
        .execution_options(populate_existing=True)
    ).all()


def _travar_auditorias_pendentes(sessao: Session, leitura_id: int) -> bool:
    """Trava (FOR UPDATE SKIP LOCKED) as auditorias pendentes da leitura antes de reabri-la.

    O `/auditoria/proxima` disputa o mesmo lock (`reservar_proxima` tambem e SKIP LOCKED):
    - se o revisor esta reservando agora, a linha dele esta travada e a leitura e pulada;
    - se ele ja reservou (commit antes), a reserva ativa aparece aqui e a leitura e pulada;
    - se o job trava primeiro, o `/proxima` pula essa auditoria e nao a entrega, e a
      invalidacao em `transicionar` acontece sem ninguem com o item na mao.
    Assim nenhum revisor ve a auditoria sumir depois de reservada (o 404 diria a origem).
    """
    # Mesmo predicado da invalidacao em `estados.transicionar` (so decisao automatica: a
    # auditoria de fila confere uma decisao humana, que nunca e reaberta).
    pendente = (
        AuditoriaAmostral.leitura_id == leitura_id,
        AuditoriaAmostral.origem != "fila",
        AuditoriaAmostral.decisao.is_(None),
        AuditoriaAmostral.invalidada_em.is_(None),
    )
    total = sessao.scalar(select(func.count()).select_from(AuditoriaAmostral).where(*pendente))
    travadas = sessao.execute(
        select(AuditoriaAmostral.id, AuditoriaAmostral.reservado_ate)
        .where(*pendente)
        .with_for_update(skip_locked=True)
    ).all()
    if len(travadas) < (total or 0):
        return False
    agora = sessao.scalar(select(func.now()))
    return not any(ate is not None and ate > agora for _, ate in travadas)


def _sugerir(politica: Politica, modelo: str, saida: dict[str, Any]) -> tuple[Sugestao, dict]:
    """Aplica a politica (so sugere a fila) e monta o `detalhe` do historico. Politica
    calibrada para outro detector nao sugere pelo score: `atencao`, com o motivo
    registrado. A v3 grava tambem a rodada e os limiares do contrato que a calibraram."""
    detalhe: dict[str, Any] = {"politica": politica.versao}
    if not politica.aceita(modelo):
        sugestao = Sugestao(fila=FilaSugerida.ATENCAO, p_reprovar=None, politica=politica.versao)
        detalhe |= {"fila_sugerida": sugestao.fila.value, "motivo": "politica_de_outro_detector"}
        return sugestao, detalhe
    sugestao = politica.sugerir(saida)
    detalhe["fila_sugerida"] = sugestao.fila.value
    if politica.do_contrato:
        detalhe |= {
            "rodada": politica.rodada,
            "limiar_rejeita": politica.limiar_rejeita,
            "limiar_atencao": politica.limiar_atencao,
        }
    return sugestao, detalhe


def gravar_sugestao(leitura: Leitura, sugestao: Sugestao) -> None:
    leitura.fila_sugerida = sugestao.fila.value
    leitura.p_reprovar = sugestao.p_reprovar
    leitura.motivo_sugerido = list(sugestao.motivo) or None
    leitura.cena_prevista = sugestao.cena
    leitura.politica_sugestao = sugestao.politica
    leitura.rodada_sugestao = sugestao.rodada


def _sair_da_triagem(
    sessao: Session, leitura: Leitura, sugestao: Sugestao, ator: str, detalhe: dict
) -> None:
    """Toda leitura triada vai para a fila humana, com a fila sugerida. Nenhuma decisao."""
    transicionar(sessao, leitura, StatusLeitura.FILA_HUMANA, ator, sugestao.p_reprovar, detalhe)
    gravar_sugestao(leitura, sugestao)
    # Depois do `transicionar` (o refresh com lock dele descartaria a sugestao pendente) e
    # ja no banco: quem chama pode expirar a sessao antes do commit.
    sessao.flush()


def _ja_inferida(sessao: Session, foto_id: int, modelo: str) -> bool:
    return bool(
        sessao.scalar(
            select(
                exists().where(
                    ResultadoInferencia.foto_id == foto_id, ResultadoInferencia.modelo == modelo
                )
            )
        )
    )


def triagem_qualidade(ctx: Contexto, sessao: Session, payload: dict) -> None:
    """Roda o detector na foto principal, grava o resultado e decide pela politica.

    Leitura em `recebida`: triagem normal. Leitura ja decidida pela maquina
    (ESTADOS_REDECIDIVEIS) e sem resultado deste detector: troca de detector,
    reabre a leitura e decide de novo. Qualquer outro caso e job duplicado ou
    decisao humana ja tomada: nada a fazer, nao e erro.
    """
    leitura = _leitura(sessao, int(payload["leitura_id"]))
    status = StatusLeitura(leitura.status_atual)
    if status is not StatusLeitura.RECEBIDA and status not in ESTADOS_REDECIDIVEIS:
        log.info("leitura %s ja esta em %s, triagem ignorada", leitura.id, status)
        return

    reaberta = status is not StatusLeitura.RECEBIDA
    if reaberta:
        # O status lido acima pode estar velho: trava e reconfere antes de reabrir.
        if not _travar_redecidiveis(sessao, select(Leitura).where(Leitura.id == leitura.id)):
            if sessao.scalar(select(Leitura.id).where(Leitura.id == leitura.id, _redecidivel())):
                # Re-decidivel, mas travada por outra transacao (auditor pegando o item).
                log.warning(
                    "leitura %s travada por outra transacao: triagem com %s nao feita; "
                    "reenfileire (reprocessar_lote) para tentar de novo",
                    leitura.id,
                    ctx.detector.nome,
                )
            else:
                log.info("leitura %s reservada ou decidida: nada a reabrir", leitura.id)
            return
        if not _travar_auditorias_pendentes(sessao, leitura.id):
            log.warning(
                "leitura %s com auditoria amostral em uso: troca para %s adiada; reenfileire",
                leitura.id,
                ctx.detector.nome,
            )
            return
        status = StatusLeitura(leitura.status_atual)
    foto = _foto_principal(sessao, leitura)
    if reaberta and _ja_inferida(sessao, foto.id, ctx.detector.nome):
        log.info("leitura %s em %s ja tem resultado de %s", leitura.id, status, ctx.detector.nome)
        return

    ator = f"modelo:{ctx.detector.nome}"
    transicionar(
        sessao,
        leitura,
        StatusLeitura.TRIAGEM_QUALIDADE,
        ator=ator,
        detalhe={"motivo": "troca_de_detector", "de": status.value} if reaberta else None,
    )

    inicio = time.perf_counter()
    imagem = decodificar(ctx.storage.abrir(foto.caminho_storage))
    saida = ctx.detector.avaliar(imagem)
    latencia_ms = int((time.perf_counter() - inicio) * 1000)

    sessao.add(
        ResultadoInferencia(
            foto_id=foto.id, modelo=ctx.detector.nome, saida=saida, latencia_ms=latencia_ms
        )
    )

    sugestao, detalhe = _sugerir(ctx.politica, ctx.detector.nome, saida)
    _sair_da_triagem(sessao, leitura, sugestao, ator, detalhe)


# Saidas da triagem: a linha do historico que diz qual detector e politica sugeriram por
# ultimo (a mesma definicao de `monitoramento.qualidade.por_detector`). Desde a solucao v2
# so `fila_humana`; as outras duas ficam para o historico anterior.
SAIDAS_DA_TRIAGEM = (
    StatusLeitura.REJEITADA_QUALIDADE.value,
    StatusLeitura.VALIDACAO_LEITURA.value,
    StatusLeitura.FILA_HUMANA.value,
)


def _ultima_decisao_automatica(
    sessao: Session, leitura_ids: list[int]
) -> dict[int, tuple[str, str | None, str | None]]:
    """leitura_id -> (ator, politica, fila sugerida) da ultima saida da triagem gravada
    pela maquina. Linha anterior a solucao v2 nao tem `fila_sugerida`: vem None e a leitura
    e recalculada."""
    if not leitura_ids:
        return {}
    consulta = (
        select(
            HistoricoStatus.leitura_id,
            HistoricoStatus.ator,
            HistoricoStatus.detalhe["politica"].astext,
            HistoricoStatus.detalhe["fila_sugerida"].astext,
        )
        .where(
            HistoricoStatus.leitura_id.in_(leitura_ids),
            HistoricoStatus.ator.like("modelo:%"),
            HistoricoStatus.status.in_(SAIDAS_DA_TRIAGEM),
        )
        .distinct(HistoricoStatus.leitura_id)
        .order_by(HistoricoStatus.leitura_id, HistoricoStatus.id.desc())
    )
    return {
        lid: (ator, politica, fila_sugerida)
        for lid, ator, politica, fila_sugerida in sessao.execute(consulta)
    }


def recalcular_decisao(ctx: Contexto, sessao: Session, payload: dict) -> None:
    """Reaplica uma politica aos resultados ja gravados do lote, sem abrir imagem. So
    recalcula a FILA SUGERIDA: a leitura sai e volta para a fila humana, nunca e decidida.

    Payload: `{lote_id, politica}` (versao, ex.: "politica@v1"; padrao: a do worker).
    So mexe em leituras em ESTADOS_REDECIDIVEIS (a fila humana) sem reserva ativa,
    travadas por `_travar_redecidiveis` ate o commit, usando o resultado mais recente do
    detector da politica para a foto principal. Leitura cuja fila sugerida nao muda E cuja
    ultima sugestao ja e desta politica (mesmo ator) nao ganha linha de historico. Fila
    igual vinda de outra politica e regravada (passa pela triagem de novo, pelo
    `transicionar`): sem isso, voltar da v3 para a v1 deixaria a ultima linha citando a
    v3, e a atribuicao por politica (`/metricas/qualidade`) ficaria com ela.
    """
    lote = sessao.get(Lote, int(payload["lote_id"]))
    if lote is None:
        raise LookupError(f"lote {payload['lote_id']} nao existe")
    politica = politica_mod.obter(payload.get("politica") or ctx.politica.versao)

    ultimo = (
        select(ResultadoInferencia.foto_id, ResultadoInferencia.modelo, ResultadoInferencia.saida)
        .join(Foto, Foto.id == ResultadoInferencia.foto_id)
        .where(Foto.lote_id == lote.id, Foto.principal.is_(True))
        .distinct(ResultadoInferencia.foto_id)
        .order_by(ResultadoInferencia.foto_id, ResultadoInferencia.id.desc())
    )
    if politica.modelo is not None:
        ultimo = ultimo.where(ResultadoInferencia.modelo == politica.modelo)
    ultimo = ultimo.subquery()

    consulta = (
        select(Leitura, ultimo.c.modelo, ultimo.c.saida)
        .join(Foto, (Foto.leitura_id == Leitura.id) & Foto.principal.is_(True))
        .join(ultimo, ultimo.c.foto_id == Foto.id)
        .where(Leitura.lote_id == lote.id)
        .order_by(Leitura.id)
    )
    candidatas = sessao.scalar(
        select(func.count()).select_from(consulta.where(_redecidivel()).order_by(None).subquery())
    )
    linhas = _travar_redecidiveis(sessao, consulta)
    ultimas = _ultima_decisao_automatica(sessao, [leitura.id for leitura, _, _ in linhas])

    contagem: Counter[str] = Counter()
    for leitura, modelo, saida in linhas:
        sugestao, detalhe = _sugerir(politica, modelo, saida)
        # "Mesma" = a ultima sugestao gravada pela maquina e esta (ator, politica e fila).
        if ultimas.get(leitura.id) == (f"modelo:{modelo}", politica.versao, sugestao.fila.value):
            # Sem linha nova no historico, mas as colunas da sugestao sao (re)gravadas: a
            # migracao da solucao v2 deixou motivo e cena nulos nas leituras antigas.
            gravar_sugestao(leitura, sugestao)
            contagem["inalterada"] += 1
            continue
        # Reconfere a linha antes de reabrir (defesa em profundidade: o lock acima ja
        # impede reserva e decisao vindas de outra transacao).
        if not _travar_redecidiveis(sessao, select(Leitura).where(Leitura.id == leitura.id)):
            contagem["reconferencia_falhou"] += 1  # reservada ou decidida depois do SELECT
            continue
        if not _travar_auditorias_pendentes(sessao, leitura.id):
            contagem["auditoria_em_uso"] += 1  # auditoria amostral reservada ou travada (M8)
            continue
        ator = f"modelo:{modelo}"
        de = leitura.status_atual
        transicionar(
            sessao,
            leitura,
            StatusLeitura.TRIAGEM_QUALIDADE,
            ator=ator,
            detalhe={"motivo": "recalcular_decisao", "de": de, "politica": politica.versao},
        )
        antes = leitura.fila_sugerida
        _sair_da_triagem(sessao, leitura, sugestao, ator, detalhe | {"recalculo": True})
        contagem[f"{antes}->{sugestao.fila.value}"] += 1
    # `candidatas` e contada sem lock, antes do SELECT que trava: uma reserva commitada
    # entre os dois tira a leitura das candidatas sem ela estar travada por ninguem.
    # Por isso a diferenca e uma estimativa das linhas travadas por outra transacao.
    travadas_por_outra = max(candidatas - len(linhas), 0)
    log.info(
        "lote %s: recalcular_decisao com %s: ~%d candidatas, %d travadas pelo job: %s",
        lote.nome,
        politica.versao,
        candidatas,
        len(linhas),
        dict(contagem),
    )
    if travadas_por_outra:
        # SKIP LOCKED: linhas em uso por outra transacao (auditor pegando o item) ficam de
        # fora desta passada, sem erro. O job e idempotente: rodar de novo as alcanca.
        log.warning(
            "lote %s: ~%d leituras puladas por estarem travadas por outra transacao "
            "(aproximado: contagem feita antes do lock); rode recalcular_decisao de novo "
            "para alcanca-las",
            lote.nome,
            travadas_por_outra,
        )
    if contagem["reconferencia_falhou"]:
        log.warning(
            "lote %s: %d leituras nao reabertas: reservadas ou decididas depois do SELECT",
            lote.nome,
            contagem["reconferencia_falhou"],
        )
    if contagem["auditoria_em_uso"]:
        log.warning(
            "lote %s: %d leituras nao reabertas: auditoria amostral em uso por um revisor; "
            "rode recalcular_decisao de novo depois que ela for decidida ou vencer",
            lote.nome,
            contagem["auditoria_em_uso"],
        )


def validacao_leitura(ctx: Contexto, sessao: Session, payload: dict) -> None:
    """Ponto B. So para jobs enfileirados antes da solucao v2 (a triagem nao enfileira mais
    validacao): a leitura vai para a fila humana, sugerida para `confirmar_leitura` (era
    a decisao `seguir` da politica), com o score e a politica da saida da triagem."""
    leitura = _leitura(sessao, int(payload["leitura_id"]))
    if leitura.status_atual != StatusLeitura.VALIDACAO_LEITURA:
        log.info("leitura %s ja esta em %s, validacao ignorada", leitura.id, leitura.status_atual)
        return
    triagem = sessao.execute(
        select(HistoricoStatus.confianca, HistoricoStatus.detalhe["politica"].astext)
        .where(
            HistoricoStatus.leitura_id == leitura.id,
            HistoricoStatus.status == StatusLeitura.VALIDACAO_LEITURA.value,
            HistoricoStatus.ator.like("modelo:%"),
        )
        .order_by(HistoricoStatus.id.desc())
        .limit(1)
    ).first()
    transicionar(
        sessao,
        leitura,
        StatusLeitura.FILA_HUMANA,
        ator="sistema",
        detalhe={
            "motivo": "ponto_b_indisponivel",
            "fila_sugerida": FilaSugerida.CONFIRMAR_LEITURA.value,
        },
    )
    if leitura.fila_sugerida is None:
        leitura.fila_sugerida = FilaSugerida.CONFIRMAR_LEITURA.value
        if triagem is not None:
            leitura.p_reprovar, leitura.politica_sugestao = triagem


def reprocessar_lote(ctx: Contexto, sessao: Session, payload: dict) -> None:
    """Enfileira triagem para as leituras do lote em `recebida` e para as ja
    decididas pela maquina que ainda nao tem resultado do detector deste worker
    (troca para um detector novo). Os resultados antigos ficam, para comparacao.

    Voltar para um detector ja usado no lote nao reabre nada: o resultado dele ja
    esta gravado e a imagem nao e reprocessada. Nesse caso o job avisa no log; quem
    re-decide a partir desses resultados e `recalcular_decisao` com a politica
    desse detector.
    """
    lote = sessao.get(Lote, int(payload["lote_id"]))
    if lote is None:
        raise LookupError(f"lote {payload['lote_id']} nao existe")
    sem_resultado = (
        Leitura.status_atual.in_([s.value for s in ESTADOS_REDECIDIVEIS])
        & exists().where(Foto.leitura_id == Leitura.id, Foto.principal.is_(True))
        & ~exists().where(
            Foto.leitura_id == Leitura.id,
            Foto.principal.is_(True),
            ResultadoInferencia.foto_id == Foto.id,
            ResultadoInferencia.modelo == ctx.detector.nome,
        )
    )
    ids = sessao.scalars(
        select(Leitura.id)
        .where(
            Leitura.lote_id == lote.id,
            or_(Leitura.status_atual == StatusLeitura.RECEBIDA, sem_resultado),
        )
        .order_by(Leitura.id)
    ).all()
    n = fila.enfileirar_em_lote(sessao, TipoJob.TRIAGEM_QUALIDADE, ({"leitura_id": i} for i in ids))
    log.info("lote %s: %d jobs de triagem enfileirados (%s)", lote.nome, n, ctx.detector.nome)

    n_volta = _decididas_por_outro_detector(sessao, lote.id, ctx.detector.nome)
    if n_volta:
        log.warning(
            "lote %s: %d leituras ja tem resultado de %s, mas a ultima decisao veio de outro "
            "detector; nada foi reenfileirado. Use recalcular_decisao com a politica de %s",
            lote.nome,
            n_volta,
            ctx.detector.nome,
            ctx.detector.nome,
        )


def _decididas_por_outro_detector(sessao: Session, lote_id: int, modelo: str) -> int:
    """Leituras re-decidiveis do lote com resultado de `modelo` cujo resultado mais
    recente e de outro detector: o caso "voltar para um detector ja usado"."""
    ultimo = (
        select(ResultadoInferencia.foto_id, ResultadoInferencia.modelo)
        .join(Foto, Foto.id == ResultadoInferencia.foto_id)
        .where(Foto.lote_id == lote_id, Foto.principal.is_(True))
        .distinct(ResultadoInferencia.foto_id)
        .order_by(ResultadoInferencia.foto_id, ResultadoInferencia.id.desc())
        .subquery()
    )
    return sessao.scalar(
        select(func.count())
        .select_from(Leitura)
        .join(Foto, (Foto.leitura_id == Leitura.id) & Foto.principal.is_(True))
        .join(ultimo, ultimo.c.foto_id == Foto.id)
        .where(
            Leitura.lote_id == lote_id,
            Leitura.status_atual.in_([s.value for s in ESTADOS_REDECIDIVEIS]),
            ultimo.c.modelo != modelo,
            exists().where(
                ResultadoInferencia.foto_id == Foto.id, ResultadoInferencia.modelo == modelo
            ),
        )
    )


def ingerir_lote(ctx: Contexto, sessao: Session, payload: dict):
    """Ingestao assincrona disparada por POST /ingest/batch ou POST /lotes/upload.

    Os codigos de ocorrencia vem do banco; a planilha so e lida se o banco ainda nao tem
    nenhum (`notas.garantir_carregadas`). Devolve a limpeza do storage do lote substituido,
    que o worker roda depois do commit."""
    from inspecao.ingest import notas as notas_mod
    from inspecao.ingest.batch import BatchFolderSource, ingerir, limpar_storage

    s = ctx.settings
    origem = BatchFolderSource(s.caminho_absoluto(s.ingest_staging_dir))
    notas_mod.garantir_carregadas(sessao, s.caminho_absoluto(s.ingest_notas_xlsx))
    r = ingerir(
        sessao, origem, payload["lote"], ctx.storage, reprocessar=bool(payload.get("reprocessar"))
    )
    log.info(
        "ingestao de %s via job: %d leituras, %d fotos, pulado=%s",
        r.lote,
        r.leituras,
        r.fotos,
        r.pulado,
    )
    storage, orfas = ctx.storage, r.chaves_orfas
    return lambda: limpar_storage(storage, orfas)


def _lote_em_importacao(sessao: Session, nome: str) -> Lote | None:
    """O lote ainda sem dados (recebido, processando ou falhou). Lote concluido nao muda de
    status por aqui: um reprocessamento recusado deixa os dados dele como estavam."""
    return sessao.scalar(
        select(Lote).where(
            Lote.nome == nome, Lote.status_processamento != StatusLote.CONCLUIDO.value
        )
    )


def iniciar_ingestao(sessao: Session, payload: dict) -> None:
    """Antes do handler, com commit proprio: a tela Lotes ve `processando` enquanto roda."""
    lote = _lote_em_importacao(sessao, payload["lote"])
    if lote is not None:
        lote.status_processamento = StatusLote.PROCESSANDO.value
        lote.erro_resumido = None


def resumo_do_erro(erro: BaseException) -> str:
    """Motivo da falha em texto para a tela (o traceback fica em `jobs.erro`)."""
    from inspecao.ingest.batch import LoteComDecisoes
    from inspecao.ingest.notas import NotasNaoCarregadas
    from inspecao.ingest.parser import CabecalhoInesperado

    if isinstance(erro, LoteComDecisoes | NotasNaoCarregadas):
        return str(erro)
    if isinstance(erro, CabecalhoInesperado):
        return "o CSV do lote nao tem o cabecalho esperado"
    if isinstance(erro, FileNotFoundError):
        return "os arquivos do lote nao foram encontrados no servidor"
    if isinstance(erro, RuntimeError) and "checksum" in str(erro):
        return "o lote ja existe com outro CSV; use Reprocessar para substituir"
    return "falha inesperada na importacao; o detalhe tecnico fica no registro do job"


def falhar_ingestao(sessao: Session, payload: dict, erro: BaseException) -> None:
    """Depois do rollback do handler: o lote ainda sem dados fica `falhou`, com o motivo."""
    lote = _lote_em_importacao(sessao, payload["lote"])
    if lote is not None:
        lote.status_processamento = StatusLote.FALHOU.value
        lote.erro_resumido = resumo_do_erro(erro)


# Ganchos por tipo de job, chamados pelo worker: antes do handler (com commit proprio) e
# depois da falha definitiva (na transacao que grava o erro do job).
AO_INICIAR = {TipoJob.INGERIR_LOTE.value: iniciar_ingestao}
AO_FALHAR = {TipoJob.INGERIR_LOTE.value: falhar_ingestao}


REGISTRY = {
    TipoJob.TRIAGEM_QUALIDADE.value: triagem_qualidade,
    TipoJob.VALIDACAO_LEITURA.value: validacao_leitura,
    TipoJob.REPROCESSAR_LOTE.value: reprocessar_lote,
    TipoJob.INGERIR_LOTE.value: ingerir_lote,
    TipoJob.RECALCULAR_DECISAO.value: recalcular_decisao,
}
