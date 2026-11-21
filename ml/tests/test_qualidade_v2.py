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
    """Dados sinteticos para avaliar -> antes_depois e rotulagem_dirigida -> texto. v1 tem os
    MESMOS scores do v2:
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
    monkeypatch.setattr(rel, "N_BOOT_CURVA", 30)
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
    assert "ausência de evidência, não platô" in d["dirigida"]
    assert "Só no último degrau (460 → 613)" in d["dirigida"]
    assert "o recall subiu com o tamanho do treino" in d["dirigida"]
    assert "~1 a cada 37 fotos rotuladas" in d["dirigida"]
    assert "34,2% de eletromecânicos (38 de 111)" in d["dirigida"]
    assert "extrapol" not in d["dirigida"] and "projeç" not in md.lower()
    # nota do youden so quando precisao e recall andam em sentidos opostos (aqui: zero)
    assert "Ponto de operação youden" not in md
    av["ponto"]["v2-v2_ref"].update(youden_reprovar_precisao=-0.02, youden_reprovar_recall=0.05)
    md2 = rel.texto(d, av, cv, ct, {"mediana": 1.0, "total": 60.0, "execucoes": 2})
    assert "sentidos opostos (precisão -0,020, recall +0,050)" in md2
    assert "Mapeamento do Lab 2" in md and "não se separa do v2" in md
    assert "conservador" in md and "(pp)" not in md
    assert "As 7 fotos ilegíveis" in md and "piloto 200 fotos (ordem 1–200, 2 rotulador" in md
    assert "2 sorteio(s) × 1 semente(s) nas frações 50%" in md and "OCR" not in md
    assert "Treino 20/05 + 21/05; validação 22/05; teste 03/07" in md
    # sem `outro` na tabela de motivo: nao quebra e conta zero
    assert "`outro` (0 fotos, 0 no treino)" in md


def test_curva_mede_variacao_sem_extrapolar(monkeypatch):
    from mlinsp import relatorio_qualidade_v2 as rel

    monkeypatch.setattr(rel, "N_BOOT_CURVA", 40)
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


def test_curva_com_tres_tamanhos_separa_faixa_de_degrau(monkeypatch):
    from mlinsp import relatorio_qualidade_v2 as rel

    monkeypatch.setattr(rel, "N_BOOT_CURVA", 40)
    rng = np.random.default_rng(5)
    d, _, _ = _cenario_relatorio(rel, rng)
    te = d["rot"]["teste"]
    y = q2.y_reprovar(te).astype(float)
    cena = q2.alvos_v2(te)["cena"]
    linhas, runs = [], {}
    for n, ruido in ((10, 4.0), (20, 1.0), (30, 0.9)):
        for sem in (0, 1):
            linhas.append({"variante": "v2", "n": n, "sorteio": 0, "semente": sem,
                           "repeticao": False, "n_cena": json.dumps({"eletromecanico": n})})
            z = rng.normal(0, ruido, len(te))
            runs[f"v2_n{n}_d0_s{sem}"] = {"teste": {
                "cena": np.eye(3)[cena] * 3 + rng.normal(0, ruido * 3, (len(te), 3)),
                "legivel": (1 - 2 * y) * 2 + z, "motivo": np.zeros((len(te), 4)),
                "defeitos": np.zeros((len(te), 4))}}
    d.update(ex=pd.DataFrame(linhas), runs=runs)
    cv = rel.curva_aprendizado(d)
    t = cv["tabela"]
    for m, _ in rel.METRICAS_CURVA:
        v = cv["variacao"][m]
        assert (v["faixa"]["de"], v["faixa"]["para"]) == (10, 30)
        assert (v["degrau"]["de"], v["degrau"]["para"]) == (20, 30)
        assert v["faixa"]["delta"] == pytest.approx(t[f"{m}_media"].iloc[2] - t[f"{m}_media"].iloc[0])
        assert v["degrau"]["delta"] == pytest.approx(t[f"{m}_media"].iloc[2]
                                                    - t[f"{m}_media"].iloc[1])
    assert cv["variacao"]["auroc_rota"]["faixa"]["delta"] > cv["variacao"]["auroc_rota"]["degrau"]["delta"]


def _av_dif(difs: dict) -> dict:
    """av minimo para os textos: {modelo: {metrica: (ponto, ic_inf, ic_sup)}}."""
    return {"ponto": {m: {k: v[0] for k, v in d.items()} for m, d in difs.items()},
            "ic": {m: {k: [v[1], v[2]] for k, v in d.items()} for m, d in difs.items()}}


def test_antes_depois_ganho_piora_limite_e_empate():
    from mlinsp import relatorio_qualidade_v2 as rel

    av = _av_dif({
        "v2-v2_ref": {"auroc_rota": (0.014, 0.004, 0.024),          # exclui zero, no limite
                      "auroc_legivel": (0.05, 0.02, 0.08),           # ganho firme
                      "cena_recall_digital": (-0.05, -0.08, -0.02),  # piora firme
                      "youden_reprovar_precisao": (-0.022, -0.046, -0.001),  # piora no limite
                      "cena_recall_sem_display": (0.033, -0.001, 0.07),      # empate
                      "motivo_top2": (0.016, -0.043, 0.077)},       # empate
        "v2_ref-v1": {"auroc_rota": (0.023, -0.001, 0.048)},
        "v2-v1": {"auroc_rota": (0.037, 0.016, 0.059)}})
    txt = rel.antes_depois(av)
    ganho, resto = txt.split(" Piora detectável: ")
    assert "AUROC de legível" in ganho and "AUROC da rota" not in ganho
    piora, resto = resto.split(" No limite ")
    assert "recall de digital" in piora and "precisão" not in piora
    limite, empate = resto.split(" Sem diferença detectável ")
    assert "AUROC da rota +0,014 (+0,004 a +0,024) (ganho)" in limite
    assert "precisão da fila de reprovar (youden) -0,022 (-0,046 a -0,001) (piora)" in limite
    # "no limite" so para IC que exclui zero: IC que inclui zero, mesmo encostado, nao leva
    assert "recall de sem_display +0,033 (-0,001 a +0,070);" in empate
    assert "no limite" not in empate
    assert "com 500 +0,023 (-0,001 a +0,048), IC inclui zero;" in txt
    assert "com 1.000 +0,037 (+0,016 a +0,059), a favor de qualidade@v2." in txt
    # so ganhos no limite: nao ha ganho firme
    so_limite = rel.antes_depois(_av_dif({"v2-v2_ref": {"auroc_rota": (0.014, 0.004, 0.024)}}))
    assert so_limite.startswith("Nenhum ganho detectável com folga")
    assert "No limite" in so_limite


def test_comparacao_marca_ic_no_limite():
    from mlinsp import relatorio_qualidade_v2 as rel

    av = _av_dif({"a-b": {"x": (0.014, 0.004, 0.024), "y": (0.05, 0.02, 0.08)}})
    rel.NOME.update(a="A", b="B")
    try:
        assert "a favor de A no limite" in rel._comparacao(av, "a", "b", "x")
        assert rel._comparacao(av, "a", "b", "y").endswith("a favor de A")
    finally:
        del rel.NOME["a"], rel.NOME["b"]


def test_texto_diz_quando_a_referencia_nao_foi_conferida(monkeypatch):
    from mlinsp import relatorio_qualidade_v2 as rel

    d = {"referencia": {"chave": "b3a7", "n_treino": 338, "sementes": [0], "max_dif_logits":
                        float("nan"), "particao": {"validacao": {"fotos": 184},
                                                   "teste": {"fotos": 178}}},
         "rot": {"teste": pd.DataFrame(index=range(5))}}
    txt = rel._texto_referencia(d)
    assert "NÃO foram conferidos" in txt and "nan" not in txt
    d["referencia"]["max_dif_logits"] = 0.0
    assert "batem com os gravados até 0.0e+00" in rel._texto_referencia(d)


def test_chave_desenho_com_e_sem_referencia():
    from types import SimpleNamespace

    from mlinsp import treino_qualidade_v2 as tq

    rot = pd.DataFrame({"split": ["treino", "teste"], "cena": ["digital", "sem_display"],
                        "legivel": [1.0, 0.0], "motivo": ["", ""]}, index=["a", "b"])
    lab = pd.DataFrame({"cena": ["digital"], "legivel": [1.0]}, index=["c"])
    cfg, sint = qualidade.Config(), SimpleNamespace(fontes=["f1", "f2"])
    sem, comp_sem = tq.chave_desenho(cfg, sint, rot, lab, "cpu")
    assert comp_sem["referencia"] is None
    com, comp = tq.chave_desenho(cfg, sint, rot, lab, "cpu", rot.iloc[:1], "b3a7")
    assert comp["referencia"]["chave"] == "b3a7" and com != sem
    outra, _ = tq.chave_desenho(cfg, sint, rot, lab, "cpu", rot.iloc[1:], "b3a7")
    assert outra != com  # rotulos da referencia entram na chave
    assert tq.chave_desenho(cfg, sint, rot, lab, "cpu")[0] == sem  # deterministica


def test_dif_logits_e_conferir_referencia(tmp_path, capsys):
    from types import SimpleNamespace

    from mlinsp import treino_qualidade_v2 as tq

    a = np.arange(6, dtype=np.float32).reshape(3, 2)
    novo = {"teste": {"cena": a, "legivel": a[:, 0]}}
    assert tq.dif_logits(novo, {"teste_cena": a, "teste_legivel": a[:, 0] + 0.5}) == 0.5
    assert tq.dif_logits(novo, {"teste_cena": a}) == 0.0  # so as chaves em comum
    with pytest.raises(ValueError, match="nenhuma saida em comum"):
        tq.dif_logits(novo, {"validacao_cena": a})
    with pytest.raises(ValueError, match="forma"):
        tq.dif_logits(novo, {"teste_cena": a[:2]})
    args = SimpleNamespace(artefatos=tmp_path, chave_referencia="x")
    assert np.isnan(tq.conferir_referencia(args, None, {}, 338, 0, None))
    assert "NAO conferida" in capsys.readouterr().out


def test_ic_reamostra_sementes_alem_das_fotos(monkeypatch):
    """Semente ruim no v2: com sementes fixas o IC de v2 - ref ficaria todo negativo; sorteando
    as sementes, ha reamostras so com a semente boa (diferenca 0) e o IC chega a zero."""
    from mlinsp import relatorio_qualidade_v2 as rel

    monkeypatch.setattr(rel, "N_BOOT", 200)
    monkeypatch.setattr(rel, "SEEDS_BOOT", (1, 2))
    rng = np.random.default_rng(7)
    d, _, _ = _cenario_relatorio(rel, rng)
    for s, r in d["rot"].items():
        bom = d["sc"][s]["v2"][0]
        ruim = {**bom, "p_reprovar": rng.random(len(r))}
        d["sc"][s]["v2"], d["sc"][s]["v2_ref"] = [bom, ruim], [bom, bom]
    av = rel.avaliar(d)
    lo, hi = av["ic"]["v2-v2_ref"]["auroc_rota"]
    assert av["ponto"]["v2-v2_ref"]["auroc_rota"] < -0.1
    assert hi == pytest.approx(0.0, abs=1e-9) and lo < -0.2
    assert rel._por_semente(av, "v2", "v2_ref", "auroc_rota")[0] == 0.0


def test_reamostra_execucoes_leva_o_limiar_junto():
    from mlinsp import relatorio_qualidade_v2 as rel

    sc = {"v2": ["a0", "a1", "a2"], "v2_ref": ["r0", "r1", "r2"], "v1": ["x"]}
    lim = {"v2": ["la0", "la1", "la2"], "v2_ref": ["lr0", "lr1", "lr2"], "v1": ["lx"]}
    rng = np.random.default_rng(0)
    for _ in range(20):
        sc_b, lim_b = rel._reamostra_execucoes(sc, lim, rng)
        assert [s[1] for s in sc_b["v2"]] == [li[2] for li in lim_b["v2"]]
        # semente k do v2 e do v2 com 500 sorteadas juntas (mesmo estagio 1)
        assert [s[1] for s in sc_b["v2"]] == [s[1] for s in sc_b["v2_ref"]]
        assert sc_b["v1"] == ["x"] and lim_b["v1"] == ["lx"]


def test_mesma_direcao_nas_sementes_nao_e_ganho():
    from mlinsp import relatorio_qualidade_v2 as rel

    av = _av_dif({"v2-v2_ref": {"auroc_rota": (0.014, -0.000, 0.028),
                                "youden_reprovar_recall": (0.057, -0.037, 0.145)},
                  "v2_ref-v1": {"auroc_rota": (0.02, 0.0, 0.04)},
                  "v2-v1": {"auroc_rota": (0.03, 0.01, 0.05)}})
    av["sementes"] = {"v2": [{"auroc_rota": 0.93, "youden_reprovar_recall": 0.8},
                             {"auroc_rota": 0.92, "youden_reprovar_recall": 0.9},
                             {"auroc_rota": 0.925, "youden_reprovar_recall": 0.7}],
                      "v2_ref": [{"auroc_rota": 0.91, "youden_reprovar_recall": 0.75}] * 3,
                      "v1": [{"auroc_rota": 0.9}]}
    txt = rel.antes_depois(av)
    assert txt.startswith("Nenhum ganho detectável")
    direcao = txt.split("não demonstrado (IC inclui zero")[1].split(" Sem diferença")[0]
    assert "AUROC da rota +0,014" in direcao and "+0,020 / +0,010 / +0,015" in direcao
    assert "recall da fila de reprovar (youden)" in txt.split(" Sem diferença detectável")[1]
    assert "mesma direção nas 3 sementes" in rel._comparacao(av, "v2", "v2_ref", "auroc_rota")


@pytest.mark.parametrize(("ic", "esperado"), [
    ((0.02, 0.05), "ainda sobe de forma detectável"),
    ((0.004, 0.05), "sobe no limite"),
    ((-0.05, -0.02), "cai de forma detectável"),
    ((-0.05, -0.004), "cai no limite"),
    ((-0.008, 0.014), "ausência de evidência, não platô"),
])
def test_leitura_do_ultimo_degrau(ic, esperado):
    from mlinsp import relatorio_qualidade_v2 as rel

    v = {"degrau": {"de": 460, "para": 613, "delta": sum(ic) / 2, "ic95": list(ic)},
         "faixa": {"de": 153, "para": 613, "delta": 0.05, "ic95": [0.03, 0.07]}}
    txt = rel._leitura_degrau(v)
    assert esperado in txt and "460 → 613" in txt
    outros = {"detectável", "no limite", "ausência"} - {w for w in ("detectável", "no limite",
                                                                     "ausência") if w in esperado}
    assert not any(w in txt for w in outros)


def test_leitura_lab2_sai_dos_numeros():
    from mlinsp import relatorio_qualidade_v2 as rel

    nada = _av_dif({"v2+lab2-v2": {"auroc_rota": (0.004, -0.008, 0.016),
                                   "auroc_legivel": (0.01, -0.01, 0.03),
                                   "precisao95_reprovar_recall": (0.031, 0.001, 0.061)}})
    txt = rel._leitura_lab2(nada)
    assert txt.startswith("A variante v2 + Lab 2 não se separa do v2 com folga")
    assert "no limite: recall precisao95" in txt and "não mostra que mais rótulo ajuda" in txt
    firme = _av_dif({"v2+lab2-v2": {"auroc_rota": (0.03, 0.02, 0.04)}})
    assert rel._leitura_lab2(firme).startswith("A variante v2 + Lab 2 se separa do v2 em: rota")
    assert rel._leitura_lab2(_av_dif({})) == ""


def test_firme_so_se_estavel_em_todas_as_seeds_de_bootstrap():
    """Caso do recall de digital: limite inferior 0,0144 / 0,0116 / 0,0125 / 0,0108 / 0,0081
    nas seeds de bootstrap -> a classificacao muda entre elas -> "no limite", nao firme."""
    from mlinsp import relatorio_qualidade_v2 as rel

    def av_com(los):
        ics = [{"v2-v2_ref": {"k": [lo, 0.14]}} for lo in los]
        return {"ponto": {"v2-v2_ref": {"k": 0.078}}, "ic": ics[0], "ic_seeds": ics}

    instavel = av_com([0.0144, 0.0116, 0.0125, 0.0108, 0.0081])
    assert rel._exclui_zero(instavel, "v2-v2_ref", "k")
    assert not rel._firme(instavel, "v2-v2_ref", "k")
    assert rel._no_limite(instavel, "v2-v2_ref", "k")
    estavel = av_com([0.0144, 0.0116, 0.0125, 0.0108, 0.0101])
    assert rel._firme(estavel, "v2-v2_ref", "k") and not rel._no_limite(estavel, "v2-v2_ref", "k")
    # exclui zero em uma seed so (e inclui nas outras): no limite
    uma = av_com([0.002, -0.001, -0.003, -0.001, -0.002])
    assert rel._no_limite(uma, "v2-v2_ref", "k")
    # nunca exclui zero: nem firme nem no limite
    nunca = av_com([-0.001] * 5)
    assert not rel._exclui_zero(nunca, "v2-v2_ref", "k") and not rel._no_limite(nunca, "v2-v2_ref", "k")
    # lados opostos entre seeds nao e firme
    misto = {"ponto": {"m": {"k": 0.0}}, "ic": {"m": {"k": [0.02, 0.05]}},
             "ic_seeds": [{"m": {"k": [0.02, 0.05]}}, {"m": {"k": [-0.05, -0.02]}}]}
    assert not rel._firme(misto, "m", "k")


def test_reamostra_pareia_pelo_numero_da_semente():
    from mlinsp import relatorio_qualidade_v2 as rel

    # v2 em ordem 2, 0, 1; ref em 0, 1, 2; lab2 so com as sementes 0 e 1 (sorteio proprio)
    sc = {"v2": ["v2_s2", "v2_s0", "v2_s1"], "v2_ref": ["r_s0", "r_s1", "r_s2"],
          "v2+lab2": ["l_s0", "l_s1"], "v1": ["x"]}
    lim = {m: [f"lim_{x}" for x in v] for m, v in sc.items()}
    sem = {"v2": [2, 0, 1], "v2_ref": [0, 1, 2], "v2+lab2": [0, 1]}
    rng = np.random.default_rng(1)
    for _ in range(30):
        sc_b, lim_b = rel._reamostra_execucoes(sc, lim, rng, sem)
        assert [x[-1] for x in sc_b["v2"]] == [x[-1] for x in sc_b["v2_ref"]]
        assert [f"lim_{x}" for x in sc_b["v2"]] == lim_b["v2"]
        assert {x[-1] for x in sc_b["v2+lab2"]} <= {"0", "1"} and len(sc_b["v2+lab2"]) == 2
        assert sc_b["v1"] == ["x"]


def test_leitura_lab2_lista_firmes_e_no_limite():
    from mlinsp import relatorio_qualidade_v2 as rel

    av = _av_dif({"v2+lab2-v2": {"auroc_rota": (0.03, 0.02, 0.04),
                                 "precisao95_reprovar_recall": (0.031, 0.001, 0.061)}})
    txt = rel._leitura_lab2(av)
    assert txt.startswith("A variante v2 + Lab 2 se separa do v2 em: rota")
    assert "no limite: recall precisao95" in txt


def test_antes_depois_avisa_quando_o_v2_segue_abaixo_do_v1():
    from mlinsp import relatorio_qualidade_v2 as rel

    av = _av_dif({"v2-v2_ref": {"cena_recall_digital": (0.078, 0.012, 0.143)},
                  "v2": {"cena_recall_digital": (0.869, 0.8, 0.93)},
                  "v1": {"cena_recall_digital": (0.931, 0.9, 0.96)},
                  "v2_ref-v1": {"auroc_rota": (0.02, -0.002, 0.05)},
                  "v2-v1": {"auroc_rota": (0.03, 0.01, 0.06)}})
    txt = rel.antes_depois(av)
    assert ("recall de digital +0,078 (+0,012 a +0,143) (o v2 segue abaixo do v1 nessa métrica "
            "(86,9% contra 93,1%))") in txt
