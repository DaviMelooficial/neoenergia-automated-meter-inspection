"""Montagem dos casos e das dobras do M9b (scripts/m9b_verificacao.py). Gabarito ficticio."""

import importlib.util
import math
from pathlib import Path

import pandas as pd
import pytest

from mlinsp import verificacao as v

_CAMINHO = Path(__file__).resolve().parents[1] / "scripts" / "m9b_verificacao.py"
_spec = importlib.util.spec_from_file_location("m9b_verificacao", _CAMINHO)
m9b = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(m9b)


def _gabarito() -> pd.DataFrame:
    linhas = [
        ("1", "confere", "2416", "02416"),
        ("2", "confere", "58", "00058"),
        ("3", "confere", "9", "000009"),
        ("4", "diverge", "3721", "05190"),
        ("5", "ilegivel", "6203", ""),
        ("6", "confere", "31862", "31862"),
    ]
    return pd.DataFrame(linhas, columns=["id_amostra", "conferencia", "posicao_lida",
                                         "leitura_conferida"]).assign(recorte="0,0,10,10")


def test_casos_sinteticas_herdam_id_e_so_saem_das_que_conferem():
    gab = _gabarito()
    casos = m9b._casos(gab)
    reais = casos[casos["tipo"] == "real"]
    assert list(reais["id_amostra"]) == list(gab["id_amostra"])
    assert not reais["nao_compativel"].any()
    sint = casos[casos["grupo"] == "sintetica"]
    confere = set(gab.loc[gab["conferencia"] == "confere", "id_amostra"])
    assert set(sint["id_amostra"]) == confere
    for r in sint.itertuples():
        original = gab.loc[gab["id_amostra"] == r.id_amostra, "posicao_lida"].item()
        assert r.declarado != v.normalizar(original)
        display = gab.loc[gab["id_amostra"] == r.id_amostra, "leitura_conferida"].item()
        assert r.nao_compativel == v.nao_compativel(r.tipo, r.declarado, display)
    # foto de 1 digito: sem 'digito_a_menos' nem 'transposicao'
    tipos_3 = set(sint.loc[sint["id_amostra"] == "3", "tipo"])
    assert "digito_a_menos" not in tipos_3 and "transposicao" not in tipos_3
    # mesma semente, mesmos casos
    pd.testing.assert_frame_equal(casos, m9b._casos(gab))


def test_dobras_disjuntas_e_cobrem_tudo():
    ids = [str(i) for i in range(1, 86)]
    a, b = m9b._dobras(ids)
    assert a.isdisjoint(b) and a | b == set(ids)
    assert {len(a), len(b)} == {42, 43}
    assert m9b._dobras(ids) == [a, b]
    assert m9b._dobras(list(reversed(ids))) == [a, b]  # nao depende da ordem de entrada


def test_limiares_so_usam_a_selecao():
    casos = pd.DataFrame([
        # foto 1 (selecao): positivo -0.5, negativo -2.0
        ("1", "confere", "real", False, -0.5),
        ("1", "sintetica", "troca_incompativel", True, -2.0),
        # foto 2 (medida): negativo alto que mudaria o limiar se vazasse
        ("2", "confere", "real", False, -3.0),
        ("2", "sintetica", "troca_incompativel", True, 0.5),
        # compativel por sete segmentos: nao entra nos negativos
        ("1", "sintetica", "transposicao", False, 1.0),
    ], columns=["id_amostra", "grupo", "tipo", "nao_compativel", "score_x"])
    t_conf, t_contra = m9b._limiares(casos, {"1"}, "x")
    assert -2.0 < t_conf < -1.99
    assert t_contra is not None and t_contra < -0.5
    t_conf_2, _ = m9b._limiares(casos, {"2"}, "x")
    assert t_conf_2 > 0.5


def test_limiares_sem_negativo_finito_nao_confirma():
    casos = pd.DataFrame([
        ("1", "confere", "real", False, -0.5),
        ("1", "sintetica", "digito_a_mais", True, -math.inf),
    ], columns=["id_amostra", "grupo", "tipo", "nao_compativel", "score_x"])
    t_conf, _ = m9b._limiares(casos, {"1"}, "x")
    assert t_conf == math.inf


@pytest.mark.parametrize("recorte, versao", [("1,2,3,4", "1.7.2"), ("1,2,3,5", "1.7.2"),
                                             ("1,2,3,4", "1.7.3")])
def test_cache_muda_com_recorte_e_versao(recorte, versao):
    base = m9b._arquivo_cache("12", "1,2,3,4", "1.7.2")
    outro = m9b._arquivo_cache("12", recorte, versao)
    assert outro.name.startswith("12_")
    assert (outro == base) == (recorte == "1,2,3,4" and versao == "1.7.2")


def test_teto_respeita_tolerancia():
    neg = [0.0, -0.1, -0.2] + [-1.0] * 97
    casos = pd.DataFrame(
        [("1", "confere", "real", False, -0.05)]
        + [("1", "sintetica", "troca_incompativel", True, s) for s in neg],
        columns=["id_amostra", "grupo", "tipo", "nao_compativel", "score_x"])
    for linha in m9b._teto(casos, "x"):
        assert linha["falso_confirma_n"] <= math.floor(linha["falso_confirma_tolerado"] * 100)
