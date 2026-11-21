"""qualidade@v2: rotulos v2.2, mapeamentos, alvos, perda, parada e metricas ponderadas (sem fotos)."""

import json
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import torch
from sklearn.metrics import roc_auc_score

from mlinsp import curva_aprendizado as curva
from mlinsp import modelo, qualidade
from mlinsp import qualidade_v2 as q2

CAB = "nome_arquivo,lote,conjunto,cena,legivel,leitura,motivo,origem\n"


def _consolidado(tmp_path, nome, linhas):
    arq = tmp_path / nome
    arq.write_text(CAB + "\n".join(linhas) + "\n")
    return arq


def test_ler_rotulos_v2_nao_carrega_leitura_e_valida_o_esquema(tmp_path):
    a = _consolidado(tmp_path, "a.csv", ["f1,1,piloto,digital,1,9999,,consenso",
                                         "f2,1,piloto,sem_display,0,,,consenso"])
    b = _consolidado(tmp_path, "b.csv", ["f3,2,principal,eletromecanico,0,,foco,um"])
    r = q2.ler_rotulos_v2([a, b])
    assert "leitura" not in r.columns
    assert list(r.index) == ["f1", "f2", "f3"] and r["legivel"].dtype == float
    with pytest.raises(ValueError, match="mais de um"):
        q2.ler_rotulos_v2([a, a])
    ruim = _consolidado(tmp_path, "c.csv", ["f4,1,piloto,sem_display,1,,,x"])
    with pytest.raises(ValueError, match="sem_display"):
        q2.ler_rotulos_v2([ruim])
    empate = _consolidado(tmp_path, "d.csv", ["f5,1,piloto,,1,,,empate"])
    with pytest.raises(ValueError, match="esquema"):
        q2.ler_rotulos_v2([empate])


def _rot():
    return pd.DataFrame({
        "cena": ["digital", "digital", "eletromecanico", "sem_display", "digital", "digital"],
        "legivel": [1.0, 0.0, 0.0, 0.0, 0.0, 0.0],
        "motivo": ["", "reflexo", "distancia", "", "display_apagado", ""],
    }, index=[f"f{i}" for i in range(6)])


def test_alvos_v2_mascaram_legivel_em_sem_display_e_motivo_fora_da_cabeca():
    a = q2.alvos_v2(_rot())
    assert a["cena"].tolist() == [0, 0, 1, 2, 0, 0]
    assert np.isnan(a["legivel"][3]) and a["legivel"][:3].tolist() == [1, 0, 0]
    # reflexo e distancia na cabeca; display_apagado fora; ilegivel sem motivo fica sem alvo
    assert a["motivo"].tolist() == [-1, q2.MOTIVOS.index("reflexo"),
                                    q2.MOTIVOS.index("distancia"), -1, -1, -1]
    assert np.isnan(a["defeitos"]).all()
    assert q2.y_reprovar(_rot()).tolist() == [0, 1, 1, 1, 1, 1]


def test_mapeamento_lab2_so_onde_e_limpo():
    lab = pd.DataFrame({"cena": ["digital", "digital", "eletromecanico", "ocorrencia",
                                 "nao_medidor", "digital", None],
                        "legivel": [1.0, 0.0, np.nan, 0.0, 0.0, 1.0, 1.0]},
                       index=list("abcdefg"))
    m = q2.rotulos_lab2_mapeados(lab)
    assert m["cena"].fillna("-").tolist() == ["digital", "-", "-", "sem_display",
                                              "sem_display", "digital", "-"]
    a = q2.alvos_v2(m)
    assert a["cena"].tolist() == [0, -1, -1, 2, 2, 0, -1]
    # ilegivel com display treina legivel=0; sem_display e empate ficam sem alvo de legivel
    assert a["legivel"][[0, 1, 5, 6]].tolist() == [1, 0, 1, 1]
    assert np.isnan(a["legivel"][[2, 3, 4]]).all()
    assert (a["motivo"] == -1).all()


def test_pesos_amostrais_reconstroem_o_pool_por_celula():
    amostra = pd.DataFrame({"lote": ["x"] * 5, "categoria": ["comum"] * 3 + ["sem_display"] * 2,
                            "n_categoria_pool": ["300"] * 3 + ["20"] * 2},
                           index=[f"f{i}" for i in range(5)])
    rot = pd.DataFrame(index=["f0", "f1", "f3", "f4"])
    w = q2.pesos_amostrais(rot, amostra)
    assert w.tolist() == [150.0, 150.0, 10.0, 10.0]


def test_subconjuntos_aninhados_e_estratificados_por_cena_e_legivel():
    rot = pd.DataFrame({"cena": ["digital"] * 60 + ["eletromecanico"] * 20 + ["sem_display"] * 20,
                        "legivel": [1.0] * 40 + [0.0] * 20 + [1.0] * 10 + [0.0] * 30},
                       index=[f"f{i:03d}" for i in range(100)])
    est = q2.estrato_treino(rot)
    for d in range(3):
        anterior = set()
        for n in (25, 50, 75, 100):
            pos = q2.subconjunto(rot, n, d, 7)
            sub = rot.iloc[pos]
            assert len(sub) == n and anterior <= set(sub.index) and list(pos) == sorted(pos)
            for v, total in est.value_counts().items():
                assert abs((est.iloc[pos] == v).sum() - total * n / 100) < 1
            anterior = set(sub.index)
    assert set(q2.subconjunto(rot, 25, 0, 7)) != set(q2.subconjunto(rot, 25, 1, 7))


def test_adaptar_cabecas_e_perda_ignoram_ausentes():
    m = q2.adaptar_cabecas(modelo.ModeloTriagem(pretreinado=False))
    saida = m.eval()(torch.zeros(4, 3, 64, 64))
    assert saida["cena"].shape == (4, 3) and saida["motivo"].shape == (4, len(q2.MOTIVOS))
    assert saida["defeitos"].shape == (4, 5) and saida["legivel"].shape == (4,)
    alvos = q2.alvos_v2(_rot().iloc[:4])
    pesos = q2.pesos_v2(alvos)
    t = {k: torch.tensor(v) for k, v in alvos.items()}
    perda = q2.perda_v2(saida, t, pesos)
    assert torch.isfinite(perda)
    # perda de cena ~ ln 3, legivel ~ ln 2 (com pos_weight), motivo ~ ln 4 no inicio
    assert 1.5 < perda.item() < 4.5
    sem_alvo = {"cena": torch.full((4,), -1), "motivo": torch.full((4,), -1),
                "legivel": torch.full((4,), float("nan"))}
    assert q2.perda_v2(saida, sem_alvo, pesos).item() == 0.0


def test_perda_validacao_e_a_ce_mais_a_bce_sem_pesos():
    lg = {"cena": np.log(np.array([[0.7, 0.2, 0.1], [0.1, 0.1, 0.8]])),
          "legivel": np.array([2.0, -1.0])}
    alvos = {"cena": np.array([0, 2]), "legivel": np.array([1.0, np.nan], np.float32)}
    esperado = -(-(np.log(0.7) + np.log(0.8)) / 2 + np.log1p(np.exp(-2.0)))
    assert q2.perda_validacao(lg, alvos) == pytest.approx(esperado)


def test_estagio2_v2_roda_para_e_volta_na_melhor_epoca():
    """Miniatura em CPU a partir do checkpoint do estagio 1 da curva."""
    rng = np.random.default_rng(0)
    imgs = torch.from_numpy(rng.integers(0, 256, (12, 3, 64, 64), dtype=np.uint8))
    sint = qualidade.Sintetico(imgs, rng.integers(0, 2, (12, 5)).astype(np.float32),
                               [f"f{i}" for i in range(12)])
    rot = pd.concat([_rot()] * 2)
    rot.index = [f"r{i}" for i in range(12)]
    cfg = qualidade.Config(lote=4, epocas_1=1, epocas_2=4, min_epocas_2=2, paciencia=1)
    cpu = torch.device("cpu")
    with tempfile.TemporaryDirectory() as d:
        ck = curva.estagio1_reaproveitado(3, cfg, sint, cpu, Path(d), pretreinado=False)
    m, g, hist = curva.restaurar(ck, cpu)
    q2.adaptar_cabecas(m)
    alvos = q2.alvos_v2(rot)
    m, hist = q2.estagio2_v2(m, g, hist, cfg, sint, imgs, alvos, imgs, alvos,
                             q2.y_reprovar(rot), cpu)
    assert 2 <= len(hist["estagio2_val_perda"]) <= 4
    assert hist["melhor_val_perda"] == min(hist["estagio2_val_perda"])
    lg = qualidade.prever(m, imgs, cpu)
    assert q2.perda_validacao(lg, alvos) == pytest.approx(-hist["melhor_val_perda"], abs=1e-5)


def test_scores_compoem_a_rota_e_mapeiam_o_v1():
    lg = {"cena": np.array([[0.0, 0.0, 50.0], [50.0, 0.0, 0.0]]), "legivel": np.array([0.0, 50.0]),
          "motivo": np.zeros((2, 4))}
    s = q2.scores_v2(lg)
    assert s["p_reprovar"] == pytest.approx([1.0, 0.0], abs=1e-6)
    v1 = {"cena": np.array([[0.0, 0.0, 30.0, 30.0]]), "legivel": np.array([0.0]),
          "defeitos": np.array([[5.0, -5.0, -5.0, -5.0, 9.0]])}
    s1 = q2.scores_v1(v1, 1.0, 1.0)
    assert s1["p_cena"][0] == pytest.approx([0, 0, 1], abs=1e-6)
    assert s1["p_reprovar"][0] == pytest.approx(0.5)
    assert np.argmax(s1["p_motivo"][0]) == q2.MOTIVOS.index("reflexo")  # display_apagado fora


def test_filas_e_limiares_ponderados():
    s = np.array([0.9, 0.8, 0.7, 0.6, 0.5, 0.4])
    y = np.array([1, 1, 0, 1, 0, 0])
    w = np.array([1, 1, 1, 1, 1, 1.0])
    f = q2.filas(y, s >= 0.6, w)
    assert f["reprovar_precisao"] == pytest.approx(3 / 4) and f["reprovar_recall"] == 1.0
    assert f["confirmar_precisao"] == 1.0 and f["confirmar_recall"] == pytest.approx(2 / 3)
    assert f["cobertura_reprovar"] == pytest.approx(4 / 6)
    assert q2.limiar_precisao(s, y, w, 1.0) == 0.8
    assert q2.limiar_precisao(s, y, w, 0.75) == 0.6
    assert q2.limiar_precisao(s, np.zeros(6, int), w, 0.5) is None
    assert q2.limiar_youden(s, y, w) == 0.6
    # peso grande na foto errada derruba a precisao do corte em 0,6
    assert q2.limiar_precisao(s, y, np.array([1, 1, 10, 1, 1, 1.0]), 0.75) == 0.8
    assert q2.precisao_por_cobertura(s, y, w, np.array([1 / 6, 0.5, 1.0])).tolist() == \
        pytest.approx([1.0, 2 / 3, 0.5])
    assert q2.auroc_ponderado(y, s, w) == pytest.approx(roc_auc_score(y, s))


def test_topk_e_bootstrap_estratificado():
    p = np.array([[0.5, 0.3, 0.2, 0.0], [0.1, 0.2, 0.3, 0.4]])
    y = np.array([1, 0])
    w = np.ones(2)
    assert q2.acuracia_topk(p, y, w, 1) == 0.0 and q2.acuracia_topk(p, y, w, 2) == 0.5
    est = np.array(["a"] * 3 + ["b"] * 2)
    for i in q2.reamostras_estratificadas(est, 20, 0):
        assert (est[i] == "a").sum() == 3 and (est[i] == "b").sum() == 2
    assert q2.ic95([0, 1, 2, 3, np.nan]) == pytest.approx([0.075, 2.925])


def test_metricas_do_relatorio_limiar_na_validacao_e_diferencas_pareadas():
    from mlinsp import relatorio_qualidade_v2 as rel

    rot = pd.DataFrame({
        "cena": ["digital"] * 4 + ["eletromecanico"] * 2 + ["sem_display"] * 2,
        "legivel": [1.0, 1.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0],
        "motivo": ["", "", "reflexo", "foco", "", "distancia", "", ""],
        "peso": [10.0] * 6 + [2.0] * 2,
        "categoria": ["comum"] * 6 + ["sem_display"] * 2,
    }, index=[f"f{i}" for i in range(8)])
    v = rel._vetores(rot)
    y = v["y"].astype(float)
    cena1h = np.eye(3)[v["cena"]]
    mot = np.eye(4)[np.maximum(v["motivo"], 0)]
    perfeito = {"p_reprovar": y * 0.8 + 0.1, "p_legivel": 1 - y, "p_cena": cena1h,
                "p_motivo": mot}
    ruim = {"p_reprovar": 1 - perfeito["p_reprovar"], "p_legivel": y, "p_cena": cena1h[::-1],
            "p_motivo": mot[::-1]}
    heur = {"p_reprovar": ruim["p_reprovar"], "p_legivel": ruim["p_legivel"]}
    sc = {"v2": [perfeito, perfeito], "v1": [ruim], "heuristica": [heur]}
    lim = rel.limiares(sc, v)
    assert lim["v2"][0]["precisao95"] == pytest.approx(0.9)
    m = rel.metricas(sc, v, lim, np.arange(8))
    assert m["v2"]["auroc_rota"] == 1.0 and m["v2"]["auroc_legivel"] == 1.0
    assert m["v2"]["precisao95_reprovar_precisao"] == 1.0
    assert m["v2"]["precisao95_reprovar_recall"] == 1.0
    assert m["v2"]["cena_acuracia"] == 1.0 and m["v2"]["motivo_top1"] == 1.0
    assert m["v2-v1"]["auroc_rota"] == pytest.approx(1.0)
    assert "cena_acuracia" not in m["heuristica"]
    assert lim["heuristica"][0]["precisao95"] is None  # nenhum corte atinge 95%
    assert "precisao95_reprovar_precisao" not in m["heuristica"]


def _cenario_relatorio(rel, rng):
    """Dados sinteticos para avaliar -> recomendacao -> texto. v1 tem os MESMOS scores do v2:
    toda diferenca v2 - v1 e zero e o texto nao pode declarar vencedor."""
    def conjunto(n):
        cena = rng.choice(["digital", "eletromecanico", "sem_display"], n, p=[0.6, 0.15, 0.25])
        leg = np.where(cena == "sem_display", 0.0, rng.integers(0, 2, n).astype(float))
        mot = np.where((cena != "sem_display") & (leg == 0),
                       rng.choice(list(q2.MOTIVOS), n), "")
        cat = np.where(cena == "sem_display", "sem_display", "comum")
        return pd.DataFrame({"cena": cena, "legivel": leg, "motivo": mot, "categoria": cat,
                             "peso": np.where(cat == "comum", 10.0, 3.0)},
                            index=[f"f{i}" for i in range(n)])

    def scores(r):
        y = q2.y_reprovar(r)
        cena = q2.alvos_v2(r)["cena"]
        ruido = rng.normal(0, 0.25, len(r))
        return {"p_reprovar": np.clip(0.3 + 0.4 * y + ruido, 0, 1),
                "p_legivel": np.clip(0.7 - 0.4 * y + ruido, 0, 1),
                "p_cena": np.eye(3)[cena] * 0.6 + 0.4 * rng.dirichlet(np.ones(3), len(r)),
                "p_motivo": rng.dirichlet(np.ones(4), len(r))}

    rot = {"validacao": conjunto(120), "teste": conjunto(120)}
    sc = {}
    for s, r in rot.items():
        a, b = scores(r), scores(r)
        sc[s] = {"v2": [a, a], "v2_ref": [a, a], "v2+lab2": [b, a], "v1": [a],
                 "v1_politica": [{"p_reprovar": a["p_reprovar"], "p_legivel": a["p_legivel"]}],
                 "heuristica": [{"p_reprovar": rng.random(len(r)), "p_legivel": rng.random(len(r))}]}
    d = {"rot": rot, "sc": sc, "principal": pd.DataFrame({"val_perda": [1.0, 1.1],
                                                          "semente": [0, 1]}),
         "desenho": {"chave": "x", "sem_split_removidas": 0, "device": "cpu",
                     "lab2_treino": {"fotos": 77, "cena": {"digital": 40}, "legivel": {"1": 40}}},
         "reprodutibilidade": {"semente": 0, "max_dif_logits": 0.0}, "paridade_v1": 1e-7,
         "n_total": 613,
         "referencia": {"chave": "b3a7", "n_treino": 338, "sementes": [0, 1],
                        "max_dif_logits": 0.0,
                        "particao": {"validacao": {"fotos": 184}, "teste": {"fotos": 178}}}}
    classes = ["digital/ilegivel", "digital/legivel", "eletromecanico/ilegivel",
               "eletromecanico/legivel", "sem_display"]
    ct = {"por_split": pd.DataFrame({"treino": [78, 114, 26, 26, 94], "validacao": [1] * 5,
                                     "teste": [1] * 5}, index=classes),
          "motivo": pd.DataFrame({"treino": [30, 30, 15, 21, 4], "validacao": [1] * 5,
                                  "teste": [1] * 5},
                                 index=["reflexo", "foco", "obstrucao", "distancia",
                                        "display_apagado"]),
          "conjuntos": {"piloto": {"fotos": 200, "rotuladores": ["2"], "adjudicadas": 91,
                                   "ordem": [1, 200]}},
          "ilegivel_sem_motivo": 7,
          "raras_por_categoria": pd.DataFrame(
              {"rotuladas": [789, 111, 300], "eletromecanico": [109, 38, 18],
               "display_apagado": [7, 3, 1], "outro": [0, 0, 1], "pool": [8387, 1063, 1307]},
              index=["comum", "eletromecanico", "sem_display"]),
          "eletro_por_split": pd.Series({"treino": 52, "validacao": 10, "teste": 12}),
          "treino_motivo": {"reflexo": 30, "foco": 30, "obstrucao": 15, "distancia": 21,
                            "display_apagado": 4},
          "treino_classe": pd.Series([78, 114, 26, 26, 94], index=classes)}
    var = {m: {"degrau": {"de": 460, "para": 613, "delta": 0.004, "ic95": [-0.006, 0.014]},
               "faixa": {"de": 153, "para": 613, "delta": 0.03, "ic95": [0.01, 0.05]}}
           for m in ("auroc_rota", "auroc_legivel", "recall_eletromecanico")}
    tab = pd.DataFrame({"execucoes": [9, 3], "eletro_treino": [26.0, 52.0],
                        **{f"{m}_{e}": [0.9, 0.91] if e == "media" else [0.01, 0.01]
                           for m in var for e in ("media", "desvio")}},
                       index=pd.Index([306, 613], name="n"))
    ex = pd.DataFrame({"n": [306, 306, 613], "sorteio": [0, 1, 0], "semente": [0, 0, 0]})
    cv = {"tabela": tab, "variacao": var, "execucoes": ex}
    return d, ct, cv


def test_texto_do_relatorio_nao_declara_vencedor_com_ic_que_inclui_zero(monkeypatch):
    from mlinsp import relatorio_qualidade_v2 as rel

    monkeypatch.setattr(rel, "N_BOOT", 30)
    d, ct, cv = _cenario_relatorio(rel, np.random.default_rng(1))
    av = rel.avaliar(d)
    assert av["ponto"]["v2-v1"]["auroc_rota"] == 0.0
    av["n_teste"], av["n_lab2"] = len(d["rot"]["teste"]), d["desenho"]["lab2_treino"]["fotos"]
    d.update(rel.referencia_motivo(ct, rel._vetores(d["rot"]["teste"])))
    assert "empate foco = reflexo (30 cada)" in d["motivo_referencia_txt"]
    assert d["motivo_base_top1"] == max(d["motivo_base_por_classe"].values())
    d["dirigida"] = rel.rotulagem_dirigida(cv, av, ct)
    d["antes_depois"] = rel.antes_depois(av)
    md = rel.texto(d, av, cv, ct, {"mediana": 1.0, "total": 60.0, "execucoes": 2})
    conclusao = md.split("Gerado por")[0]
    assert "IC inclui zero" in conclusao and "v2 melhor" not in conclusao
    assert "é a melhor" not in md
    assert "+ 77 fotos do treino do Lab 2" in md and "163" not in md
    assert "qualidade@v1 (score de política)" in md
    # v2 e v2 com 500 tem os mesmos scores: nenhum ganho pode ser declarado
    assert d["antes_depois"].startswith("Nenhum ganho detectável")
    assert "## 4. 500 → 1.000" in md and "## 5. Curva" in md and "## 6. Limitações" in md
    # a curva so e lida pelo IC: faixa exclui zero (sobe), ultimo degrau nao
    assert "não sobe de forma detectável" in d["dirigida"]
    assert "o recall subiu com o tamanho do treino" in d["dirigida"]
    assert "~1 a cada 37 fotos rotuladas" in d["dirigida"]
    assert "34,2% de eletromecânicos (38 de 111)" in d["dirigida"]
    assert "extrapol" not in d["dirigida"] and "projeç" not in md.lower()
    assert "conservador" in md and "(pp)" not in md
    assert "As 7 fotos ilegíveis" in md and "piloto 200 fotos (ordem 1–200, 2 rotulador" in md
    assert "2 sorteio(s) × 1 semente(s) nas frações 50%" in md and "OCR" not in md
    assert "Treino 20/05 + 21/05; validação 22/05; teste 03/07" in md
    # sem `outro` na tabela de motivo: nao quebra e conta zero
    assert "`outro` (0 fotos, 0 no treino)" in md


def test_curva_mede_variacao_sem_extrapolar(monkeypatch):
    from mlinsp import relatorio_qualidade_v2 as rel

    monkeypatch.setattr(rel, "N_BOOT", 40)
    rng = np.random.default_rng(3)
    d, _, _ = _cenario_relatorio(rel, rng)
    te = d["rot"]["teste"]
    y = q2.y_reprovar(te).astype(float)
    cena = q2.alvos_v2(te)["cena"]

    def logits(ruido):
        z = rng.normal(0, ruido, len(te))
        return {"cena": np.eye(3)[cena] * 4 + rng.normal(0, ruido * 4, (len(te), 3)),
                "legivel": (1 - 2 * y) * 2 + z, "motivo": np.zeros((len(te), 4)),
                "defeitos": np.zeros((len(te), 4))}

    linhas, runs = [], {}
    for n, ruido in ((10, 3.0), (20, 0.3)):
        for sem in (0, 1):
            linhas.append({"variante": "v2", "n": n, "sorteio": 0, "semente": sem,
                           "repeticao": False,
                           "n_cena": json.dumps({"digital": n, "eletromecanico": n // 5})})
            runs[f"v2_n{n}_d0_s{sem}"] = {"teste": logits(ruido)}
    d.update(ex=pd.DataFrame(linhas), runs=runs)
    cv = rel.curva_aprendizado(d)
    assert list(cv["tabela"].index) == [10, 20]
    assert cv["tabela"]["eletro_treino"].tolist() == [2.0, 4.0]
    for m, _ in rel.METRICAS_CURVA:
        v = cv["variacao"][m]
        assert v["faixa"] == {**v["degrau"], "de": 10}  # com dois tamanhos, faixa = degrau
        assert v["faixa"]["para"] == 20 and v["faixa"]["delta"] > 0
        assert v["faixa"]["ic95"][0] <= v["faixa"]["delta"] <= v["faixa"]["ic95"][1]
    assert "projecao" not in cv and "n_novo" not in cv


def test_plano_da_referencia_e_retomada():
    from mlinsp import treino_qualidade_v2 as tq

    p = tq.plano(["principal", "referencia"], [0, 1], 613, 163, [0.5], 1, set(), n_ref=338)
    assert p[-2:] == [(tq.VARIANTE_REF, 338, 0, 0, False), (tq.VARIANTE_REF, 338, 0, 1, False)]
    feitas = {(tq.VARIANTE_REF, 338, 0, 0, False)}
    assert tq.plano(["referencia"], [0, 1], 613, 0, [0.5], 1, feitas, n_ref=338) == [
        (tq.VARIANTE_REF, 338, 0, 1, False)]
    # sem consolidado de referencia nao ha o que treinar
    assert tq.plano(["referencia"], [0], 613, 0, [0.5], 1, set()) == []
