"""Treino do qualidade@v2 (esquema v2.2) e da curva de aprendizado, com retomada.

    uv run python -m mlinsp.treino_qualidade_v2 --base "../Base cliente" \
        --exportacao artifacts/heuristicas_exportacao.csv [--etapas principal lab2 curva]

Execucoes (todas com o estagio 1 do M7 reaproveitado por semente, ver `qualidade_v2`):
- principal: treino v2 inteiro, sementes da Config (0, 1, 2), e a primeira semente de novo
  do zero (prova de reprodutibilidade: logits iguais);
- lab2: treino v2 + os 163 rotulos humanos do treino do Lab 2 mapeados
  (`qualidade_v2.rotulos_lab2_mapeados`), mesmas sementes;
- curva: subamostras aninhadas e estratificadas (cena x legivel) do treino v2 nas --fracoes,
  --sorteios sorteios x as sementes; a fracao 1 e a execucao principal;
- referencia: o modelo de um conjunto de rotulos anterior (--referencia, padrao o principal de
  500 arquivado em 07/11), treinado de novo com o MESMO protocolo daquela rodada (treino e
  parada nos conjuntos dela) e avaliado na validacao e no teste atuais, para comparar antes e
  depois pareado nas mesmas fotos. Os pesos de 07/11 nao foram gravados, so os logits; o
  retreino e conferido contra eles nas fotos do teste daquela rodada
  (`max_dif_logits_referencia`, ~0 = mesmo modelo).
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
from mlinsp.dados import rotulos_lab2
from mlinsp.relatorio_heuristicas import ler_exportacao

SPLITS = ("treino", "validacao", "teste")
SEMENTE_SORTEIO = 20261107
VERSAO_DESENHO = 2
CONSOLIDADOS = ("piloto/saida_adjudicada/piloto_consolidado.csv",
                "principal/saida/principal_consolidado.csv")
# principal das primeiras 500 fotos, arquivado quando o principal chegou a 1.000, e o desenho
# em que ele foi treinado (07/11)
REFERENCIA = "principal/arquivo_500_20261107/principal_consolidado.csv"
CHAVE_REFERENCIA = "b3a7e90242ba"
VARIANTE_REF = "v2_ref"
CHAVE_LINHA = ["variante", "n", "sorteio", "semente", "repeticao"]
# retreino da semente de producao: diferenca maxima aceita para os logits gravados (no mesmo
# device o treino e deterministico; a repeticao da semente 0 deu 0.0)
TOL_REPRODUCAO = 1e-5


def dados(args) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, dict]:
    """(base particionada, rotulos v2 com split/caminho/peso, amostra, contagens). Foto
    rotulada sem split (removida por vazamento na particao) sai e e contada."""
    part = qualidade.base_particionada(args.base)
    amostra = pd.read_csv(args.rotulador_v2 / "amostra.csv", dtype=str).set_index("arquivo")
    rot, cont = rotulos_particionados(part, amostra,
                                      [args.rotulador_v2 / c for c in CONSOLIDADOS])
    return part, rot, amostra, cont


def consolidados_referencia(args) -> list[Path]:
    """Os consolidados da rodada de referencia (piloto + o principal arquivado), na MESMA
    ordem em que ela os leu: a ordem das fotos decide os lotes do treino."""
    return [args.rotulador_v2 / CONSOLIDADOS[0], args.referencia]


def rotulos_particionados(part: pd.DataFrame, amostra: pd.DataFrame,
                          consolidados: list[Path]) -> tuple[pd.DataFrame, dict]:
    rot = q2.ler_rotulos_v2(consolidados)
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
    return rot, {"sem_split_removidas": sem_split}


def lab2_treino(args, part: pd.DataFrame, rot_v2: pd.DataFrame) -> pd.DataFrame:
    """Rotulos do Lab 2 do TREINO, mapeados; fora as fotos que tambem estao no v2."""
    lab = qualidade.rotulos_humanos(args.repo, args.rotulos_lab2)
    lab = lab.join(part[["caminho", "lote", "split"]], how="inner")
    lab = lab[(lab["split"] == "treino") & ~lab.index.isin(rot_v2.index)]
    return q2.rotulos_lab2_mapeados(lab).join(lab[["caminho", "lote", "split"]])


def _sha_rotulos(rot: pd.DataFrame) -> str:
    return curva._sha(rot[["split", "cena", "legivel", "motivo"]].reset_index().astype(str)
                      .values.tolist())


def chave_desenho(cfg, sint, rot: pd.DataFrame, lab: pd.DataFrame, device_tipo: str,
                  rot_ref: pd.DataFrame | None = None, chave_ref: str | None = None):
    comp = {
        "versao": VERSAO_DESENHO,
        "config": curva._cfg_sem_sementes(cfg),
        "sintetico": curva._sha(sint.fontes),
        "rotulos_v2": _sha_rotulos(rot),
        "rotulos_lab2": curva._sha(lab[["cena", "legivel"]].reset_index().astype(str)
                                   .values.tolist()),
        "semente_sorteio": SEMENTE_SORTEIO,
        "device": device_tipo,
        "referencia": None if rot_ref is None else {"rotulos": _sha_rotulos(rot_ref),
                                                    "chave": chave_ref},
    }
    return curva._sha(comp), comp


def plano(etapas, sementes, n_total: int, n_lab2: int, fracoes, sorteios, feitas: set,
          n_ref: int | None = None):
    p = []
    if "principal" in etapas:
        p += [("v2", n_total, 0, s, False) for s in sementes]
        p += [("v2", n_total, 0, sementes[0], True)]
    if "lab2" in etapas:
        p += [("v2+lab2", n_total + n_lab2, 0, s, False) for s in sementes]
    if "curva" in etapas:
        tamanhos = sorted({round(f * n_total) for f in fracoes if f < 1})
        p += [("v2", n, d, s, False) for d in range(sorteios) for n in tamanhos for s in sementes]
    if "referencia" in etapas and n_ref:
        p += [(VARIANTE_REF, n_ref, 0, s, False) for s in sementes]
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


def dif_logits(novo: dict[str, dict[str, np.ndarray]], antigo: dict[str, np.ndarray]) -> float:
    """Maior |diferenca| entre `novo` ({conjunto: {saida: logits}}) e um npz gravado (chaves
    `<conjunto>_<saida>`). Falha se nenhuma chave casa ou se as formas diferem: comparar nada
    nao pode passar por "identico"."""
    difs = []
    for s, saidas in novo.items():
        for k, v in saidas.items():
            if f"{s}_{k}" not in antigo:
                continue
            if antigo[f"{s}_{k}"].shape != v.shape:
                raise ValueError(f"{s}_{k}: forma {v.shape} diferente da gravada "
                                 f"{antigo[f'{s}_{k}'].shape}")
            difs.append(float(np.abs(v - antigo[f"{s}_{k}"]).max()))
    if not difs:
        raise ValueError("nenhuma saida em comum com os logits gravados da referencia")
    return max(difs)


def conferir_referencia(args, m, imgs_ref: dict, n: int, seed: int, device) -> float:
    """Maior |diferenca| entre os logits do retreino e os gravados pela rodada de referencia
    (validacao e teste DELA, mesma ordem de fotos). NaN, com aviso, se a rodada nao gravou
    essa semente (o relatorio diz entao que a reproducao nao foi conferida)."""
    arq = (args.artefatos / "qualidade_v2"
           / f"logits_{args.chave_referencia}_{nome_execucao('v2', n, 0, seed, False)}.npz")
    if not arq.exists():
        print(f"AVISO: {arq.name} nao existe; reproducao da referencia NAO conferida", flush=True)
        return float("nan")
    with np.load(arq) as z:
        antigo = dict(z)
    return dif_logits({s: qualidade.prever(m, imgs_ref[s], device)
                       for s in ("validacao", "teste")}, antigo)


def preparar(args, cfg: qualidade.Config, device) -> tuple:
    """Rotulos, Lab 2, referencia, sintetico e a chave do desenho: o que `executar` e
    `modelo_producao` precisam para treinar no mesmo desenho."""
    part, rot, amostra, cont = dados(args)
    lab = lab2_treino(args, part, rot)
    rot_ref = None
    if args.referencia is not None:
        rot_ref, _ = rotulos_particionados(part, amostra, consolidados_referencia(args))
    p_ruim = ler_exportacao(args.exportacao)["p_ruim"]
    sint = qualidade.conjunto_sintetico(part, p_ruim, cfg.n_fontes_sinteticas,
                                        cfg.semente_sintetico, cache=args.artefatos / "m7")
    chave, comp = chave_desenho(cfg, sint, rot, lab, device.type, rot_ref,
                                args.chave_referencia if rot_ref is not None else None)
    return part, rot, amostra, cont, lab, rot_ref, sint, chave, comp


def semente_producao(execucoes: pd.DataFrame) -> int:
    """Semente de producao: a de menor perda de validacao no treino principal (v2 inteiro,
    sorteio 0, sem a repeticao); empate vai para a menor semente. Mesma regra da semente da
    matriz no relatorio."""
    ex = execucoes[(execucoes["variante"] == "v2") & (execucoes["sorteio"] == 0)
                   & ~execucoes["repeticao"].astype(bool)]
    ex = ex[ex["n"] == ex["n"].max()]
    if not len(ex):
        raise SystemExit("execucoes.csv sem o treino principal do v2")
    return int(ex.sort_values(["val_perda", "semente"]).iloc[0]["semente"])


def arquivo_modelo(dir_art: Path, chave: str, n: int, semente: int) -> Path:
    return dir_art / f"modelo_{chave}_v2_n{n}_s{semente}.pt"


def conferir_reproducao(dif: float, tolerancia: float = TOL_REPRODUCAO) -> None:
    """Recusa (SystemExit) se o retreino nao reproduz os logits gravados; NaN tambem recusa."""
    if not dif <= tolerancia:
        raise SystemExit(f"retreino nao reproduz os logits gravados (diferenca {dif:.3g} > "
                         f"{tolerancia}); pesos NAO gravados")


def gravar_pesos(estado: dict, destino: Path) -> bool:
    """Grava o state_dict em `destino`. Ja existindo: pesos identicos = nada a fazer (False);
    outros pesos = recusa, sem sobrescrever. True = gravado."""
    if destino.exists():
        atual = torch.load(destino, map_location="cpu", weights_only=True)
        if atual.keys() != estado.keys() or any(not torch.equal(atual[k], estado[k])
                                                for k in estado):
            raise SystemExit(f"{destino} ja existe com outros pesos; nao sobrescrito")
        return False
    torch.save(estado, destino)
    return True


def modelo_producao(args) -> None:
    """Retreina a semente de producao do v2 (desenho de reports/qualidade_v2/desenho.json),
    confere os logits de validacao e teste contra o npz gravado pela execucao principal e so
    entao grava o state_dict final em artifacts/qualidade_v2/modelo_<chave>_v2_n<n>_s<s>.pt.
    Nao toca em execucoes.csv, desenho.json, rotulos nem logits. Recusa: desenho diferente do
    versionado, diferenca de logits acima de TOL_REPRODUCAO, e um .pt existente com outros
    pesos."""
    cfg = qualidade.Config(sementes=tuple(args.sementes))
    torch.set_num_threads(args.threads)
    device = modelo.escolher_device()
    curva._checar_device(device)
    dir_art = args.artefatos / "qualidade_v2"
    desenho = json.loads((args.saida / "desenho.json").read_text())
    _, rot, _, _, _, _, sint, chave, _ = preparar(args, cfg, device)
    if chave != desenho["chave"]:
        raise SystemExit(f"desenho {chave} != o versionado {desenho['chave']}: os pesos nao "
                         "seriam os do relatorio")
    seed = semente_producao(curva.ler_execucoes(args.saida / "execucoes.csv", chave))
    conj = {s: rot[rot["split"] == s] for s in SPLITS}
    n = len(conj["treino"])
    arq_npz = dir_art / f"logits_{chave}_{nome_execucao('v2', n, 0, seed, False)}.npz"
    with np.load(arq_npz) as z:
        gravados = dict(z)
    print(f"semente de producao {seed} (menor perda de validacao); desenho {chave}; "
          f"device {device.type}", flush=True)
    imgs = {s: qualidade.carregar_lote(list(d["caminho"])) for s, d in conj.items()}
    t = time.perf_counter()
    m, g, hist = curva.restaurar(
        curva.estagio1_reaproveitado(seed, cfg, sint, device, args.artefatos / "curva"), device)
    q2.adaptar_cabecas(m)
    m, hist = q2.estagio2_v2(m, g, hist, cfg, sint, imgs["treino"], q2.alvos_v2(conj["treino"]),
                             imgs["validacao"], q2.alvos_v2(conj["validacao"]),
                             q2.y_reprovar(conj["validacao"]), device)
    dif = dif_logits({s: qualidade.prever(m, imgs[s], device) for s in ("validacao", "teste")},
                     gravados)
    print(f"retreino: {time.perf_counter() - t:.0f} s, epoca {hist['melhor_epoca_2']}; "
          f"max |logits - {arq_npz.name}| = {dif:.3g}", flush=True)
    conferir_reproducao(dif)
    destino = arquivo_modelo(dir_art, chave, n, seed)
    gravado = gravar_pesos({k: v.detach().cpu().clone() for k, v in m.state_dict().items()},
                           destino)
    print(f"{destino}: {'gravado' if gravado else 'ja existe, pesos identicos'}", flush=True)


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

    _, rot, _, cont, lab, rot_ref, sint, chave, comp = preparar(args, cfg, device)
    if rot_ref is not None:
        conj_ref = {s: rot_ref[rot_ref["split"] == s] for s in SPLITS}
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
        "rodada_v1": json.loads((args.artefatos / "qualidade@v1.json").read_text())["rodada"],
        "referencia_particao": None if rot_ref is None else {
            s: {"fotos": len(d), "principal": int((d["conjunto"] == "principal").sum())}
            for s, d in conj_ref.items()}})

    fazer = plano(args.etapas, list(cfg.sementes), len(conj["treino"]), len(lab), args.fracoes,
                  args.sorteios, feitas, len(conj_ref["treino"]) if rot_ref is not None else None)
    print(f"{len(fazer)} execucoes a fazer ({len(feitas)} ja no csv); preparo "
          f"{time.perf_counter() - t0:.0f} s", flush=True)
    ck, ref = {}, None
    for variante, n, sorteio, seed, rep in fazer:
        if seed not in ck:
            ck[seed] = curva.estagio1_reaproveitado(seed, cfg, sint, device, args.artefatos / "curva")
            print(f"estagio 1 semente {seed}: chave {ck[seed]['chave']}", flush=True)
        t = time.perf_counter()
        img_va, a_va, y_va = imgs["validacao"], alvos["validacao"], y_rep_va
        if variante == VARIANTE_REF:
            if ref is None:
                ref = {s: qualidade.carregar_lote(list(d["caminho"])) for s, d in conj_ref.items()}
            # treino E parada nos conjuntos da rodada de referencia: o mesmo modelo de la
            img_tr, rot_tr = ref["treino"], conj_ref["treino"]
            img_va, a_va = ref["validacao"], q2.alvos_v2(conj_ref["validacao"])
            y_va = q2.y_reprovar(conj_ref["validacao"])
        elif variante == "v2+lab2":
            img_tr = torch.cat([imgs["treino"], img_lab])
            rot_tr = pd.concat([conj["treino"][["cena", "legivel", "motivo"]],
                                lab[["cena", "legivel", "motivo"]]])
        else:
            pos = q2.subconjunto(conj["treino"], n, sorteio, SEMENTE_SORTEIO)
            img_tr, rot_tr = imgs["treino"][pos], conj["treino"].iloc[pos]
        m, g, hist = curva.restaurar(ck[seed], device)
        q2.adaptar_cabecas(m)
        m, hist = q2.estagio2_v2(m, g, hist, cfg, sint, img_tr, q2.alvos_v2(rot_tr),
                                 img_va, a_va, y_va, device)
        lg = {s: qualidade.prever(m, imgs[s], device) for s in ("validacao", "teste")}
        dif_ref = np.nan
        if variante == VARIANTE_REF:
            dif_ref = conferir_referencia(args, m, ref, n, seed, device)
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
            # so na referencia: diferenca maxima para os logits gravados na rodada original
            "max_dif_logits_referencia": dif_ref,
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
    ap.add_argument("--etapas", nargs="+", default=["principal", "lab2", "curva", "referencia"],
                    choices=["principal", "lab2", "curva", "referencia"])
    ap.add_argument("--referencia", type=Path, default=None,
                    help=f"consolidado do principal da rodada de referencia (padrao: "
                         f"<rotulador-v2>/{REFERENCIA}, se existir)")
    ap.add_argument("--chave-referencia", default=CHAVE_REFERENCIA,
                    help="chave do desenho da rodada de referencia (para conferir os logits)")
    ap.add_argument("--sementes", type=int, nargs="+", default=list(qualidade.Config.sementes))
    ap.add_argument("--fracoes", type=float, nargs="+", default=[0.25, 0.5, 0.75])
    ap.add_argument("--sorteios", type=int, default=3)
    ap.add_argument("--modelo-producao", action="store_true",
                    help="so retreina a semente de producao (menor perda de validacao) e grava "
                         "o state_dict, se os logits baterem com os gravados")
    ap.add_argument("--threads", type=int, default=4,
                    help="threads de CPU do torch (o treino roda no MPS; a CPU e dividida)")
    args = ap.parse_args(argv)
    args.rotulos_lab2 = rotulos_lab2(args.rotulos_lab2)
    args.rotulador_v2 = args.rotulador_v2 or args.base / "_rotulador_v2"
    if args.referencia is None and (args.rotulador_v2 / REFERENCIA).exists():
        args.referencia = args.rotulador_v2 / REFERENCIA
    elif args.referencia is not None and not args.referencia.exists():
        raise SystemExit(f"--referencia {args.referencia}: arquivo nao existe")
    if "referencia" in args.etapas and args.referencia is None:
        print(f"AVISO: etapa referencia pulada: {args.rotulador_v2 / REFERENCIA} nao existe "
              "(passe --referencia)", flush=True)
    if args.modelo_producao:
        modelo_producao(args)
    else:
        executar(args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
