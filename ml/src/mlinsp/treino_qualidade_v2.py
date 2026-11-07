"""Treino do qualidade@v2 (esquema v2.2) e da curva de aprendizado, com retomada.

    uv run python -m mlinsp.treino_qualidade_v2 --base "../Base cliente" \
        --exportacao artifacts/heuristicas_exportacao.csv [--etapas principal lab2 curva]

Execucoes (todas com o estagio 1 do M7 reaproveitado por semente, ver `qualidade_v2`):
- principal: treino v2 inteiro, sementes da Config (0, 1, 2), e a primeira semente de novo
  do zero (prova de reprodutibilidade: logits iguais);
- lab2: treino v2 + os 163 rotulos humanos do treino do Lab 2 mapeados
  (`qualidade_v2.rotulos_lab2_mapeados`), mesmas sementes;
- curva: subamostras aninhadas e estratificadas (cena x legivel) do treino v2 nas --fracoes,
  --sorteios sorteios x as sementes; a fracao 1 e a execucao principal.
Tambem grava os logits do qualidade@v1 (rodada do M7, semente exportada) na validacao e no
teste, e os rotulos de cada conjunto sem leitura (para o relatorio).

Saidas: `reports/qualidade_v2/execucoes.csv` e `desenho.json` (versionados) e
`artifacts/qualidade_v2/` (fora do git: logits, rotulos por foto). Rodar de novo continua de
onde parou; um execucoes.csv de outro desenho e recusado.
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import numpy as np
import pandas as pd
import torch
from sklearn.metrics import roc_auc_score

from mlinsp import curva_aprendizado as curva
from mlinsp import modelo, qualidade
from mlinsp import qualidade_v2 as q2
from mlinsp.relatorio_heuristicas import ler_exportacao

SPLITS = ("treino", "validacao", "teste")
SEMENTE_SORTEIO = 20261107
VERSAO_DESENHO = 1
CONSOLIDADOS = ("piloto/saida_adjudicada/piloto_consolidado.csv",
                "principal/saida/principal_consolidado.csv")
CHAVE_LINHA = ["variante", "n", "sorteio", "semente", "repeticao"]


def dados(args) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, dict]:
    """(base particionada, rotulos v2 com split/caminho/peso, amostra, contagens). Foto
    rotulada sem split (removida por vazamento na particao) sai e e contada."""
    part = qualidade.base_particionada(args.base)
    rot = q2.ler_rotulos_v2([args.rotulador_v2 / c for c in CONSOLIDADOS])
    amostra = pd.read_csv(args.rotulador_v2 / "amostra.csv", dtype=str).set_index("arquivo")
    faltam = rot.index.difference(part.index)
    if len(faltam):
        raise SystemExit(f"{len(faltam)} fotos rotuladas fora do manifesto da base")
    rot = rot.drop(columns="lote").join(part[["caminho", "lote", "split"]])
    sem_split = int(rot["split"].isna().sum())
    rot = rot[rot["split"].notna()].copy()
    rot["categoria"] = amostra.loc[rot.index, "categoria"]
    rot["peso"] = np.nan
    for s in ("validacao", "teste"):
        sel = rot["split"] == s
        rot.loc[sel, "peso"] = q2.pesos_amostrais(rot[sel], amostra)
    return part, rot, amostra, {"sem_split_removidas": sem_split}


def lab2_treino(args, part: pd.DataFrame, rot_v2: pd.DataFrame) -> pd.DataFrame:
    """Rotulos do Lab 2 do TREINO, mapeados; fora as fotos que tambem estao no v2."""
    lab = qualidade.rotulos_humanos(args.repo, args.rotulos_lab2)
    lab = lab.join(part[["caminho", "lote", "split"]], how="inner")
    lab = lab[(lab["split"] == "treino") & ~lab.index.isin(rot_v2.index)]
    return q2.rotulos_lab2_mapeados(lab).join(lab[["caminho", "lote", "split"]])


def chave_desenho(cfg, sint, rot: pd.DataFrame, lab: pd.DataFrame, device_tipo: str):
    comp = {
        "versao": VERSAO_DESENHO,
        "config": curva._cfg_sem_sementes(cfg),
        "sintetico": curva._sha(sint.fontes),
        "rotulos_v2": curva._sha(rot[["split", "cena", "legivel", "motivo"]]
                                 .reset_index().astype(str).values.tolist()),
        "rotulos_lab2": curva._sha(lab[["cena", "legivel"]].reset_index().astype(str)
                                   .values.tolist()),
        "semente_sorteio": SEMENTE_SORTEIO,
        "device": device_tipo,
    }
    return curva._sha(comp), comp


def plano(etapas, sementes, n_total: int, n_lab2: int, fracoes, sorteios, feitas: set):
    p = []
    if "principal" in etapas:
        p += [("v2", n_total, 0, s, False) for s in sementes]
        p += [("v2", n_total, 0, sementes[0], True)]
    if "lab2" in etapas:
        p += [("v2+lab2", n_total + n_lab2, 0, s, False) for s in sementes]
    if "curva" in etapas:
        tamanhos = sorted({round(f * n_total) for f in fracoes if f < 1})
        p += [("v2", n, d, s, False) for d in range(sorteios) for n in tamanhos for s in sementes]
    return [x for x in p if x not in feitas]


def nome_execucao(variante, n, sorteio, semente, repeticao) -> str:
    return f"{variante}_n{n}_d{sorteio}_s{semente}" + ("_rep" if repeticao else "")


def logits_v1(args, imgs: dict, device) -> dict:
    """qualidade@v1: a semente exportada da rodada do M7, sem temperatura (o relatorio aplica)."""
    contrato = json.loads((args.artefatos / "qualidade@v1.json").read_text())
    m = modelo.ModeloTriagem(pretreinado=False)
    m.load_state_dict(torch.load(args.artefatos / "m7" / contrato["rodada"]
                                 / f"modelo_s{contrato['semente']}.pt", weights_only=True))
    return {s: qualidade.prever(m, imgs[s], device) for s in ("validacao", "teste")}


def executar(args) -> None:
    cfg = qualidade.Config(sementes=tuple(args.sementes))
    torch.set_num_threads(args.threads)
    device = modelo.escolher_device()
    curva._checar_device(device)
    dir_art, dir_rep = args.artefatos / "qualidade_v2", args.saida
    dir_art.mkdir(parents=True, exist_ok=True)
    dir_rep.mkdir(parents=True, exist_ok=True)
    arq_csv = dir_rep / "execucoes.csv"
    t0 = time.perf_counter()

    part, rot, _, cont = dados(args)
    lab = lab2_treino(args, part, rot)
    p_ruim = ler_exportacao(args.exportacao)["p_ruim"]
    sint = qualidade.conjunto_sintetico(part, p_ruim, cfg.n_fontes_sinteticas,
                                        cfg.semente_sintetico, cache=args.artefatos / "m7")
    chave, comp = chave_desenho(cfg, sint, rot, lab, device.type)
    ant = curva.ler_execucoes(arq_csv, chave)
    feitas = {(v, int(n), int(d), int(s), bool(r)) for v, n, d, s, r in
              ant[CHAVE_LINHA].itertuples(index=False)} if len(ant) else set()
    conj = {s: rot[rot["split"] == s] for s in SPLITS}
    print(f"rotuladas: { {s: len(d) for s, d in conj.items()} } + Lab 2 {len(lab)}; device "
          f"{device.type}; desenho {chave}", flush=True)

    imgs = {s: qualidade.carregar_lote(list(d["caminho"])) for s, d in conj.items()}
    img_lab = qualidade.carregar_lote(list(lab["caminho"]))
    alvos = {s: q2.alvos_v2(d) for s, d in conj.items()}
    y_rep_va = q2.y_reprovar(conj["validacao"])
    for s in ("validacao", "teste"):
        cols = ["lote", "categoria", "peso", "cena", "legivel", "motivo"]
        conj[s][cols].to_csv(dir_art / f"rotulos_{s}_{chave}.csv")
    arq_v1 = dir_art / f"logits_v1_{chave}.npz"
    if not arq_v1.exists():
        lv1 = logits_v1(args, imgs, device)
        np.savez(arq_v1, **{f"{s}_{k}": v for s, d in lv1.items() for k, v in d.items()})
    qualidade.salvar_json(dir_rep / "desenho.json", {
        "chave": chave, **comp, **cont,
        "particao": {s: {"lotes": sorted(map(str, d["lote"].unique())), "fotos": len(d)}
                     for s, d in conj.items()},
        "lab2_treino": {"fotos": len(lab),
                        "cena": lab["cena"].fillna("sem alvo").value_counts().to_dict(),
                        "legivel": lab["legivel"].map(
                            lambda v: "sem alvo" if pd.isna(v) else str(int(v)))
                        .value_counts().to_dict()},
        "rodada_v1": json.loads((args.artefatos / "qualidade@v1.json").read_text())["rodada"]})

    fazer = plano(args.etapas, list(cfg.sementes), len(conj["treino"]), len(lab), args.fracoes,
                  args.sorteios, feitas)
    print(f"{len(fazer)} execucoes a fazer ({len(feitas)} ja no csv); preparo "
          f"{time.perf_counter() - t0:.0f} s", flush=True)
    ck = {}
    for variante, n, sorteio, seed, rep in fazer:
        if seed not in ck:
            ck[seed] = curva.estagio1_reaproveitado(seed, cfg, sint, device, args.artefatos / "curva")
            print(f"estagio 1 semente {seed}: chave {ck[seed]['chave']}", flush=True)
        t = time.perf_counter()
        if variante == "v2+lab2":
            img_tr = torch.cat([imgs["treino"], img_lab])
            rot_tr = pd.concat([conj["treino"][["cena", "legivel", "motivo"]],
                                lab[["cena", "legivel", "motivo"]]])
        else:
            pos = q2.subconjunto(conj["treino"], n, sorteio, SEMENTE_SORTEIO)
            img_tr, rot_tr = imgs["treino"][pos], conj["treino"].iloc[pos]
        m, g, hist = curva.restaurar(ck[seed], device)
        q2.adaptar_cabecas(m)
        m, hist = q2.estagio2_v2(m, g, hist, cfg, sint, img_tr, q2.alvos_v2(rot_tr),
                                 imgs["validacao"], alvos["validacao"], y_rep_va, device)
        lg = {s: qualidade.prever(m, imgs[s], device) for s in ("validacao", "teste")}
        dur = time.perf_counter() - t
        nome = nome_execucao(variante, n, sorteio, seed, rep)
        np.savez(dir_art / f"logits_{chave}_{nome}.npz",
                 **{f"{s}_{k}": v for s, d in lg.items() for k, v in d.items()})
        sc = q2.scores_v2(lg["teste"])
        y_te = q2.y_reprovar(conj["teste"])
        ok = ~np.isnan(alvos["teste"]["legivel"])
        linha = {
            "chave_desenho": chave, "variante": variante, "n": n, "sorteio": sorteio,
            "semente": seed, "repeticao": rep, "chave_estagio1": ck[seed]["chave"],
            "n_cena": json.dumps({str(k): int(v) for k, v in
                                  rot_tr["cena"].fillna("sem_alvo").value_counts().items()}),
            "melhor_epoca_2": hist["melhor_epoca_2"], "epocas_2": len(hist["estagio2_perda"]),
            "val_perda": round(hist["melhor_val_perda"], 5),
            "val_auroc_rota": round(hist["estagio2_val_auroc_rota"][hist["melhor_epoca_2"] - 1], 5),
            # informativo, sem peso amostral (o relatorio recalcula tudo com peso e IC)
            "teste_auroc_rota_sem_peso": round(float(roc_auc_score(y_te, sc["p_reprovar"])), 5),
            "teste_auroc_legivel_sem_peso": round(float(roc_auc_score(
                alvos["teste"]["legivel"][ok].astype(int), sc["p_legivel"][ok])), 5),
            "segundos_estagio2": round(dur, 1),
        }
        curva.anexar_linha(arq_csv, linha)
        qualidade.salvar_json(dir_art / f"hist_{chave}_{nome}.json", hist)
        del m
        if device.type == "mps":
            torch.mps.empty_cache()
        print(f"{nome}: {dur:.0f} s, epoca {linha['melhor_epoca_2']}/{linha['epocas_2']}, "
              f"AUROC rota teste {linha['teste_auroc_rota_sem_peso']:.3f}, legivel "
              f"{linha['teste_auroc_legivel_sem_peso']:.3f}", flush=True)
    print(f"fim: {time.perf_counter() - t0:.0f} s", flush=True)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--base", type=Path, required=True)
    ap.add_argument("--exportacao", type=Path, required=True)
    ap.add_argument("--rotulador-v2", type=Path, default=None,
                    help="pasta _rotulador_v2 (padrao: <base>/_rotulador_v2)")
    ap.add_argument("--repo", type=Path, default=Path(".."))
    ap.add_argument("--rotulos-lab2", type=Path, default=Path("../lab-02/rotulos/rotulos.csv"))
    ap.add_argument("--saida", type=Path, default=Path("reports/qualidade_v2"))
    ap.add_argument("--artefatos", type=Path, default=Path("artifacts"))
    ap.add_argument("--etapas", nargs="+", default=["principal", "lab2", "curva"],
                    choices=["principal", "lab2", "curva"])
    ap.add_argument("--sementes", type=int, nargs="+", default=list(qualidade.Config.sementes))
    ap.add_argument("--fracoes", type=float, nargs="+", default=[0.25, 0.5, 0.75])
    ap.add_argument("--sorteios", type=int, default=3)
    ap.add_argument("--threads", type=int, default=4,
                    help="threads de CPU do torch (o treino roda no MPS; a CPU e dividida)")
    args = ap.parse_args(argv)
    args.rotulador_v2 = args.rotulador_v2 or args.base / "_rotulador_v2"
    executar(args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
