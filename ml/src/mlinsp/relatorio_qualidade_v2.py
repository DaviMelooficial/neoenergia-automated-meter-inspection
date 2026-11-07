"""Relatorio do qualidade@v2: metricas de produto no teste, comparacoes e curva de aprendizado.

    uv run python -m mlinsp.relatorio_qualidade_v2 --base "../Base cliente" \
        --exportacao artifacts/heuristicas_exportacao.csv

Le o que o `treino_qualidade_v2` gravou (execucoes.csv, desenho.json e os logits em
artifacts/qualidade_v2/) e escreve em reports/qualidade_v2/: relatorio.md, resumo.json,
metricas_teste.csv, curva.csv, curva_aprendizado.png e precisao_cobertura.png.

Regras:
- Tudo o que e escolhido (limiar de cada fila, semente para a matriz) sai da VALIDACAO (22/05);
  o teste (03/07) so recebe. Limiar por modelo e por semente, com a mesma regra para todos.
- Metricas ponderadas pelo peso amostral (N/n da celula lote x categoria): estimam o pool, nao
  a amostra, que reforcou sem_display e eletromecanico. As versoes sem peso ficam no json.
- IC 95% por bootstrap de fotos do teste, estratificado pela celula do peso (2000 reamostras);
  as tres sementes da v2 entram juntas (media das sementes em cada reamostra), e as diferencas
  entre modelos sao pareadas (mesmas fotos).
- Nenhum valor de leitura e lido (os rotulos por foto vem sem a coluna).
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from mlinsp import curva_aprendizado as curva
from mlinsp import qualidade
from mlinsp import qualidade_v2 as q2
from mlinsp.relatorio_heuristicas import ler_exportacao
from mlinsp.treino_qualidade_v2 import CONSOLIDADOS, nome_execucao

N_BOOT = 2000
SEMENTE_BOOT = 20261107
ALVO_PRECISAO = 0.95
COBERTURAS = np.round(np.arange(0.05, 1.0001, 0.05), 2)
MODELOS = ("v2", "v2+lab2", "v1", "v1_politica", "heuristica")
NOME = {"v2": "qualidade@v2", "v2+lab2": "v2 + Lab 2", "v1": "qualidade@v1 (rota composta)",
        "v1_politica": "qualidade@v1 (score de política)", "heuristica": "heurística@v1"}
# Pares (a, b) com diferenca pareada a - b. A comparacao principal com o v1 usa a rota composta
# (a mesma formula da v2 sobre as saidas do v1); o score de politica (p_ilegivel) e secundario.
DIFERENCAS = (("v2", "v1"), ("v2", "v1_politica"), ("v2", "heuristica"), ("v2+lab2", "v2"),
              ("v2+lab2", "v1"), ("v2+lab2", "v1_politica"))
OPERACOES = ("precisao95", "youden")


# ---------------------------------------------------------------- dados


def carregar(args) -> dict:
    desenho = json.loads((args.saida / "desenho.json").read_text())
    chave = desenho["chave"]
    dir_art = args.artefatos / "qualidade_v2"
    ex = curva.ler_execucoes(args.saida / "execucoes.csv", chave)
    rot = {s: pd.read_csv(dir_art / f"rotulos_{s}_{chave}.csv", dtype={"lote": str,
                                                                       "motivo": str},
                          keep_default_na=False, na_values=[""]).set_index("arquivo")
           for s in ("validacao", "teste")}
    for r in rot.values():
        r["motivo"] = r["motivo"].fillna("")
        r["legivel"] = r["legivel"].astype(float)
    p_ruim = ler_exportacao(args.exportacao)["p_ruim"]
    faltam = {s: int(r.index.difference(p_ruim.index).size) for s, r in rot.items()}
    if any(faltam.values()):
        raise SystemExit(f"fotos sem score da heuristica: {faltam}")
    contrato = json.loads((args.artefatos / "qualidade@v1.json").read_text())
    with np.load(dir_art / f"logits_v1_{chave}.npz") as z:
        lv1 = dict(z)
    sc = {s: {} for s in rot}
    for s in rot:
        v1 = q2.scores_v1({k: lv1[f"{s}_{k}"] for k in ("cena", "legivel", "defeitos")},
                          contrato["temperatura_legivel"], contrato["temperatura_cena"])
        # principal: rota composta (mesma formula da v2); secundaria: o score da politica do v1
        sc[s]["v1"] = [{**v1, "p_reprovar": v1["p_reprovar_composto"]}]
        sc[s]["v1_politica"] = [{"p_reprovar": v1["p_reprovar"], "p_legivel": v1["p_legivel"]}]
        sc[s]["heuristica"] = [{"p_reprovar": p_ruim.loc[rot[s].index].to_numpy(float),
                                "p_legivel": 1 - p_ruim.loc[rot[s].index].to_numpy(float)}]
    n_total = int(ex.loc[(ex["variante"] == "v2") & (ex["sorteio"] == 0), "n"].max())
    runs = {}
    for r in ex.itertuples(index=False):
        nome = nome_execucao(r.variante, r.n, r.sorteio, r.semente, r.repeticao)
        with np.load(dir_art / f"logits_{chave}_{nome}.npz") as z:
            runs[nome] = {s: {k: z[f"{s}_{k}"] for k in ("cena", "legivel", "motivo",
                                                           "defeitos")} for s in rot}
    principal = ex[(ex["variante"] == "v2") & (ex["n"] == n_total) & ~ex["repeticao"]]
    lab2 = ex[(ex["variante"] == "v2+lab2") & ~ex["repeticao"]]
    for s in rot:
        for mod, linhas in (("v2", principal), ("v2+lab2", lab2)):
            sc[s][mod] = [q2.scores_v2(runs[nome_execucao(x.variante, x.n, x.sorteio, x.semente,
                                                          False)][s])
                          for x in linhas.sort_values("semente").itertuples(index=False)]
    # paridade do v1 recalculado com o p_ilegivel da base gravado pelo M7
    base_v1 = pd.read_csv(args.artefatos / "m7" / contrato["rodada"] / "p_ilegivel_base.csv"
                          ).set_index("arquivo")["p_ilegivel"]
    paridade = float(np.abs(base_v1.loc[rot["teste"].index].to_numpy()
                            - sc["teste"]["v1_politica"][0]["p_reprovar"]).max())
    rep = ex[ex["repeticao"]]
    reprod = None
    if len(rep):
        x = rep.iloc[0]
        a = runs[nome_execucao(x.variante, x.n, x.sorteio, x.semente, True)]
        b = runs[nome_execucao(x.variante, x.n, x.sorteio, x.semente, False)]
        reprod = {"semente": int(x.semente), "max_dif_logits": max(
            float(np.abs(a[s][k] - b[s][k]).max()) for s in a for k in a[s])}
    return {"desenho": desenho, "ex": ex, "rot": rot, "sc": sc, "runs": runs,
            "n_total": n_total, "contrato": contrato, "paridade_v1": paridade,
            "reprodutibilidade": reprod, "principal": principal}


def _vetores(r: pd.DataFrame) -> dict:
    a = q2.alvos_v2(r)
    return {"y": q2.y_reprovar(r), "w": r["peso"].to_numpy(float), "cena": a["cena"],
            "leg": a["legivel"], "motivo": a["motivo"], "estrato": r["categoria"].to_numpy()}


# ---------------------------------------------------------------- metricas


def limiares(sc_va: dict, va: dict) -> dict:
    """{modelo: [{operacao: limiar} por semente]} escolhidos na validacao."""
    out = {}
    for mod, lista in sc_va.items():
        out[mod] = [{"precisao95": q2.limiar_precisao(s["p_reprovar"], va["y"], va["w"],
                                                      ALVO_PRECISAO),
                     "youden": q2.limiar_youden(s["p_reprovar"], va["y"], va["w"])}
                    for s in lista]
    return out


def metricas(sc_te: dict, te: dict, lim: dict, idx: np.ndarray, ponderado: bool = True) -> dict:
    """Metricas planas {modelo: {metrica: valor medio nas sementes}} nas fotos `idx`."""
    y, cena, leg, mot = te["y"][idx], te["cena"][idx], te["leg"][idx], te["motivo"][idx]
    w = te["w"][idx] if ponderado else np.ones(len(idx))
    disp, okm = ~np.isnan(leg), mot >= 0
    out = {}
    for mod, lista in sc_te.items():
        por = []
        for s, li in zip(lista, lim[mod]):
            p = s["p_reprovar"][idx]
            m = {"auroc_rota": q2.auroc_ponderado(y, p, w),
                 "auroc_legivel": q2.auroc_ponderado(leg[disp], s["p_legivel"][idx][disp],
                                                     w[disp])}
            for op in OPERACOES:
                if li[op] is None:
                    continue
                for k, v in q2.filas(y, p >= li[op], w).items():
                    m[f"{op}_{k}"] = v
            if "p_cena" in s:
                pc = s["p_cena"][idx]
                pred = pc.argmax(1)
                m["cena_acuracia"] = float((w * (pred == cena)).sum() / w.sum())
                for i, c in enumerate(q2.CENAS_V2):
                    sel = cena == i
                    m[f"cena_recall_{c}"] = float((w[sel] * (pred[sel] == i)).sum() / w[sel].sum())
                    selp = pred == i
                    m[f"cena_precisao_{c}"] = (float((w[selp] * (cena[selp] == i)).sum()
                                                     / w[selp].sum()) if selp.any() else np.nan)
            if "p_motivo" in s and okm.any():
                pm = s["p_motivo"][idx][okm]
                m["motivo_top1"] = q2.acuracia_topk(pm, mot[okm], w[okm], 1)
                m["motivo_top2"] = q2.acuracia_topk(pm, mot[okm], w[okm], 2)
            por.append(m)
        out[mod] = {k: _media_finita([m.get(k, np.nan) for m in por])
                    for k in dict.fromkeys(k for m in por for k in m)}
    for a, b in DIFERENCAS:
        if a in out and b in out:
            out[f"{a}-{b}"] = {k: out[a][k] - out[b][k] for k in out[a] if k in out[b]}
    return out


def _media_finita(xs) -> float:
    xs = [x for x in xs if not np.isnan(x)]
    return float(np.mean(xs)) if xs else float("nan")


def avaliar(d: dict) -> dict:
    va, te = _vetores(d["rot"]["validacao"]), _vetores(d["rot"]["teste"])
    lim = limiares(d["sc"]["validacao"], va)
    tudo = np.arange(len(te["y"]))
    ponto = metricas(d["sc"]["teste"], te, lim, tudo)
    sem_peso = metricas(d["sc"]["teste"], te, lim, tudo, ponderado=False)
    boot = [metricas(d["sc"]["teste"], te, lim, i)
            for i in q2.reamostras_estratificadas(te["estrato"], N_BOOT, SEMENTE_BOOT)]
    ic = {mod: {k: q2.ic95([b[mod].get(k, np.nan) for b in boot]) for k in ponto[mod]}
          for mod in ponto}
    # dispersao entre sementes (so v2): metrica por semente no teste inteiro
    sementes = {mod: [metricas({mod: [s]}, te, {mod: [li]}, tudo)[mod]
                      for s, li in zip(d["sc"]["teste"][mod], lim[mod])]
                for mod in ("v2", "v2+lab2")}
    # validacao (para a escolha da semente da matriz e para o relatorio)
    val = metricas(d["sc"]["validacao"], va, lim, np.arange(len(va["y"])))
    melhor = int(d["principal"].sort_values(["val_perda", "semente"]).iloc[0]["semente"])
    seeds = sorted(d["principal"]["semente"])
    s_best = d["sc"]["teste"]["v2"][seeds.index(melhor)]
    l_best = lim["v2"][seeds.index(melhor)]
    pred_rota = s_best["p_reprovar"] >= l_best["precisao95"]
    matriz_rota = pd.crosstab(pd.Series(te["y"], name="rotulo"), pd.Series(pred_rota.astype(int),
                              name="fila")).reindex(index=[1, 0], columns=[1, 0], fill_value=0)
    matriz_cena = pd.crosstab(pd.Series(te["cena"], name="rotulo"),
                              pd.Series(s_best["p_cena"].argmax(1), name="previsto")
                              ).reindex(index=range(3), columns=range(3), fill_value=0)
    v1_cena = pd.crosstab(pd.Series(te["cena"], name="rotulo"),
                          pd.Series(d["sc"]["teste"]["v1"][0]["p_cena"].argmax(1),
                                    name="previsto")).reindex(index=range(3), columns=range(3),
                                                             fill_value=0)
    # referencia de motivo: classe mais frequente no treino (top-1) com o mesmo peso
    okm = te["motivo"] >= 0
    curvas = {mod: np.mean([q2.precisao_por_cobertura(s["p_reprovar"], te["y"], te["w"],
                                                      COBERTURAS) for s in lista], 0)
              for mod, lista in d["sc"]["teste"].items()}
    return {"limiares": lim, "ponto": ponto, "ic": ic, "sem_peso": sem_peso,
            "sementes": sementes, "validacao": val, "semente_matriz": melhor,
            "matriz_rota": matriz_rota, "matriz_cena": matriz_cena, "matriz_cena_v1": v1_cena,
            "prevalencia_reprovar": float((te["w"] * te["y"]).sum() / te["w"].sum()),
            "curvas": curvas, "n_motivo_teste": int(okm.sum()),
            "n_boot": len(boot)}


# ---------------------------------------------------------------- curva


def curva_aprendizado(d: dict, n_novo: int) -> dict:
    """Metrica por execucao da curva (variante v2, todos os tamanhos), ajuste a - b n^-c nas
    medias e projecao para n_novo, com IC por bootstrap (fotos do teste + execucoes)."""
    te = _vetores(d["rot"]["teste"])
    ex = d["ex"][(d["ex"]["variante"] == "v2") & ~d["ex"]["repeticao"]].copy()
    sc = {}
    for x in ex.itertuples(index=False):
        nome = nome_execucao(x.variante, x.n, x.sorteio, x.semente, False)
        sc[nome] = q2.scores_v2(d["runs"][nome]["teste"])
    ex["nome"] = [nome_execucao(x.variante, x.n, x.sorteio, x.semente, False)
                  for x in ex.itertuples(index=False)]
    disp = ~np.isnan(te["leg"])

    def met(nome, i):
        s = sc[nome]
        di = disp[i]
        return (q2.auroc_ponderado(te["y"][i], s["p_reprovar"][i], te["w"][i]),
                q2.auroc_ponderado(te["leg"][i][di], s["p_legivel"][i][di], te["w"][i][di]))

    tudo = np.arange(len(te["y"]))
    vals = np.array([met(n, tudo) for n in ex["nome"]])
    ex["auroc_rota"], ex["auroc_legivel"] = vals[:, 0], vals[:, 1]
    ns = sorted(ex["n"].unique())
    por_n = {n: list(ex.loc[ex["n"] == n, "nome"]) for n in ns}
    tab = ex.groupby("n").agg(execucoes=("nome", "size"),
                              auroc_rota_media=("auroc_rota", "mean"),
                              auroc_rota_desvio=("auroc_rota", "std"),
                              auroc_legivel_media=("auroc_legivel", "mean"),
                              auroc_legivel_desvio=("auroc_legivel", "std"))
    pts = np.array([d["n_total"], n_novo], float)
    nsf = np.array(ns, float)
    rng = np.random.default_rng(SEMENTE_BOOT)
    mets = ("auroc_rota", "auroc_legivel")
    ep = {m: np.maximum((tab[f"{m}_desvio"].fillna(0) / np.sqrt(tab["execucoes"])).to_numpy(),
                        3e-3) for m in mets}
    boot = {m: {"pot": [], "log": [], "degrau": []} for m in mets}
    for i in q2.reamostras_estratificadas(te["estrato"], N_BOOT, SEMENTE_BOOT + 1):
        if te["y"][i].min() == te["y"][i].max():
            continue
        escolha = {n: [por_n[n][k] for k in rng.integers(0, len(por_n[n]), len(por_n[n]))]
                   for n in ns}
        cache = {nome: met(nome, i) for nome in {x for v in escolha.values() for x in v}}
        for j, m in enumerate(mets):
            medias = np.array([np.mean([cache[x][j] for x in escolha[n]]) for n in ns])
            fb = curva.prever(curva.perfil(nsf, medias, ep[m]), pts)
            boot[m]["pot"].append(fb[1] - fb[0])
            boot[m]["log"].append(curva.ajuste_log(nsf, medias, ep[m])[1] * np.log(pts[1] / pts[0]))
            boot[m]["degrau"].append(medias[-1] - medias[-2])
    res = {}
    for m in mets:
        media = tab[f"{m}_media"].to_numpy()
        aj = curva.perfil(nsf, media, ep[m])
        f = curva.prever(aj, pts)
        lg = curva.ajuste_log(nsf, media, ep[m])
        f_log = np.minimum(lg[0] + lg[1] * np.log(pts), 1.0)
        res[m] = {
            "potencia": {"a": aj["a"], "b": aj["b"], "c": aj["c"],
                         "nivel_atual": float(f[0]), "nivel_novo": float(f[1]),
                         "ganho": float(f[1] - f[0]), "ganho_ic95": q2.ic95(boot[m]["pot"]),
                         "c_perfil": [float(aj["perfil"][:, 0].min()),
                                      float(aj["perfil"][:, 0].max())]},
            "log": {"b_por_ln": float(lg[1]), "ganho": float(f_log[1] - f_log[0]),
                    "ganho_ic95": q2.ic95(boot[m]["log"])},
            "ultimo_degrau": {"de": int(ns[-2]), "para": int(ns[-1]),
                              "delta": float(media[-1] - media[-2]),
                              "ic95": q2.ic95(boot[m]["degrau"])},
        }
    return {"tabela": tab, "execucoes": ex, "projecao": res, "n_novo": int(n_novo)}


# ---------------------------------------------------------------- contagens


def contagens(args, d: dict) -> dict:
    """Contagens por particao e classe, o que as 500 fotos seguintes (ordem 501-1000 do
    principal) acrescentam por particao, e a projecao de exemplos por classe no treino."""
    part = qualidade.base_particionada(args.base)
    v2 = q2.ler_rotulos_v2([args.rotulador_v2 / c for c in CONSOLIDADOS])
    v2 = v2.drop(columns="lote").join(part[["split"]])
    amostra = pd.read_csv(args.rotulador_v2 / "amostra.csv", dtype=str).set_index("arquivo")
    v2["categoria"] = amostra.loc[v2.index, "categoria"]
    v2["classe"] = np.where(v2["cena"] == "sem_display", "sem_display",
                            v2["cena"] + np.where(v2["legivel"] == 1, "/legivel", "/ilegivel"))
    por_split = pd.crosstab(v2["classe"], v2["split"]).reindex(
        columns=["treino", "validacao", "teste"])
    motivo = pd.crosstab(v2["motivo"].replace("", "(sem motivo)"), v2["split"]).reindex(
        columns=["treino", "validacao", "teste"], fill_value=0)
    amostra["ordem"] = amostra["ordem"].astype(int)
    prox = amostra[(amostra["conjunto"] == "principal") & (amostra["ordem"] > 500)
                   & ~amostra.index.isin(v2.index)].join(part[["split"]])
    prox_split = prox["split"].value_counts().reindex(["treino", "validacao", "teste"]).fillna(0)
    # taxa de cada classe/motivo por categoria nas fotos do principal ja rotuladas (mesmo
    # desenho de sorteio das proximas), aplicada a categoria das proximas fotos de treino
    ja = v2[v2["conjunto"] == "principal"] if "conjunto" in v2 else v2
    prox_tr = prox[prox["split"] == "treino"]["categoria"].value_counts()
    esperado = {}
    for col in ("classe", "motivo"):
        taxa = pd.crosstab(ja["categoria"], ja[col], normalize="index")
        esp = (taxa.mul(prox_tr.reindex(taxa.index).fillna(0), axis=0)).sum()
        esperado[col] = esp.round(1).to_dict()
    # descricao dos conjuntos rotulados (colunas sem leitura)
    meta = pd.concat([pd.read_csv(args.rotulador_v2 / c, dtype=str, keep_default_na=False,
                                  usecols=["nome_arquivo", "conjunto", "n_rotuladores", "origem"])
                      for c in CONSOLIDADOS])
    conjuntos = {}
    for nome, g in meta.groupby("conjunto", sort=False):
        ordem = amostra.loc[g["nome_arquivo"], "ordem"].astype(int)
        conjuntos[nome] = {"fotos": len(g), "rotuladores": sorted(set(g["n_rotuladores"])),
                           "adjudicadas": int((g["origem"] == "adjudicado").sum()),
                           "ordem": [int(ordem.min()), int(ordem.max())]}
    sem_motivo = int(((v2["cena"] != "sem_display") & (v2["legivel"] == 0)
                      & (v2["motivo"] == "")).sum())
    return {"por_split": por_split, "motivo": motivo, "prox_split": prox_split.astype(int),
            "conjuntos": conjuntos, "ilegivel_sem_motivo": sem_motivo,
            "prox_treino_categoria": prox_tr.to_dict(), "esperado": esperado,
            "treino_motivo": motivo["treino"].to_dict(), "treino_classe": por_split["treino"]}


# ---------------------------------------------------------------- graficos


def graficos(av: dict, cv: dict, dir_rep: Path) -> None:
    fig, ax = plt.subplots(figsize=(6, 4))
    for mod, c in av["curvas"].items():
        ax.plot(COBERTURAS, c, "o-", ms=3, label=NOME[mod])
    ax.axhline(av["prevalencia_reprovar"], color="grey", ls=":", lw=1,
               label="prevalência (fila = tudo)")
    ax.set_xlabel("cobertura da fila 'sugere reprovar' (fração do pool)")
    ax.set_ylabel("precisão da fila (ponderada)")
    ax.set_title("Teste 03/07: precisão x cobertura", fontsize=9)
    ax.legend(fontsize=7)
    fig.tight_layout()
    fig.savefig(dir_rep / "precisao_cobertura.png", dpi=110)
    plt.close(fig)

    fig, eixos = plt.subplots(1, 2, figsize=(10, 3.8))
    t, ex = cv["tabela"], cv["execucoes"]
    grade = np.linspace(min(t.index), cv["n_novo"], 100)
    for ax, met, tit in zip(eixos, ("auroc_rota", "auroc_legivel"),
                            ("AUROC da rota (sugere reprovar)", "AUROC de legível (com display)")):
        ax.scatter(ex["n"], ex[met], s=8, alpha=0.4, color="C0")
        ax.errorbar(t.index, t[f"{met}_media"], yerr=t[f"{met}_desvio"].fillna(0), fmt="o",
                    color="C0", label="medido (média ± desvio)")
        p = cv["projecao"][met]["potencia"]
        ax.plot(grade, p["a"] - p["b"] * grade ** -p["c"], "--", color="C1",
                label="a - b·n^-c (extrapolado após o último ponto)")
        ax.axvline(cv["n_novo"], color="grey", ls=":", lw=1)
        ax.set_title(tit, fontsize=9)
        ax.set_xlabel("fotos rotuladas no treino")
        ax.legend(fontsize=7)
    fig.tight_layout()
    fig.savefig(dir_rep / "curva_aprendizado.png", dpi=110)
    plt.close(fig)


# ---------------------------------------------------------------- texto


def _f(x, casas=3, sinal=False) -> str:
    if x is None or (isinstance(x, float) and np.isnan(x)):
        return "—"
    s = f"{x:+.{casas}f}" if sinal else f"{x:.{casas}f}"
    return s.replace(".", ",")


def _p(x) -> str:
    return "—" if x is None or np.isnan(x) else f"{100 * x:.1f}%".replace(".", ",")


def _vic(av, mod, k, casas=3, sinal=False, pct=False) -> str:
    v, ic = av["ponto"][mod].get(k, np.nan), av["ic"][mod].get(k, [np.nan, np.nan])
    if pct:
        return f"{_p(v)} ({_p(ic[0])} a {_p(ic[1])})"
    return f"{_f(v, casas, sinal)} ({_f(ic[0], casas, sinal)} a {_f(ic[1], casas, sinal)})"


def _n_motivo(ct: dict, motivo: str, split: str | None = None) -> int:
    m = ct["motivo"]
    if motivo not in m.index:
        return 0
    return int(m.loc[motivo].sum() if split is None else m.loc[motivo, split])


def _exclui_zero(av, mod, k) -> bool:
    if k not in av["ic"].get(mod, {}):
        return False
    lo, hi = av["ic"][mod][k]
    return lo > 0 or hi < 0


def _comparacao(av, a: str, b: str, k: str) -> str:
    """Diferenca pareada a - b com IC e a leitura (IC inclui zero ou a favor de quem)."""
    dif = f"{a}-{b}"
    if k not in av["ponto"].get(dif, {}):
        return "—"
    txt = _vic(av, dif, k, sinal=True)
    if not _exclui_zero(av, dif, k):
        return f"{txt}, IC inclui zero"
    melhor = a if av["ponto"][dif][k] > 0 else b
    return f"{txt}, a favor de {NOME[melhor]}"


LIMITE_ZERO = 0.01  # IC com uma ponta a menos disso de zero: classificacao fragil


def _no_limite(av, mod, k) -> bool:
    lo, hi = av["ic"].get(mod, {}).get(k, (np.nan, np.nan))
    return bool(min(abs(lo), abs(hi)) < LIMITE_ZERO)


def _meia_largura(av, mod, k) -> float:
    lo, hi = av["ic"][mod][k]
    return (hi - lo) / 2


METRICAS_SEPARA = (("auroc_rota", "AUROC da rota"), ("auroc_legivel", "AUROC de legível"),
                   ("precisao95_reprovar_recall", "recall da fila de reprovar (precisao95)"),
                   ("youden_reprovar_recall", "recall da fila de reprovar (youden)"),
                   ("cena_acuracia", "acurácia de cena"),
                   ("cena_recall_digital", "recall de digital"),
                   ("cena_recall_eletromecanico", "recall de eletromecânico"),
                   ("cena_recall_sem_display", "recall de sem_display"),
                   ("motivo_top1", "motivo top-1"), ("motivo_top2", "motivo top-2"))


def _onde_separa(av, d) -> str:
    """Lista, a partir do IC de v2 - v1, onde o v2 e melhor, pior ou indistinguivel."""
    dif = "v2-v1"
    grupos = {"melhor": [], "pior": [], "empate": []}
    for k, nome in METRICAS_SEPARA:
        if k not in av["ponto"].get(dif, {}):
            continue
        txt = f"{nome} {_vic(av, dif, k, sinal=True)}"
        if _no_limite(av, dif, k):
            txt += " (no limite: a classificação depende do bootstrap)"
        if not _exclui_zero(av, dif, k):
            grupos["empate"].append(txt)
        else:
            grupos["melhor" if av["ponto"][dif][k] > 0 else "pior"].append(txt)
    partes = []
    if grupos["melhor"]:
        partes.append("v2 melhor (IC de v2 − v1 exclui zero): " + "; ".join(grupos["melhor"]) + ".")
    if grupos["pior"]:
        partes.append(" v2 pior: " + "; ".join(grupos["pior"]) + ".")
    if grupos["empate"]:
        partes.append(" Sem diferença detectável (IC inclui zero): "
                      + "; ".join(grupos["empate"]) + ".")
    partes.append(f" Referência de motivo: acaso top-1 25% / top-2 50%; {d['motivo_referencia_txt']}"
                  f" O v2 dá top-1 {_vic(av, 'v2', 'motivo_top1', pct=True)} e top-2 "
                  f"{_vic(av, 'v2', 'motivo_top2', pct=True)} ({av['n_motivo_teste']} fotos). "
                  "Diferenças em frações (0,100 = 10 pp).")
    return "".join(partes)


def texto(d: dict, av: dict, cv: dict, ct: dict, tempos: dict) -> str:
    n_tot, n_novo = d["n_total"], cv["n_novo"]
    pr = av["ponto"]
    nt = len(d["rot"]["teste"])
    linhas = ["# qualidade@v2: modelo de qualidade com o esquema de rótulo v2.2", ""]
    fila = "precisao95_reprovar"
    concl = [
        (f"> **Conclusão (teste 03/07, {nt} fotos, pesos do pool; IC 95% por bootstrap de fotos, "
         "diferenças pareadas).** **Rota \"sugere reprovar\":** AUROC "
         f"{_vic(av, 'v2', 'auroc_rota')} no qualidade@v2, {_vic(av, 'v1', 'auroc_rota')} no "
         "qualidade@v1 com a mesma fórmula de rota (comparação principal), "
         f"{_vic(av, 'v1_politica', 'auroc_rota')} no v1 com o score de política (p_ilegível) e "
         f"{_vic(av, 'heuristica', 'auroc_rota')} na heurística@v1. "
         f"v2 − v1: {_comparacao(av, 'v2', 'v1', 'auroc_rota')}; v2 − v1 (política): "
         f"{_comparacao(av, 'v2', 'v1_politica', 'auroc_rota')}; v2 + Lab 2 − v1: "
         f"{_comparacao(av, 'v2+lab2', 'v1', 'auroc_rota')}; v2 − heurística: "
         f"{_comparacao(av, 'v2', 'heuristica', 'auroc_rota')}. "
         f"Na regra \"precisão ≥ {_p(ALVO_PRECISAO)} na validação\", a fila de reprovar fica no "
         f"teste com precisão {_vic(av, 'v2', fila + '_precisao', pct=True)} e recall "
         f"{_vic(av, 'v2', fila + '_recall', pct=True)} no v2, contra "
         f"{_vic(av, 'v1', fila + '_precisao', pct=True)} e "
         f"{_vic(av, 'v1', fila + '_recall', pct=True)} no v1 (recall v2 − v1: "
         f"{_comparacao(av, 'v2', 'v1', fila + '_recall')}). Legível (com display): "
         f"v2 − v1 {_comparacao(av, 'v2', 'v1', 'auroc_legivel')}."),
        "",
        "> **Onde o esquema v2 se separa do v1.** " + _onde_separa(av, d),
        "",
        (f"> **As 500 fotos seguintes (ordem 501–1000)** levam o treino de {n_tot} para {n_novo} "
         f"fotos ({ct['prox_split']['treino']} novas; as outras "
         f"{ct['prox_split']['validacao']} e {ct['prox_split']['teste']} vão para validação e "
         "teste). " + d["recomendacao"]),
        "",
    ]
    linhas += concl
    linhas += [
        "Gerado por `ml/src/mlinsp/relatorio_qualidade_v2.py` a partir de `execucoes.csv`, "
        "`desenho.json` (desenho `" + d["desenho"]["chave"] + "`) e dos logits em "
        "`ml/artifacts/qualidade_v2/` (fora do git: um clone limpo não reproduz esta página sem "
        "retreinar). Reproduzir: `make qualidade-v2-consolidar`, `make qualidade-v2-treinar` e `make qualidade-v2-relatorio`. Números por modelo "
        "em `metricas_teste.csv` e `resumo.json`; por execução da curva em `curva.csv`.",
        "",
        "## 1. Desenho",
        "",
        ("- **Pipeline do M7 mudando o mínimo.** MobileNetV3-Small, entrada 224 letterbox, "
        "estágio 1 sintético idêntico (o checkpoint do fim do estágio 1 da curva de "
        "aprendizado do M7 é reaproveitado por semente), estágio 2 com os rótulos v2.2, a "
        "mesma Config (lr, paciência 5, mínimo 10 e teto de 30 épocas, lotes sintéticos "
        "intercalados), sementes 0, 1 e 2."),
        ("- **Cabeças.** `cena` com 3 classes (digital, eletromecânico, sem_display); `legivel` "
        "binária treinada e avaliada só com display (em sem_display o \"não\" é regra); `motivo` "
        "com 4 classes (reflexo, foco, obstrução, distância) só em foto com display e ilegível. "
        "A cabeça de defeitos sintéticos continua informativa."),
        ("- **Classes raras fora da cabeça de motivo:** "
        + " e ".join(f"`{m}` ({_n_motivo(ct, m)} fotos, {_n_motivo(ct, m, 'treino')} no treino)"
                     for m in q2.MOTIVOS_FORA) + ". "
        f"Com {' e '.join(str(_n_motivo(ct, m, 'treino')) for m in q2.MOTIVOS_FORA)} exemplos "
        "de treino não há o que aprender; fundi-las numa classe \"outro\" de "
        f"{sum(_n_motivo(ct, m, 'treino') for m in q2.MOTIVOS_FORA)} exemplos só poria ruído "
        "na perda. Essas fotos treinam cena e legível; na avaliação de "
        "motivo ficam fora (e o modelo, nelas, sempre erra o motivo). As "
        f"{ct['ilegivel_sem_motivo']} fotos ilegíveis com display e motivo vazio (no piloto, "
        "adjudicação sem motivo único: `ambiguo_v20`) também ficam sem alvo de motivo."),
        ("- **Critério de parada `perda`:** CE de cena + BCE de legível (com display) na "
        "validação, sem pesos e sem motivo. Na curva de aprendizado do M7 a parada por perda "
        "empatou com a por AUROC e superou a macro-F1 (`ml/reports/curva_aprendizado/`). A "
        "cena entra porque a rota depende dela (sem_display); motivo fica fora por ser sinal "
        "informativo e ter poucas fotos por classe na validação."),
        ("- **Rota:** `p_reprovar = p(sem_display) + (1 − p(sem_display))·(1 − p(legível))`. "
        "Rótulo da rota: sem_display ou legível = 0."),
        (f"- **Limiares** escolhidos na validação (22/05), por modelo e por semente, com a mesma "
        f"regra para todos: `precisao95` = maior recall da fila de reprovar com precisão "
        f"ponderada ≥ {_p(ALVO_PRECISAO)}; `youden` = máximo de TPR − FPR ponderados. O modelo "
        "só sugere fila; o analista decide."),
        ("- **Pesos amostrais:** o sorteio reforçou sem_display e eletromecânico (previstos pelo "
        "v1). Cada foto pesa N/n da célula lote × categoria do pool; todas as métricas do "
        "relatório são ponderadas (estimam o pool). As sem peso ficam em `resumo.json`."),
        f"- **Reprodutibilidade:** a semente {d['reprodutibilidade']['semente']} treinada de novo "
        f"do zero dá diferença máxima de logits {d['reprodutibilidade']['max_dif_logits']:.1e}. "
        f"O qualidade@v1 recalculado aqui bate com o `p_ilegivel_base.csv` do M7 até "
        f"{d['paridade_v1']:.1e}." if d["reprodutibilidade"] else "",
        "",
        "### Partição por lote (igual ao M7 v1) e contagens",
        "",
        (_texto_particao() + ", com a remoção de vazamento por "
        f"medidor/id do `particao.py` (fotos rotuladas removidas: "
        f"{d['desenho']['sem_split_removidas']}). Conjuntos rotulados: "
        + "; ".join(f"{nome} {c['fotos']} fotos (ordem {c['ordem'][0]}–{c['ordem'][1]}, "
                    f"{'/'.join(c['rotuladores'])} rotulador(es) por foto, "
                    f"{c['adjudicadas']} adjudicadas)" for nome, c in ct["conjuntos"].items())
        + "."),
        "",
        "| Classe (cena / legível) | Treino | Validação | Teste |",
        "| --- | --- | --- | --- |",
    ]
    for c, r in ct["por_split"].iterrows():
        linhas.append(f"| {c} | {r['treino']} | {r['validacao']} | {r['teste']} |")
    tot = ct["por_split"].sum()
    linhas.append(f"| **total** | {tot['treino']} | {tot['validacao']} | {tot['teste']} |")
    linhas += ["", "| Motivo (ilegível com display) | Treino | Validação | Teste |",
               "| --- | --- | --- | --- |"]
    for c, r in ct["motivo"].iterrows():
        linhas.append(f"| {c} | {r['treino']} | {r['validacao']} | {r['teste']} |")
    lab = d["desenho"]["lab2_treino"]
    linhas += ["",
               f"Variante v2 + Lab 2: + {lab['fotos']} fotos do treino do Lab 2 (cena: "
               + ", ".join(f"{k} {v}" for k, v in lab["cena"].items()) + "; legível: "
               + ", ".join(f"{k} {v}" for k, v in lab["legivel"].items()) + ").", ""]

    # ---- metricas
    linhas += ["## 2. Rota de produto no teste (03/07)", "",
               (f"Prevalência ponderada de \"deveria reprovar\" no teste: "
               f"{_p(av['prevalencia_reprovar'])}. v2 e v2 + Lab 2: média das 3 sementes "
               "(limiar de cada semente escolhido na validação)."), "",
               ("| Modelo | AUROC rota | AUROC legível | Precisão reprovar | Recall reprovar | "
               "Precisão confirmar | Recall confirmar | Cobertura reprovar |"),
               "| --- | --- | --- | --- | --- | --- | --- | --- |"]
    for op in OPERACOES:
        for mod in MODELOS:
            if mod not in pr:
                continue
            linhas.append(
                f"| {NOME[mod]} ({op}) | {_vic(av, mod, 'auroc_rota')} | "
                f"{_vic(av, mod, 'auroc_legivel')} | "
                + " | ".join(_vic(av, mod, f"{op}_{k}", pct=True) if f"{op}_{k}" in pr[mod]
                             else "sem limiar" for k in
                             ("reprovar_precisao", "reprovar_recall", "confirmar_precisao",
                              "confirmar_recall", "cobertura_reprovar")) + " |")
    linhas += ["", "**Diferenças pareadas (mesmas fotos):**", "",
               ("| Diferença | AUROC rota | AUROC legível | Recall reprovar (precisao95) | "
               "Precisão reprovar (precisao95) |"), "| --- | --- | --- | --- | --- |"]
    for a, b in DIFERENCAS:
        dif = f"{a}-{b}"
        if dif not in pr:
            continue
        linhas.append(f"| {NOME[a]} − {NOME[b]} | {_vic(av, dif, 'auroc_rota', sinal=True)} | "
                      f"{_vic(av, dif, 'auroc_legivel', sinal=True)} | "
                      + " | ".join(_vic(av, dif, k, sinal=True) if k in pr[dif] else "—"
                                   for k in ("precisao95_reprovar_recall",
                                             "precisao95_reprovar_precisao")) + " |")
    sem = av["sementes"]["v2"]
    linhas += ["",
               "**Entre sementes (v2, teste inteiro):** AUROC rota "
               + ", ".join(_f(m["auroc_rota"]) for m in sem) + "; AUROC legível "
               + ", ".join(_f(m["auroc_legivel"]) for m in sem) + "; recall reprovar (precisao95) "
               + ", ".join(_p(m.get("precisao95_reprovar_recall", np.nan)) for m in sem) + ".",
               "",
               ("**Sem peso amostral (a amostra, não o pool):** AUROC rota v2 "
               f"{_f(av['sem_peso']['v2']['auroc_rota'])}, v1 composta {_f(av['sem_peso']['v1']['auroc_rota'])}"
               f", v1 política {_f(av['sem_peso']['v1_politica']['auroc_rota'])}"
               f", heurística {_f(av['sem_peso']['heuristica']['auroc_rota'])}; precisão/recall "
               f"reprovar v2 (precisao95) {_p(av['sem_peso']['v2'].get('precisao95_reprovar_precisao', np.nan))}"
               f" / {_p(av['sem_peso']['v2'].get('precisao95_reprovar_recall', np.nan))}."),
               "",
               "**Limiares da validação** (p_reprovar ≥ limiar → sugere reprovar): "
               + "; ".join(f"{NOME[m]}: " + ", ".join(
                   f"{op} " + "/".join(_f(li[op]) if li[op] is not None else "nenhum"
                                       for li in av["limiares"][m]) for op in OPERACOES)
                   for m in MODELOS if m in av["limiares"]) + ".", "",
               (f"**Matriz da rota** (v2, semente {av['semente_matriz']}: a de menor perda na "
               "validação; limiar precisao95; contagem na amostra, sem peso):"), "",
               "| rótulo \\ fila | sugere reprovar | confirmar leitura |", "| --- | --- | --- |"]
    mr = av["matriz_rota"]
    linhas += [f"| deveria reprovar | {mr.loc[1, 1]} | {mr.loc[1, 0]} |",
               f"| deveria confirmar | {mr.loc[0, 1]} | {mr.loc[0, 0]} |", "",
               "![precisão x cobertura](precisao_cobertura.png)", "",
               ("**Precisão da fila de reprovar por cobertura** (fração do pool enviada à fila, "
               "por ordem de score):"), "",
               "| Cobertura | " + " | ".join(NOME[m] for m in MODELOS if m in av["curvas"]) + " |",
               "| --- | " + " | ".join("---" for m in MODELOS if m in av["curvas"]) + " |"]
    for i, c in enumerate(COBERTURAS):
        if round(c * 100) % 10 == 0 and c <= 0.6 + 1e-9:
            linhas.append(f"| {_p(c)} | " + " | ".join(_p(av["curvas"][m][i]) for m in MODELOS
                                                     if m in av["curvas"]) + " |")
    # ---- cena e motivo
    linhas += ["", "## 3. Cena e motivo", "",
               ("| Modelo | Acurácia cena | Recall digital | Recall eletromecânico | "
               "Precisão eletromecânico | Recall sem_display | Motivo top-1 | Motivo top-2 |"),
               "| --- | --- | --- | --- | --- | --- | --- | --- |"]
    for mod in ("v2", "v2+lab2", "v1", "v2-v1"):
        if mod not in pr:
            continue
        nome = "qualidade@v2 − qualidade@v1 (diferença, em fração)" if mod == "v2-v1" else NOME[mod].split(" (")[0]
        linhas.append(f"| {nome} | " + " | ".join(
            (_vic(av, mod, k, pct=True) if mod != "v2-v1" else _vic(av, mod, k, sinal=True))
            if k in pr[mod] else "—" for k in
            ("cena_acuracia", "cena_recall_digital", "cena_recall_eletromecanico",
             "cena_precisao_eletromecanico", "cena_recall_sem_display", "motivo_top1",
             "motivo_top2")) + " |")
    linhas += ["",
               ("v1: cena mapeada (ocorrência + não medidor → sem_display); motivo = argmax dos "
               "defeitos sintéticos mapeados (reflexo → reflexo, fora_de_foco → foco, tampa_suja "
               "→ obstrução, enquadramento → distância). Acaso no motivo: top-1 25%, top-2 50%. "
               + d["motivo_referencia_txt"] + " Na linha de diferença, os valores são frações "
               "(0,100 = 10 pp)."), "",
               f"**Matriz de cena** (v2, semente {av['semente_matriz']}; contagem, sem peso):",
               "", "| rótulo \\ previsto | digital | eletromecânico | sem_display |",
               "| --- | --- | --- | --- |"]
    for i, c in enumerate(q2.CENAS_V2):
        r = av["matriz_cena"].loc[i]
        linhas.append(f"| {c} | {r[0]} | {r[1]} | {r[2]} |")
    linhas += ["", "**Matriz de cena do qualidade@v1** (mapeada):", "",
               "| rótulo \\ previsto | digital | eletromecânico | sem_display |",
               "| --- | --- | --- | --- |"]
    for i, c in enumerate(q2.CENAS_V2):
        r = av["matriz_cena_v1"].loc[i]
        linhas.append(f"| {c} | {r[0]} | {r[1]} | {r[2]} |")

    # ---- curva
    t = cv["tabela"]
    linhas += ["", "## 4. Curva de aprendizado (dados v2)", "",
               _texto_curva(cv, n_tot), "",
               "| Fotos no treino | Execuções | AUROC rota | AUROC legível |",
               "| --- | --- | --- | --- |"]
    for n, r in t.iterrows():
        linhas.append(f"| {n} | {int(r['execucoes'])} | {_f(r['auroc_rota_media'])} ± "
                      f"{_f(r['auroc_rota_desvio'])} | {_f(r['auroc_legivel_media'])} ± "
                      f"{_f(r['auroc_legivel_desvio'])} |")
    linhas += ["", "![curva](curva_aprendizado.png)", "",
               (f"**Projeção para {n_novo} fotos de treino** (extrapolação de "
               f"{_f(np.log2(n_novo / n_tot), 2)} dobra além do último ponto; ajuste "
               "a − b·n^(−c) nas médias com pesos 1/EP², c em grade; IC por bootstrap das fotos "
               "do teste e das execuções de cada tamanho, que trata como fixos o pool de treino e "
               "o estágio 1, por isso é otimista):"), "",
               "| Métrica | Nível em " + str(n_tot) + " (ajuste) | Ganho a − b·n^(−c) | IC 95% | "
               "c (perfil 95%) | Ganho log-linear | IC 95% |",
               "| --- | --- | --- | --- | --- | --- | --- |"]
    for met, nome in (("auroc_rota", "AUROC rota"), ("auroc_legivel", "AUROC legível")):
        p, lg = cv["projecao"][met]["potencia"], cv["projecao"][met]["log"]
        linhas.append(f"| {nome} | {_f(p['nivel_atual'])} | {_f(p['ganho'], 3, True)} | "
                      f"{_f(p['ganho_ic95'][0], 3, True)} a {_f(p['ganho_ic95'][1], 3, True)} | "
                      f"{_f(p['c'], 2)} ({_f(p['c_perfil'][0], 2)} a {_f(p['c_perfil'][1], 2)}) | "
                      f"{_f(lg['ganho'], 3, True)} | {_f(lg['ganho_ic95'][0], 3, True)} a "
                      f"{_f(lg['ganho_ic95'][1], 3, True)} |")
    hw = av["ic"]["v2"]["auroc_rota"]
    linhas += ["",
               (f"**O teste também cresce:** com +{ct['prox_split']['teste']} fotos o teste vai de "
               f"{len(d['rot']['teste'])} para {len(d['rot']['teste']) + ct['prox_split']['teste']}"
               f"; a meia-largura do IC da AUROC da rota cairia de ~{_f((hw[1] - hw[0]) / 2)} "
               f"para ~{_f((hw[1] - hw[0]) / 2 * np.sqrt(len(d['rot']['teste']) / (len(d['rot']['teste']) + ct['prox_split']['teste'])))}"
               " (escala 1/√n)."), "",
               "### Classes que continuam com pouco exemplo", "",
               ("Exemplos de treino hoje e o esperado depois das 500 (taxa de cada classe por "
               "categoria de sorteio no principal 1–500, aplicada à categoria das "
               f"{ct['prox_split']['treino']} fotos novas de treino):"), "",
               "| Classe / motivo | Treino hoje | + esperado | Treino depois |",
               "| --- | --- | --- | --- |"]
    for c, v in ct["treino_classe"].items():
        e = ct["esperado"]["classe"].get(c, 0)
        linhas.append(f"| {c} | {v} | {_f(e, 0)} | {_f(v + e, 0)} |")
    for c, v in ct["treino_motivo"].items():
        if c == "(sem motivo)":
            continue
        e = ct["esperado"]["motivo"].get(c, 0)
        linhas.append(f"| motivo {c} | {v} | {_f(e, 0)} | {_f(v + e, 0)} |")

    # ---- limitacoes
    linhas += ["", "## 5. Limitações", "",
               (f"- **Teste de um lote só (03/07), {len(d['rot']['teste'])} fotos**; métricas "
               "ponderadas dependem do peso de poucas fotos nas células pequenas (eletromecânico e "
               "sem_display pesam menos que o comum, porque foram reforçados)."),
               ("- **Principal com um rotulador só** (sem κ); o piloto foi adjudicado. Ruído de "
               "rótulo do principal não está medido."),
               ("- **IC com limiares fixos:** o bootstrap reamostra só o teste; os limiares "
                "escolhidos na validação ficam fixos, então o IC de precisão e recall das filas é "
                "um pouco estreito."),
               (f"- **A meta de precisão ({_p(ALVO_PRECISAO)}) vale na validação;** no teste a "
                f"fila de reprovar do v2 fica em {_p(av['ponto']['v2'].get('precisao95_reprovar_precisao', np.nan))}."),
               ("- **Mapeamento do Lab 2:** foto digital/eletromecânica ilegível do Lab 2 entra "
                "com legível = 0 e cena sem alvo; na v2.2 parte delas seria sem_display (sem alvo "
                "de legível). O ganho da variante v2 + Lab 2 é evidência de que mais rótulo ajuda, "
                "não de que o rótulo do Lab 2 seja equivalente ao v2.2."),
               ("- **Pesos:** o peso usado é recalculado sobre as fotos rotuladas de cada "
                "conjunto (N do pool / n rotuladas na célula lote × categoria); a coluna "
                "`peso_unido` dos consolidados (piloto + principal de 1.000) não é usada."),
               ("- **Projeção:** as duas formas (a − b·n^(−c) e log-linear) dão números "
                "diferentes e estão lado a lado; nenhuma é medida. A log-linear não satura e tende "
                "a superestimar."),
               ("- **v1 com dois scores de rota:** a comparação principal aplica ao v1 a mesma "
                "fórmula da v2 (p(sem_display) do v1 = ocorrência + não medidor); o score que a "
                "política do v1 usa em produção (p_ilegível) aparece como linha secundária."),
               ("- **A comparação com o qualidade@v1 favorece o v2 no rótulo:** o v1 aprendeu o "
               "esquema do Lab 2 (cena de 4 classes, legível em todas as fotos) e é avaliado aqui "
               "contra a definição v2.2. O mapeamento de cena é exato no sentido v1 → v2, mas a "
               "v2.2 chama de sem_display fotos de medidor longe/escuro que o Lab 2 chamaria de "
               "digital ilegível."),
               ("- **Curva:** mede \"mais fotos dos mesmos lotes de treino\", com o estágio 1 fixo; "
               "o IC da projeção não reamostra o pool nem o estágio 1. A projeção é extrapolação."),
               ("- **Fora do escopo:** ONNX, backend e calibração de temperatura da v2 (os limiares "
               "são cortes em score, não probabilidades calibradas)."),
               "", "## 6. Tempos", "",
               (f"- Estágio 2 por execução ({d['desenho']['device'].upper()}; o tempo depende da "
                "carga da máquina): "
               f"mediana {_f(tempos['mediana'], 0)} s, total {_f(tempos['total'] / 60, 0)} min em "
               f"{tempos['execucoes']} execuções. Estágio 1: reaproveitado da curva do M7."),
               ""]
    return "\n".join(x for x in linhas if x is not None)


# ---------------------------------------------------------------- main


def recomendacao(cv: dict, av: dict, ct: dict) -> str:
    """O que os numeros dizem sobre rotular as proximas 500 (cada frase condicionada aos ICs)."""
    P, L = cv["projecao"]["auroc_rota"], cv["projecao"]["auroc_legivel"]

    def proj(x, forma):
        g, (lo, hi) = x[forma]["ganho"], x[forma]["ganho_ic95"]
        return f"{_f(g, 3, True)} (IC {_f(lo, 3, True)} a {_f(hi, 3, True)})"

    def exclui(x, forma):
        lo, hi = x[forma]["ganho_ic95"]
        return lo > 0 or hi < 0

    todas = all(exclui(x, f) for x in (P, L) for f in ("potencia", "log"))
    n_te, n_te_novo = av["n_teste"], len_teste_novo(ct, av)
    escala = np.sqrt(n_te / n_te_novo)
    ganhos = sorted((P["potencia"]["ganho"], P["log"]["ganho"]))
    alvo = [(k, nome) for k, nome in METRICAS_SEPARA
            if k.startswith(("motivo", "cena_recall_eletromecanico"))]
    alvo = [(k, nome) for k, nome in alvo if k in av["ponto"].get("v2-v1", {})]
    separa = [f"{nome} ({_vic(av, 'v2-v1', k, sinal=True)}, "
              + ("v2 melhor" if av["ponto"]["v2-v1"][k] > 0 else "v2 pior") + ")"
              for k, nome in alvo if _exclui_zero(av, "v2-v1", k)]
    nao_separa = [f"{nome} ({_vic(av, 'v2-v1', k, sinal=True)})" for k, nome in alvo
                  if not _exclui_zero(av, "v2-v1", k)]
    partes = [
        "Projeção da curva (extrapolação de "
        f"{_f(np.log2(cv['n_novo'] / cv['tabela'].index.max()), 2)} dobra, não medida): AUROC da "
        f"rota {proj(P, 'potencia')} na forma a − b·n^(−c) e {proj(P, 'log')} na log-linear; "
        f"AUROC de legível {proj(L, 'potencia')} e {proj(L, 'log')}. "
        + ("Os quatro ICs excluem zero, mas não reamostram o pool nem o estágio 1 (otimistas). "
           if todas else "Nem todos os ICs excluem zero. ")
        + f"Último degrau medido ({P['ultimo_degrau']['de']} → {P['ultimo_degrau']['para']}): "
        f"rota {_f(P['ultimo_degrau']['delta'], 3, True)} (IC "
        f"{_f(P['ultimo_degrau']['ic95'][0], 3, True)} a "
        f"{_f(P['ultimo_degrau']['ic95'][1], 3, True)})."]
    dl = "v2+lab2-v2"
    if dl in av["ponto"]:
        sinal = _exclui_zero(av, dl, "auroc_rota")
        partes.append(
            f" Medida direta de \"mais rótulo\": somar os {av['n_lab2']} rótulos do Lab 2 "
            f"(mapeados) ao treino v2 deu, na AUROC da rota, "
            f"{_comparacao(av, 'v2+lab2', 'v2', 'auroc_rota')}; no recall da fila de reprovar, "
            f"{_comparacao(av, 'v2+lab2', 'v2', 'precisao95_reprovar_recall')}"
            + ("; é evidência de que mais rótulo humano ajuda (não do Lab 2 em si)"
               if sinal else "; inconclusivo")
            + f". Contra o v1, v2 + Lab 2 fica em {_comparacao(av, 'v2+lab2', 'v1', 'auroc_rota')}"
            + (" — nem com esses rótulos a rota se separa do v1." if not _exclui_zero(
                av, "v2+lab2-v1", "auroc_rota") else "."))
    partes.append(_leitura(av, ganhos, escala, n_te_novo, separa, nao_separa))
    raras = [m for m in q2.MOTIVOS_FORA
             if ct["treino_motivo"].get(m, 0) + ct["esperado"]["motivo"].get(m, 0) < 10]
    eletro = ct["treino_classe"].filter(like="eletromecanico").sum()
    eletro_esp = sum(v for k, v in ct["esperado"]["classe"].items() if "eletromecanico" in k)
    partes.append(
        " Classes que as 500 não resolvem: eletromecânico (recall de cena "
        f"{_p(av['ponto']['v2']['cena_recall_eletromecanico'])}; o treino passa de "
        f"{int(eletro)} para ~{_f(eletro + eletro_esp, 0)})"
        + (f" e os motivos {', '.join(raras)} (< 10 exemplos de treino mesmo depois): pedem "
           "sorteio dirigido, não mais fotos aleatórias." if raras else "."))
    return "".join(partes)


# Diferenca verdadeira = meia-largura do IC95 da ~50% de poder; (1,96 + 0,84) / 1,96 = 1,43
# meias-larguras da ~80% (teste bilateral a 5%).
FATOR_PODER_80 = (1.96 + 0.84) / 1.96


def _texto_particao() -> str:
    from mlinsp.particao import SPLIT_POR_LOTE

    por = {}
    for lote, split in SPLIT_POR_LOTE.items():
        por.setdefault(split, []).append(f"{lote[:2]}/{lote[2:4]}")
    nomes = {"validacao": "validação"}
    return "; ".join(f"{nomes.get(s, s)} {' + '.join(v)}" for s, v in por.items()).capitalize()


def _texto_curva(cv: dict, n_tot: int) -> str:
    ex = cv["execucoes"]
    sub = ex[ex["n"] < n_tot]
    fr = "/".join(f"{round(100 * n / n_tot)}%" for n in sorted(sub["n"].unique()))
    sem = sorted(ex["semente"].unique())
    return (f"Subamostras aninhadas do treino v2, estratificadas por cena × legível: "
            f"{sub['sorteio'].nunique()} sorteio(s) × {sub['semente'].nunique()} semente(s) nas "
            f"frações {fr}; 100% ({n_tot} fotos) = as execuções principais (sementes "
            f"{', '.join(map(str, sem))}). Validação e teste fixos. Métricas ponderadas no teste.")


def _detectavel(g: float, hw: float) -> str:
    if g >= FATOR_PODER_80 * hw:
        return "provavelmente"
    return "no limite" if g >= hw else "dificilmente"


def _leitura(av, ganhos, escala, n_te_novo, separa, nao_separa) -> str:
    """Compara o ganho projetado com as meias-larguras dos ICs PAREADOS (antes x depois no mesmo
    teste e v2 x v1), escaladas por raiz(n_teste / n_teste_novo)."""
    g_min, g_max = ganhos
    txt = (f" **Leitura:** o ganho de rota projetado para as 500 vai de {_f(g_min, 3, True)} a "
           f"{_f(g_max, 3, True)}. Antes e depois no mesmo teste é uma comparação pareada")
    if "v2+lab2-v2" in av["ic"]:
        hw = _meia_largura(av, "v2+lab2-v2", "auroc_rota")
        hw_n = hw * escala
        txt += (f": a meia-largura do IC pareado de um degrau de treino (v2 + Lab 2 − v2) é "
                f"{_f(hw)} hoje e ~{_f(hw_n)} com {n_te_novo} fotos de teste. Um ganho igual à "
                "meia-largura tem ~50% de chance de ser detectado e um de "
                f"{_f(FATOR_PODER_80, 2)}× a meia-largura (~{_f(FATOR_PODER_80 * hw_n)}), ~80%: "
                f"no topo da faixa ({_f(g_max, 3, True)}) o ganho {_detectavel(g_max, hw_n)} "
                f"seria detectável; no piso ({_f(g_min, 3, True)}), {_detectavel(g_min, hw_n)}.")
    else:
        txt += "."
    if "v2-v1" in av["ic"]:
        hw1 = _meia_largura(av, "v2-v1", "auroc_rota")
        hw1_n = hw1 * escala
        base = av["ponto"]["v2-v1"]["auroc_rota"]
        txt += (f" Contra o v1 o IC pareado é mais largo ({_f(hw1)} hoje, ~{_f(hw1_n)} com "
                f"{n_te_novo}) e a diferença hoje é {_f(base, 3, True)}: mesmo no topo da faixa "
                f"({_f(base + g_max, 3, True)}), demonstrar com as 500 que a rota supera o v1 "
                + {"provavelmente": "é provável (~80% de chance ou mais).",
                   "no limite": "fica no limite (~50% de chance): não dá para contar com isso.",
                   "dificilmente": "é improvável (menos de ~50% de chance)."}[
                    _detectavel(base + g_max, hw1_n)])
    txt += (" O que as 500 compram com certeza é teste maior e mais exemplos de motivo e de "
            "eletromecânico. "
            + "Entre motivo top-1, motivo top-2 e recall de eletromecânico, "
            + (f"o v2 se separa do v1 em: {'; '.join(separa)}. " if separa
               else "o v2 não se separa do v1 em nenhuma. ")
            + (f"Não se separa em: {'; '.join(nao_separa)}." if nao_separa else "")
            + " (Todas as métricas, nos dois sentidos, estão em \"Onde o esquema v2 se separa "
            "do v1\".)")
    return txt


def len_teste_novo(ct: dict, av: dict) -> int:
    return int(av["n_teste"] + ct["prox_split"]["teste"])


def referencia_motivo(ct: dict, te: dict) -> dict:
    """Top-1 de chutar sempre a classe mais frequente do treino. Com empate no topo, reporta
    o empate e usa a MAIOR das referencias (a mais dificil de bater)."""
    mt = {k: v for k, v in ct["treino_motivo"].items() if k in q2.MOTIVOS}
    topo = sorted(k for k, v in mt.items() if v == max(mt.values()))
    okm = te["motivo"] >= 0
    base = {k: float((te["w"][okm] * (te["motivo"][okm] == q2.MOTIVOS.index(k))).sum()
                     / te["w"][okm].sum()) for k in topo}
    melhor = max(topo, key=lambda k: base[k])
    if len(topo) > 1:
        txt = (f"classe mais frequente do treino: empate {' = '.join(topo)} ({mt[melhor]} cada); "
               f"chutar a melhor delas ({melhor}) acertaria {_p(base[melhor])} no teste "
               "(top-1, ponderado); escolher a de maior acerto é conservador, porque torna a "
               "referência mais exigente.")
    else:
        txt = (f"classe mais frequente do treino ({melhor}) acertaria {_p(base[melhor])} no "
               "teste (top-1, ponderado).")
    return {"motivo_base_top1": base[melhor], "motivo_referencia_txt": txt,
            "motivo_base_por_classe": base}


def _plano(dic: dict) -> pd.DataFrame:
    linhas = []
    for mod, mets in dic["ponto"].items():
        for k, v in mets.items():
            ic = dic["ic"][mod].get(k, [np.nan, np.nan])
            linhas.append({"modelo": mod, "metrica": k, "valor": v, "ic95_inf": ic[0],
                           "ic95_sup": ic[1], "sem_peso": dic["sem_peso"].get(mod, {}).get(k)})
    return pd.DataFrame(linhas)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--base", type=Path, required=True)
    ap.add_argument("--exportacao", type=Path, required=True)
    ap.add_argument("--rotulador-v2", type=Path, default=None)
    ap.add_argument("--saida", type=Path, default=Path("reports/qualidade_v2"))
    ap.add_argument("--artefatos", type=Path, default=Path("artifacts"))
    args = ap.parse_args(argv)
    args.rotulador_v2 = args.rotulador_v2 or args.base / "_rotulador_v2"

    d = carregar(args)
    ct = contagens(args, d)
    av = avaliar(d)
    n_novo = d["n_total"] + int(ct["prox_split"]["treino"])
    cv = curva_aprendizado(d, n_novo)
    d.update(referencia_motivo(ct, _vetores(d["rot"]["teste"])))
    av["n_teste"] = len(d["rot"]["teste"])
    av["n_lab2"] = d["desenho"]["lab2_treino"]["fotos"]
    d["recomendacao"] = recomendacao(cv, av, ct)
    ex = d["ex"]
    tempos = {"mediana": float(ex["segundos_estagio2"].median()),
              "total": float(ex["segundos_estagio2"].sum()), "execucoes": len(ex)}
    graficos(av, cv, args.saida)
    _plano(av).to_csv(args.saida / "metricas_teste.csv", index=False)
    cv["execucoes"].drop(columns="nome").to_csv(args.saida / "curva.csv", index=False)
    qualidade.salvar_json(args.saida / "resumo.json", {
        "desenho": d["desenho"]["chave"], "n_boot": av["n_boot"],
        "alvo_precisao": ALVO_PRECISAO, "limiares": av["limiares"],
        "ponto": av["ponto"], "ic95": av["ic"], "sem_peso": av["sem_peso"],
        "validacao": av["validacao"], "sementes": av["sementes"],
        "semente_matriz": av["semente_matriz"],
        "matriz_rota": av["matriz_rota"].to_dict(), "matriz_cena": av["matriz_cena"].to_dict(),
        "prevalencia_reprovar_teste": av["prevalencia_reprovar"],
        "precisao_por_cobertura": {"coberturas": COBERTURAS, **av["curvas"]},
        "curva": {"tabela": cv["tabela"].reset_index().to_dict("records"),
                  "projecao": cv["projecao"], "n_novo": cv["n_novo"]},
        "contagens": {"por_split": ct["por_split"].to_dict(), "motivo": ct["motivo"].to_dict(),
                      "proximas_500": ct["prox_split"].to_dict(),
                      "esperado_treino": ct["esperado"]},
        "paridade_v1": d["paridade_v1"], "reprodutibilidade": d["reprodutibilidade"],
        "tempos": tempos,
    })
    (args.saida / "relatorio.md").write_text(texto(d, av, cv, ct, tempos), encoding="utf-8")
    print(d["recomendacao"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
