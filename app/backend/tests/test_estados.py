"""Maquina de estados: tabela de transicoes e a garantia de caminho unico."""

import re
from pathlib import Path

import pytest

from inspecao.enums import StatusLeitura
from inspecao.estados import (
    DECISOES_AUTOMATICAS_AUDITADAS,
    ESTADO_INICIAL,
    ESTADOS_FINAIS,
    ESTADOS_REDECIDIVEIS,
    TRANSICOES,
    TransicaoInvalida,
    validar_transicao,
)

RAIZ_SRC = Path(__file__).resolve().parents[1] / "src" / "inspecao"


def test_todo_estado_tem_entrada_na_tabela():
    assert set(TRANSICOES) == set(StatusLeitura)


def test_estado_inicial_e_recebida_e_nao_e_final():
    assert ESTADO_INICIAL is StatusLeitura.RECEBIDA
    assert ESTADO_INICIAL not in ESTADOS_FINAIS


# Estados de decisao automatica, de antes da solucao v2: ficam no enum pelos dados antigos.
LEGADOS = {
    StatusLeitura.REJEITADA_QUALIDADE,
    StatusLeitura.AUTO_APROVADA,
    StatusLeitura.AUTO_REJEITADA,
    StatusLeitura.SEM_FOTO,
}
DECISOES_HUMANAS = {StatusLeitura.APROVADA_HUMANO, StatusLeitura.REPROVADA_HUMANO}


def test_estados_finais_sao_as_decisoes_humanas_e_os_legados():
    assert ESTADOS_FINAIS == DECISOES_HUMANAS | LEGADOS


def _alcancaveis() -> set[StatusLeitura]:
    vistos, pilha = {ESTADO_INICIAL}, [ESTADO_INICIAL]
    while pilha:
        for destino in TRANSICOES[pilha.pop()]:
            if destino not in vistos:
                vistos.add(destino)
                pilha.append(destino)
    return vistos


def test_nenhuma_transicao_automatica_terminal():
    """Solucao v2: nada e aprovado nem reprovado sem clique humano. Nenhuma aresta chega
    num estado de decisao automatica, e as decisoes humanas so saem da fila humana."""
    destinos = {d for saidas in TRANSICOES.values() for d in saidas}
    assert not destinos & LEGADOS
    assert not _alcancaveis() & LEGADOS
    for de, saidas in TRANSICOES.items():
        if saidas & DECISOES_HUMANAS:
            assert de is StatusLeitura.FILA_HUMANA
    # Todo caminho a partir da recepcao termina numa decisao humana.
    finais_alcancaveis = {e for e in _alcancaveis() if not TRANSICOES[e]}
    assert finais_alcancaveis == DECISOES_HUMANAS
    assert not DECISOES_AUTOMATICAS_AUDITADAS & {d.value for d in destinos}


@pytest.mark.parametrize(
    ("de", "para"),
    [
        (StatusLeitura.RECEBIDA, StatusLeitura.FILA_HUMANA),  # sem foto
        (StatusLeitura.RECEBIDA, StatusLeitura.TRIAGEM_QUALIDADE),
        (StatusLeitura.TRIAGEM_QUALIDADE, StatusLeitura.FILA_HUMANA),
        (StatusLeitura.VALIDACAO_LEITURA, StatusLeitura.FILA_HUMANA),
        (StatusLeitura.FILA_HUMANA, StatusLeitura.APROVADA_HUMANO),
    ],
)
def test_transicoes_permitidas(de, para):
    validar_transicao(de, para)


def test_so_decisao_da_maquina_volta_para_triagem():
    """Recalcular a sugestao reabre so a fila humana; decisao humana e estados finais
    nunca voltam."""
    voltam = {de for de, saidas in TRANSICOES.items() if StatusLeitura.TRIAGEM_QUALIDADE in saidas}
    assert voltam == {StatusLeitura.RECEBIDA} | ESTADOS_REDECIDIVEIS
    assert not ESTADOS_REDECIDIVEIS & ESTADOS_FINAIS


@pytest.mark.parametrize(
    ("de", "para"),
    [
        (StatusLeitura.RECEBIDA, StatusLeitura.AUTO_APROVADA),  # pula a triagem
        (StatusLeitura.RECEBIDA, StatusLeitura.RECEBIDA),  # laco
        (StatusLeitura.SEM_FOTO, StatusLeitura.TRIAGEM_QUALIDADE),  # sai de final
        (StatusLeitura.APROVADA_HUMANO, StatusLeitura.REPROVADA_HUMANO),  # muda veredito
        (StatusLeitura.FILA_HUMANA, StatusLeitura.AUTO_APROVADA),  # humano nao auto-decide
        (StatusLeitura.FILA_HUMANA, StatusLeitura.REJEITADA_QUALIDADE),  # so via triagem
        (StatusLeitura.APROVADA_HUMANO, StatusLeitura.TRIAGEM_QUALIDADE),  # humano nao reabre
        (StatusLeitura.RECEBIDA, StatusLeitura.SEM_FOTO),  # sem foto vai para a fila
        (StatusLeitura.TRIAGEM_QUALIDADE, StatusLeitura.REJEITADA_QUALIDADE),  # nao auto-rejeita
        (StatusLeitura.TRIAGEM_QUALIDADE, StatusLeitura.VALIDACAO_LEITURA),
        (StatusLeitura.VALIDACAO_LEITURA, StatusLeitura.AUTO_APROVADA),
        (StatusLeitura.VALIDACAO_LEITURA, StatusLeitura.AUTO_REJEITADA),
        (StatusLeitura.REJEITADA_QUALIDADE, StatusLeitura.TRIAGEM_QUALIDADE),
    ],
)
def test_transicoes_proibidas(de, para):
    with pytest.raises(TransicaoInvalida):
        validar_transicao(de, para)


def test_aceita_status_como_string():
    validar_transicao("recebida", "fila_humana")
    with pytest.raises(ValueError):
        validar_transicao("recebida", "inexistente")


def test_status_atual_so_e_escrito_por_estados_py():
    """Varredura do codigo-fonte (T-M3-08, antecipado para o M2).

    Qualquer escrita em `status_atual` fora de `estados.py` quebra este teste.
    Unica excecao: a insercao inicial na ingestao, que precisa citar
    ESTADO_INICIAL na mesma linha.
    """
    padroes = [
        re.compile(r"\.status_atual\s*=[^=]"),
        re.compile(r"status_atual\s*=[^=]"),  # values(status_atual=...), kwargs, etc.
        re.compile(r"[\"']status_atual[\"']\s*:"),  # bulk mappings
        re.compile(r"setattr\(.*status_atual"),
    ]
    excecao_batch = '"status_atual": ESTADO_INICIAL.value,'
    # Leituras (nao escritas) que a regex ampla pega. Allowlist explicita, por linha.
    permitidas = {
        ("routers/operacao.py", "status_atual=leitura.status_atual,"),  # kwarg de schema Pydantic
        # leva B: kwarg de ReaberturaOut (resposta da reabertura); quem escreve e estados.py
        ("routers/consulta.py", "status_atual=leitura.status_atual,"),
        # M8: copia da RESPOSTA (LeituraOut.model_copy) com a decisao oculta; nao toca o banco
        ("routers/operacao.py", 'oculto = {"status_atual": STATUS_OCULTO}'),
    }
    violacoes: list[str] = []
    for arquivo in RAIZ_SRC.rglob("*.py"):
        if arquivo.name == "estados.py":
            continue
        for numero, linha in enumerate(arquivo.read_text(encoding="utf-8").splitlines(), 1):
            if any(p.search(linha) for p in padroes):
                if arquivo.name == "batch.py" and linha.strip().startswith(excecao_batch):
                    continue
                if "mapped_column" in linha:  # a declaracao da coluna em models.py
                    continue
                if (str(arquivo.relative_to(RAIZ_SRC)), linha.strip()) in permitidas:
                    continue
                violacoes.append(f"{arquivo.relative_to(RAIZ_SRC)}:{numero}: {linha.strip()}")
    assert not violacoes, "status_atual escrito fora de estados.py:\n" + "\n".join(violacoes)
