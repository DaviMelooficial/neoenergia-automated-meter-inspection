"""Montagem do dev e do teste do M9c (scripts/m9c_ocr.py). Dados ficticios.

O teste final nao pode influenciar a selecao: o dev exclui as fotos do gabarito, as etapas de
desenvolvimento so leem `posicao_lida` do dev, e o teste exige as finalistas gravadas antes.
"""

import importlib.util
import inspect
import json
from pathlib import Path

import pandas as pd
import pytest

_CAMINHO = Path(__file__).resolve().parents[1] / "scripts" / "m9c_ocr.py"
_spec = importlib.util.spec_from_file_location("m9c_ocr", _CAMINHO)
m9c = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(m9c)


def _csvs(n: int = 60) -> pd.DataFrame:
    linhas = []
    for i in range(n):
        lote = ["201001", "201002"][i % 2]
        linhas.append({"arquivo": f"PSP_EXTRATLEITIMPL_{lote}_0101_{i:020d}_000.jpg",
                       "medidores": "A1" if i % 7 else "A1/B2",
                       "posicao_lida": "0" if i % 11 == 0 else ("NA" if i % 13 == 0 else f"8{i:06d}")})
    return pd.DataFrame(linhas).set_index("arquivo")


def test_pool_dev_exclui_gabarito_multimedidor_zero_e_nao_numerico():
    csvs = _csvs()
    excluir = set(csvs.index[:5])
    pool = m9c.pool_dev(csvs, excluir)
    assert not set(pool.index) & excluir
    assert not pool["medidores"].str.contains("/").any()
    assert pool["posicao_lida"].str.fullmatch(r"\d+").all()
    assert (pool["posicao_lida"] != "0").all()


def _pool_rotulado() -> pd.DataFrame:
    csvs = _csvs(200)
    pool = m9c.pool_dev(csvs, set())
    pool["lote"] = pool.index.str.split("_").str[2]
    pool["cena"] = ["digital" if i % 4 else "eletromecanico" for i in range(len(pool))]
    pool["legivel"] = [0 if i % 9 == 0 else 1 for i in range(len(pool))]
    return pool


def test_sortear_dev_cotas_semente_e_subconjunto():
    pool = _pool_rotulado()
    n = {"digital": 40, "eletromecanico": 12}
    dev = m9c.sortear_dev(pool, n, semente=3)
    assert dev["cena"].value_counts().to_dict() == n
    assert (dev["legivel"] == 1).all()
    assert dev.index.is_unique
    # metade de cada cena no subconjunto de busca
    busca = dev[dev["subconjunto"] == "busca"]["cena"].value_counts().to_dict()
    assert busca == {"digital": 20, "eletromecanico": 6}
    # deterministico com a semente
    assert list(m9c.sortear_dev(pool, n, semente=3).index) == list(dev.index)
    assert list(m9c.sortear_dev(pool, n, semente=4).index) != list(dev.index)


def test_conjunto_teste_so_conferidas():
    gab = pd.DataFrame({"arquivo": list("abcde"),
                        "leitura_conferida": ["9071345", "", "7350298", "", "1350298"],
                        "conferencia": ["confere", "ilegivel", "diverge", "ilegivel", "confere"]})
    assert list(m9c.conjunto_teste(gab)["arquivo"]) == ["a", "c", "e"]


def test_etapas_de_dev_nao_leem_o_gabarito_conferido():
    """Nenhuma funcao de selecao toca `leitura_conferida`; so `teste` e `relatorio`."""
    for fn in (m9c.dev_sortear, m9c.dev_aleatoria, m9c.dev_gulosa, m9c.dev_motores, m9c.dev_vlm,
               m9c.dev_completo, m9c.dev_finalistas, m9c.escolher_votacao, m9c.tabela,
               m9c._rotulos_dev, m9c.pipelines_aleatoria):
        assert "leitura_conferida" not in inspect.getsource(fn), fn.__name__


def test_dev_recusa_lista_contaminada(tmp_path, monkeypatch):
    dados = tmp_path / "dados"
    dados.mkdir()
    pd.DataFrame({"arquivo": ["x.jpg", "y.jpg"], "posicao_lida": ["9813642", "1813642"]}).to_csv(
        dados / "dev.csv", index=False)
    gab = tmp_path / "gab.csv"
    pd.DataFrame({"arquivo": ["y.jpg"], "leitura_conferida": [""]}).to_csv(gab, index=False)
    monkeypatch.setenv("M9_GABARITO", str(gab))
    args = type("A", (), {"dados": str(dados), "base": str(tmp_path)})()
    with pytest.raises(SystemExit):
        m9c._dev(args)


def test_teste_exige_finalistas_e_roda_uma_vez(tmp_path, monkeypatch):
    dados = tmp_path / "dados"
    args = type("A", (), {"dados": str(dados), "base": str(tmp_path), "forcar": False})()
    monkeypatch.setattr(m9c, "FINALISTAS", tmp_path / "nao_existe.json")
    with pytest.raises(SystemExit, match="nao existe"):
        m9c.teste(args)
    fin = tmp_path / "fin.json"
    fin.write_text(json.dumps({"finalistas": []}))
    monkeypatch.setattr(m9c, "FINALISTAS", fin)
    dados.mkdir(exist_ok=True)
    (dados / "teste_selo.json").write_text("{}")
    with pytest.raises(SystemExit, match="ja rodou"):
        m9c.teste(args)


def test_pipelines_teste_inclui_recorte_manual_so_para_recorte():
    fin = {"finalistas": [
        {"nome": "F1", "pipelines": [{"loc": "rapid", "motor": "tesseract"}]},
        {"nome": "F3", "pipelines": [{"loc": "foto", "motor": "vlm"}]},
        {"nome": "F4", "pipelines": [{"loc": "foto", "motor": "rapid"},
                                     {"loc": "easy", "motor": "easy"}]},
    ]}
    medidas = m9c.pipelines_teste(fin)
    assert [(n, loc) for n, loc, _ in medidas] == [
        ("F1", "auto"), ("F1", "manual"), ("F3", "auto"), ("F4", "auto"), ("F4", "manual")]
    f4_manual = medidas[-1][2]
    assert [p["loc"] for p in f4_manual] == ["foto", "manual"]


def test_metricas_wilson_e_cer():
    df = pd.DataFrame({"texto": ["007350298", "7350299", "", "17350298"],
                       "rotulo": ["7350298"] * 4,
                       "seg": [0.1, 0.2, 0.3, 0.4]})
    m = m9c.metricas(df, n_boot=200)
    assert m["n"] == 4 and m["exato_n"] == 1 and m["sem_leitura_n"] == 1
    assert m["ultimos4_n"] == 2  # '17350298' acerta os ultimos 4
    assert m["cer"] == pytest.approx((0 + 1 + 7 + 1) / 28)
    assert m["exato_ic95_inf"] < 0.25 < m["exato_ic95_sup"]
    assert m["cer_ic95_inf"] <= m["cer"] <= m["cer_ic95_sup"]


def test_confusoes_digito_a_digito_so_no_mesmo_comprimento():
    assert m9c.confusoes("9071345", "1071345") == [("1", "9")] + [(d, d) for d in "071345"]
    assert m9c.confusoes("19071345", "9071345") == []


def test_tipo_erro():
    assert m9c.tipo_erro("0007350298", "7350298") == "exato"
    assert m9c.tipo_erro("", "7350298") == "sem_leitura"
    assert m9c.tipo_erro("1350298", "7350298") == "1_troca"
    assert m9c.tipo_erro("1350299", "7350298") == "2+_trocas"
    assert m9c.tipo_erro("73502981", "7350298") == "digito_a_mais_no_fim"
    assert m9c.tipo_erro("350298", "7350298") == "outro_comprimento"
