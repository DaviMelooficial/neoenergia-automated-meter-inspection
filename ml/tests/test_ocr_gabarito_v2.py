"""Montagem do conjunto, badge e metricas do OCR contra o gabarito v2
(scripts/ocr_gabarito_v2.py). Leituras ficticias de 7 digitos, conferidas contra as reais."""

import argparse
import importlib.util
import json
import sys
from pathlib import Path

import pandas as pd
import pytest

_SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(_SCRIPTS))
_spec = importlib.util.spec_from_file_location("ocr_gabarito_v2", _SCRIPTS / "ocr_gabarito_v2.py")
v2 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(v2)

from mlinsp import ocr
from mlinsp import ocr_motores as om

A, A_ULT, A_MEIO, CURTA, CURTA_ZERO, B = ("4718203", "4718209", "4713203", "471820", "0471820",
                                          "5926381")


def _rotulos(linhas, conjunto):
    cols = ["nome_arquivo", "lote", "cena", "legivel", "leitura", "motivo", "quadro"]
    return pd.DataFrame([dict(zip(cols, r, strict=True)) for r in linhas]).assign(
        conjunto=conjunto)


def test_carregar_gabarito_junta_conjuntos_e_mantem_zeros():
    pil = _rotulos([("f1.jpg", "200526", "digital", "1", CURTA_ZERO, "", "certo"),
                    ("f2.jpg", "200526", "sem_display", "0", "", "", "")], "piloto")
    pri = _rotulos([("f3.jpg", "210526", "eletromecanico", "0", "", "foco", "errado")],
                   "principal")
    g = v2.carregar_gabarito(pil, pri)
    assert list(g["conjunto"]) == ["piloto", "piloto", "principal"]
    assert g.loc[0, "leitura"] == CURTA_ZERO
    assert g["legivel"].tolist() == [1, 0, 0]
    d = v2.com_display(g)
    assert list(d["arquivo"]) == ["f1.jpg", "f3.jpg"]


def test_carregar_gabarito_recusa_repetida_e_legivel_sem_leitura():
    pil = _rotulos([("f1.jpg", "200526", "digital", "1", A, "", "")], "piloto")
    with pytest.raises(ValueError, match="repetida"):
        v2.carregar_gabarito(pil, pil.copy())
    sem = _rotulos([("f2.jpg", "200526", "digital", "1", "", "", "")], "principal")
    with pytest.raises(ValueError, match="sem leitura"):
        v2.carregar_gabarito(pil, sem)


def test_votar_bruto_mantem_zeros_e_concorda_com_votar():
    casos = [
        [CURTA_ZERO, "", ""],               # so o VLM leu: o bruto mantem o zero
        ["", CURTA_ZERO + ".5", ""],        # fallback para o segundo, casa decimal fora
        [A, B, B],                           # maioria contra o primeiro
        [A, B, ""],                          # duas diferentes: empate para o primeiro
        ["", "", ""],
        [CURTA, CURTA_ZERO, B],             # mesma leitura normalizada: vale o primeiro bruto
    ]
    for leituras in casos:
        bruto = v2.votar_bruto(leituras)
        assert ocr.normalizar_leitura(bruto) == om.votar(leituras)
    assert v2.votar_bruto([CURTA_ZERO, "", ""]) == CURTA_ZERO
    assert v2.votar_bruto(["", CURTA_ZERO + ".5", ""]) == CURTA_ZERO
    assert v2.votar_bruto([A, B, B]) == B
    assert v2.votar_bruto([CURTA, CURTA_ZERO, B]) == CURTA


def test_declarada_valida():
    assert v2.declarada_valida("NA") == ""
    assert v2.declarada_valida(" ") == ""
    assert v2.declarada_valida(CURTA_ZERO) == CURTA


def test_badge():
    assert v2.badge(CURTA_ZERO, CURTA) == "confere"      # compara sem zeros
    assert v2.badge(A, A_ULT) == "digitos_diferentes"
    assert v2.badge("", A) == "nao_leu"
    assert v2.badge(None, A) == "nao_leu"


def test_tipo_divergencia_classes_exclusivas():
    assert v2.tipo_divergencia(CURTA_ZERO, CURTA) == "igual"
    assert v2.tipo_divergencia(A, A_ULT) == "ultimo_digito"
    assert v2.tipo_divergencia(A, A_MEIO) == "um_digito_outro"
    assert v2.tipo_divergencia(A, B) == "dois_ou_mais"
    assert v2.tipo_divergencia(A, CURTA) == "tamanho_diferente"
    assert set(v2.TIPOS_DIV) == {"igual", "ultimo_digito", "um_digito_outro", "dois_ou_mais",
                                 "tamanho_diferente"}


def test_tabela_badge_e_derivadas():
    df = pd.DataFrame({
        "b": ["confere"] * 6 + ["digitos_diferentes"] * 4 + ["nao_leu"] * 2,
        "humano_difere": [False] * 5 + [True] + [True] * 3 + [False] + [True, False],
    })
    t = v2.tabela_badge(df, "b")
    assert t.loc["confere"].tolist() == [5, 1]
    assert t.loc["digitos_diferentes"].tolist() == [1, 3]
    assert t.loc["nao_leu"].tolist() == [1, 1]
    d = v2.derivadas_badge(t)
    assert d["falso_conforto"]["k"] == 1 and d["falso_conforto"]["n"] == 6
    assert d["vpp_alerta"]["taxa"] == pytest.approx(3 / 4)
    assert d["sensibilidade_alerta"]["n"] == 5 and d["sensibilidade_alerta"]["k"] == 3
    assert d["confere_quando_igual"]["taxa"] == pytest.approx(5 / 7)
    lo, hi = ocr.wilson(1, 6)
    assert d["falso_conforto"]["ic95_inf"] == pytest.approx(lo)
    assert d["falso_conforto"]["ic95_sup"] == pytest.approx(hi)


def test_tabela_badge_completa_categorias_ausentes():
    df = pd.DataFrame({"b": ["confere"], "humano_difere": [False]})
    t = v2.tabela_badge(df, "b")
    assert list(t.index) == list(v2.BADGES)
    assert t.to_numpy().sum() == 1
    assert v2.derivadas_badge(t)["vpp_alerta"]["n"] == 0


def test_pesos_celula_e_media_ponderada():
    amostra = pd.DataFrame({
        "arquivo": ["a", "b", "c", "d"],
        "lote": ["1", "1", "1", "2"],
        "categoria": ["comum", "comum", "eletromecanico", "comum"],
        "n_categoria_pool": ["100", "100", "30", "50"],
    })
    p = v2.pesos_celula(amostra, ["a", "b", "c", "d"])
    assert p.to_dict() == {"a": 50.0, "b": 50.0, "c": 30.0, "d": 50.0}
    # so as rotuladas contam no n da celula
    assert v2.pesos_celula(amostra, ["a", "c"]).to_dict() == {"a": 100.0, "c": 30.0}
    assert v2.media_ponderada([1, 0], [3, 1]) == pytest.approx(0.75)


def test_leituras_finalista_votacao_e_unica():
    ps = [{"motor": "vlm", "loc": "foto", "opc": {"m": 1}},
          {"motor": "rapid", "loc": "easy", "opc": {}}]
    res = {v2.m9c.pid(ps[0]): {"f": {"texto": "", "seg": 1.0}},
           v2.m9c.pid(ps[1]): {"f": {"texto": CURTA_ZERO, "seg": 0.5}}}
    assert v2.leituras_finalista(ps, res, "f") == (CURTA_ZERO, 1.5)
    assert v2.leituras_finalista(ps[1:], res, "f") == (CURTA_ZERO, 0.5)


def test_metricas_humano_conta_tipos():
    df = pd.DataFrame({
        "arquivo": list("abcd"), "legivel": [1, 1, 1, 0], "cena": ["digital"] * 4,
        "conjunto": ["piloto"] * 4, "multimedidor": [False] * 4,
        "leitura": [CURTA_ZERO, A, A, ""], "declarada": [CURTA, A_ULT, "", A],
    })
    linhas = pd.DataFrame(v2.metricas_humano(df))
    tot = linhas[(linhas["recorte"] == "total")].set_index("metrica")
    assert tot.loc["humano_difere_declarada", "n"] == 2  # sem declarada e ilegivel ficam fora
    assert tot.loc["humano_difere_declarada", "k"] == 1
    assert tot.loc["tipo_ultimo_digito", "k"] == 1


def test_estrutura_tamanho_e_faixa_digitos():
    assert v2.estrutura_tamanho(A, A + "5") == "declarada_com_digitos_a_mais_no_fim"
    assert v2.estrutura_tamanho(A + "5", A) == "humano_com_digitos_a_mais_no_fim"
    assert v2.estrutura_tamanho(A, "718203") == "diferem_so_no_inicio"
    assert v2.estrutura_tamanho(A, "59263810") == "sem_prefixo_nem_sufixo_comum"
    assert v2.faixa_digitos("000" + "471") == "1-3"
    assert v2.faixa_digitos(CURTA_ZERO) == "6"


def test_metricas_analise_composicao_dos_alertas():
    # a: OCR exato, humano = declarada; b: alerta falso (OCR erra 1 digito);
    # c: alerta verdadeiro com OCR = humano; d: falso conforto (OCR = declarada != humano)
    df = pd.DataFrame({
        "arquivo": list("abcd"), "legivel": [1, 1, 1, 1],
        "leitura": [A, A, A, A + "5"], "declarada": [A, A, B, A],
        f"{v2.PRINCIPAL}_texto": [A, A_ULT, A, A],
    })
    m = pd.DataFrame(v2.metricas_analise(df)).set_index(["metrica", "valor"])
    assert m.loc[("tipo_erro", "exato"), "k"] == 2  # a e c; d erra o comprimento
    assert m.loc[("tipo_erro", "1_troca"), "k"] == 1
    assert m.loc[("alerta_falso_tipo_erro", "1_troca"), "n"] == 1
    assert m.loc[("alerta_verdadeiro_ocr_igual_humano", "todas"), "k"] == 1
    assert m.loc[("falso_conforto_tipo", "tamanho_diferente"), "k"] == 1
    assert m.loc[("declarada_maior_que_humano", "todas"), "n"] == 2
    assert m.loc[("estrutura_tamanho_diferente", "humano_com_digitos_a_mais_no_fim"), "k"] == 1
    assert m.loc[("exato_por_digitos", "7"), "n"] == 3
    assert m.loc[("tipo_erro", "outro_comprimento"), "k"] == 1


def test_arquivos_usados_antes_le_csvs_cache_e_avisa_pulados(tmp_path, capsys):
    (tmp_path / "_m9_ocr").mkdir()
    (tmp_path / "_m9c_ocr" / "cache" / "loc").mkdir(parents=True)
    pd.DataFrame({"arquivo": ["x.jpg"], "outra": ["1"]}).to_csv(tmp_path / "_m9_ocr" / "g.csv",
                                                                 index=False)
    pd.DataFrame({"foto": ["y.jpg"]}).to_csv(tmp_path / "_m9c_ocr" / "sem.csv", index=False)
    (tmp_path / "_m9c_ocr" / "ruim.csv").write_bytes(b"\xff\xfe\x00arquivo\n\x00\xff")
    (tmp_path / "_m9c_ocr" / "cache" / "loc" / "z.jpg.json").write_text("{}")
    usados = v2._arquivos_usados_antes(tmp_path)
    assert usados == {"x.jpg", "z.jpg"}
    saida = capsys.readouterr().out
    assert "sem coluna arquivo" in saida and "sem.csv" in saida
    assert "ruim.csv" in saida


def test_hashes_mudados_ignora_so_o_script():
    selo = {"sha256": {"script": "a", "ocr.py": "b", "protocolo": "c"}}
    assert v2.hashes_mudados(selo, {"script": "x", "ocr.py": "b", "protocolo": "c"}) == []
    assert v2.hashes_mudados(selo, {"script": "a", "ocr.py": "y", "protocolo": "c"}) == ["ocr.py"]


# ---------------------------------------------------------------------------
# rodar / relatorio sem OCR: tudo que mede e substituido por dublês
# ---------------------------------------------------------------------------

_HASHES = {"script": "s1", "ocr.py": "o1"}


@pytest.fixture
def ambiente_falso(tmp_path, monkeypatch):
    chamadas = []
    pipes = [("F3_vlm", [{"motor": "vlm", "loc": "foto", "opc": {"modelo": "vlm-x"}}])]
    monkeypatch.setattr(v2, "montar", lambda args: (pd.DataFrame({"arquivo": ["f1.jpg"]}),
                                                    {"fotos": 1}))
    monkeypatch.setattr(v2, "_finalistas", lambda: pipes)
    monkeypatch.setattr(v2, "hashes", lambda args: dict(_HASHES))
    monkeypatch.setattr(v2, "_ollama_digest", lambda m: "dg1")
    monkeypatch.setattr(v2, "_ollama_versao", lambda: "0.1")
    monkeypatch.setattr(v2, "ambiente", lambda: {"uv.lock": "l1", "easyocr": "1"})
    monkeypatch.setattr(v2, "_commit", lambda: "abc")
    monkeypatch.setattr(v2, "_aquecer_vlm", lambda ps: None)
    monkeypatch.setattr(v2.m9c, "localizar_todas", lambda a, arqs: chamadas.append(("loc", arqs)))
    monkeypatch.setattr(v2.m9c, "executar",
                        lambda a, conj, ps, arqs, procs=None: chamadas.append(("exec", conj)))
    monkeypatch.setattr(v2.m9c, "_gabarito", lambda a: pd.DataFrame())
    monkeypatch.setattr(v2.m9c, "conjunto_teste", lambda g: pd.DataFrame({"arquivo": ["t.jpg"]}))
    args = argparse.Namespace(base=str(tmp_path), dados=str(tmp_path / "dados"), forcar=False,
                              aceitar_hash_diferente=False)
    return args, tmp_path / "dados", chamadas


def _selo(dados, **extra):
    dados.mkdir(parents=True, exist_ok=True)
    s = {"inicio": "2026-01-02 03:04:05", "sha256": dict(_HASHES), "vlm_digest": "dg1",
         "ollama": "0.1", "ambiente": {"uv.lock": "l1", "easyocr": "1"}, "forcado": False,
         **extra}
    (dados / "selo.json").write_text(json.dumps(s))
    return s


def test_rodar_recusa_execucao_concluida_sem_forcar(ambiente_falso):
    args, dados, chamadas = ambiente_falso
    original = _selo(dados, fim="2026-01-02 04:00:00")
    with pytest.raises(SystemExit, match="ja rodou"):
        v2.rodar(args)
    assert chamadas == []
    assert json.loads((dados / "selo.json").read_text()) == original


@pytest.mark.parametrize("mudanca", [{"sha256": {"script": "s1", "ocr.py": "OUTRO"}},
                                     {"vlm_digest": "OUTRO"}, {"ollama": "9.9"},
                                     {"ambiente": {"uv.lock": "OUTRO", "easyocr": "1"}}])
def test_rodar_nao_retoma_com_algo_diferente(ambiente_falso, mudanca):
    args, dados, chamadas = ambiente_falso
    _selo(dados, **mudanca)
    with pytest.raises(SystemExit, match="nao retoma"):
        v2.rodar(args)
    assert chamadas == []


def test_rodar_retoma_execucao_interrompida_igual(ambiente_falso):
    args, dados, chamadas = ambiente_falso
    _selo(dados)
    v2.rodar(args)
    s = json.loads((dados / "selo.json").read_text())
    assert s["retomadas"] == 1 and "fim" in s and s["forcado"] is False
    assert ("exec", v2.CONJ_V2) in chamadas and ("exec", v2.CONJ_REP) in chamadas


def test_rodar_forcar_arquiva_e_mede_do_zero(ambiente_falso):
    args, dados, chamadas = ambiente_falso
    antigo = _selo(dados, fim="2026-01-02 04:00:00")
    (dados / "resultados" / "v2").mkdir(parents=True)
    (dados / "resultados" / "v2" / "p.jsonl").write_text("{}\n")
    (dados / "cache" / "loc").mkdir(parents=True)
    (dados / "cache" / "loc" / "f1.jpg.json").write_text("{}")
    args.forcar = True
    v2.rodar(args)
    arq = dados / "arquivo_2026-01-02_030405"
    assert json.loads((arq / "selo_2026-01-02_030405.json").read_text()) == antigo
    assert (arq / "resultados" / "v2" / "p.jsonl").exists()
    assert (arq / "cache" / "loc" / "f1.jpg.json").exists()
    assert not (dados / "resultados").exists() and not (dados / "cache" / "loc").exists()
    novo = json.loads((dados / "selo.json").read_text())
    assert novo["forcado"] is True and "fim" in novo and novo["inicio"] != antigo["inicio"]
    assert novo["ambiente"] == {"uv.lock": "l1", "easyocr": "1"}
    assert ("loc", ["f1.jpg"]) in chamadas and ("exec", v2.CONJ_V2) in chamadas


def test_rodar_forcar_recusa_sobrescrever_arquivo_existente(ambiente_falso):
    args, dados, chamadas = ambiente_falso
    _selo(dados, fim="2026-01-02 04:00:00")
    (dados / "arquivo_2026-01-02_030405").mkdir(parents=True)
    args.forcar = True
    with pytest.raises(SystemExit, match="ja existe"):
        v2.rodar(args)
    assert chamadas == [] and (dados / "selo.json").exists()


def test_conferir_selo_recusa_hash_diferente_sem_flag(ambiente_falso, monkeypatch):
    args, dados, _ = ambiente_falso
    _selo(dados, fim="x")
    monkeypatch.setattr(v2, "hashes", lambda a: {"script": "s1", "ocr.py": "OUTRO"})
    with pytest.raises(SystemExit, match="mudou desde o selo"):
        v2.conferir_selo(args)
    args.aceitar_hash_diferente = True
    v2.conferir_selo(args)
    # so o script mudou: passa sem flag
    args.aceitar_hash_diferente = False
    monkeypatch.setattr(v2, "hashes", lambda a: {"script": "OUTRO", "ocr.py": "o1"})
    v2.conferir_selo(args)


def test_conferir_selo_recusa_execucao_incompleta(ambiente_falso):
    args, dados, _ = ambiente_falso
    _selo(dados)
    with pytest.raises(SystemExit, match="nao terminou"):
        v2.conferir_selo(args)


def test_z_duas_proporcoes():
    z, p = v2.z_duas_proporcoes(30, 100, 30, 100)
    assert z == pytest.approx(0.0) and p == pytest.approx(1.0)
    z, p = v2.z_duas_proporcoes(60, 100, 40, 100)
    assert z == pytest.approx(2.828, abs=1e-3) and p == pytest.approx(0.00468, abs=1e-4)
