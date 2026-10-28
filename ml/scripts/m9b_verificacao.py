"""M9b: o display confirma a leitura declarada? Mesmas 150 fotos do spike M9.

    cd ml
    uv run --group ocr python scripts/m9b_verificacao.py extrair    # EasyOCR nas 150 (retoma)
    uv run --group ocr python scripts/m9b_verificacao.py avaliar    # limiares, metricas, CSV

`extrair` grava, por foto, as linhas de texto com as probabilidades do reconhecedor em
`ml/artifacts/m9b_linhas/` (fora do git), uma foto por arquivo: se o processo cair, a proxima
execucao continua de onde parou. `avaliar` so le esse cache.

Gabarito: --gabarito ou M9_GABARITO (padrao: reports/ocr_gabarito.csv, fora do git).
Fotos: --base ou M9_BASE (padrao: "Base cliente/" na raiz do repo).
O resultado por foto (`reports/ocr_verificacao_por_foto.csv`) tem leitura real e fica fora do
git; so `reports/ocr_verificacao_metricas.csv` (agregado) e versionado.
"""

from __future__ import annotations

import argparse
import math
import os
import pickle
import random
import time
from pathlib import Path

import cv2
import numpy as np
import pandas as pd

from mlinsp import ocr
from mlinsp import verificacao as v

RAIZ = Path(__file__).resolve().parents[2]
REPORTS = RAIZ / "ml" / "reports"
CACHE = RAIZ / "ml" / "artifacts" / "m9b_linhas"
POR_FOTO = REPORTS / "ocr_verificacao_por_foto.csv"
METRICAS = REPORTS / "ocr_verificacao_metricas.csv"
VARIANTES = ("recorte", "foto")
SEMENTE = 2026


def _base(arg: str | None) -> Path:
    return Path(arg or os.environ.get("M9_BASE") or RAIZ / "Base cliente")


def _gabarito(arg: str | None) -> pd.DataFrame:
    caminho = Path(arg or os.environ.get("M9_GABARITO") or REPORTS / "ocr_gabarito.csv")
    return pd.read_csv(caminho, dtype=str, keep_default_na=False)


def _caminho(base: Path, arquivo: str) -> Path:
    return base / "_".join(arquivo.split("_")[:4]) / arquivo


def _rgb(caminho: Path) -> np.ndarray:
    img = cv2.imread(str(caminho), cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError(f"imagem invalida: {caminho}")
    return cv2.cvtColor(img, cv2.COLOR_BGR2RGB)


def _recorte_ampliado(rgb: np.ndarray, caixa) -> np.ndarray:
    """O mesmo recorte do M9 (`LeitorEasyOCR.candidatos_recorte`): margem 10%, 64 px de altura."""
    rec = ocr.recortar_caixa(rgb, caixa)
    escala = max(1.0, 64 / rec.shape[0])
    if escala > 1.0:
        rec = cv2.resize(rec, None, fx=escala, fy=escala, interpolation=cv2.INTER_CUBIC)
    return rec


def extrair(args) -> None:
    import torch

    torch.set_num_threads(args.threads)
    base = _base(args.base)
    gab = _gabarito(args.gabarito)
    CACHE.mkdir(parents=True, exist_ok=True)
    pendentes = [r for r in gab.itertuples() if not (CACHE / f"{r.id_amostra}.pkl").exists()]
    print(f"{len(gab) - len(pendentes)} no cache, {len(pendentes)} pendentes", flush=True)
    if not pendentes:
        return
    leitor = v.LeitorLinhas()
    for r in pendentes:
        rgb = _rgb(_caminho(base, r.arquivo))
        saida = {}
        t0 = time.perf_counter()
        saida["recorte"] = leitor.linhas(_recorte_ampliado(rgb, ocr.ler_caixa(r.recorte)),
                                         imagem_toda=True)
        t1 = time.perf_counter()
        saida["foto"] = leitor.linhas(rgb)
        t2 = time.perf_counter()
        saida["segundos"] = {"recorte": t1 - t0, "foto": t2 - t1}
        tmp = CACHE / f"{r.id_amostra}.pkl.tmp"
        with open(tmp, "wb") as f:
            pickle.dump(saida, f)
        tmp.rename(CACHE / f"{r.id_amostra}.pkl")  # atomico: arquivo parcial nunca vira cache
        print(f"#{r.id_amostra} {t1 - t0:.2f}s {t2 - t1:.2f}s", flush=True)


def conferir_extracao(args) -> None:
    """Sanidade: a leitura gulosa das linhas bate com o `readtext` do EasyOCR (allowlist do M9)?"""
    import torch

    torch.set_num_threads(args.threads)
    base = _base(args.base)
    gab = _gabarito(args.gabarito).head(args.n)
    leitor = v.LeitorLinhas()
    iguais = total = 0
    for r in gab.itertuples():
        rec = _recorte_ampliado(_rgb(_caminho(base, r.arquivo)), ocr.ler_caixa(r.recorte))
        nossos = sorted(lin.texto for lin in leitor.linhas(rec))
        deles = sorted(t for _, t, _ in leitor.reader.readtext(rec, allowlist=ocr.WHITELIST))
        iguais += nossos == deles
        total += 1
    print(f"recorte: linhas iguais ao readtext em {iguais}/{total} fotos")


def _carregar_cache(ids) -> dict:
    faltam = [i for i in ids if not (CACHE / f"{i}.pkl").exists()]
    if faltam:
        raise SystemExit(f"{len(faltam)} fotos sem cache (rode `extrair`): {faltam[:5]}...")
    cache = {}
    for i in ids:
        with open(CACHE / f"{i}.pkl", "rb") as f:
            cache[i] = pickle.load(f)
    return cache


def _casos(gab: pd.DataFrame) -> pd.DataFrame:
    """Uma linha por (foto, declarado): o declarado real e as divergencias sinteticas."""
    linhas = []
    for r in gab.itertuples():
        linhas.append({"id_amostra": r.id_amostra, "grupo": r.conferencia, "tipo": "real",
                       "declarado": v.normalizar(r.posicao_lida)})
        if r.conferencia != "confere":
            continue
        for tipo in v.TIPOS_PERTURBACAO:
            rng = random.Random(f"{SEMENTE}-{r.id_amostra}-{tipo}")
            novo = v.perturbar(r.posicao_lida, tipo, rng)
            if novo is not None:
                linhas.append({"id_amostra": r.id_amostra, "grupo": "sintetica", "tipo": tipo,
                               "declarado": novo})
    return pd.DataFrame(linhas)


def _limiares(casos: pd.DataFrame, ids_selecao: set, chave: str) -> tuple[float, float]:
    sel = casos[casos["id_amostra"].isin(ids_selecao)]
    neg = sel[(sel["grupo"] == "sintetica") & sel["tipo"].isin(v.NAO_COMPATIVEIS)]
    pos = sel[(sel["grupo"] == "confere") & (sel["tipo"] == "real")]
    t_conf = v.limiar_confirma(list(neg[f"score_{chave}"]))
    t_contra = min(v.limiar_contradiz(list(pos[f"score_{chave}"])), t_conf)
    return t_conf, t_contra


def _taxas(decisoes: pd.Series) -> dict:
    n = len(decisoes)
    saida = {"n": n}
    for d in v.DECISOES:
        k = int((decisoes == d).sum())
        lo, hi = ocr.wilson(k, n)
        saida[f"{d}_n"] = k
        saida[d] = k / n if n else math.nan
        saida[f"{d}_ic95_inf"], saida[f"{d}_ic95_sup"] = lo, hi
    return saida


def _teto(casos: pd.DataFrame, chave: str) -> list[dict]:
    """Cobertura de "confirma" nas 85 se o limiar fosse escolhido nelas mesmas (otimista), para
    alguns niveis de falso "confirma" tolerado nas sinteticas nao-compativeis."""
    pos = casos[(casos["grupo"] == "confere") & (casos["tipo"] == "real")][f"score_{chave}"]
    neg = casos[(casos["grupo"] == "sintetica") & casos["tipo"].isin(v.NAO_COMPATIVEIS)][f"score_{chave}"]
    neg = np.sort(neg.to_numpy())[::-1]
    linhas = []
    for tolerado in (0.0, 0.01, 0.05):
        k = math.floor(tolerado * len(neg))  # quantos negativos podem passar
        limiar = float(np.nextafter(neg[k], math.inf)) if k < len(neg) else -math.inf
        cobertos = int((pos >= limiar).sum())
        lo, hi = ocr.wilson(cobertos, len(pos))
        linhas.append({"chave": chave, "falso_confirma_tolerado": tolerado,
                       "falso_confirma_n": int((neg >= limiar).sum()), "n_negativos": len(neg),
                       "limiar": limiar, "confirma_n": cobertos, "n": len(pos),
                       "confirma": cobertos / len(pos), "ic95_inf": lo, "ic95_sup": hi})
    return linhas


# Regra declarada antes da medida (v1) e a correcao de formato feita depois de ver o resultado
# (v2: a leitura ocupa pelo menos 4 posicoes no display). A v2 e a posteriori: otimista.
REGRAS = {"v1": 1, "v2": 4}


def avaliar(args) -> None:
    gab = _gabarito(args.gabarito)
    cache = _carregar_cache(list(gab["id_amostra"]))
    casos = _casos(gab)
    pares = list(zip(casos["id_amostra"], casos["declarado"]))
    chaves = [(regra, variante) for regra in REGRAS for variante in VARIANTES]
    for regra, variante in chaves:
        chave, minimo = f"{regra}_{variante}", REGRAS[regra]
        evs = [v.evidencia(cache[i][variante], d, minimo) for i, d in pares]
        casos[f"score_{chave}"] = [e.score for e in evs]
        casos[f"compat_{chave}"] = [e.alguma_compativel for e in evs]
        casos[f"leitura_{chave}"] = [e.ha_leitura for e in evs]
        casos[f"decimal_colado_{chave}"] = [e.decimal_colado for e in evs]
        casos[f"discreto_{chave}"] = [v.decidir_discreto(cache[i][variante], d, minimo)
                                      for i, d in pares]

    confere = sorted(gab.loc[gab["conferencia"] == "confere", "id_amostra"], key=int)
    ordem = confere[:]
    random.Random(SEMENTE).shuffle(ordem)
    dobras = [set(ordem[: len(ordem) // 2]), set(ordem[len(ordem) // 2:])]
    todos = set(confere)

    limiares, teto = [], []
    for regra, variante in chaves:
        chave = f"{regra}_{variante}"

        def decidir_com(linhas: pd.DataFrame, t_conf: float, t_contra: float,
                        chave: str = chave) -> list[str]:
            return [v.decidir(v.Evidencia(s, c, l), t_conf, t_contra) for s, c, l in
                    zip(linhas[f"score_{chave}"], linhas[f"compat_{chave}"],
                        linhas[f"leitura_{chave}"])]

        # Validacao cruzada em 2 dobras nas 85: limiar escolhido numa dobra, medido na outra.
        oof = pd.Series(index=casos.index, dtype=object)
        for k, medir in enumerate(dobras):
            t_conf, t_contra = _limiares(casos, todos - medir, chave)
            limiares.append({"regra": regra, "variante": variante, "selecao": f"dobra_{k + 1}",
                             "n_fotos_selecao": len(todos - medir), "limiar_confirma": t_conf,
                             "limiar_contradiz": t_contra})
            alvo = casos["id_amostra"].isin(medir)
            oof[alvo] = decidir_com(casos[alvo], t_conf, t_contra)
        casos[f"ctc_cv_{chave}"] = oof
        # Limiar escolhido nas 85 inteiras: aplicado as 7 discrepancias e 58 ilegiveis (fora da
        # selecao) e, como referencia otimista, as proprias 85.
        t_conf, t_contra = _limiares(casos, todos, chave)
        limiares.append({"regra": regra, "variante": variante, "selecao": "todas_85",
                         "n_fotos_selecao": len(todos), "limiar_confirma": t_conf,
                         "limiar_contradiz": t_contra})
        casos[f"ctc_tudo_{chave}"] = decidir_com(casos, t_conf, t_contra)
        teto += _teto(casos, chave)

    linhas = []
    for regra, variante in chaves:
        chave = f"{regra}_{variante}"
        for metodo, coluna, grupos in (
            ("ctc_cv", f"ctc_cv_{chave}", ("confere", "sintetica")),
            ("ctc_limiar_85", f"ctc_tudo_{chave}", ("confere", "sintetica", "diverge", "ilegivel")),
            ("discreto", f"discreto_{chave}", ("confere", "sintetica", "diverge", "ilegivel")),
        ):
            base = {"regra": regra, "variante": variante, "metodo": metodo}
            for grupo in grupos:
                g = casos[casos["grupo"] == grupo]
                for tipo, gt in (g.groupby("tipo", sort=False) if grupo == "sintetica"
                                 else [("real", g)]):
                    linhas.append({**base, "grupo": grupo, "tipo": tipo, **_taxas(gt[coluna])})
            sint = casos[(casos["grupo"] == "sintetica") & casos["tipo"].isin(v.NAO_COMPATIVEIS)]
            linhas.append({**base, "grupo": "sintetica", "tipo": "nao_compativeis",
                           **_taxas(sint[coluna])})
    tab = pd.DataFrame(linhas)
    tab.to_csv(METRICAS, index=False, float_format="%.4f")
    lim = pd.DataFrame(limiares)
    lim.to_csv(REPORTS / "ocr_verificacao_limiares.csv", index=False, float_format="%.4f")
    tt = pd.DataFrame(teto)
    tt.to_csv(REPORTS / "ocr_verificacao_teto.csv", index=False, float_format="%.4f")

    casos.merge(gab[["id_amostra", "cena", "obs"]], on="id_amostra").to_csv(POR_FOTO, index=False)

    seg = pd.DataFrame([cache[i]["segundos"] for i in cache])
    with pd.option_context("display.width", 220, "display.max_columns", 30, "display.max_rows", 300):
        print(lim.round(4).to_string(index=False))
        cols = ["regra", "variante", "metodo", "grupo", "tipo", "n", "confirma_n", "confirma",
                "confirma_ic95_sup", "contradiz_n", "contradiz", "inconclusivo_n"]
        print(tab[cols].round(3).to_string(index=False))
        print(tt.round(3).to_string(index=False))
        print("segundos por foto p50:", seg.median().round(3).to_dict(),
              "p95:", seg.quantile(0.95).round(3).to_dict())
        d = casos[casos["grupo"] == "diverge"]
        for regra, variante in chaves:
            print(regra, variante, "decimal colado sinalizado nas 7 divergencias:",
                  int(d[f"decimal_colado_{regra}_{variante}"].sum()))
    print(f"por foto -> {POR_FOTO} (fora do git); agregado -> {METRICAS}")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--base", help='pasta com os lotes (padrao: M9_BASE ou "Base cliente/")')
    p.add_argument("--gabarito", help="gabarito do M9 (padrao: M9_GABARITO ou reports/ocr_gabarito.csv)")
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("extrair")
    a.add_argument("--threads", type=int, default=1)
    a.set_defaults(fn=extrair)
    c = sub.add_parser("conferir-extracao")
    c.add_argument("--threads", type=int, default=1)
    c.add_argument("--n", type=int, default=20)
    c.set_defaults(fn=conferir_extracao)
    b = sub.add_parser("avaliar")
    b.set_defaults(fn=avaliar)
    args = p.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
