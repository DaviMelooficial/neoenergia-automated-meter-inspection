"""Maquina de estados da leitura.

Este modulo e o UNICO lugar do codigo autorizado a escrever `leituras.status_atual`
e a inserir em `historico_status`. Routers, jobs e ingestao chamam `transicionar`
ou `transicionar_em_lote`; nenhum deles toca a coluna diretamente. Um teste
(`tests/test_estados.py`) varre o codigo-fonte para garantir isso.
"""

from collections.abc import Iterable, Sequence

from sqlalchemy import String, func, or_, select, update
from sqlalchemy.orm import Session

from inspecao.enums import FilaSugerida, StatusLeitura
from inspecao.models import AuditoriaAmostral, HistoricoStatus, Leitura

ESTADO_INICIAL = StatusLeitura.RECEBIDA

# Solucao v2 (decisao do cliente): nada e aprovado nem reprovado sem clique humano. A
# maquina so sugere a fila (`leituras.fila_sugerida`); toda leitura, com ou sem foto,
# termina na fila humana, e os unicos estados finais alcancaveis sao os do analista.
TRANSICOES: dict[StatusLeitura, frozenset[StatusLeitura]] = {
    # -> FILA_HUMANA: leitura sem foto, com fila_sugerida `sem_foto` (ingestao).
    StatusLeitura.RECEBIDA: frozenset({StatusLeitura.TRIAGEM_QUALIDADE, StatusLeitura.FILA_HUMANA}),
    StatusLeitura.TRIAGEM_QUALIDADE: frozenset({StatusLeitura.FILA_HUMANA}),
    # So para jobs de validacao enfileirados antes da solucao v2.
    StatusLeitura.VALIDACAO_LEITURA: frozenset({StatusLeitura.FILA_HUMANA}),
    # -> TRIAGEM_QUALIDADE: recalculo da sugestao (recalcular_decisao, troca de detector).
    StatusLeitura.FILA_HUMANA: frozenset(
        {
            StatusLeitura.APROVADA_HUMANO,
            StatusLeitura.REPROVADA_HUMANO,
            StatusLeitura.TRIAGEM_QUALIDADE,
        }
    ),
    StatusLeitura.APROVADA_HUMANO: frozenset(),
    StatusLeitura.REPROVADA_HUMANO: frozenset(),
    # Estados de decisao automatica, anteriores a solucao v2: nenhuma aresta chega neles
    # nem sai deles (a migracao f3b9d1c7e520 devolveu as leituras deles para a fila).
    StatusLeitura.REJEITADA_QUALIDADE: frozenset(),
    StatusLeitura.AUTO_APROVADA: frozenset(),
    StatusLeitura.AUTO_REJEITADA: frozenset(),
    StatusLeitura.SEM_FOTO: frozenset(),
}

ESTADOS_FINAIS: frozenset[StatusLeitura] = frozenset(
    estado for estado, saidas in TRANSICOES.items() if not saidas
)

# Estados em que a ultima palavra foi da maquina e nenhum humano decidiu ainda: mudar a
# politica ou o detector recalcula a sugestao (volta para triagem e sai de novo para a
# fila humana). Decisao humana nunca e reaberta.
ESTADOS_REDECIDIVEIS: frozenset[StatusLeitura] = frozenset({StatusLeitura.FILA_HUMANA})

# Decisoes automaticas, so de antes da solucao v2. Nenhuma aresta de TRANSICOES chega
# nelas (tests/test_estados.py); a auditoria amostral (M8) continua lendo as antigas. Se
# uma voltasse a existir, `transicionar` a sortearia e `transicionar_em_lote` a recusaria.
DECISOES_AUTOMATICAS_AUDITADAS: frozenset[str] = frozenset(
    {
        StatusLeitura.REJEITADA_QUALIDADE.value,
        StatusLeitura.AUTO_REJEITADA.value,
        StatusLeitura.AUTO_APROVADA.value,
    }
)


# Leva B (decisao do Davi): o supervisor corrige uma decisao humana REABRINDO a leitura, e o
# analista desfaz a propria decisao nos segundos seguintes. A leitura volta para a fila humana e
# um analista decide de novo; nada e decidido aqui. Fica fora de TRANSICOES de proposito: os
# estados finais continuam finais para a maquina (recalculo, triagem, ingestao), e so
# `reabrir_decisao_humana`, com ator humano e motivo, anda por estas arestas.
REABERTURA_HUMANA: dict[StatusLeitura, StatusLeitura] = {
    StatusLeitura.APROVADA_HUMANO: StatusLeitura.FILA_HUMANA,
    StatusLeitura.REPROVADA_HUMANO: StatusLeitura.FILA_HUMANA,
}


class TransicaoInvalida(ValueError):
    """Tentativa de mover uma leitura por uma aresta que nao existe."""


def validar_transicao(de: StatusLeitura | str, para: StatusLeitura | str) -> None:
    origem = StatusLeitura(de)
    destino = StatusLeitura(para)
    if destino not in TRANSICOES[origem]:
        raise TransicaoInvalida(f"transicao nao permitida: {origem.value} -> {destino.value}")


def transicionar(
    sessao: Session,
    leitura: Leitura,
    novo_status: StatusLeitura | str,
    ator: str,
    confianca: float | None = None,
    detalhe: dict | None = None,
) -> HistoricoStatus:
    """Move UMA leitura de estado e grava o historico na mesma transacao.

    Nao faz commit: quem chama decide a fronteira transacional.
    """
    destino = StatusLeitura(novo_status)
    # Relê a linha com lock: dois workers concorrentes nao podem transicionar a
    # mesma leitura duas vezes a partir de um estado ja obsoleto em memoria.
    sessao.refresh(leitura, with_for_update=True)
    validar_transicao(leitura.status_atual, destino)

    if destino is StatusLeitura.TRIAGEM_QUALIDADE and leitura.status_atual != ESTADO_INICIAL:
        # Reabertura pela maquina: a decisao automatica conferida deixa de existir, e a
        # auditoria PENDENTE dela deixa de valer (M8). A decidida fica como medida. Quem
        # reabre ja travou essas auditorias (`handlers._travar_auditorias_pendentes`);
        # o predicado da reserva se repete aqui para nunca apagar uma reserva ativa.
        sessao.execute(
            update(AuditoriaAmostral)
            .where(
                AuditoriaAmostral.leitura_id == leitura.id,
                AuditoriaAmostral.origem != "fila",
                AuditoriaAmostral.decisao.is_(None),
                AuditoriaAmostral.invalidada_em.is_(None),
                or_(
                    AuditoriaAmostral.reservado_ate.is_(None),
                    AuditoriaAmostral.reservado_ate < func.now(),
                ),
            )
            .values(invalidada_em=func.now(), reservado_por=None, reservado_ate=None)
        )
    leitura.status_atual = destino.value
    registro = HistoricoStatus(
        leitura_id=leitura.id,
        status=destino.value,
        ator=ator,
        confianca=confianca,
        detalhe=detalhe,
    )
    sessao.add(registro)
    sessao.flush()
    if destino.value in DECISOES_AUTOMATICAS_AUDITADAS:
        # Auditoria amostral (M8): toda decisao automatica que pode ser conferida passa pelo
        # sorteio aqui, onde ela e gravada, venha da triagem, do recalculo ou da validacao.
        # A primeira decisao automatica de cada politica grava a ativacao dela: o falso
        # positivo da politica so mede lotes ingeridos depois disso.
        from inspecao import auditoria

        auditoria.registrar_ativacao(sessao, registro)
        auditoria.sortear_decisao_automatica(sessao, leitura.id, registro)
    return registro


def reabrir_decisao_humana(
    sessao: Session, leitura: Leitura, ator: str, detalhe: dict
) -> HistoricoStatus:
    """Devolve uma leitura decidida por humano para a fila humana (append-only: a revisao
    original fica intacta e esta linha do historico diz quem reabriu e por que).

    So ator humano (`usuario:<id>`) e com o motivo no `detalhe`. A fila sugerida da leitura
    nao muda. Nao faz commit; trava a linha como `transicionar`.
    """
    if not ator.startswith("usuario:"):
        raise TransicaoInvalida("so um usuario reabre decisao humana")
    if not (detalhe or {}).get("motivo"):
        raise TransicaoInvalida("reabrir exige motivo")
    sessao.refresh(leitura, with_for_update=True)
    origem = StatusLeitura(leitura.status_atual)
    destino = REABERTURA_HUMANA.get(origem)
    if destino is None:
        raise TransicaoInvalida(f"reabertura nao permitida a partir de {origem.value}")
    leitura.status_atual = destino.value
    registro = HistoricoStatus(
        leitura_id=leitura.id,
        status=destino.value,
        ator=ator,
        detalhe={"reabertura": True, **detalhe},
    )
    sessao.add(registro)
    sessao.flush()
    return registro


def revisao_substituida(coluna_revisao_id, coluna_leitura_id):
    """Condicao SQL: a revisao foi reaberta (supervisor) ou desfeita (o proprio analista), isto
    e, ha no historico da leitura uma reabertura que aponta para ela. A decisao vigente e a
    seguinte; medidas de decisao (concordancia com a sugestao, acerto da fila, motivos) usam
    `~revisao_substituida(...)`. O trabalho feito (decididas, ritmo, horas) continua contando."""
    return (
        select(HistoricoStatus.id)
        .where(
            HistoricoStatus.leitura_id == coluna_leitura_id,
            HistoricoStatus.detalhe["reabertura"].astext == "true",
            HistoricoStatus.detalhe["revisao_id"].astext == func.cast(coluna_revisao_id, String),
        )
        .exists()
    )


def transicionar_em_lote(
    sessao: Session,
    leitura_ids: Sequence[int],
    de: StatusLeitura | str,
    para: StatusLeitura | str,
    ator: str,
    confianca: float | None = None,
    detalhe: dict | None = None,
    fila_sugerida: FilaSugerida | None = None,
) -> int:
    """Move varias leituras pela MESMA aresta, em duas instrucoes SQL.

    `fila_sugerida`, se dada, e gravada no mesmo UPDATE (ex.: `sem_foto` na ingestao).

    Usado pela ingestao (milhares de leituras por lote). O UPDATE exige que a
    leitura esteja em `de`: se alguma nao estiver, a funcao desfaz o UPDATE
    parcial (savepoint) e levanta TransicaoInvalida. Nunca deixa status alterado
    sem a linha correspondente em historico_status, independentemente de quem
    chama fazer rollback ou nao.
    """
    origem = StatusLeitura(de)
    destino = StatusLeitura(para)
    validar_transicao(origem, destino)
    if destino.value in DECISOES_AUTOMATICAS_AUDITADAS:
        raise TransicaoInvalida(
            f"{destino.value} e decisao automatica auditada: use transicionar, que sorteia"
        )
    if not leitura_ids:
        return 0

    ids = list(leitura_ids)
    with sessao.begin_nested() as savepoint:
        atualizados = (
            sessao.execute(
                update(Leitura)
                .where(Leitura.id.in_(ids), Leitura.status_atual == origem.value)
                .values(
                    status_atual=destino.value,
                    **({"fila_sugerida": fila_sugerida.value} if fila_sugerida else {}),
                )
                .returning(Leitura.id)
            )
            .scalars()
            .all()
        )

        if len(atualizados) != len(ids):
            faltantes = sorted(set(ids) - set(atualizados))[:5]
            savepoint.rollback()
            raise TransicaoInvalida(
                f"{len(ids) - len(atualizados)} leituras nao estavam em {origem.value}; "
                f"exemplos: {faltantes}"
            )

        sessao.bulk_insert_mappings(
            HistoricoStatus,
            [
                {
                    "leitura_id": lid,
                    "status": destino.value,
                    "ator": ator,
                    "confianca": confianca,
                    "detalhe": detalhe,
                }
                for lid in atualizados
            ],
        )
    return len(atualizados)


def registrar_estado_inicial(sessao: Session, leitura_ids: Iterable[int], ator: str) -> int:
    """Grava a primeira linha do historico (`recebida`) para leituras recem-criadas.

    Nao e uma transicao: e o nascimento do registro. A leitura ja foi inserida
    com `status_atual = ESTADO_INICIAL` pela ingestao.
    """
    linhas = [
        {"leitura_id": lid, "status": ESTADO_INICIAL.value, "ator": ator} for lid in leitura_ids
    ]
    if linhas:
        sessao.bulk_insert_mappings(HistoricoStatus, linhas)
    return len(linhas)
