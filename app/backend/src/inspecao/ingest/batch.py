"""Ingestao de um lote a partir de pasta em disco.

Uso:
    python -m inspecao.ingest.batch --lote PSP_EXTRATLEITIMPL_200526_0352
    python -m inspecao.ingest.batch --todos [--reprocessar]
"""

import argparse
import hashlib
import logging
import sys
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import IO

from sqlalchemy import delete, exists, func, select
from sqlalchemy.orm import Session

from inspecao.config import get_settings
from inspecao.db import SessionLocal
from inspecao.enums import Ator, Severidade, StatusLeitura, StatusLote, TipoJob
from inspecao.estados import ESTADO_INICIAL, registrar_estado_inicial
from inspecao.ingest import notas as notas_mod
from inspecao.ingest.parser import (
    PADRAO_LOTE,
    analisar_nome_foto,
    dimensoes_jpeg,
    ler_csv,
)
from inspecao.ingest.validacao import ResumoValidacao, validar_lote
from inspecao.jobs import fila
from inspecao.models import (
    AuditoriaAmostral,
    Foto,
    Leitura,
    LeituraMedidor,
    Lote,
    Quarentena,
    RevisaoHumana,
    Rotulo,
)
from inspecao.storage.local import LocalFileStorage

log = logging.getLogger(__name__)

LOTE_INSERCAO = 2000


class BatchFolderSource:
    """Le lotes de um diretorio de staging."""

    def __init__(self, raiz: Path) -> None:
        self.raiz = raiz

    def _pasta(self, lote: str) -> Path:
        pasta = self.raiz / lote
        if not pasta.is_dir():
            raise FileNotFoundError(f"lote nao encontrado em {self.raiz}: {lote}")
        return pasta

    def lotes_disponiveis(self) -> list[str]:
        if not self.raiz.is_dir():
            return []
        return sorted(
            p.name for p in self.raiz.iterdir() if p.is_dir() and PADRAO_LOTE.match(p.name)
        )

    def caminho_csv(self, lote: str) -> Path:
        arquivos = sorted(self._pasta(lote).glob("*.csv"))
        if not arquivos:
            raise FileNotFoundError(f"nenhum CSV no lote {lote}")
        return arquivos[0]

    def nome_csv(self, lote: str) -> str:
        return self.caminho_csv(lote).name

    def abrir_csv(self, lote: str) -> IO[str]:
        # newline="" para o modulo csv tratar o CRLF; errors="replace" porque um
        # lote futuro pode trazer acento fora de ASCII.
        return self.caminho_csv(lote).open(encoding="utf-8", errors="replace", newline="")

    def listar_fotos(self, lote: str) -> Iterator[tuple[str, bytes]]:
        for caminho in sorted(self._pasta(lote).glob("*.jpg")):
            yield caminho.name, caminho.read_bytes()


@dataclass(slots=True)
class ResultadoIngestao:
    lote: str
    leituras: int = 0
    medidores: int = 0
    fotos: int = 0
    fotos_orfas: int = 0
    fotos_ausentes: list[str] = field(default_factory=list)
    validacao: ResumoValidacao = field(default_factory=ResumoValidacao)
    jobs_enfileirados: int = 0
    segundos: float = 0.0
    pulado: bool = False
    # Arquivos do storage do lote substituido que a nova ingestao nao regravou. Quem chama
    # apaga DEPOIS do commit (`limpar_storage`): antes, um rollback deixaria o lote antigo
    # de volta sem as fotos.
    chaves_orfas: list[str] = field(default_factory=list)


# Status que nao estao mais com a maquina nem na fila: a decisao final da leitura.
STATUS_DECIDIDOS = (
    StatusLeitura.APROVADA_HUMANO.value,
    StatusLeitura.REPROVADA_HUMANO.value,
    StatusLeitura.AUTO_APROVADA.value,
    StatusLeitura.AUTO_REJEITADA.value,
    StatusLeitura.REJEITADA_QUALIDADE.value,
)
# Ainda com a maquina (ingestao e triagem).
STATUS_EM_PROCESSAMENTO = (
    StatusLeitura.RECEBIDA.value,
    StatusLeitura.TRIAGEM_QUALIDADE.value,
    StatusLeitura.VALIDACAO_LEITURA.value,
)


class LoteComDecisoes(RuntimeError):
    """Reprocessar apagaria trabalho humano: o lote tem revisoes, auditorias decididas ou
    rotulos. Reprocessar e DELETE do lote, e o CASCADE leva tudo isso junto."""

    def __init__(self, lote: str, perdas: dict[str, int]) -> None:
        self.lote = lote
        self.perdas = perdas
        super().__init__(
            f"o lote {lote} tem trabalho humano que o reprocessamento apagaria: "
            f"{perdas['revisoes']} decisoes da fila, {perdas['auditorias']} auditorias "
            f"decididas, {perdas['rotulos']} rotulos e {perdas['quarentena_resolvida']} "
            "registros de quarentena resolvidos. Reprocessamento recusado."
        )


def perdas_do_reprocessamento(sessao: Session, lote_id: int) -> dict[str, int]:
    """O que o DELETE do lote apagaria de trabalho humano: revisoes da fila, auditorias
    amostrais decididas, rotulos (rotulagem ou producao) das fotos do lote e quarentena ja
    resolvida por supervisor."""
    leituras = select(Leitura.id).where(Leitura.lote_id == lote_id)
    return {
        "revisoes": sessao.scalar(
            select(func.count())
            .select_from(RevisaoHumana)
            .where(RevisaoHumana.leitura_id.in_(leituras))
        )
        or 0,
        "auditorias": sessao.scalar(
            select(func.count())
            .select_from(AuditoriaAmostral)
            .where(
                AuditoriaAmostral.leitura_id.in_(leituras),
                AuditoriaAmostral.decisao.is_not(None),
            )
        )
        or 0,
        "rotulos": sessao.scalar(
            select(func.count())
            .select_from(Rotulo)
            .where(Rotulo.foto_id.in_(select(Foto.id).where(Foto.lote_id == lote_id)))
        )
        or 0,
        "quarentena_resolvida": sessao.scalar(
            select(func.count())
            .select_from(Quarentena)
            .where(Quarentena.lote_id == lote_id, Quarentena.resolvido.is_(True))
        )
        or 0,
    }


def travar_lote(sessao: Session, lote_id: int) -> None:
    """Trava (FOR UPDATE, ate o fim da transacao) as linhas do lote que o trabalho humano
    toca, para a contagem das perdas valer ate o DELETE (sem janela entre os dois):
    - leituras e fotos: inserir revisao, auditoria ou rotulo pede FOR KEY SHARE nelas pela
      chave estrangeira, e isso espera o FOR UPDATE;
    - auditorias e quarentena: decidir a auditoria e resolver a quarentena sao UPDATE delas.
    Ordem fixa (leituras, fotos, auditorias, quarentena), a mesma em todo chamador."""
    leituras = select(Leitura.id).where(Leitura.lote_id == lote_id)
    sessao.execute(leituras.order_by(Leitura.id).with_for_update())
    sessao.execute(
        select(Foto.id).where(Foto.lote_id == lote_id).order_by(Foto.id).with_for_update()
    )
    sessao.execute(
        select(AuditoriaAmostral.id)
        .where(AuditoriaAmostral.leitura_id.in_(leituras))
        .order_by(AuditoriaAmostral.id)
        .with_for_update()
    )
    sessao.execute(
        select(Quarentena.id)
        .where(Quarentena.lote_id == lote_id)
        .order_by(Quarentena.id)
        .with_for_update()
    )


def garantir_sem_decisoes(sessao: Session, lote: Lote) -> None:
    """Trava o lote e confere que nao ha trabalho humano. Chamar na mesma transacao do
    DELETE: a trava segura ate o commit."""
    travar_lote(sessao, lote.id)
    perdas = perdas_do_reprocessamento(sessao, lote.id)
    if any(perdas.values()):
        raise LoteComDecisoes(lote.nome, perdas)


def limpar_storage(storage: LocalFileStorage, chaves: list[str]) -> int:
    """Apaga os arquivos orfaos do lote substituido. Chamar depois do commit."""
    for chave in chaves:
        storage.remover(chave)
    if chaves:
        log.info("storage: %d arquivos do lote anterior removidos", len(chaves))
    return len(chaves)


def _checksum(caminho: Path) -> str:
    h = hashlib.sha256()
    with caminho.open("rb") as fh:
        for bloco in iter(lambda: fh.read(1 << 20), b""):
            h.update(bloco)
    return h.hexdigest()


def _data_do_lote(nome: str) -> tuple[date | None, str | None]:
    m = PADRAO_LOTE.match(nome)
    if not m:
        return None, None
    bruto = m.group("data")  # DDMMAA
    try:
        d = date(2000 + int(bruto[4:6]), int(bruto[2:4]), int(bruto[0:2]))
    except ValueError:
        d = None
    return d, m.group("hora")


def ingerir(
    sessao: Session,
    origem: BatchFolderSource,
    lote_nome: str,
    storage: LocalFileStorage,
    reprocessar: bool = False,
) -> ResultadoIngestao:
    inicio = time.perf_counter()
    resultado = ResultadoIngestao(lote=lote_nome)

    caminho_csv = origem.caminho_csv(lote_nome)
    checksum = _checksum(caminho_csv)

    existente = sessao.scalar(select(Lote).where(Lote.nome == lote_nome).with_for_update())
    data_extracao, hora_extracao = _data_do_lote(lote_nome)
    importado: tuple[int | None, datetime | None] = (None, datetime.now(UTC))
    chaves_antigas: set[str] = set()
    vazio = existente is not None and not sessao.scalar(
        select(exists().where(Leitura.lote_id == existente.id))
    )
    if vazio and existente.status_processamento != StatusLote.CONCLUIDO:
        # Lote enviado pela tela (`recebido`) ou tentativa anterior que falhou: a ingestao e
        # uma transacao so, entao ele nao tem leituras. Reaproveita o registro (e quem
        # importou), sem DELETE. So sem leituras: um lote com dados passa sempre pelo
        # caminho do reprocessamento, com a checagem de decisoes.
        lote = existente
        lote.data_extracao, lote.hora_extracao = data_extracao, hora_extracao
        lote.csv_nome, lote.checksum_csv = origem.nome_csv(lote_nome), checksum
    else:
        if existente is not None:
            if existente.checksum_csv == checksum and not reprocessar:
                log.info("lote %s ja ingerido com o mesmo checksum, nada a fazer", lote_nome)
                resultado.pulado = True
                return resultado
            if not reprocessar:
                raise RuntimeError(
                    f"lote {lote_nome} ja existe com checksum diferente. "
                    "Use --reprocessar para substituir."
                )
            # Antes do DELETE: o CASCADE apagaria revisoes, auditorias e rotulos.
            garantir_sem_decisoes(sessao, existente)
            log.warning("reprocessando lote %s: apagando dados anteriores", lote_nome)
            chaves_antigas = set(
                sessao.scalars(select(Foto.caminho_storage).where(Foto.lote_id == existente.id))
            )
            importado = (existente.importado_por, existente.importado_em)
            sessao.execute(delete(Lote).where(Lote.id == existente.id))
            sessao.flush()
        lote = Lote(
            nome=lote_nome,
            data_extracao=data_extracao,
            hora_extracao=hora_extracao,
            csv_nome=origem.nome_csv(lote_nome),
            checksum_csv=checksum,
            importado_por=importado[0],
            importado_em=importado[1],
        )
        sessao.add(lote)
    lote.status_processamento = StatusLote.PROCESSANDO.value
    lote.erro_resumido = None
    sessao.flush()  # garante lote.id
    resultado.chaves_orfas = sorted(chaves_antigas)

    # ---------------------------------------------------------------- leituras
    linhas = []
    with origem.abrir_csv(lote_nome) as fh:
        linhas = list(ler_csv(fh))

    sessao.bulk_insert_mappings(
        Leitura,
        [
            {
                "lote_id": lote.id,
                "linha_csv": ln.linha_csv,
                "posicao_lida": ln.posicao_lida,
                "nota_codigo": ln.nota_codigo,
                "status_atual": ESTADO_INICIAL.value,  # unico ponto fora de estados.py
            }
            for ln in linhas
        ],
    )
    sessao.flush()
    resultado.leituras = len(linhas)

    # Mapeia linha_csv -> id, para ligar medidores e fotos sem um SELECT por linha.
    id_por_linha = dict(
        sessao.execute(
            select(Leitura.linha_csv, Leitura.id).where(Leitura.lote_id == lote.id)
        ).all()
    )

    medidores = [
        {"leitura_id": id_por_linha[ln.linha_csv], "numero": numero, "ordem": ordem}
        for ln in linhas
        for ordem, numero in enumerate(ln.medidores)
    ]
    for i in range(0, len(medidores), LOTE_INSERCAO):
        sessao.bulk_insert_mappings(LeituraMedidor, medidores[i : i + LOTE_INSERCAO])
    resultado.medidores = len(medidores)

    # ------------------------------------------------------------------- fotos
    # Nome de arquivo -> id da leitura que o referencia no CSV. Se duas linhas
    # apontarem o mesmo arquivo, a PRIMEIRA fica com a foto; a outra e tratada
    # pela validacao como referencia nao atendida (foto_referenciada_ausente).
    leitura_por_foto: dict[str, int] = {}
    for ln in linhas:
        if ln.foto_nome:
            leitura_por_foto.setdefault(ln.foto_nome, id_por_linha[ln.linha_csv])
    vistos: set[str] = set()
    pendentes: list[dict] = []

    for nome, dados in origem.listar_fotos(lote_nome):
        vistos.add(nome)
        partes = analisar_nome_foto(nome)
        largura, altura = dimensoes_jpeg(dados)
        chave = f"{lote_nome}/{nome}"
        storage.salvar(chave, dados)

        leitura_id = leitura_por_foto.get(nome)
        if leitura_id is None:
            resultado.fotos_orfas += 1

        pendentes.append(
            {
                "lote_id": lote.id,
                "leitura_id": leitura_id,
                "principal": leitura_id is not None,
                "nome_arquivo": nome,
                "id_externo": partes.id_externo if partes else "",
                "sequencia": partes.sequencia if partes else -1,
                "caminho_storage": chave,
                "largura": largura,
                "altura": altura,
                "bytes": len(dados),
                "sha256": hashlib.sha256(dados).hexdigest(),
            }
        )
        if len(pendentes) >= LOTE_INSERCAO:
            sessao.bulk_insert_mappings(Foto, pendentes)
            pendentes.clear()

    if pendentes:
        sessao.bulk_insert_mappings(Foto, pendentes)

    resultado.fotos = len(vistos)
    # Fotos ausentes: NOMES DISTINTOS citados no CSV sem arquivo no lote (`contagens.
    # fotos_ausentes`). A quarentena `foto_referenciada_ausente` conta por linha e tambem pega o
    # arquivo que existe mas ja e de outra linha; o backfill da d4e8a2c6f917 segue esta regra.
    resultado.fotos_ausentes = sorted(set(leitura_por_foto) - vistos)

    # ------------------------------------------------- historico e validacao
    registrar_estado_inicial(sessao, id_por_linha.values(), Ator.INGESTAO.value)
    resultado.validacao = validar_lote(sessao, lote.id, linhas, id_por_linha, vistos)

    # Quem continua em `recebida` tem foto e segue para a triagem de qualidade.
    para_triagem = sessao.scalars(
        select(Leitura.id).where(
            Leitura.lote_id == lote.id, Leitura.status_atual == StatusLeitura.RECEBIDA
        )
    ).all()
    resultado.jobs_enfileirados = fila.enfileirar_em_lote(
        sessao, TipoJob.TRIAGEM_QUALIDADE, ({"leitura_id": i} for i in para_triagem)
    )

    lote.total_linhas = resultado.leituras
    lote.total_fotos_disco = resultado.fotos
    lote.status_processamento = StatusLote.CONCLUIDO.value
    lote.ingerido_em = datetime.now(UTC)
    lote.contagens = _contagens(sessao, lote.id, resultado)
    sessao.flush()

    # Regravadas com a mesma chave: nao sao orfas.
    chaves_novas = {f"{lote_nome}/{nome}" for nome in vistos}
    resultado.chaves_orfas = [c for c in resultado.chaves_orfas if c not in chaves_novas]

    resultado.segundos = time.perf_counter() - inicio
    return resultado


def _contagens(sessao: Session, lote_id: int, r: ResultadoIngestao) -> dict:
    """Resultado da ingestao gravado no lote (`lotes.contagens`)."""
    por_severidade = dict(
        sessao.execute(
            select(Quarentena.severidade, func.count())
            .where(Quarentena.lote_id == lote_id)
            .group_by(Quarentena.severidade)
        ).all()
    )
    return {
        "leituras": r.leituras,
        "medidores": r.medidores,
        "fotos": r.fotos,
        "fotos_orfas": r.fotos_orfas,
        "fotos_ausentes": len(r.fotos_ausentes),
        "sem_foto": r.validacao.sem_foto,
        "para_triagem": r.jobs_enfileirados,
        "quarentena_por_severidade": {
            s.value: int(por_severidade.get(s.value, 0)) for s in Severidade
        },
        "quarentena_por_tipo": dict(r.validacao.quarentena_por_tipo),
    }


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    ap = argparse.ArgumentParser(description="Ingere lotes de fotos e leituras")
    ap.add_argument("--lote", help="nome do lote em data/staging")
    ap.add_argument("--todos", action="store_true", help="ingere todos os lotes disponiveis")
    ap.add_argument("--reprocessar", action="store_true", help="substitui lote ja ingerido")
    args = ap.parse_args(argv)

    if not args.lote and not args.todos:
        ap.error("informe --lote NOME ou --todos")

    settings = get_settings()
    origem = BatchFolderSource(settings.caminho_absoluto(settings.ingest_staging_dir))
    storage = LocalFileStorage()

    alvos = origem.lotes_disponiveis() if args.todos else [args.lote]
    if not alvos:
        log.error("nenhum lote em %s. Rode: make seed-staging LOTE=...", origem.raiz)
        return 1

    total = time.perf_counter()
    recusados: list[str] = []
    with SessionLocal() as sessao:
        try:
            notas_mod.garantir_carregadas(
                sessao, settings.caminho_absoluto(settings.ingest_notas_xlsx)
            )
        except notas_mod.NotasNaoCarregadas as erro:
            log.error("%s", erro)
            return 1
        sessao.commit()

        for nome in alvos:
            try:
                r = ingerir(sessao, origem, nome, storage, reprocessar=args.reprocessar)
                sessao.commit()
            except LoteComDecisoes as erro:
                # Recusa, nao falha: os outros lotes de --todos seguem; o codigo de saida
                # no fim diz que algum foi recusado.
                sessao.rollback()
                log.error("%s", erro)
                recusados.append(nome)
                continue
            except Exception:
                sessao.rollback()
                log.exception("falha ao ingerir %s", nome)
                return 1
            limpar_storage(storage, r.chaves_orfas)

            if r.pulado:
                log.info("%s: ja ingerido, pulado", nome)
                continue
            log.info(
                "%s: %d leituras, %d medidores, %d fotos (%d orfas) em %.1fs",
                nome,
                r.leituras,
                r.medidores,
                r.fotos,
                r.fotos_orfas,
                r.segundos,
            )
            v = r.validacao
            log.info(
                "%s: %d sem_foto, %d seguem para triagem (%d jobs), %d bloqueantes; quarentena: %s",
                nome,
                v.sem_foto,
                v.seguem_para_triagem,
                r.jobs_enfileirados,
                v.bloqueantes,
                v.quarentena_por_tipo,
            )
            if r.fotos_ausentes:
                log.warning(
                    "%s: %d fotos referenciadas no CSV ausentes do disco",
                    nome,
                    len(r.fotos_ausentes),
                )

    log.info("tempo total: %.1fs", time.perf_counter() - total)
    if recusados:
        log.error(
            "reprocessamento recusado (o lote tem decisoes humanas): %s", ", ".join(recusados)
        )
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
