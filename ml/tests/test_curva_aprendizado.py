import argparse
import hashlib
import json
from dataclasses import asdict
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import torch
from sklearn.metrics import roc_auc_score

from mlinsp import curva_aprendizado as curva
from mlinsp import qualidade


def _treino_ficticio(n_leg=90, n_ileg=68, n_emp=5):
    leg = [1.0] * n_leg + [0.0] * n_ileg + [np.nan] * n_emp
    return pd.DataFrame({"legivel": leg}, index=[f"f{i:03d}" for i in range(len(leg))])


def test_subamostras_aninhadas_e_estratificadas():
    rot = _treino_ficticio()
    for sorteio in range(3):
        anterior = set()
        for n in (20, 40, 80, 120, 163):
            pos = curva.subconjunto(rot, n, sorteio)
            sub = rot.iloc[pos]
            assert len(sub) == n
            assert anterior <= set(sub.index)
            assert list(pos) == sorted(pos)  # ordem original preservada
            # cada estrato fica a menos de 1 foto da cota proporcional
            for v, total in ((1.0, 90), (0.0, 68)):
                assert abs((sub["legivel"] == v).sum() - total * n / 163) < 1
            anterior = set(sub.index)
    a, b = (set(rot.index[curva.subconjunto(rot, 40, d)]) for d in (0, 1))
    assert a != b


def test_estagio1_reaproveitado_reproduz_o_treino_inteiro(tmp_path):
    """Checkpoint do estagio 1 + estagio 2 = qualidade.treinar (CPU, miniatura)."""
    rng = np.random.default_rng(0)
    imgs = torch.from_numpy(rng.integers(0, 256, (8, 3, 64, 64), dtype=np.uint8))
    sint = qualidade.Sintetico(imgs, rng.integers(0, 2, (8, 5)).astype(np.float32),
                               [f"f{i}" for i in range(8)])
    rot = pd.DataFrame({"cena": ["digital", "eletromecanico"] * 4, "legivel": [1.0, 0.0] * 4})
    alvos, y = qualidade.alvos_humanos(rot), rot["legivel"].to_numpy(np.float32)
    cfg = qualidade.Config(lote=4, epocas_1=1, epocas_2=2, min_epocas_2=1)
    cpu = torch.device("cpu")
    m, _ = qualidade.treinar(1, cfg, sint, imgs, alvos, imgs, y, cpu, pretreinado=False)
    ref = qualidade.prever(m, imgs, cpu)["legivel"]
    for _ in range(2):  # a segunda volta le o checkpoint do disco
        ck = curva.estagio1_reaproveitado(1, cfg, sint, cpu, tmp_path, pretreinado=False)
        torch.manual_seed(123)  # baguncar o gerador global entre execucoes
        m2, g, hist = curva.restaurar(ck, cpu)
        m2, _ = qualidade.estagio2(m2, g, hist, cfg, sint, imgs, alvos, imgs, y, cpu)
        assert np.array_equal(qualidade.prever(m2, imgs, cpu)["legivel"], ref)
    assert len(list(tmp_path.glob("estagio1_s1_*.pt"))) == 1


def test_auroc_por_postos_igual_ao_sklearn():
    rng = np.random.default_rng(3)
    y = rng.integers(0, 2, 83)
    p = np.round(rng.random(83), 2)  # com empates
    assert np.isclose(curva.auroc(y, p), roc_auc_score(y, p))


def test_retomada_recusa_outro_desenho_e_pula_o_que_ja_rodou(tmp_path):
    arq = tmp_path / "execucoes.csv"
    assert curva.ler_execucoes(arq, "abc").empty
    pd.DataFrame({"chave_desenho": ["abc"] * 2, "variante": ["epocas"] * 2,
                  "criterio": ["f1"] * 2, "n": [163, 20], "sorteio": [0, 0],
                  "semente": [0, 0]}).to_csv(arq, index=False)
    df = curva.ler_execucoes(arq, "abc")
    feitas = set(map(tuple, df[curva.CHAVE_LINHA].to_numpy().tolist()))
    plano = curva.plano_execucoes("epocas", [20, 40, 163], 163, 2, (0, 1), feitas)
    assert ("epocas", "f1", 163, 0, 0) not in plano and ("epocas", "f1", 20, 0, 0) not in plano
    assert plano[0] == ("epocas", "f1", 163, 0, 1)  # o ponto completo vem antes dos sorteios
    assert len(plano) == 2 + 2 * 2 * 2 - 2  # 2 sementes no 163 + 2 tamanhos x 2 x 2, menos 2 feitas
    # outro criterio de parada nao conta como feito
    assert ("epocas", "auroc", 163, 0, 0) in curva.plano_execucoes(
        "epocas", [163], 163, 1, (0,), feitas, "auroc")
    assert all(n < 163 for _, _, n, _, _ in curva.plano_execucoes("passos", [20, 163], 163, 1,
                                                                    (0,), set()))
    with pytest.raises(SystemExit):
        curva.ler_execucoes(arq, "outra")
    pd.DataFrame({"n": [20]}).to_csv(arq, index=False)  # csv antigo, sem chave
    with pytest.raises(SystemExit):
        curva.ler_execucoes(arq, "abc")


def test_anexar_linha_segue_o_cabecalho_e_recusa_colunas_novas(tmp_path):
    arq = tmp_path / "e.csv"
    curva.anexar_linha(arq, {"a": 1, "b": 2})
    curva.anexar_linha(arq, {"b": 4, "a": 3})
    assert pd.read_csv(arq).to_dict("list") == {"a": [1, 3], "b": [2, 4]}
    with pytest.raises(SystemExit):
        curva.anexar_linha(arq, {"a": 1, "c": 2})


def test_chave_do_estagio1_muda_com_pretreinado_e_device():
    sint = qualidade.Sintetico(torch.zeros(2, 3, 4, 4, dtype=torch.uint8), np.zeros((2, 5)),
                               ["a", "b"])
    cfg = qualidade.Config()
    chaves = {curva._chave_estagio1(cfg, sint, 0, pt, dev)
              for pt in (True, False) for dev in ("cpu", "mps")}
    assert len(chaves) == 4
    with pytest.raises(ValueError):
        curva._checar_device(torch.device("cuda"))


def test_perfil_recupera_a_curva_e_prever_bate():
    n = np.array([20, 40, 80, 120, 163], float)
    v = 0.95 - 1.1 * n ** -0.5
    aj = curva.perfil(n, v, np.full(5, 0.01))
    assert abs(aj["a"] - 0.95) < 0.01 and abs(aj["c"] - 0.5) < 0.02
    assert np.allclose(curva.prever(aj, n), v, atol=2e-3)
    linhas = np.array([[aj["c"], aj["a"], aj["b"]]])
    assert np.allclose(curva.prever(linhas, n)[0], curva.prever(aj, n))
    assert (aj["perfil"][:, 1] <= 1).all()  # restricao a <= 1


def test_ab_dado_c_respeita_a_menor_ou_igual_a_1():
    x = np.array([0.5, 0.2, 0.1])
    a, b, _ = curva._ab_dado_c(x, np.array([0.9, 1.0, 1.05]), np.ones(3))
    assert a == 1.0 and b >= 0


def test_variantes_de_forma_e_ganhos():
    n = np.array([20, 40, 80, 120, 163], float)
    v = 0.95 - 1.1 * n ** -0.5
    fo = curva.variantes_forma(n, v, np.full(5, 0.01), 163)
    assert set(fo) == {"potencia", "potencia_sem_20", "perfil_c_95", "log_truncado_em_1"}
    pot = fo["potencia"]
    assert np.isclose(pot["ganho_1000_2000"], pot["nivel"]["2000"] - pot["nivel"]["1000"])
    assert pot["ganho_163_500"] > pot["ganho_1000_2000"] > 0
    assert max(fo["log_truncado_em_1"]["nivel"].values()) <= 1.0
    lo, hi = fo["perfil_c_95"]["ganho_1000_2000"]
    assert lo <= pot["ganho_1000_2000"] <= hi


def test_bootstrap_e_ep_pareado_em_dados_sinteticos():
    rng = np.random.default_rng(0)
    y_te = np.r_[np.ones(40), np.zeros(40), [np.nan]].astype(np.float32)  # 1 = legivel
    ilegivel = 1 - np.nan_to_num(y_te)
    p, n_por = {}, {}
    for n, sep in ((20, 0.6), (40, 0.9), (80, 1.2), (163, 1.5)):
        for s in range(3):
            k = ("epocas", n, 0, s)
            p[k] = ilegivel * sep + rng.normal(0, 1, len(y_te))
            n_por[k] = n
    ep = np.full(4, 0.02)
    b = curva.bootstrap(p, n_por, ep, y_te, 163, np.random.default_rng(1), n_boot=60,
                        grade=np.array([50.0, 500.0]))
    assert b["n_validos"] == 60
    lo, hi = b["nivel"]["500"]
    assert 0.5 < lo <= hi <= 1.0
    assert len(b["faixa_grade"][0]) == 2
    epp = curva.ep_pareado_degraus(p, n_por, y_te, np.random.default_rng(2), n_boot=60)
    assert set(epp) == {"20-40", "40-80", "80-163"} and all(0 < v < 0.1 for v in epp.values())


def test_passos_fixos_mantem_o_m7_quando_none_e_igualam_os_passos():
    """passos_por_epoca=None e o estagio 2 do M7; com passos, cada epoca tem lotes cheios."""
    rng = np.random.default_rng(0)
    imgs = torch.from_numpy(rng.integers(0, 256, (6, 3, 32, 32), dtype=np.uint8))
    sint = qualidade.Sintetico(imgs, rng.integers(0, 2, (6, 5)).astype(np.float32),
                               [f"f{i}" for i in range(6)])
    rot = pd.DataFrame({"cena": ["digital", "eletromecanico"] * 3, "legivel": [1.0, 0.0] * 3})
    alvos, y = qualidade.alvos_humanos(rot), rot["legivel"].to_numpy(np.float32)
    cfg = qualidade.Config(lote=4, epocas_1=1, epocas_2=2, min_epocas_2=1)
    cpu = torch.device("cpu")
    m, _ = qualidade.treinar(1, cfg, sint, imgs, alvos, imgs, y, cpu, pretreinado=False)
    ref = qualidade.prever(m, imgs, cpu)["legivel"]
    m2, g, hist = qualidade.estagio1(1, cfg, sint, cpu, pretreinado=False)
    m2, _ = qualidade.estagio2(m2, g, hist, cfg, sint, imgs, alvos, imgs, y, cpu,
                               passos_por_epoca=None)
    assert np.array_equal(qualidade.prever(m2, imgs, cpu)["legivel"], ref)
    m3, g, hist = qualidade.estagio1(1, cfg, sint, cpu, pretreinado=False)
    m3, _ = qualidade.estagio2(m3, g, hist, cfg, sint, imgs, alvos, imgs, y, cpu,
                               passos_por_epoca=3)
    assert not np.array_equal(qualidade.prever(m3, imgs, cpu)["legivel"], ref)
    assert curva.passos_m7(163, 32) == 6


def test_decomposicao_de_variancia_e_teto_cortado_em_zero():
    df = pd.DataFrame({"n": [20] * 6, "sorteio": [0, 0, 0, 1, 1, 1], "semente": [0, 1, 2] * 2,
                       "teste_auroc": [0.70, 0.72, 0.74, 0.71, 0.73, 0.72]})
    d = curva.decompor_variancia(df).loc[20]
    assert d.componente_sorteio == 0.0 and d.desvio_semente > 0


def test_criterios_de_parada_novos_pontuam_e_o_padrao_e_o_m7():
    y = np.array([1, 0, 1, 0, np.nan], np.float32)
    z = np.array([2.0, -1.0, 0.5, 0.2, 9.0], np.float32)
    assert qualidade.pontuar_validacao(z, y, "auroc") == 1.0
    assert qualidade.pontuar_validacao(z, y, "perda") < 0
    with pytest.raises(ValueError):
        qualidade.pontuar_validacao(z, y, "outro")


def test_estagio2_com_criterio_novo_grava_a_epoca_do_criterio():
    rng = np.random.default_rng(0)
    imgs = torch.from_numpy(rng.integers(0, 256, (6, 3, 32, 32), dtype=np.uint8))
    sint = qualidade.Sintetico(imgs, rng.integers(0, 2, (6, 5)).astype(np.float32),
                               [f"f{i}" for i in range(6)])
    rot = pd.DataFrame({"cena": ["digital", "eletromecanico"] * 3, "legivel": [1.0, 0.0] * 3})
    alvos, y = qualidade.alvos_humanos(rot), rot["legivel"].to_numpy(np.float32)
    cfg = qualidade.Config(lote=4, epocas_1=1, epocas_2=3, min_epocas_2=3)
    cpu = torch.device("cpu")
    m, g, hist = qualidade.estagio1(1, cfg, sint, cpu, pretreinado=False)
    _, h = qualidade.estagio2(m, g, hist, cfg, sint, imgs, alvos, imgs, y, cpu, criterio="perda")
    assert h["melhor_epoca_2"] == int(np.argmax(h["estagio2_val_criterio"])) + 1
    assert h["melhor_val_criterio"] == max(h["estagio2_val_criterio"])
    m, g, hist = qualidade.estagio1(1, cfg, sint, cpu, pretreinado=False)
    _, h0 = qualidade.estagio2(m, g, hist, cfg, sint, imgs, alvos, imgs, y, cpu)
    assert "estagio2_val_criterio" not in h0  # o historico do M7 nao muda


REPO = Path(__file__).resolve().parents[2]


def _rodada_ficticia(tmp_path, completa: bool):
    """Pasta de rodada minima: so epocas/f1 e sementes 0-2 (completa=False) ou com passos,
    sementes extras e criterios novos (completa=True)."""
    rng = np.random.default_rng(0)
    saida, art = tmp_path / "rep", tmp_path / "art"
    (art / "curva").mkdir(parents=True)
    saida.mkdir()
    fotos = [f"t{i:02d}.jpg" for i in range(30)]
    y_te = np.r_[np.ones(15), np.zeros(15)].astype(np.float32)  # 1 = legivel
    chave = "fict"
    np.save(art / "curva" / f"y_teste_{chave}.npy", y_te)
    pd.DataFrame({"legivel": y_te}, index=pd.Index(fotos, name="arquivo")).to_csv(
        art / "curva" / f"teste_{chave}.csv")
    linhas = []

    def execucao(variante, criterio, n, d, s, sep):
        z = (2 * y_te - 1) * sep + rng.normal(0, 1, len(y_te))
        np.savez(art / "curva" / curva.nome_logits(chave, variante, criterio, n, d, s),
                 validacao_legivel=z, teste_legivel=z)
        au = float(roc_auc_score(1 - y_te, -z))
        linhas.append({"chave_desenho": chave, "variante": variante, "criterio": criterio,
                       "n": n, "sorteio": d, "semente": s, "melhor_epoca_2": int(rng.integers(3, 25)),
                       "epocas_2": 30, "limiar_val": 0.5, "teste_auroc": au, "teste_pr_auc": au,
                       "teste_macro_f1": au - 0.1, "teste_macro_f1_05": au - 0.1,
                       "val_auroc": au, "segundos_estagio2": 1.0,
                       "dif_logits_m7": 0.0 if (n == 163 and criterio == "f1") else np.nan})

    sep = {20: 0.4, 40: 0.7, 80: 0.9, 120: 1.0, 163: 1.05}
    sementes = (0, 1, 2)
    for n in (20, 40, 80, 120):
        for d in (0, 1):
            for s in sementes:
                execucao("epocas", "f1", n, d, s, sep[n])
                if completa:
                    execucao("passos", "f1", n, d, s, sep[n] + 0.05)
    for s in sementes + ((3, 4) if completa else ()):
        execucao("epocas", "f1", 163, 0, s, sep[163])
        if completa and s > 2:
            execucao("epocas", "f1", 120, 0, s, sep[120])
    if completa:
        for c in ("auroc", "perda"):
            for s in (0, 1, 2, 3, 4):
                execucao("epocas", c, 120, 0, s, sep[120])
                execucao("epocas", c, 163, 0, s, sep[163] + 0.1)
    pd.DataFrame(linhas).to_csv(saida / "execucoes.csv", index=False)
    rot = tmp_path / "rotulos.csv"
    votos = [(f, r, v) for i, f in enumerate(fotos) if 10 <= i < 20 for r, v in
             enumerate(["0" if y_te[i] == 0 else "1"] * (3 if i % 2 else 2))]
    pd.DataFrame([{"nome_arquivo": f, "rotulador": f"r{r}", "legivel": v, "pulada": "0"}
                  for f, r, v in votos]).to_csv(rot, index=False)
    cfg = {k: v for k, v in asdict(qualidade.Config()).items() if k != "sementes"}
    qualidade.salvar_json(saida / "desenho.json", {
        "chave": chave, "versao": 1, "config": cfg, "rotulos": qualidade.sha256(rot),
        "n_total": 163, "lotes": {"treino": ["200526", "210526"], "validacao": ["220526"],
                                  "teste": ["030726"]},
        "n_rotuladas": {"treino": 163, "validacao": 82, "teste": 30}})
    qualidade.salvar_json(saida / "heuristica.json", {"n_teste": 30, "teste_auroc": 0.67,
                                                      "teste_pr_auc": 0.62,
                                                      "teste_macro_f1": 0.65})
    return argparse.Namespace(saida=saida, artefatos=art, repo=REPO, rotulos=rot,
                              n_bootstrap=20)


# Rodadas parciais que o gerador precisa aguentar (casos do gate; o filtro age sobre a completa).
CASOS_PARCIAIS = {
    "so_163": lambda d: d[(d.n == 163) & (d.criterio == "f1")],
    "163_120": lambda d: d[d.n.isin([120, 163]) & (d.criterio == "f1") & (d.variante == "epocas")],
    "tres_tamanhos": lambda d: d[d.n.isin([40, 120, 163]) & (d.criterio == "f1")
                                 & (d.variante == "epocas")],
    "parada_sem_curva": lambda d: d[(d.variante == "epocas") & d.n.isin([120, 163])
                                    & (d.sorteio == 0)],
    "parada_so_perda": lambda d: d[d.criterio != "auroc"],
    "passos_sem_par": lambda d: d[(d.criterio == "f1")
                                  & ~((d.variante == "epocas") & (d.n == 20))],
    "passos_sem_20": lambda d: d[(d.criterio == "f1") & ~((d.variante == "passos") & (d.n == 20))],
    "sem_f1_no_120": lambda d: d[~((d.criterio == "f1") & (d.n == 120) & (d.variante == "epocas"))],
    "um_sorteio": lambda d: d[d.sorteio == 0],
    "um_sorteio_f1": lambda d: d[(d.sorteio == 0) & (d.criterio == "f1") & (d.variante == "epocas")],
    "sem_163": lambda d: d[d.n < 163],
}


@pytest.mark.parametrize("caso", sorted(CASOS_PARCIAIS))
def test_relatorio_aguenta_rodadas_parciais(tmp_path, caso):
    args = _rodada_ficticia(tmp_path, True)
    arq = args.saida / "execucoes.csv"
    CASOS_PARCIAIS[caso](pd.read_csv(arq)).to_csv(arq, index=False)
    curva.relatorio(args)
    assert (args.saida / "relatorio.md").read_text().startswith("# Curva de aprendizado")


@pytest.mark.parametrize("completa", [False, True])
def test_relatorio_de_ponta_a_ponta(tmp_path, completa):
    args = _rodada_ficticia(tmp_path, completa)
    curva.relatorio(args)
    texto = (args.saida / "relatorio.md").read_text()
    assert texto.startswith("# Curva de aprendizado")
    assert (args.saida / "curva_aprendizado.png").exists()
    resumo = json.loads((args.saida / "resumo.json").read_text())
    assert resumo["formas_funcionais"]["potencia"]["ganho_1000_2000"] >= 0
    assert ("## 5. Critério de parada" in texto) == completa
    assert ("passos fixos" in texto) == completa
    assert ("Desenho desequilibrado" in texto) == completa
    assert resumo["teto_humano"]["fotos"] == 10


def test_relatorio_recusa_pasta_sem_csv_e_rotulos_alterados(tmp_path):
    vazia = argparse.Namespace(saida=tmp_path, artefatos=tmp_path, repo=REPO,
                               rotulos=tmp_path / "x.csv")
    with pytest.raises(SystemExit, match="rode o treino"):
        curva.relatorio(vazia)
    args = _rodada_ficticia(tmp_path, False)
    args.rotulos.write_text(args.rotulos.read_text() + "\n")
    with pytest.raises(SystemExit, match="difere"):
        curva.relatorio(args)


# Golden do M7, gerado com o `treinar` do commit anterior a curva (git show
# HEAD:ml/src/mlinsp/qualidade.py, 4148106), em CPU com 1 thread. A miniatura roda todas as
# epocas do estagio 2 (minimo = teto), e o teste fixa o hash da SERIE de perdas e de F1 de
# validacao, alem dos logits: qualquer mudanca na sequencia do estagio 2 (RNG, ordem, perda)
# em qualquer epoca muda pelo menos um deles, mesmo quando a melhor epoca e a primeira.
GOLDEN_M7 = {
    "estagio1_perda": "6fe0aa0d173054660e08d93c7f6fa631d6a011ec836ea14df2ae49c02349fbc5",
    "estagio2_perda": "5b5ff3e68b0b6cbc34f88f932f9b2d01e3c47bd2710ac21d082b30a05bf2b36b",
    "estagio2_val_f1": "1d4287425581a4532da1941d8779aba76e36a5a0fff19b0407cfcefad949a968",
    "logits": "3d90fe145bee0ebfe2193fcf8e55b3226e1408fbc2198b8d6c8bb9d2dbe43401",
}
CHAVES_HIST_M7 = {"estagio1_perda", "estagio2_perda", "estagio2_val_f1", "melhor_epoca_2",
                  "melhor_val_f1"}


def _miniatura_golden():
    rng = np.random.default_rng(0)
    leg = np.array([1.0, 0.0] * 4)
    base = rng.integers(0, 60, (8, 3, 64, 64))
    imgs = torch.from_numpy((base + leg[:, None, None, None] * 180).astype(np.uint8))
    sint = qualidade.Sintetico(imgs, rng.integers(0, 2, (8, 5)).astype(np.float32),
                               [f"f{i}" for i in range(8)])
    rot = pd.DataFrame({"cena": ["digital", "eletromecanico"] * 4, "legivel": [1.0, 0.0] * 4})
    cfg = qualidade.Config(lote=4, epocas_1=1, epocas_2=6, min_epocas_2=6, lr_2_cabecas=1e-2,
                           p_flip=0.0, jitter=0.0)
    return imgs, sint, qualidade.alvos_humanos(rot), rot["legivel"].to_numpy(np.float32), cfg


def _hashes(hist: dict, z: dict) -> dict:
    out = {k: hashlib.sha256(np.asarray(hist[k], np.float64).tobytes()).hexdigest()
           for k in ("estagio1_perda", "estagio2_perda", "estagio2_val_f1")}
    out["logits"] = hashlib.sha256(b"".join(np.ascontiguousarray(z[k], np.float32).tobytes()
                                            for k in sorted(z))).hexdigest()
    return out


def test_golden_m7_treinar_e_curva_batem_com_o_commit_anterior(tmp_path):
    antes = torch.get_num_threads()
    torch.set_num_threads(1)
    try:
        _golden(tmp_path)
    finally:
        torch.set_num_threads(antes)


def _golden(tmp_path):
    imgs, sint, alvos, y, cfg = _miniatura_golden()
    cpu = torch.device("cpu")
    m, hist = qualidade.treinar(1, cfg, sint, imgs, alvos, imgs, y, cpu, pretreinado=False)
    assert set(hist) == CHAVES_HIST_M7
    assert len(hist["estagio2_perda"]) == cfg.epocas_2
    assert _hashes(hist, qualidade.prever(m, imgs, cpu)) == GOLDEN_M7
    # caminho da curva: checkpoint do estagio 1 em disco -> restaurar -> estagio2
    ck = curva.estagio1_reaproveitado(1, cfg, sint, cpu, tmp_path, pretreinado=False)
    ck = curva.estagio1_reaproveitado(1, cfg, sint, cpu, tmp_path, pretreinado=False)  # do disco
    m2, g, h = curva.restaurar(ck, cpu)
    m2, h2 = qualidade.estagio2(m2, g, h, cfg, sint, imgs, alvos, imgs, y, cpu)
    assert set(h2) == CHAVES_HIST_M7
    assert _hashes(h2, qualidade.prever(m2, imgs, cpu)) == GOLDEN_M7



def test_relatorio_sem_o_treino_completo_nao_o_chama_de_completo(tmp_path):
    args = _rodada_ficticia(tmp_path, True)
    arq = args.saida / "execucoes.csv"
    CASOS_PARCIAIS["sem_163"](pd.read_csv(arq)).to_csv(arq, index=False)
    curva.relatorio(args)
    texto = (args.saida / "relatorio.md").read_text()
    assert "O treino completo (163) não foi medido" in texto
    conclusao = next(linha for linha in texto.splitlines() if linha.startswith("> **Conclusão"))
    assert "n/d" not in conclusao  # criterio sem degrau medido fica fora da frase
    assert "20/05 e 21/05" in texto  # lotes do desenho.json, nao o fallback


def test_sentinela_aceita_criterio_com_nota_abaixo_de_menos_1(monkeypatch):
    """Com BCE > 1 em todas as epocas (nota < -1), a melhor epoca tem de ser a de maior nota;
    com a sentinela -1 do M7 nenhuma epoca venceria e o checkpoint seria o inicial."""
    notas = iter([-5.0, -3.0, -4.0])
    monkeypatch.setattr(qualidade, "pontuar_validacao", lambda *a, **k: next(notas))
    rng = np.random.default_rng(0)
    imgs = torch.from_numpy(rng.integers(0, 256, (6, 3, 32, 32), dtype=np.uint8))
    sint = qualidade.Sintetico(imgs, rng.integers(0, 2, (6, 5)).astype(np.float32),
                               [f"f{i}" for i in range(6)])
    rot = pd.DataFrame({"cena": ["digital", "eletromecanico"] * 3, "legivel": [1.0, 0.0] * 3})
    alvos, y = qualidade.alvos_humanos(rot), rot["legivel"].to_numpy(np.float32)
    cfg = qualidade.Config(lote=4, epocas_1=1, epocas_2=3, min_epocas_2=3)
    cpu = torch.device("cpu")
    m, g, hist = qualidade.estagio1(1, cfg, sint, cpu, pretreinado=False)
    _, h = qualidade.estagio2(m, g, hist, cfg, sint, imgs, alvos, imgs, y, cpu, criterio="perda")
    assert h["estagio2_val_criterio"] == [-5.0, -3.0, -4.0]
    assert h["melhor_epoca_2"] == 2 and h["melhor_val_criterio"] == -3.0
