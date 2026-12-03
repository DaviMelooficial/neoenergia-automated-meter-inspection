"""Retencao de fotos e dados pessoais (LGPD, leva B). DESLIGADA por padrao.

O prazo de guarda depende da Neoenergia (runbook `runbook_deploy_solucao_v2.md`). Enquanto ela
nao define, `RETENCAO_ATIVA=false` e nada e removido: o comando so conta o que seria removido.

Com `RETENCAO_ATIVA=true` e `RETENCAO_DIAS=N` (N > 0), `aplicar` faz, para cada lote recebido
ha mais de N dias e sem nada em aberto (leitura pendente na fila ou com a maquina, auditoria
amostral pendente, divergencia da auditoria nao tratada, quarentena nao resolvida):
- remove os arquivos das fotos do storage (a linha da foto fica, sem o arquivo: a tela mostra
  "foto indisponivel");
- troca os numeros de medidor por `removido` (o numero identifica a instalacao do cliente).
E apaga IP e navegador das linhas de `log_acesso` mais antigas que N dias (quem entrou e
quando ficam, para a trilha). Decisoes, motivos e a trilha de atividades ficam.

Idempotente: lote ja tratado nao tem mais arquivo nem numero a remover. Ordem: `aplicar`
anonimiza no banco e registra o evento `retencao_aplicada` na trilha, na mesma transacao; quem
chama faz o commit e SO DEPOIS remove os arquivos (`remover_arquivos`). Se o commit falhar,
nenhuma foto some sem o registro.
"""

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import exists, func, select, update
from sqlalchemy.orm import Session

from inspecao import trilha
from inspecao.enums import AcaoAdmin, StatusLeitura
from inspecao.ingest.batch import STATUS_EM_PROCESSAMENTO
from inspecao.models import (
    AuditoriaAmostral,
    Foto,
    Leitura,
    LeituraMedidor,
    LogAcesso,
    Lote,
    Quarentena,
    RevisaoHumana,
    TratamentoDivergencia,
)
from inspecao.storage.local import LocalFileStorage

log = logging.getLogger(__name__)
MEDIDOR_REMOVIDO = "removido"
PENDENTES = (
    StatusLeitura.FILA_HUMANA.value,
    StatusLeitura.SEM_FOTO.value,  # estado antigo: espera a fila Sem foto
    *STATUS_EM_PROCESSAMENTO,
)


class RetencaoDesligada(RuntimeError):
    pass


@dataclass(frozen=True)
class Resultado:
    lotes: int
    fotos: int
    medidores: int
    acessos: int
    # arquivos a remover do storage DEPOIS do commit (`remover_arquivos`)
    chaves: tuple[str, ...] = ()


def _lotes_elegiveis(dias: int, agora: datetime):
    do_lote = Leitura.lote_id == Lote.id
    pendente = exists().where(do_lote, Leitura.status_atual.in_(PENDENTES))
    auditoria_pendente = exists().where(
        AuditoriaAmostral.leitura_id == Leitura.id,
        do_lote,
        AuditoriaAmostral.decisao.is_(None),
        AuditoriaAmostral.invalidada_em.is_(None),
    )
    # divergencia nao tratada: o segundo revisor decidiu o outro lado e ninguem reabriu nem
    # manteve (a regra de `consulta.divergencias`, sem exigir que a revisao seja a vigente)
    divergencia_aberta = exists().where(
        AuditoriaAmostral.leitura_id == Leitura.id,
        do_lote,
        AuditoriaAmostral.origem == "fila",
        AuditoriaAmostral.decisao.is_not(None),
        RevisaoHumana.id == AuditoriaAmostral.revisao_id,
        AuditoriaAmostral.decisao != RevisaoHumana.decisao,
        ~exists().where(TratamentoDivergencia.auditoria_id == AuditoriaAmostral.id),
    )
    quarentena_aberta = exists().where(
        Quarentena.lote_id == Lote.id, Quarentena.resolvido.is_(False)
    )
    return select(Lote.id).where(
        Lote.ingerido_em < agora - timedelta(days=dias),
        ~pendente,
        ~auditoria_pendente,
        ~divergencia_aberta,
        ~quarentena_aberta,
    )


def contar(db: Session, dias: int, agora: datetime) -> dict[str, int]:
    """O que `aplicar` alcancaria com `dias` (0: nada)."""
    if dias <= 0:
        return {"lotes": 0, "fotos": 0}
    ids = _lotes_elegiveis(dias, agora).subquery()
    lotes = db.scalar(select(func.count()).select_from(ids)) or 0
    fotos = db.scalar(select(func.count()).select_from(Foto).where(Foto.lote_id.in_(select(ids))))
    return {"lotes": int(lotes), "fotos": int(fotos or 0)}


def aplicar(
    db: Session,
    ativa: bool,
    dias: int,
    agora: datetime,
    storage: LocalFileStorage | None = None,
) -> Resultado:
    """Anonimiza no banco e registra o evento (ver docstring), sem commit e SEM tocar nos
    arquivos: devolve as chaves que existem no storage, para `remover_arquivos` depois do
    commit. Recusa se desligada ou sem prazo."""
    if not ativa or dias <= 0:
        raise RetencaoDesligada(
            "retencao desligada: defina RETENCAO_ATIVA=true e RETENCAO_DIAS > 0 (runbook)"
        )
    storage = storage or LocalFileStorage()
    ids = list(db.scalars(_lotes_elegiveis(dias, agora)))
    chaves = tuple(
        chave
        for chave in db.scalars(select(Foto.caminho_storage).where(Foto.lote_id.in_(ids)))
        if storage.existe(chave)
    )
    fotos = len(chaves)
    medidores = db.execute(
        update(LeituraMedidor)
        .where(
            LeituraMedidor.leitura_id.in_(select(Leitura.id).where(Leitura.lote_id.in_(ids))),
            LeituraMedidor.numero != MEDIDOR_REMOVIDO,
        )
        .values(numero=MEDIDOR_REMOVIDO)
    ).rowcount
    acessos = db.execute(
        update(LogAcesso)
        .where(
            LogAcesso.criado_em < agora - timedelta(days=dias),
            (LogAcesso.ip_origem.is_not(None)) | (LogAcesso.user_agent.is_not(None)),
        )
        .values(ip_origem=None, user_agent=None)
    ).rowcount
    resultado = Resultado(len(ids), fotos, int(medidores or 0), int(acessos or 0), chaves)
    trilha.registrar(
        db,
        None,
        AcaoAdmin.RETENCAO_APLICADA,
        "retencao",
        dias,
        {
            "lotes": resultado.lotes,
            "fotos": resultado.fotos,
            "medidores": resultado.medidores,
            "acessos": resultado.acessos,
        },
    )
    log.info(
        "retencao de %s dias: %s lotes, %s fotos a remover depois do commit",
        dias,
        resultado.lotes,
        resultado.fotos,
    )
    return resultado


def remover_arquivos(chaves: tuple[str, ...], storage: LocalFileStorage | None = None) -> int:
    """Apaga os arquivos das fotos. Chame so DEPOIS do commit de `aplicar`."""
    storage = storage or LocalFileStorage()
    removidos = 0
    for chave in chaves:
        if storage.existe(chave):
            storage.remover(chave)
            removidos += 1
    return removidos
