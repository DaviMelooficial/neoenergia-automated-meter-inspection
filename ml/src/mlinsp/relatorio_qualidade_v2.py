"""Relatorio do qualidade@v2: metricas de produto no teste, comparacoes, antes e depois da
rodada de referencia (500 fotos do principal) e curva de aprendizado.

    uv run python -m mlinsp.relatorio_qualidade_v2 --base "../Base cliente" \
        --exportacao artifacts/heuristicas_exportacao.csv

Le o que o `treino_qualidade_v2` gravou (execucoes.csv, desenho.json e os logits em
artifacts/qualidade_v2/) e escreve em reports/qualidade_v2/: relatorio.md, resumo.json,
metricas_teste.csv, curva.csv, curva_aprendizado.png e precisao_cobertura.png.

Regras:
- Tudo o que e escolhido (limiar de cada fila, semente para a matriz) sai da VALIDACAO (22/05);
  o teste (03/07) so recebe. Limiar por modelo e por semente, com a mesma regra e a MESMA
  validacao (a atual) para todos, inclusive o modelo da referencia (que parou na validacao dela).
- Metricas ponderadas pelo peso amostral (N/n da celula lote x categoria): estimam o pool, nao
  a amostra, que reforcou sem_display e eletromecanico. As versoes sem peso ficam no json.
- IC 95% por bootstrap de fotos do teste (estratificado pela celula do peso) E das execucoes
  (N_BOOT reamostras): em cada reamostra, as sementes de cada modelo sao sorteadas com reposicao
  e a metrica e a media delas, o mesmo esquema da curva de aprendizado. As diferencas entre
  modelos sao pareadas nas fotos; a variacao entre sementes entra no IC. O bootstrap roda em
  cada uma das SEEDS_BOOT; "detectavel" = IC exclui zero por >= LIMITE_ZERO, do mesmo lado, em
  TODAS elas; exclui zero em alguma mas nao assim em todas = "no limite". IC que inclui zero com as
  diferencas por semente todas do mesmo sinal: "mesma direcao nas N sementes, nao demonstrado".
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
from mlinsp.treino_qualidade_v2 import CONSOLIDADOS, VARIANTE_REF, nome_execucao

N_BOOT = 5000  # reamostras por seed de bootstrap nas metricas de produto
# a classificacao "firme" tem de valer em TODAS estas seeds de bootstrap (a primeira e a do IC
# mostrado); se mudar entre elas, e "no limite"
SEEDS_BOOT = (20261107, 20261108, 20261109, 20261110, 20261111)
N_BOOT_CURVA = 2000  # curva de aprendizado: reamostra fotos e execucoes de cada tamanho
SEMENTE_BOOT = SEEDS_BOOT[0]
ALVO_PRECISAO = 0.95
COBERTURAS = np.round(np.arange(0.05, 1.0001, 0.05), 2)
REF = VARIANTE_REF
MODELOS = ("v2", REF, "v2+lab2", "v1", "v1_politica", "heuristica")
NOME = {"v2": "qualidade@v2", REF: "qualidade@v2 com 500", "v2+lab2": "v2 + Lab 2",
        "v1": "qualidade@v1 (rota composta)", "v1_politica": "qualidade@v1 (score de política)",
        "heuristica": "heurística@v1"}
# Pares (a, b) com diferenca pareada a - b. A comparacao principal com o v1 usa a rota composta
# (a mesma formula da v2 sobre as saidas do v1); o score de politica (p_ilegivel) e secundario.
DIFERENCAS = (("v2", "v1"), ("v2", "v1_politica"), ("v2", "heuristica"), ("v2", REF),
              (REF, "v1"), ("v2+lab2", "v2"), ("v2+lab2", "v1"), ("v2+lab2", "v1_politica"))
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
    ref = ex[(ex["variante"] == REF) & ~ex["repeticao"]]
    for s in rot:
        for mod, linhas in (("v2", principal), ("v2+lab2", lab2), (REF, ref)):
            if not len(linhas):
                continue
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
    referencia = None
    if len(ref):
        referencia = {"chave": desenho["referencia"]["chave"], "n_treino": int(ref["n"].iloc[0]),
                      "sementes": sorted(map(int, ref["semente"])),
                      # NaN se alguma semente nao foi conferida
                      "max_dif_logits": float(ref["max_dif_logits_referencia"].max(skipna=False)),
                      "particao": desenho["referencia_particao"]}
    return {"desenho": desenho, "ex": ex, "rot": rot, "sc": sc, "runs": runs,
            "n_total": n_total, "contrato": contrato, "paridade_v1": paridade,
            "reprodutibilidade": reprod, "principal": principal, "referencia": referencia,
            # semente de cada execucao, na ordem de sc[...][modelo] (pareia o bootstrap)
            "sementes_modelo": {mod: sorted(map(int, linhas["semente"]))
                                for mod, linhas in (("v2", principal), ("v2+lab2", lab2),
                                                    (REF, ref)) if len(linhas)}}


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


def _reamostra_execucoes(sc: dict, lim: dict, rng,
                        sementes: dict | None = None) -> tuple[dict, dict]:
    """Sorteia, com reposicao, as execucoes levando junto o limiar de cada uma. O sorteio e
    feito sobre os NUMEROS de semente: modelos com o mesmo conjunto de sementes (v2, v2 com
    500, v2 + Lab 2: a semente k deles compartilha o estagio 1) recebem as mesmas sementes
    sorteadas, entao as diferencas entre eles ficam pareadas tambem na semente. `sementes`:
    {modelo: [semente de cada execucao, na ordem de `sc`]}; sem ela, a execucao i e a
    semente i. Modelo de uma execucao so (v1, heuristica) fica igual."""
    sementes = sementes or {}
    sorteio: dict[tuple, list] = {}
    sc_b, lim_b = {}, {}
    for mod, lista in sc.items():
        sem = list(sementes.get(mod, range(len(lista))))
        chave = tuple(sorted(sem))
        if chave not in sorteio:
            sorteio[chave] = list(rng.choice(chave, len(chave)))
        pos = {x: n for n, x in enumerate(sem)}
        j = [pos[x] for x in sorteio[chave]]
        sc_b[mod], lim_b[mod] = [lista[x] for x in j], [lim[mod][x] for x in j]
    return sc_b, lim_b


def _media_finita(xs) -> float:
    xs = [x for x in xs if not np.isnan(x)]
    return float(np.mean(xs)) if xs else float("nan")


def avaliar(d: dict) -> dict:
    va, te = _vetores(d["rot"]["validacao"]), _vetores(d["rot"]["teste"])
    lim = limiares(d["sc"]["validacao"], va)
    tudo = np.arange(len(te["y"]))
    ponto = metricas(d["sc"]["teste"], te, lim, tudo)
    sem_peso = metricas(d["sc"]["teste"], te, lim, tudo, ponderado=False)
    ic_seeds = []
    for seed in SEEDS_BOOT:
        rng = np.random.default_rng([seed, 2])
        boot = []
        for i in q2.reamostras_estratificadas(te["estrato"], N_BOOT, seed):
            sc_b, lim_b = _reamostra_execucoes(d["sc"]["teste"], lim, rng,
                                               d.get("sementes_modelo"))
            boot.append(metricas(sc_b, te, lim_b, i))
        ic_seeds.append({mod: {k: q2.ic95([b[mod].get(k, np.nan) for b in boot])
                               for k in ponto[mod]} for mod in ponto})
    ic = ic_seeds[0]
    # metrica por semente no teste inteiro (todos os modelos; v1 e heuristica tem uma so)
    sementes = {mod: [metricas({mod: [s]}, te, {mod: [li]}, tudo)[mod]
                      for s, li in zip(d["sc"]["teste"][mod], lim[mod])]
                for mod in d["sc"]["teste"]}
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
    return {"limiares": lim, "ponto": ponto, "ic": ic, "ic_seeds": ic_seeds, "sem_peso": sem_peso,
            "sementes": sementes, "validacao": val, "semente_matriz": melhor,
            "matriz_rota": matriz_rota, "matriz_cena": matriz_cena, "matriz_cena_v1": v1_cena,
            "prevalencia_reprovar": float((te["w"] * te["y"]).sum() / te["w"].sum()),
            "curvas": curvas, "n_motivo_teste": int(okm.sum()),
            "n_boot": len(boot), "seeds_boot": list(SEEDS_BOOT)}


# ---------------------------------------------------------------- curva

ELETRO = q2.CENAS_V2.index("eletromecanico")
METRICAS_CURVA = (("auroc_rota", "AUROC da rota"), ("auroc_legivel", "AUROC de legível"),
                  ("recall_eletromecanico", "recall de eletromecânico (cena)"))


def _metricas_curva(s: dict, te: dict, i: np.ndarray) -> tuple[float, float, float]:
    """(AUROC da rota, AUROC de legivel com display, recall ponderado de eletromecanico) nas
    fotos `i` do teste."""
    y, w, leg, cena = te["y"][i], te["w"][i], te["leg"][i], te["cena"][i]
    di, el = ~np.isnan(leg), cena == ELETRO
    rec = float("nan")
    if el.any():
        rec = float((w[el] * (s["p_cena"][i][el].argmax(1) == ELETRO)).sum() / w[el].sum())
    return (q2.auroc_ponderado(y, s["p_reprovar"][i], w),
            q2.auroc_ponderado(leg[di], s["p_legivel"][i][di], w[di]), rec)


def curva_aprendizado(d: dict) -> dict:
    """Metricas por execucao da curva (variante v2, todos os tamanhos) no teste e a variacao
    MEDIDA entre tamanhos: o ultimo degrau e do menor ao maior, com IC por bootstrap das fotos
    do teste (estratificado) e das execucoes de cada tamanho. Nada e extrapolado alem do maior
    tamanho medido."""
    te = _vetores(d["rot"]["teste"])
    ex = d["ex"][(d["ex"]["variante"] == "v2") & ~d["ex"]["repeticao"]].copy()
    ex["nome"] = [nome_execucao(x.variante, x.n, x.sorteio, x.semente, False)
                  for x in ex.itertuples(index=False)]
    sc = {nome: q2.scores_v2(d["runs"][nome]["teste"]) for nome in ex["nome"]}
    tudo = np.arange(len(te["y"]))
    vals = np.array([_metricas_curva(sc[n], te, tudo) for n in ex["nome"]])
    mets = [m for m, _ in METRICAS_CURVA]
    for j, m in enumerate(mets):
        ex[m] = vals[:, j]
    ex["eletro_treino"] = [json.loads(t).get("eletromecanico", 0) for t in ex["n_cena"]]
    ns = sorted(ex["n"].unique())
    por_n = {n: list(ex.loc[ex["n"] == n, "nome"]) for n in ns}
    agg = {"execucoes": ("nome", "size"), "eletro_treino": ("eletro_treino", "mean")}
    for m in mets:
        agg[f"{m}_media"], agg[f"{m}_desvio"] = (m, "mean"), (m, "std")
    tab = ex.groupby("n").agg(**agg)
    rng = np.random.default_rng(SEMENTE_BOOT)
    boot = {m: {"degrau": [], "faixa": []} for m in mets}
    for i in q2.reamostras_estratificadas(te["estrato"], N_BOOT_CURVA, SEMENTE_BOOT + 1):
        if te["y"][i].min() == te["y"][i].max():
            continue
        escolha = {n: [por_n[n][k] for k in rng.integers(0, len(por_n[n]), len(por_n[n]))]
                   for n in ns}
        cache = {nome: _metricas_curva(sc[nome], te, i)
                 for nome in {x for v in escolha.values() for x in v}}
        for j, m in enumerate(mets):
            medias = [np.mean([cache[x][j] for x in escolha[n]]) for n in ns]
            boot[m]["degrau"].append(medias[-1] - medias[-2])
            boot[m]["faixa"].append(medias[-1] - medias[0])
    var = {}
    for m in mets:
        media = tab[f"{m}_media"].to_numpy()
        var[m] = {"degrau": {"de": int(ns[-2]), "para": int(ns[-1]),
                             "delta": float(media[-1] - media[-2]),
                             "ic95": q2.ic95(boot[m]["degrau"])},
                  "faixa": {"de": int(ns[0]), "para": int(ns[-1]),
                            "delta": float(media[-1] - media[0]),
                            "ic95": q2.ic95(boot[m]["faixa"])}}
    return {"tabela": tab, "execucoes": ex, "variacao": var}


# ---------------------------------------------------------------- contagens

RARAS = ("eletromecanico", "display_apagado", "outro")


def contagens(args, d: dict) -> dict:
    """Contagens por particao e classe e, por categoria do sorteio (o que o qualidade@v1
    previu para a foto), quantas das fotos rotuladas sairam de cada classe rara: e o
    rendimento medido de rotular mais fotos de cada categoria."""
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
    raras = pd.DataFrame({
        "rotuladas": v2.groupby("categoria").size(),
        "eletromecanico": v2["cena"].eq("eletromecanico").groupby(v2["categoria"]).sum(),
        "display_apagado": v2["motivo"].eq("display_apagado").groupby(v2["categoria"]).sum(),
        "outro": v2["motivo"].eq("outro").groupby(v2["categoria"]).sum(),
    }).astype(int)
    pool = (amostra.drop_duplicates(["lote", "categoria"])
            .assign(n=lambda a: a["n_categoria_pool"].astype(int))
            .groupby("categoria")["n"].sum())
    raras["pool"] = pool.reindex(raras.index).fillna(0).astype(int)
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
    eletro_split = v2[v2["cena"] == "eletromecanico"]["split"].value_counts().reindex(
        ["treino", "validacao", "teste"], fill_value=0)
    return {"por_split": por_split, "motivo": motivo, "conjuntos": conjuntos,
            "ilegivel_sem_motivo": sem_motivo, "raras_por_categoria": raras,
            "eletro_por_split": eletro_split.astype(int),
            "treino_motivo": motivo["treino"].to_dict(), "treino_classe": por_split["treino"]}


# ---------------------------------------------------------------- graficos


def graficos(av: dict, cv: dict, dir_rep: Path, ref_pontos: dict | None = None) -> None:
    """`ref_pontos`: {metrica: (n, [valor por semente])} do modelo da referencia, marcado a
    parte na curva (o treino dele nao e subamostra do treino atual)."""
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

    fig, eixos = plt.subplots(1, len(METRICAS_CURVA), figsize=(14, 3.8))
    t, ex = cv["tabela"], cv["execucoes"]
    for ax, (met, tit) in zip(eixos, METRICAS_CURVA):
        ax.scatter(ex["n"], ex[met], s=8, alpha=0.4, color="C0")
        ax.errorbar(t.index, t[f"{met}_media"], yerr=t[f"{met}_desvio"].fillna(0), fmt="o-",
                    color="C0", label="subamostras do treino atual (média ± desvio)")
        if ref_pontos and met in ref_pontos:
            n_ref, v = ref_pontos[met]
            ax.errorbar([n_ref], [np.mean(v)], yerr=[np.std(v, ddof=1) if len(v) > 1 else 0],
                        fmt="s", color="C3", label="modelo das 500 (07/11)")
        ax.set_title(tit + " no teste", fontsize=9)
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


def _ics(av, mod, k) -> list:
    """IC da metrica em cada seed de bootstrap (so o IC mostrado, se nao houver outras)."""
    return [x[mod][k] for x in av.get("ic_seeds") or [av["ic"]] if k in x.get(mod, {})]


def _exclui_zero(av, mod, k) -> bool:
    """IC exclui zero em ALGUMA seed de bootstrap (o resto da regua decide se e firme)."""
    return any(lo > 0 or hi < 0 for lo, hi in _ics(av, mod, k))


def _firme(av, mod, k) -> bool:
    """IC exclui zero com folga >= LIMITE_ZERO, do mesmo lado, em TODAS as seeds."""
    ics = _ics(av, mod, k)
    return bool(ics) and (all(lo >= LIMITE_ZERO for lo, _ in ics)
                          or all(hi <= -LIMITE_ZERO for _, hi in ics))


METRICAS_LAB2 = (("auroc_rota", "rota"), ("auroc_legivel", "legível"),
                 ("precisao95_reprovar_recall", "recall precisao95"),
                 ("precisao95_reprovar_precisao", "precisão precisao95"),
                 ("youden_reprovar_recall", "recall youden"),
                 ("youden_reprovar_precisao", "precisão youden"))


def _leitura_lab2(av) -> str:
    """O que a variante v2 + Lab 2 diz sobre mais rotulo, lido do IC de v2+lab2 - v2."""
    dif = "v2+lab2-v2"
    if dif not in av["ponto"]:
        return ""
    ks = [(k, n) for k, n in METRICAS_LAB2 if k in av["ponto"][dif]]
    firmes = [(k, n) for k, n in ks if _firme(av, dif, k)]
    limite = [n for k, n in ks if _no_limite(av, dif, k)]
    rota = f"rota {_vic(av, dif, 'auroc_rota', sinal=True)}"
    if not firmes:
        return ("A variante v2 + Lab 2 não se separa do v2 com folga em nenhuma dessas métricas "
                f"({', '.join(n for _, n in ks)}; {rota}"
                + (f"; no limite: {', '.join(limite)}" if limite else "")
                + "): não mostra que mais rótulo ajuda nem que o rótulo do Lab 2 seja "
                "equivalente ao v2.2.")
    return ("A variante v2 + Lab 2 se separa do v2 em: "
            + "; ".join(f"{n} {_vic(av, dif, k, sinal=True)}" for k, n in firmes)
            + (f"; no limite: {', '.join(limite)}" if limite else "")
            + f" ({rota}). Isso diz que esses rótulos mudaram o modelo, não que o rótulo do "
            "Lab 2 seja equivalente ao v2.2.")


def _por_semente(av, a: str, b: str, k: str) -> list[float]:
    """Diferenca a - b no teste inteiro, semente a semente (pareadas pela ordem das sementes;
    modelo de uma execucao so entra igual em todas). Vazio se faltar a metrica."""
    sa, sb = av.get("sementes", {}).get(a, []), av.get("sementes", {}).get(b, [])
    if not sa or not sb:
        return []
    if len(sb) == 1:
        sb = sb * len(sa)
    if len(sa) == 1:
        sa = sa * len(sb)
    if len(sa) != len(sb):
        return []
    return [float(x.get(k, np.nan) - y.get(k, np.nan)) for x, y in zip(sa, sb)]


def _mesma_direcao(av, a: str, b: str, k: str) -> bool:
    ds = _por_semente(av, a, b, k)
    return len(ds) >= 2 and (all(x > 0 for x in ds) or all(x < 0 for x in ds))


def _txt_sementes(av, a: str, b: str, k: str) -> str:
    ds = _por_semente(av, a, b, k)
    return " / ".join(_f(x, 3, True) for x in ds) if ds else "—"


def _comparacao(av, a: str, b: str, k: str) -> str:
    """Diferenca pareada a - b com IC e a leitura (IC inclui zero ou a favor de quem)."""
    dif = f"{a}-{b}"
    if k not in av["ponto"].get(dif, {}):
        return "—"
    txt = _vic(av, dif, k, sinal=True)
    limite = _no_limite(av, dif, k)
    if not _exclui_zero(av, dif, k):
        return (f"{txt}, IC inclui zero"
                + (f"; mesma direção nas {len(_por_semente(av, a, b, k))} sementes, não "
                   "demonstrado" if _mesma_direcao(av, a, b, k) else ""))
    melhor = a if av["ponto"][dif][k] > 0 else b
    if limite:
        return f"{txt}, a favor de {NOME[melhor]} no limite ({_TXT_LIMITE})"
    return f"{txt}, a favor de {NOME[melhor]}"


LIMITE_ZERO = 0.01  # IC com uma ponta a menos disso de zero: classificacao fragil
_TXT_LIMITE = ("a classificação depende do bootstrap: o IC exclui zero em alguma seed de "
               f"bootstrap, mas não por {_f(LIMITE_ZERO, 2)} ou mais em todas")


def _txt_firme() -> str:
    return (f"IC exclui zero por {_f(LIMITE_ZERO, 2)} ou mais, do mesmo lado, em todas as "
            f"{len(SEEDS_BOOT)} seeds de bootstrap")


def _no_limite(av, mod, k) -> bool:
    """IC que exclui zero em alguma seed de bootstrap, mas nao com folga >= LIMITE_ZERO em
    todas: a classificacao depende do bootstrap. IC que nunca exclui zero nao e "no limite"."""
    return _exclui_zero(av, mod, k) and not _firme(av, mod, k)


METRICAS_SEPARA = (("auroc_rota", "AUROC da rota"), ("auroc_legivel", "AUROC de legível"),
                   ("precisao95_reprovar_recall", "recall da fila de reprovar (precisao95)"),
                   ("youden_reprovar_recall", "recall da fila de reprovar (youden)"),
                   ("cena_acuracia", "acurácia de cena"),
                   ("cena_recall_digital", "recall de digital"),
                   ("cena_recall_eletromecanico", "recall de eletromecânico"),
                   ("cena_recall_sem_display", "recall de sem_display"),
                   ("motivo_top1", "motivo top-1"), ("motivo_top2", "motivo top-2"))


def _onde_separa(av, d) -> str:
    """Lista, a partir do IC de v2 - v1, onde o v2 e melhor, pior, no limite ou
    indistinguivel (a mesma regua da secao 500 -> 1.000)."""
    dif = "v2-v1"
    grupos = {"melhor": [], "pior": [], "limite": [], "empate": []}
    for k, nome in METRICAS_SEPARA:
        if k not in av["ponto"].get(dif, {}):
            continue
        txt = f"{nome} {_vic(av, dif, k, sinal=True)}"
        lado = "v2 melhor" if av["ponto"][dif][k] > 0 else "v2 pior"
        if not _exclui_zero(av, dif, k):
            if _mesma_direcao(av, "v2", "v1", k):
                txt += (f" ({lado} nas {len(_por_semente(av, 'v2', 'v1', k))} sementes, "
                        "não demonstrado)")
            grupos["empate"].append(txt)
        elif _no_limite(av, dif, k):
            grupos["limite"].append(f"{txt} ({lado})")
        else:
            grupos["melhor" if lado == "v2 melhor" else "pior"].append(txt)
    partes = []
    if grupos["melhor"]:
        partes.append(f"v2 melhor ({_txt_firme()}): "
                      + "; ".join(grupos["melhor"]) + ".")
    if grupos["pior"]:
        partes.append(" v2 pior: " + "; ".join(grupos["pior"]) + ".")
    if grupos["limite"]:
        partes.append(f" No limite ({_TXT_LIMITE}): " + "; ".join(grupos["limite"]) + ".")
    if grupos["empate"]:
        partes.append(" Sem diferença detectável (IC inclui zero): "
                      + "; ".join(grupos["empate"]) + ".")
    partes.append(f" Referência de motivo: acaso top-1 25% / top-2 50%; {d['motivo_referencia_txt']}"
                  f" O v2 dá top-1 {_vic(av, 'v2', 'motivo_top1', pct=True)} e top-2 "
                  f"{_vic(av, 'v2', 'motivo_top2', pct=True)} ({av['n_motivo_teste']} fotos). "
                  "Diferenças em frações (0,100 = 10 pp).")
    return "".join(partes)


def texto(d: dict, av: dict, cv: dict, ct: dict, tempos: dict) -> str:
    n_tot = d["n_total"]
    pr = av["ponto"]
    nt = len(d["rot"]["teste"])
    linhas = ["# qualidade@v2: modelo de qualidade com o esquema de rótulo v2.2", ""]
    fila = "precisao95_reprovar"
    concl = [
        (f"> **Conclusão (teste 03/07, {nt} fotos, pesos do pool; IC 95% por bootstrap de fotos "
         "e de sementes, diferenças pareadas nas fotos).** **Rota \"sugere reprovar\":** AUROC "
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
    ]
    if REF in pr:
        concl += [(f"> **500 → 1.000 fotos do principal** (treino de {d['referencia']['n_treino']} "
                   f"para {n_tot} fotos; modelos das duas rodadas nas mesmas {nt} fotos de teste, "
                   f"diferença pareada). AUROC da rota {_vic(av, REF, 'auroc_rota')} → "
                   f"{_vic(av, 'v2', 'auroc_rota')}. " + d["antes_depois"]), ""]
    concl += ["> **O que a curva diz sobre rotulagem dirigida.** " + d["dirigida"], ""]
    linhas += concl
    linhas += [
        "Gerado por `ml/src/mlinsp/relatorio_qualidade_v2.py` a partir de `execucoes.csv`, "
        "`desenho.json` (desenho `" + d["desenho"]["chave"] + "`) e dos logits em "
        "`ml/artifacts/qualidade_v2/` (fora do git: um clone limpo não reproduz esta página sem "
        "retreinar). Reproduzir: `make qualidade-v2-consolidar`, `make qualidade-v2-treinar` e `make qualidade-v2-relatorio`. Números por modelo "
        "em `metricas_teste.csv` e `resumo.json`; por execução da curva em `curva.csv`. O "
        "relatório da rodada das 500 (07/11, desenho `b3a7e90242ba`) está no histórico do git: "
        "`ml/reports/qualidade_v2/relatorio.md` no commit 4d84215 (ou `git log -S b3a7e90242ba "
        "-- ml/reports/qualidade_v2/desenho.json`).",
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
        (f"- **IC e régua de classificação:** IC 95% por bootstrap de fotos do teste "
         "(estratificado pela célula do peso) e de sementes (pareadas pelo número da semente "
         f"entre v2, v2 com 500 e v2 + Lab 2), {N_BOOT} reamostras; o IC mostrado é o da seed "
         f"de bootstrap {SEEDS_BOOT[0]}. A mesma conta roda em {len(SEEDS_BOOT)} seeds de "
         f"bootstrap: \"detectável\" (a favor de / melhor / pior) = {_txt_firme()}; "
         f"\"no limite\" = {_TXT_LIMITE}; IC que inclui zero com a diferença do mesmo sinal "
         "em cada semente de treino = \"mesma direção, não demonstrado\". Vale para todas as "
         "comparações (500 × 1.000, v2 × v1, v2 + Lab 2 × v2)."),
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
               f"{_p(av['prevalencia_reprovar'])}. v2, v2 com 500 e v2 + Lab 2: média das 3 sementes "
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
    for mod in ("v2", REF, "v2+lab2", "v1", "v2-v1"):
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

    # ---- 500 -> 1000
    if REF in pr:
        linhas += ["", "## 4. 500 → 1.000 fotos do principal (pareado no teste atual)", "",
                   _texto_referencia(d), "",
                   ("| Métrica | v2 com 500 | v2 com 1.000 | 1.000 − 500 (pareada) | "
                    "1.000 − 500 por semente (" + "/".join(map(str, d["referencia"]["sementes"]))
                    + ") | qualidade@v1 (rota composta) |"),
                   "| --- | --- | --- | --- | --- | --- |"]
        for k, nome in COMPARA_500:
            if k not in pr[REF] or k not in pr["v2"]:
                continue
            pct = not k.startswith("auroc")
            linhas.append(f"| {nome} | {_vic(av, REF, k, pct=pct)} | {_vic(av, 'v2', k, pct=pct)} "
                          f"| {_comparacao(av, 'v2', REF, k)} | {_txt_sementes(av, 'v2', REF, k)} | "
                          + (_vic(av, "v1", k, pct=pct) if k in pr["v1"] else "—") + " |")
        li_y = [li["youden"] for m in ("v2", REF) for li in av["limiares"][m]]
        dy = av["ponto"][f"v2-{REF}"]
        opostos = (dy.get("youden_reprovar_precisao", 0) * dy.get("youden_reprovar_recall", 0)
                   < 0)
        linhas += ["", ("Diferenças em fração (0,100 = 10 pp). IC por bootstrap de fotos e de "
                        "sementes (as 3 sementes sorteadas com reposição em cada reamostra, pareadas "
                        "pelo número da semente nos dois modelos, que compartilham o estágio 1 "
                        "por semente; régua de classificação no item 1); a coluna por semente compara a "
                        "semente k das 1.000 com a semente k das 500 no teste inteiro. A leitura "
                        "(onde o ganho é ou não detectável) está na conclusão, no topo."), "",
                   (f"**Ponto de operação youden:** precisão e recall youden andaram em sentidos "
                    f"opostos (precisão {_f(dy['youden_reprovar_precisao'], 3, True)}, recall "
                    f"{_f(dy['youden_reprovar_recall'], 3, True)}) e o limiar youden varia muito "
                    f"entre sementes ({_f(min(li_y))} a {_f(max(li_y))} nos dois modelos): é "
                    "troca de ponto de operação na curva, não piora nem melhora do modelo — a "
                    "comparação de ordenação é a AUROC." if opostos else None)]
    # ---- curva
    t = cv["tabela"]
    linhas += ["", f"## {5 if REF in pr else 4}. Curva de aprendizado (dados v2)", "",
               _texto_curva(cv, n_tot), "",
               ("| Fotos no treino | Execuções | Eletromecânicos no treino (média) | AUROC rota | "
                "AUROC legível | Recall eletromecânico |"),
               "| --- | --- | --- | --- | --- | --- |"]
    for n, r in t.iterrows():
        linhas.append(f"| {n} | {int(r['execucoes'])} | {_f(r['eletro_treino'], 0)} | "
                      + " | ".join(f"{_f(r[f'{m}_media'])} ± {_f(r[f'{m}_desvio'])}"
                                   for m, _ in METRICAS_CURVA) + " |")
    linhas += ["", "![curva](curva_aprendizado.png)", "",
               ("**Variação medida** (média das execuções de cada tamanho; IC 95% por bootstrap "
                "das fotos do teste e das execuções de cada tamanho, que trata como fixos o pool "
                "de treino e o estágio 1; nada é extrapolado além do maior tamanho):"), "",
               "| Métrica | Do menor ao maior | IC 95% | Último degrau | IC 95% |",
               "| --- | --- | --- | --- | --- |"]
    for m, nome in METRICAS_CURVA:
        f, g = cv["variacao"][m]["faixa"], cv["variacao"][m]["degrau"]
        linhas.append(f"| {nome} | {f['de']} → {f['para']}: {_f(f['delta'], 3, True)} | "
                      f"{_f(f['ic95'][0], 3, True)} a {_f(f['ic95'][1], 3, True)} | "
                      f"{g['de']} → {g['para']}: {_f(g['delta'], 3, True)} | "
                      f"{_f(g['ic95'][0], 3, True)} a {_f(g['ic95'][1], 3, True)} |")
    rc = ct["raras_por_categoria"]
    linhas += ["", "### Rotulagem dirigida: eletromecânico, display_apagado e outro", "",
               ("A leitura está na conclusão, no topo. Rendimento medido por categoria do sorteio (a categoria é o que o qualidade@v1 "
                "previu para a foto; piloto + principal, sem peso):"), "",
               ("| Categoria do sorteio | Fotos no pool | Rotuladas | Eletromecânico | "
                "display_apagado | outro |"), "| --- | --- | --- | --- | --- | --- |"]
    for cat, r in rc.iterrows():
        linhas.append(f"| {cat} | {r['pool']} | {r['rotuladas']} | " + " | ".join(
            f"{r[c]} ({_p(r[c] / r['rotuladas'])})" for c in RARAS) + " |")

    # ---- limitacoes
    linhas += ["", f"## {6 if REF in pr else 5}. Limitações", "",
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
                "de legível). " + _leitura_lab2(av)),
               ("- **Pesos:** o peso usado é recalculado sobre as fotos rotuladas de cada "
                "conjunto (N do pool / n rotuladas na célula lote × categoria); a coluna "
                "`peso_unido` dos consolidados (piloto + principal de 1.000) não é usada."),
               ("- **500 → 1.000:** o IC pareado reamostra fotos do teste e sementes (execuções); "
                "não reamostra o pool de treino nem o estágio 1. As sementes de v2, v2 com 500 "
                "e v2 + Lab 2 são sorteadas com o MESMO índice em cada reamostra (a semente k "
                "dos três parte do mesmo estágio 1), então a diferença entre eles é pareada nas "
                "fotos e na semente. Com 3 sementes por modelo, a parte de sementes do IC é "
                "grosseira. "
                "O modelo das 500 parou na validação dele ("
                f"{d['referencia']['particao']['validacao']['fotos'] if d['referencia'] else '—'} "
                "fotos), o das 1.000 na atual; os "
                "limiares dos dois saem da validação atual. O treino das 1.000 contém o das 500, "
                "então a comparação mede \"mais fotos do mesmo sorteio\", não outro desenho."
                if REF in pr else None),
               ("- **v1 com dois scores de rota:** a comparação principal aplica ao v1 a mesma "
                "fórmula da v2 (p(sem_display) do v1 = ocorrência + não medidor); o score que a "
                "política do v1 usa em produção (p_ilegível) aparece como linha secundária."),
               ("- **A comparação com o qualidade@v1 favorece o v2 no rótulo:** o v1 aprendeu o "
               "esquema do Lab 2 (cena de 4 classes, legível em todas as fotos) e é avaliado aqui "
               "contra a definição v2.2. O mapeamento de cena é exato no sentido v1 → v2, mas a "
               "v2.2 chama de sem_display fotos de medidor longe/escuro que o Lab 2 chamaria de "
               "digital ilegível."),
               ("- **Curva:** mede \"mais fotos dos mesmos lotes de treino\", com o estágio 1 fixo; "
               "o IC da variação não reamostra o pool nem o estágio 1. Nada é extrapolado além do "
               "maior tamanho; o rendimento por categoria do sorteio é contagem sem peso, e o "
               "efeito de rótulos dirigidos sobre as métricas não está medido."),
               ("- **Fora do escopo:** backend e calibração de temperatura da v2 (os limiares "
               "são cortes em score, não probabilidades calibradas)."),
               ("- **Exportação de produção** (`contrato_qualidade@v2.json`, `make "
                "qualidade-v2-exportar`; semente de menor perda de validação, modo rigoroso): o "
                "ONNX reproduz o p_reprovar do treino com diferença de até ~1e-5 (float32 do "
                "onnxruntime em CPU contra o treino em MPS), então a fila calculada no ONNX pode "
                "divergir da do treino numa foto cujo score coincide com o limiar. Na exportação "
                "de 27/11 (semente 2) isso aconteceu em 1 das 295 fotos da validação, a própria "
                "foto que define o limiar (distância 0); no teste nenhuma foto mudou de fila (a "
                "mais próxima está a 0,0018 de um limiar)."),
               "", f"## {7 if REF in pr else 6}. Tempos", "",
               (f"- Estágio 2 por execução ({d['desenho']['device'].upper()}; o tempo depende da "
                "carga da máquina): "
               f"mediana {_f(tempos['mediana'], 0)} s, total {_f(tempos['total'] / 60, 0)} min em "
               f"{tempos['execucoes']} execuções. Estágio 1: reaproveitado da curva do M7."),
               ""]
    return "\n".join(x for x in linhas if x is not None)


# ---------------------------------------------------------------- 500 -> 1000 e rotulagem dirigida


COMPARA_500 = (("auroc_rota", "AUROC da rota"), ("auroc_legivel", "AUROC de legível"),
               ("precisao95_reprovar_recall", "recall da fila de reprovar (precisao95)"),
               ("precisao95_reprovar_precisao", "precisão da fila de reprovar (precisao95)"),
               ("youden_reprovar_recall", "recall da fila de reprovar (youden)"),
               ("youden_reprovar_precisao", "precisão da fila de reprovar (youden)"),
               ("cena_acuracia", "acurácia de cena"),
               ("cena_recall_digital", "recall de digital"),
               ("cena_recall_eletromecanico", "recall de eletromecânico"),
               ("cena_precisao_eletromecanico", "precisão de eletromecânico"),
               ("cena_recall_sem_display", "recall de sem_display"),
               ("motivo_top1", "motivo top-1"), ("motivo_top2", "motivo top-2"))


def _abaixo_do_v1(av, k: str) -> str:
    """Aviso quando o v2 das 1.000 ainda fica abaixo do v1 na metrica (vazio se nao)."""
    v2, v1 = av["ponto"].get("v2", {}).get(k), av["ponto"].get("v1", {}).get(k)
    if v2 is None or v1 is None or np.isnan(v1) or v2 >= v1:
        return ""
    fmt = _f if k.startswith("auroc") else _p
    return f"; o v2 segue abaixo do v1 nessa métrica ({fmt(v2)} contra {fmt(v1)})"


def _texto_referencia(d: dict) -> str:
    r = d["referencia"]
    pt = r["particao"]
    return (f"O modelo das 500 é a rodada de 07/11 (desenho `{r['chave']}`): treino de "
            f"{r['n_treino']} fotos e parada na validação daquela rodada "
            f"({pt['validacao']['fotos']} fotos). Os pesos não tinham sido gravados, só os logits; "
            f"ele foi treinado de novo com o mesmo protocolo (sementes "
            f"{', '.join(map(str, r['sementes']))}, mesmo estágio 1, mesma ordem de fotos) e os "
            + ("logits nas fotos de validação e teste daquela rodada batem com os gravados até "
               f"{r['max_dif_logits']:.1e}." if not np.isnan(r["max_dif_logits"]) else
               "logits NÃO foram conferidos (a rodada de referência não tem logits gravados "
               "para essas sementes): não há prova de que é o mesmo modelo.")
            + " Os dois modelos são avaliados nas MESMAS "
            f"{len(d['rot']['teste'])} fotos do teste atual (as {pt['teste']['fotos']} do teste "
            "antigo estão entre elas), com limiares escolhidos pela mesma regra na MESMA "
            "validação (a atual): a diferença 1.000 − 500 é pareada por foto e não mistura "
            "o efeito do limiar escolhido com mais ou menos fotos de validação.")


def antes_depois(av: dict) -> str:
    """Leitura de 1.000 - 500 a partir dos ICs pareados (fotos e sementes reamostradas).
    Ganho/piora so se firme (`_firme`: todas as seeds de bootstrap); senao, "no limite";
    IC com zero e as diferencas por semente todas do mesmo sinal: "mesma direcao, nao
    demonstrado"."""
    dif = f"v2-{REF}"
    grupos = {"ganho": [], "perda": [], "limite": [], "direcao": [], "empate": []}
    for k, nome in COMPARA_500:
        if k not in av["ponto"].get(dif, {}):
            continue
        txt = f"{nome} {_vic(av, dif, k, sinal=True)}"
        sinal = "ganho" if av["ponto"][dif][k] > 0 else "piora"
        if not _exclui_zero(av, dif, k):
            if _mesma_direcao(av, "v2", REF, k):
                grupos["direcao"].append(f"{txt} ({sinal}; por semente "
                                         f"{_txt_sementes(av, 'v2', REF, k)}"
                                         f"{_abaixo_do_v1(av, k)})")
            else:
                grupos["empate"].append(txt)
        elif _no_limite(av, dif, k):
            grupos["limite"].append(f"{txt} ({sinal}{_abaixo_do_v1(av, k)})")
        else:
            abaixo = _abaixo_do_v1(av, k)
            grupos["ganho" if sinal == "ganho" else "perda"].append(
                txt + (f" ({abaixo[2:]})" if abaixo else ""))
    folga = _f(LIMITE_ZERO, 2)
    partes = []
    if grupos["ganho"]:
        partes.append(f"Ganho detectável ({_txt_firme()}): "
                      + "; ".join(grupos["ganho"]) + ".")
    else:
        partes.append("Nenhum ganho detectável com folga: em nenhuma métrica o IC pareado de "
                      f"1.000 − 500 fica a {folga} ou mais de zero do lado do ganho em todas as "
                      f"{len(SEEDS_BOOT)} seeds de bootstrap.")
    if grupos["perda"]:
        partes.append(" Piora detectável: " + "; ".join(grupos["perda"]) + ".")
    if grupos["limite"]:
        partes.append(f" No limite ({_TXT_LIMITE}): " + "; ".join(grupos["limite"]) + ".")
    if grupos["direcao"]:
        partes.append(" Mesma direção nas sementes, não demonstrado (IC inclui zero, mas a "
                      "diferença tem o mesmo sinal em cada semente): "
                      + "; ".join(grupos["direcao"]) + ".")
    if grupos["empate"]:
        partes.append(" Sem diferença detectável (IC inclui zero): " + "; ".join(grupos["empate"])
                      + ".")
    partes.append(f" Contra o v1 (rota composta), AUROC da rota: com 500 "
                  f"{_comparacao(av, REF, 'v1', 'auroc_rota')}; com 1.000 "
                  f"{_comparacao(av, 'v2', 'v1', 'auroc_rota')}. Os dois ICs se sobrepõem: "
                  "isso não mostra que \"com 500 não separava e com 1.000 separa\".")
    return "".join(partes)


def _leitura_degrau(v: dict) -> str:
    """O ultimo degrau da rota lido pelo IC: sobe, ou ausencia de evidencia (nao plato)."""
    g, f = v["degrau"], v["faixa"]
    lo, hi = g["ic95"]
    ic = f"(IC {_f(lo, 3, True)} a {_f(hi, 3, True)})"
    if lo > 0:
        if lo < LIMITE_ZERO:
            return (f"No último degrau ({g['de']} → {g['para']}) a rota sobe no limite {ic}: o "
                    f"IC exclui zero por menos de {_f(LIMITE_ZERO, 2)}. ")
        return (f"No último degrau ({g['de']} → {g['para']}) a rota ainda sobe de forma "
                f"detectável {ic}. ")
    if hi < 0:
        if hi > -LIMITE_ZERO:
            return (f"No último degrau ({g['de']} → {g['para']}) a rota cai no limite {ic}: o "
                    f"IC exclui zero por menos de {_f(LIMITE_ZERO, 2)}. ")
        return (f"No último degrau ({g['de']} → {g['para']}) a rota cai de forma detectável "
                f"{ic}: mais fotos do mesmo sorteio pioraram a rota nesse degrau. ")
    return (f"Só no último degrau ({g['de']} → {g['para']}) o ganho não é demonstrado: o IC "
            f"({_f(lo, 3, True)} a {_f(hi, 3, True)}) inclui zero mas também ganhos de até "
            f"{_f(hi, 3, True)}, então é ausência de evidência, não platô; o ganho de "
            f"{f['de']} a {f['para']} fotos, acima, é o que está demonstrado. ")


def rotulagem_dirigida(cv: dict, av: dict, ct: dict) -> str:
    """O que a curva e as contagens MEDIDAS dizem sobre rotular eletromecanico, display_apagado
    e outro de proposito (cada frase condicionada a um IC ou a uma contagem)."""
    var = cv["variacao"]

    def faixa(m):
        f = var[m]["faixa"]
        return (f"{_f(f['delta'], 3, True)} de {f['de']} para {f['para']} fotos (IC "
                f"{_f(f['ic95'][0], 3, True)} a {_f(f['ic95'][1], 3, True)})")

    def degrau(m):
        g = var[m]["degrau"]
        return (f"{_f(g['delta'], 3, True)} no último degrau, {g['de']} → {g['para']} (IC "
                f"{_f(g['ic95'][0], 3, True)} a {_f(g['ic95'][1], 3, True)})")

    def sobe(m, parte):
        return var[m][parte]["ic95"][0] > 0

    rc = ct["raras_por_categoria"]
    taxa = rc[list(RARAS)].div(rc["rotuladas"], axis=0)
    t = cv["tabela"]
    el_tr = int(ct["treino_classe"].filter(like="eletromecanico").sum())
    el_te = int(ct["eletro_por_split"]["teste"])
    partes = [
        f"**Rota e legível:** AUROC da rota {faixa('auroc_rota')} e {degrau('auroc_rota')}; "
        f"AUROC de legível {faixa('auroc_legivel')} e {degrau('auroc_legivel')}. "
        + _leitura_degrau(var["auroc_rota"]),
        f"**Eletromecânico:** {el_tr} fotos no treino, {el_te} no teste; recall de cena no v2 "
        f"{_vic(av, 'v2', 'cena_recall_eletromecanico', pct=True)}. Na curva (de "
        f"{_f(t['eletro_treino'].iloc[0], 0)} para {_f(t['eletro_treino'].iloc[-1], 0)} "
        f"eletromecânicos no treino, em média) o recall variou {faixa('recall_eletromecanico')}"
        + ("; o recall subiu com o tamanho do treino (que trouxe junto mais eletromecânicos) "
           "dentro da faixa medida. " if sobe("recall_eletromecanico", "faixa") else
           "; a curva não mostra efeito detectável do tamanho do treino (e do número de "
           "eletromecânicos que vem com ele) sobre o recall. "),
    ]
    if "eletromecanico" in taxa.index and "comum" in taxa.index:
        partes.append(
            f"No sorteio, a categoria \"eletromecanico\" (previsão do v1) rendeu "
            f"{_p(taxa.loc['eletromecanico', 'eletromecanico'])} de eletromecânicos "
            f"({rc.loc['eletromecanico', 'eletromecanico']} de "
            f"{rc.loc['eletromecanico', 'rotuladas']}), contra "
            f"{_p(taxa.loc['comum', 'eletromecanico'])} na \"comum\"; o pool tem "
            f"{rc.loc['eletromecanico', 'pool']} fotos nessa categoria, "
            f"{rc.loc['eletromecanico', 'rotuladas']} já rotuladas. Dirigir a rotulagem por ela "
            "traz mais eletromecânicos por foto; se isso sobe o recall não está medido aqui. ")
    for m in ("display_apagado", "outro"):
        tot, tr = int(rc[m].sum()), int(ct["treino_motivo"].get(m, 0))
        melhor = taxa[m].idxmax()
        partes.append(
            f"**{m}:** {tot} foto(s) em todos os rótulos ({tr} no treino), fora da cabeça de "
            "motivo; a curva não mede nada sobre esta classe. "
            + (f"A categoria de maior rendimento ({melhor}) deu {_p(taxa.loc[melhor, m])} "
               f"({rc.loc[melhor, m]} de {rc.loc[melhor, 'rotuladas']}, ~1 a cada "
               f"{round(1 / taxa.loc[melhor, m])} fotos rotuladas; taxa de poucas ocorrências, "
               "incerta): nenhuma categoria do sorteio passa disso; juntar exemplos dela pede "
               "outro critério de busca, que estes dados não testam. "
               if tot else "Nenhuma ocorrência nos rótulos atuais. "))
    return "".join(partes)


# ---------------------------------------------------------------- main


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
    cv = curva_aprendizado(d)
    d.update(referencia_motivo(ct, _vetores(d["rot"]["teste"])))
    d["dirigida"] = rotulagem_dirigida(cv, av, ct)
    d["antes_depois"] = antes_depois(av) if REF in av["ponto"] else ""
    ex = d["ex"]
    tempos = {"mediana": float(ex["segundos_estagio2"].median()),
              "total": float(ex["segundos_estagio2"].sum()), "execucoes": len(ex)}
    ref_pontos = None
    if REF in av["sementes"]:
        ref_pontos = {m: (d["referencia"]["n_treino"],
                          [x.get(k, np.nan) for x in av["sementes"][REF]])
                      for m, k in (("auroc_rota", "auroc_rota"),
                                   ("auroc_legivel", "auroc_legivel"),
                                   ("recall_eletromecanico", "cena_recall_eletromecanico"))}
    graficos(av, cv, args.saida, ref_pontos)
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
                  "variacao": cv["variacao"]},
        "contagens": {"por_split": ct["por_split"].to_dict(), "motivo": ct["motivo"].to_dict(),
                      "raras_por_categoria": ct["raras_por_categoria"].to_dict()},
        "paridade_v1": d["paridade_v1"], "reprodutibilidade": d["reprodutibilidade"],
        "referencia": d["referencia"],
        "tempos": tempos,
    })
    (args.saida / "relatorio.md").write_text(texto(d, av, cv, ct, tempos), encoding="utf-8")
    print(d["antes_depois"])
    print(d["dirigida"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
