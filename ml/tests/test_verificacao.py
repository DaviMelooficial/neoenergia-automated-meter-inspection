"""Regras do verificador de leitura declarada (M9b). Valores ficticios, sem foto nem leitura real."""

import math
import random

import numpy as np
import pytest

from mlinsp import verificacao as v

# --- sete segmentos e formato ---------------------------------------------------------------

@pytest.mark.parametrize("a, b", [("1", "7"), ("0", "8"), ("5", "6"), ("5", "9"), ("8", "9"),
                                  ("6", "8"), ("3", "9"), ("3", "8"), ("0", "3"), ("4", "4")])
def test_digitos_compativeis(a, b):
    assert v.digito_compativel(a, b) and v.digito_compativel(b, a)


@pytest.mark.parametrize("a, b", [("1", "2"), ("4", "7"), ("2", "5"), ("0", "1"), ("6", "9"),
                                  ("1", "8")])
def test_digitos_incompativeis(a, b):
    assert not v.digito_compativel(a, b)


def test_pares_de_um_segmento():
    um = {frozenset((a, b)) for a in v.SEGMENTOS for b in v.SEGMENTOS
          if a < b and v._distancia_segmentos(a, b) == 1}
    assert um == {frozenset(p) for p in ("08", "17", "39", "56", "59", "68", "89")}


def test_formas_display():
    f = v.formas_display("1162")
    assert f[:3] == ["1162", "01162", "001162"]
    assert "03001162" in f and "0" * 4 + "1162" not in f
    assert v.formas_display("001162") == f  # o declarado e normalizado
    assert v.formas_display("1234567") == ["1234567", "031234567"]
    assert v.formas_display("") == []


def test_formas_display_min_posicoes():
    assert v.formas_display("6", 4) == ["0006", "00006", "000006", "030006", "0300006", "03000006"]
    assert v.formas_display("1162", 4) == v.formas_display("1162")
    assert not v.compativel("6", "6", min_posicoes=4) and v.compativel("6", "6")
    assert v.compativel("00006", "6", min_posicoes=4)
    linhas = [v.Linha(_matriz("6"), texto="6")]
    assert v.decidir_discreto(linhas, "6") == "confirma"
    assert v.decidir_discreto(linhas, "4", min_posicoes=4) == "inconclusivo"
    assert v.score_linha(linhas[0], "6", 4) < v.score_linha(linhas[0], "6") - 1


@pytest.mark.parametrize("lido, declarado, esperado", [
    ("01162", "1162", True),
    ("03001162", "1162", True),     # codigo de registro colado
    ("01122", "1162", False),       # 6 -> 2 nao e par
    ("01762", "1162", True),        # 1 lido como 7
    ("011.62", "1162", True),       # o ponto sai
    ("11620", "1162", False),       # digito a mais
    ("", "1162", False),
])
def test_compativel(lido, declarado, esperado):
    assert v.compativel(lido, declarado) is esperado


def test_formato_decimal_colado():
    assert v.formato_decimal_colado("23046", "230462")
    assert not v.formato_decimal_colado("230462", "230462")
    assert not v.formato_decimal_colado("57575", "230462")
    # com a regra v2 (4+ posicoes), um display de 2 digitos nao sustenta o formato colado
    assert v.formato_decimal_colado("42", "421")
    assert not v.formato_decimal_colado("42", "421", min_posicoes=4)
    assert v.formato_decimal_colado("0042", "421", min_posicoes=4)


def test_nao_compativel_usa_o_display():
    assert v.nao_compativel("transposicao", "2416", "2146")  # 1/4 nao e par
    assert not v.nao_compativel("transposicao", "7136", "01736")   # 17 -> 71: par 1/7
    assert not v.nao_compativel("digito_a_mais", "82036", "02036")  # 8 sobre o zero: par 0/8
    assert not v.nao_compativel("troca_compativel", "2086", "2036")  # tipo compativel


# --- perturbacao sintetica -------------------------------------------------------------------

@pytest.mark.parametrize("tipo", v.TIPOS_PERTURBACAO)
def test_perturbar_difere_e_e_reprodutivel(tipo):
    for d in ("204816", "1162", "37290", "40"):
        a = v.perturbar(d, tipo, random.Random(7))
        b = v.perturbar(d, tipo, random.Random(7))
        assert a == b
        if a is not None:
            assert a != d and a == v.normalizar(a)


def test_perturbar_tipos():
    rng = random.Random(1)
    for _ in range(200):
        d = str(rng.randrange(10, 10**6))
        t = v.perturbar(d, "troca_incompativel", rng)
        if t is not None:
            dif = [(x, y) for x, y in zip(d, t) if x != y]
            assert len(t) == len(d) and len(dif) == 1
            assert not v.digito_compativel(*dif[0])
        t = v.perturbar(d, "troca_compativel", rng)
        if t is not None:
            dif = [(x, y) for x, y in zip(d, t) if x != y]
            assert len(t) == len(d) and len(dif) == 1 and v.digito_compativel(*dif[0])
        assert len(v.perturbar(d, "digito_a_mais", rng)) == len(d) + 1
        menos = v.perturbar(d, "digito_a_menos", rng)
        assert menos is None or len(menos) <= len(d) - 1
        t = v.perturbar(d, "transposicao", rng)
        if t is not None:
            assert sorted(t) == sorted(d) and len(t) == len(d)


def test_perturbar_nao_se_aplica():
    rng = random.Random(0)
    assert v.perturbar("7", "digito_a_menos", rng) is None
    assert v.perturbar("1111", "transposicao", rng) is None
    assert v.perturbar("", "digito_a_mais", rng) is None
    with pytest.raises(ValueError):
        v.perturbar("12", "outro", rng)


# --- CTC e score -----------------------------------------------------------------------------

def _matriz(texto: str, p: float = 0.9, extra: dict | None = None) -> np.ndarray:
    """Quadros sinteticos: cada caractere em um quadro com prob p, separado por um branco.

    `extra` = {posicao: (caractere, prob)} divide a massa daquele caractere com outro.
    """
    n = 1 + len(v.ALFABETO)
    quadros = []
    for i, c in enumerate(texto):
        q = np.full(n, (1 - p) / (n - 1))
        q[v.ALFABETO.index(c) + 1] = p
        if extra and i in extra:
            outro, po = extra[i]
            q[v.ALFABETO.index(outro) + 1] += po
            q[v.ALFABETO.index(c) + 1] -= po
        quadros.append(q)
        b = np.full(n, 0.02 / (n - 1))
        b[0] = 0.98
        quadros.append(b)
    m = np.array(quadros)
    return np.log(m / m.sum(axis=1, keepdims=True))


def test_decodificar_guloso():
    assert v.decodificar_guloso(_matriz("0115")) == "0115"


def test_log_prob_ctc_ordena():
    lp = v.log_prob_ctc(_matriz("01162"), ["01162", "01762", "1162"])
    caminho_guloso = 5 * np.log(0.9) + 5 * np.log(0.98)  # CTC soma este e outros alinhamentos
    assert caminho_guloso <= lp[0] < 0
    assert lp[0] > lp[1] + 4 and lp[0] > lp[2] + 4
    assert math.isinf(v.log_prob_ctc(_matriz("12"), ["1234567"])[0])


def test_score_linha_aceita_zeros_e_codigo():
    assert v.score_linha(v.Linha(_matriz("001162")), "1162") == pytest.approx(0, abs=1e-6)
    assert v.score_linha(v.Linha(_matriz("03001162")), "1162") == pytest.approx(0, abs=1e-6)


def test_score_linha_tolera_ambiguidade_de_sete_segmentos():
    # quadro do 1 dividido com 7: o declarado com 7 fica perto da leitura gulosa
    linha = v.Linha(_matriz("01162", p=0.9, extra={1: ("7", 0.45)}))
    ambiguo = v.score_linha(linha, "7162")
    trocado = v.score_linha(v.Linha(_matriz("01162")), "7162")
    assert ambiguo > trocado
    assert v.score_linha(linha, "2162") < ambiguo


# --- decisao ---------------------------------------------------------------------------------

def test_decidir():
    ev = v.Evidencia(score=-0.1, alguma_compativel=False, ha_leitura=True)
    assert v.decidir(ev, -0.2, -1.0) == "confirma"
    assert v.decidir(ev, 0.0, -1.0) == "inconclusivo"
    assert v.decidir(ev, 0.0, -0.05) == "contradiz"
    assert v.decidir(v.Evidencia(-0.1, True, True), 0.0, -0.05) == "inconclusivo"
    assert v.decidir(v.Evidencia(-0.1, False, False), 0.0, -0.05) == "inconclusivo"
    assert v.decidir(v.Evidencia(-math.inf, False, False), 0.0, -0.05) == "inconclusivo"
    with pytest.raises(ValueError):
        v.decidir(ev, -1.0, 0.0)


def test_evidencia_e_decisao_ponta_a_ponta():
    linhas = [v.Linha(_matriz("03001162"), texto="03001162"), v.Linha(_matriz("240"), texto="240")]
    ev = v.evidencia(linhas, "1162")
    assert ev.alguma_compativel and ev.ha_leitura and ev.score == pytest.approx(0, abs=1e-6)
    assert v.decidir(ev, -0.5, -2.0) == "confirma"
    ev = v.evidencia(linhas, "5858")
    assert not ev.alguma_compativel and ev.score < -2.0
    assert v.decidir(ev, -0.5, -2.0) == "contradiz"
    assert v.evidencia([], "1162").score == -math.inf


def test_decidir_discreto():
    linhas = [v.Linha(_matriz("001162"), texto="001162")]
    assert v.decidir_discreto(linhas, "1162") == "confirma"
    assert v.decidir_discreto(linhas, "7162") == "inconclusivo"  # 1/7 compativel, nao exato
    assert v.decidir_discreto(linhas, "5858") == "contradiz"
    assert v.decidir_discreto([], "1162") == "inconclusivo"


def test_limiares():
    assert v.limiar_confirma([-3.0, -1.0, -math.inf]) > -1.0
    pos = [-0.1 * i for i in range(40)]  # 40 positivos: no maximo 2 abaixo do limiar
    t = v.limiar_contradiz(pos)
    assert sum(s <= t for s in pos) == 2
    assert v.limiar_contradiz([-1.0]) < -1.0


@pytest.mark.parametrize("negativos", [[], [-math.inf], [-math.inf, -math.inf]])
def test_limiar_confirma_sem_negativo_finito_nunca_confirma(negativos):
    t = v.limiar_confirma(negativos)
    assert t == math.inf
    for score in (0.0, 5.0, -1.0):
        assert v.decidir(v.Evidencia(score, True, True), t, None) != "confirma"


def test_limiar_confirma_com_tolerancia():
    neg = [0.0, -0.1, -0.2, -0.3, -math.inf] + [-1.0] * 95  # 100 negativos
    for tol, k in ((0.0, 0), (0.01, 1), (0.05, 5)):
        t = v.limiar_confirma(neg, tol)
        assert sum(s >= t for s in neg) <= k
    # tolerancia que libera todos os finitos: os -inf continuam barrados
    t = v.limiar_confirma([-1.0, -math.inf], 0.5)
    assert -1.0 >= t and not (-math.inf >= t)


def test_limiar_contradiz_respeita_teto_com_menos_infinito():
    # 40 positivos, 3 em -inf: o teto de 5% permite 2, entao nao ha limiar valido
    pos = [-math.inf] * 3 + [-0.1 * i for i in range(37)]
    assert v.limiar_contradiz(pos) is None
    ev = v.Evidencia(-math.inf, False, True)
    assert v.decidir(ev, 0.0, None) == "inconclusivo"
    # 2 em -inf: cabem no teto e o limiar respeita a contagem
    pos = [-math.inf] * 2 + [-0.1 * i for i in range(38)]
    t = v.limiar_contradiz(pos)
    assert t is not None and sum(s <= t for s in pos) == 2
    assert v.limiar_contradiz([]) is None
