"""Curva de aprendizado do modelo de qualidade do M7: AUROC no teste x rotulos humanos.

    uv run python -m mlinsp.curva_aprendizado --base "../Base cliente" \
        --exportacao artifacts/heuristicas_exportacao.csv [--sorteios 6] [--variante passos]
    uv run python -m mlinsp.curva_aprendizado --so-relatorio

Responde "vale rotular mais, e quantas?". O pipeline e o do M7 (`qualidade.estagio1` e
`qualidade.estagio2`, mesma Config, mesmos conjuntos de validacao e teste da particao por
lote, mesma parada); so o treino humano do estagio 2 muda de tamanho.

- Subamostra estratificada por `legivel` (1, 0 e empate) e ANINHADA dentro de cada sorteio:
  uma ordem estratificada das 163 e cortada nos tamanhos, entao o conjunto de 20 esta
  contido no de 40, e assim por diante. 163 = todas, um sorteio so. A ordem original das
  fotos e mantida dentro do subconjunto, para que o tamanho 163 seja o M7 exato.
- Variantes: `epocas` (o M7: uma passada pelo treino por epoca) e `passos` (toda epoca com
  os 6 passos do treino completo), para separar "mais rotulo" de "mais passo de otimizacao".
- O estagio 1 nao depende de rotulo humano: e treinado uma vez por semente e o checkpoint
  (pesos + estado dos geradores no fim do estagio 1) e reaproveitado por todos os tamanhos.
  O `train_quality` do M7 treina os dois estagios em sequencia por semente; com o estado
  restaurado, o estagio 2 de 163 reproduz os logits do M7 (coluna `dif_logits_m7`).
- Metricas sem temperatura: AUROC, PR-AUC e o limiar de macro-F1 escolhido na validacao
  nao mudam com transformacao monotona, e macro-F1 a 0,5 (a do M7) tambem nao (z/T >= 0
  sse z >= 0).
- Retomada: cada linha do execucoes.csv grava a `chave_desenho` (dados, Config, insumos,
  device) e os logits levam a chave no nome. Rodar de novo continua de onde parou e recusa
  um csv de outro desenho.

Saidas: `reports/curva_aprendizado/` (execucoes.csv, heuristica.json, resumo.json,
curva_aprendizado.png e relatorio.md, todos gerados aqui) e `artifacts/curva/` (fora do
git: checkpoints do estagio 1 e logits de cada execucao).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import time
from dataclasses import asdict
from itertools import pairwise
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import torch
from scipy.special import expit
from scipy.stats import rankdata

from mlinsp import modelo, qualidade
from mlinsp.dados import carregar_consolidar, rotulos_lab2
from mlinsp.evaluate import melhor_limiar_macro_f1, metricas_legivel
from mlinsp.relatorio_heuristicas import ler_exportacao
from mlinsp.train_quality import dados_rotulados

TAMANHOS = (20, 40, 80, 120, 163)
SEMENTE_SORTEIO = 20261027
RODADA_M7 = "20261016-213656"
EXTRAPOLAR = (500, 1000, 2000)
N_BOOTSTRAP = 2000
SORTEIOS = 6  # sorteios por tamanho < todos (padrao do argparse e do make m7-curva)
# Parametros do TEXTO do relatorio (nao do treino): a meta de rotulagem em discussao e o
# lote de rotulos novos que a recomendacao dimensiona.
META_DISCUTIDA = (1500, 2000)
TREINO_NOVO_PROPOSTO = (150, 200)


# ---------------------------------------------------------------- subamostra


def ordem_estratificada(legivel: pd.Series, sorteio: int) -> list:
    """Ordem das fotos em que todo prefixo e estratificado por legivel (1, 0, empate).

    Cada estrato e embaralhado; a cada posicao entra o estrato mais abaixo da sua cota
    (proporcao x posicao). Cortar a ordem em k da o subconjunto de tamanho k, e os
    subconjuntos de um mesmo sorteio ficam aninhados por construcao."""
    rng = np.random.default_rng([SEMENTE_SORTEIO, sorteio])
    estrato = legivel.fillna(-1.0)
    grupos = {v: list(rng.permutation(estrato.index[estrato == v].to_numpy()))
              for v in sorted(estrato.unique())}
    total = len(estrato)
    cota = {v: len(g) / total for v, g in grupos.items()}
    tirados = dict.fromkeys(grupos, 0)
    ordem = []
    for k in range(1, total + 1):
        v = max((v for v in grupos if tirados[v] < len(grupos[v])),
                key=lambda v: (cota[v] * k - tirados[v], -v))
        ordem.append(grupos[v][tirados[v]])
        tirados[v] += 1
    return ordem


def subconjunto(rot_tr: pd.DataFrame, n: int, sorteio: int) -> np.ndarray:
    """Posicoes (na ordem original do treino) das n fotos do sorteio."""
    if n >= len(rot_tr):
        return np.arange(len(rot_tr))
    escolhidas = set(ordem_estratificada(rot_tr["legivel"], sorteio)[:n])
    return np.flatnonzero(rot_tr.index.isin(escolhidas))


# ---------------------------------------------------------------- estagio 1 reaproveitado

DEVICES_COM_ESTADO = ("cpu", "mps")  # geradores salvos e restaurados no checkpoint


def _sha(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()[:12]


def _cfg_sem_sementes(cfg: qualidade.Config) -> dict:
    return {k: v for k, v in asdict(cfg).items() if k != "sementes"}


def _chave_estagio1(cfg: qualidade.Config, sint: qualidade.Sintetico, seed: int,
                    pretreinado: bool, device_tipo: str) -> str:
    return _sha([seed, _cfg_sem_sementes(cfg), sint.fontes, pretreinado, device_tipo])


def _checar_device(device) -> None:
    if device.type not in DEVICES_COM_ESTADO:
        raise ValueError(f"device {device.type}: o checkpoint do estagio 1 so salva o estado "
                         f"dos geradores de {DEVICES_COM_ESTADO}; o estagio 2 nao reproduziria")


def estagio1_reaproveitado(seed: int, cfg: qualidade.Config, sint: qualidade.Sintetico,
                           device, dir_art: Path, pretreinado: bool = True) -> dict:
    """Checkpoint do fim do estagio 1: pesos, historico e o estado dos tres geradores que o
    estagio 2 continua (o `g` do treino, o global da CPU e o do MPS, que sorteia o dropout)."""
    _checar_device(device)
    chave = _chave_estagio1(cfg, sint, seed, pretreinado, device.type)
    arq = dir_art / f"estagio1_s{seed}_{chave}.pt"
    if arq.exists():
        return torch.load(arq, weights_only=False)
    t = time.perf_counter()
    m, g, hist = qualidade.estagio1(seed, cfg, sint, device, pretreinado)
    if device.type == "mps":
        torch.mps.synchronize()
    ck = {
        "chave": chave,
        "modelo": {k: v.detach().cpu().clone() for k, v in m.state_dict().items()},
        "g": g.get_state(),
        "rng_cpu": torch.get_rng_state(),
        "rng_mps": torch.mps.get_rng_state() if device.type == "mps" else None,
        "hist": hist,
        "segundos": round(time.perf_counter() - t, 1),
    }
    arq.parent.mkdir(parents=True, exist_ok=True)
    torch.save(ck, arq)
    del m
    return ck


def restaurar(ck: dict, device) -> tuple:
    """Modelo e gerador no ponto exato em que o `qualidade.treinar` entraria no estagio 2."""
    _checar_device(device)
    if (ck["rng_mps"] is not None) != (device.type == "mps"):
        raise ValueError("checkpoint do estagio 1 gravado em outro device")
    m = modelo.ModeloTriagem(pretreinado=False)
    m.load_state_dict(ck["modelo"])
    m.to(device)
    # Depois de construir o modelo: a inicializacao das cabecas consome o gerador global.
    torch.set_rng_state(ck["rng_cpu"])
    if ck["rng_mps"] is not None:
        torch.mps.set_rng_state(ck["rng_mps"])
    g = torch.Generator()
    g.set_state(ck["g"])
    hist = {k: list(v) for k, v in ck["hist"].items()}
    return m, g, hist


# ---------------------------------------------------------------- desenho e retomada

VARIANTES = ("epocas", "passos")
CHAVE_LINHA = ["variante", "criterio", "n", "sorteio", "semente"]
# Suba quando o estagio 2, a subamostra ou o calculo das metricas mudarem de um jeito que
# mude o resultado de uma linha ja gravada: a retomada passa a recusar o csv antigo.
VERSAO_DESENHO = 1


def chave_desenho(cfg: qualidade.Config, sint: qualidade.Sintetico, conj: dict,
                  arq_rotulos: Path, arq_exportacao: Path, pretreinado: bool,
                  device_tipo: str) -> tuple[str, dict]:
    """O que, se mudar, torna as linhas gravadas incomparaveis com as novas: Config (sem a
    lista de sementes: cada linha grava a sua semente e a `chave_estagio1`, que a inclui, e
    acrescentar sementes estende o mesmo desenho), fontes sinteticas, os tres conjuntos
    rotulados (foto e legivel), o n do pool, o conteudo de --rotulos e --exportacao, a semente
    dos sorteios, `pretreinado`, o device e VERSAO_DESENHO. Variante e criterio de parada
    sao colunas da linha (CHAVE_LINHA). Devolve (chave, componentes legiveis)."""
    componentes = {
        "versao": VERSAO_DESENHO,
        "config": _cfg_sem_sementes(cfg),
        "sintetico": _sha(sint.fontes),
        "conjuntos": {s: [[a, str(v)] for a, v in d["legivel"].items()] for s, d in conj.items()},
        "n_total": len(conj["treino"]),
        "rotulos": qualidade.sha256(arq_rotulos),
        "exportacao": qualidade.sha256(arq_exportacao),
        "semente_sorteio": SEMENTE_SORTEIO,
        "pretreinado": pretreinado,
        "device": device_tipo,
    }
    return _sha(componentes), {k: v for k, v in componentes.items() if k != "conjuntos"}


def nome_logits(chave: str, variante: str, criterio: str, n: int, sorteio: int,
                semente: int) -> str:
    return f"logits_{chave}_{variante}_{criterio}_n{n}_d{sorteio}_s{semente}.npz"


def ler_execucoes(arq_csv: Path, chave: str | None = None) -> pd.DataFrame:
    """Linhas gravadas de UM desenho. Recusa csv sem `chave_desenho`, com mais de uma chave
    ou (se `chave` for dada) com chave diferente: misturar desenhos na retomada invalida a
    curva sem erro aparente."""
    if not arq_csv.exists():
        return pd.DataFrame(columns=CHAVE_LINHA + ["chave_desenho"])
    df = pd.read_csv(arq_csv)
    if "chave_desenho" not in df.columns:
        raise SystemExit(f"{arq_csv}: sem coluna chave_desenho; use outra --saida")
    chaves = set(df["chave_desenho"])
    if len(chaves) > 1 or (chave is not None and chaves and chaves != {chave}):
        raise SystemExit(f"{arq_csv}: desenho gravado {sorted(chaves)} difere do atual {chave}; "
                         "use outra --saida")
    return df


def plano_execucoes(variante: str, tamanhos, n_total: int, sorteios: int, sementes,
                    feitas: set, criterio: str = "f1") -> list[tuple]:
    """(variante, criterio, n, sorteio, semente) ainda nao gravados. Ordem: o ponto completo primeiro
    (confere o M7), depois sorteio a sorteio em todos os tamanhos, para que uma parada no
    meio deixe a curva equilibrada. Na variante de passos fixos o treino completo nao entra:
    ele ja tem os 6 passos por epoca, e o ponto de referencia e o do M7."""
    tamanhos = sorted({min(n, n_total) for n in tamanhos})
    plano = []
    if n_total in tamanhos and variante == "epocas":
        plano += [(variante, criterio, n_total, 0, s) for s in sementes]
    plano += [(variante, criterio, n, d, s) for d in range(sorteios) for n in tamanhos
              if n < n_total for s in sementes]
    return [p for p in plano if p not in feitas]


def anexar_linha(arq_csv: Path, linha: dict) -> None:
    """Acrescenta uma execucao na ordem do cabecalho gravado (o append do csv e posicional)."""
    if not arq_csv.exists():
        pd.DataFrame([linha]).to_csv(arq_csv, index=False)
        return
    colunas = list(pd.read_csv(arq_csv, nrows=0).columns)
    if set(colunas) != set(linha):
        raise SystemExit(f"{arq_csv}: colunas gravadas diferem das da execucao; use outra --saida")
    pd.DataFrame([linha])[colunas].to_csv(arq_csv, mode="a", header=False, index=False)


def passos_m7(n_total: int, lote: int) -> int:
    """Passos por epoca do treino completo no M7: ceil(163 / 32) = 6."""
    return -(-n_total // lote)


# ---------------------------------------------------------------- metricas


def metricas_execucao(logit_va: np.ndarray, logit_te: np.ndarray, y_va: np.ndarray,
                      y_te: np.ndarray) -> dict:
    """p_ilegivel = 1 - sigmoid(logit). Limiar de macro-F1 escolhido na validacao."""
    p_va, p_te = 1 - expit(logit_va), 1 - expit(logit_te)
    t = melhor_limiar_macro_f1(p_va, y_va)
    va, te = metricas_legivel(p_va, y_va, t), metricas_legivel(p_te, y_te, t)
    return {
        "limiar_val": t,
        "val_auroc": va["auroc"], "val_pr_auc": va["pr_auc_ilegivel"],
        "val_macro_f1": va["macro_f1"],
        "teste_auroc": te["auroc"], "teste_pr_auc": te["pr_auc_ilegivel"],
        "teste_macro_f1": te["macro_f1"],
        "teste_macro_f1_05": metricas_legivel(p_te, y_te, 0.5)["macro_f1"],
    }


def referencia_heuristica(rot: dict, exportacao: Path) -> dict:
    """heuristica@v1 no mesmo conjunto, como no `evaluate` do M7."""
    p_ruim = ler_exportacao(exportacao)["p_ruim"]
    heu = {s: rot[s].join(p_ruim, how="inner") for s in ("validacao", "teste")}
    t = melhor_limiar_macro_f1(heu["validacao"]["p_ruim"].to_numpy(),
                               heu["validacao"]["legivel"].to_numpy())
    te = metricas_legivel(heu["teste"]["p_ruim"].to_numpy(),
                          heu["teste"]["legivel"].to_numpy(), t)
    return {"limiar_val": t, "n_teste": te["n"], "teste_auroc": te["auroc"],
            "teste_pr_auc": te["pr_auc_ilegivel"], "teste_macro_f1": te["macro_f1"]}


# ---------------------------------------------------------------- execucao


def executar(args) -> None:
    cfg = qualidade.Config(sementes=tuple(args.sementes))
    device = modelo.escolher_device()
    _checar_device(device)
    dir_art = args.artefatos / "curva"
    dir_rep = args.saida
    dir_rep.mkdir(parents=True, exist_ok=True)
    dir_art.mkdir(parents=True, exist_ok=True)
    arq_csv = dir_rep / "execucoes.csv"

    part, rot = dados_rotulados(args)
    p_ruim = ler_exportacao(args.exportacao)["p_ruim"]
    sint = qualidade.conjunto_sintetico(part, p_ruim, cfg.n_fontes_sinteticas,
                                        cfg.semente_sintetico, cache=args.artefatos / "m7")
    conj = {s: rot[rot["split"] == s] for s in ("treino", "validacao", "teste")}
    n_total = len(conj["treino"])
    chave, componentes = chave_desenho(cfg, sint, conj, args.rotulos, args.exportacao, True,
                                       device.type)
    ant = ler_execucoes(arq_csv, chave)
    feitas = set(map(tuple, ant[CHAVE_LINHA].to_numpy().tolist()))
    print(f"rotuladas: { {s: len(d) for s, d in conj.items()} }; device {device.type}; "
          f"desenho {chave}", flush=True)
    imgs = {s: qualidade.carregar_lote(list(d["caminho"])) for s, d in conj.items()}
    y = {s: conj[s]["legivel"].to_numpy(np.float32) for s in ("validacao", "teste")}
    qualidade.salvar_json(dir_rep / "heuristica.json", referencia_heuristica(conj, args.exportacao))
    np.save(dir_art / f"y_teste_{chave}.npy", y["teste"])
    conj["teste"][["legivel"]].to_csv(dir_art / f"teste_{chave}.csv")
    qualidade.salvar_json(dir_rep / "desenho.json", {
        "chave": chave, **componentes,
        # informativo (fora do hash: os conjuntos ja estao na chave)
        "lotes": {s_: sorted(map(str, d["lote"].unique())) for s_, d in conj.items()},
        "n_rotuladas": {s_: len(d) for s_, d in conj.items()}})

    passos = passos_m7(n_total, cfg.lote) if args.variante == "passos" else None
    plano = plano_execucoes(args.variante, args.tamanhos, n_total, args.sorteios,
                            cfg.sementes, feitas, args.criterio)
    print(f"{len(plano)} execucoes a fazer ({len(feitas)} ja no csv)", flush=True)

    ck_por_semente = {}
    for variante, criterio, n, sorteio, seed in plano:
        if seed not in ck_por_semente:
            ck_por_semente[seed] = estagio1_reaproveitado(seed, cfg, sint, device, dir_art)
            print(f"estagio 1 semente {seed}: {ck_por_semente[seed]['segundos']:.0f} s "
                  f"(chave {ck_por_semente[seed]['chave']})", flush=True)
        t_iter = time.perf_counter()
        pos = subconjunto(conj["treino"], n, sorteio)
        sub = conj["treino"].iloc[pos]
        t = time.perf_counter()
        m, g, hist = restaurar(ck_por_semente[seed], device)
        m, hist = qualidade.estagio2(m, g, hist, cfg, sint, imgs["treino"][pos],
                                     qualidade.alvos_humanos(sub), imgs["validacao"],
                                     y["validacao"], device, passos_por_epoca=passos,
                                     criterio=criterio)
        logits = {s: qualidade.prever(m, imgs[s], device) for s in ("validacao", "teste")}
        dur = time.perf_counter() - t
        np.savez(dir_art / nome_logits(chave, variante, criterio, n, sorteio, seed),
                 **{f"{s}_{k}": v for s, d in logits.items() for k, v in d.items()})
        dif_m7 = None
        ref = args.artefatos / "m7" / RODADA_M7 / f"logits_s{seed}.npz"
        if n == n_total and variante == "epocas" and criterio == "f1" and ref.exists():
            with np.load(ref) as z:
                dif_m7 = max(float(np.abs(z[f"{s}_legivel"] - logits[s]["legivel"]).max())
                             for s in ("validacao", "teste"))
        linha = {
            "chave_desenho": chave, "variante": variante, "criterio": criterio,
            "n": n, "sorteio": sorteio, "semente": seed,
            "chave_estagio1": ck_por_semente[seed]["chave"],
            "n_legivel": int((sub["legivel"] == 1).sum()),
            "n_ilegivel": int((sub["legivel"] == 0).sum()),
            "n_empate": int(sub["legivel"].isna().sum()),
            "passos_por_epoca": passos or passos_m7(n, cfg.lote),
            "melhor_epoca_2": hist["melhor_epoca_2"],
            "epocas_2": len(hist["estagio2_val_f1"]),
            "val_f1_parada": hist["melhor_val_f1"],
            "val_criterio_parada": hist.get("melhor_val_criterio", hist["melhor_val_f1"]),
            **metricas_execucao(logits["validacao"]["legivel"], logits["teste"]["legivel"],
                                y["validacao"], y["teste"]),
            "dif_logits_m7": dif_m7,
            "segundos_estagio2": round(dur, 1),
        }
        anexar_linha(arq_csv, linha)
        t_lim = time.perf_counter()
        del m
        if device.type == "mps":
            torch.mps.empty_cache()
        fim = time.perf_counter()
        print(f"{variante}/{criterio} n {n:>3} sorteio {sorteio} semente {seed}: estagio 2 {dur:.0f} s "
              f"(iteracao {fim - t_iter:.0f} s, limpeza {fim - t_lim:.0f} s), epoca "
              f"{linha['melhor_epoca_2']}/{linha['epocas_2']}, AUROC teste "
              f"{linha['teste_auroc']:.3f}, macro-F1 {linha['teste_macro_f1']:.3f}"
              + (f", dif M7 {dif_m7:.1e}" if dif_m7 is not None else ""), flush=True)


# ---------------------------------------------------------------- ajuste


GRADE_C = np.linspace(0.05, 3.0, 591)
DCHI2_95 = 3.841  # qui-quadrado com 1 grau de liberdade, 95%


def auroc(y: np.ndarray, p: np.ndarray) -> float:
    """AUROC pela estatistica de Mann-Whitney (empates valem 1/2), igual ao do sklearn."""
    r = rankdata(p)
    n1 = int(y.sum())
    return float((r[y == 1].sum() - n1 * (n1 + 1) / 2) / (n1 * (len(y) - n1)))


def _ab_dado_c(x: np.ndarray, v: np.ndarray, w: np.ndarray) -> tuple[float, float, float]:
    """Minimos quadrados ponderados de v = a - b*x com a <= 1 e b >= 0. Devolve (a, b, qui2)."""
    sw, sx, sv = w.sum(), (w * x).sum(), (w * v).sum()
    sxx, sxv = (w * x * x).sum(), (w * x * v).sum()
    det = sw * sxx - sx * sx
    a = (sxx * sv - sx * sxv) / det
    b = -(sw * sxv - sx * sv) / det
    if b < 0:
        a, b = sv / sw, 0.0
    if a > 1:
        a, b = 1.0, max(0.0, (w * x * (1 - v)).sum() / sxx)
    return a, b, float((w * (v - (a - b * x)) ** 2).sum())


def perfil(n: np.ndarray, v: np.ndarray, ep: np.ndarray) -> dict:
    """a - b*n^-c ajustado nas MEDIAS por tamanho, pesos 1/EP^2, com c varrido na grade.
    O ponto e o minimo do qui2; o perfil e o conjunto de c com qui2 - min <= 3,84."""
    n, v, w = np.asarray(n, float), np.asarray(v, float), 1 / np.asarray(ep, float) ** 2
    linhas = np.array([(c, *_ab_dado_c(n ** -c, v, w)) for c in GRADE_C])
    i = int(np.argmin(linhas[:, 3]))
    ok = linhas[:, 3] - linhas[i, 3] <= DCHI2_95
    return {"c": linhas[i, 0], "a": linhas[i, 1], "b": linhas[i, 2], "qui2": linhas[i, 3],
            "perfil": linhas[ok, :3]}


def prever(par: dict | np.ndarray, n) -> np.ndarray:
    """Previsao de a - b*n^-c; `par` e o dict do `perfil` ou linhas (c, a, b)."""
    n = np.asarray(n, float)
    if isinstance(par, dict):
        return par["a"] - par["b"] * n ** -par["c"]
    return par[:, 1:2] - par[:, 2:3] * n[None, :] ** -par[:, 0:1]


def ajuste_log(n: np.ndarray, v: np.ndarray, ep: np.ndarray) -> np.ndarray:
    """a + b ln n ponderado (sem teto; quem usa corta em 1)."""
    return np.polyfit(np.log(np.asarray(n, float)), v, 1, w=1 / np.asarray(ep, float))[::-1]


def ganhos(f: np.ndarray, n_ref: int) -> dict:
    """f = previsao em (n_ref, *EXTRAPOLAR). Niveis e os dois ganhos que decidem a meta."""
    nivel = dict(zip(EXTRAPOLAR, f[1:]))
    return {"nivel": {str(k): float(x) for k, x in nivel.items()},
            f"ganho_{n_ref}_500": float(nivel[500] - f[0]),
            "ganho_1000_2000": float(nivel[2000] - nivel[1000])}


def variantes_forma(n, v, ep, n_ref: int) -> dict:
    """Ganho e nivel em cada forma funcional plausivel: o que for igual em todas e robusto."""
    pts = np.array([n_ref, *EXTRAPOLAR], float)
    tudo = perfil(n, v, ep)
    sem20 = perfil(n[1:], v[1:], ep[1:])
    prof = prever(tudo["perfil"], pts)
    lg = ajuste_log(n, v, ep)
    log_pts = np.minimum(lg[0] + lg[1] * np.log(pts), 1.0)
    return {
        "potencia": {"a": tudo["a"], "b": tudo["b"], "c": tudo["c"], **ganhos(prever(tudo, pts), n_ref)},
        "potencia_sem_20": {"a": sem20["a"], "b": sem20["b"], "c": sem20["c"],
                            **ganhos(prever(sem20, pts), n_ref)},
        "perfil_c_95": {
            "c": [float(tudo["perfil"][:, 0].min()), float(tudo["perfil"][:, 0].max())],
            "a": [float(tudo["perfil"][:, 1].min()), float(tudo["perfil"][:, 1].max())],
            **{k: [float(x.min()), float(x.max())] for k, x in (
                ("nivel_2000", prof[:, 3]), (f"ganho_{n_ref}_500", prof[:, 1] - prof[:, 0]),
                ("ganho_1000_2000", prof[:, 3] - prof[:, 2]))}},
        "log_truncado_em_1": {"a": float(lg[0]), "b": float(lg[1]), **ganhos(log_pts, n_ref)},
    }


def bootstrap(p: dict, n_por_run: dict, ep: np.ndarray, y_te: np.ndarray, n_ref: int,
              rng: np.random.Generator, n_boot: int = N_BOOTSTRAP, grade=None) -> dict:
    """IC 95% do MESMO estimador do ponto (perfil nas medias por tamanho, pesos fixos).

    Cada reamostragem sorteia, juntas, as fotos do teste (as mesmas para todas as
    execucoes: pareado) e as execucoes dentro de cada tamanho. NAO reamostra o pool de 163
    (todos os tamanhos saem dele) nem os checkpoints do estagio 1, que os tamanhos dividem
    por semente: o IC trata como fixos o pool, o lote de treino e o estagio 1."""
    ok = ~np.isnan(y_te)
    y = (1 - y_te[ok]).astype(int)
    ns = sorted(set(n_por_run.values()))
    por_n = {n: [k for k, m in n_por_run.items() if m == n] for n in ns}
    pts = np.array([n_ref, *EXTRAPOLAR] + ([] if grade is None else list(grade)), float)
    saida, curvas = [], []
    for _ in range(n_boot):
        i = rng.integers(0, len(y), len(y))
        if y[i].min() == y[i].max():
            continue
        medias = [np.mean([auroc(y[i], p[k][ok][i]) for k in
                           (por_n[n][j] for j in rng.integers(0, len(por_n[n]), len(por_n[n])))])
                  for n in ns]
        f = prever(perfil(np.array(ns), np.array(medias), ep), pts)
        saida.append(ganhos(f[: 1 + len(EXTRAPOLAR)], n_ref))
        curvas.append(f[1 + len(EXTRAPOLAR):])

    def ic(xs):
        return [float(np.percentile(xs, 2.5)), float(np.percentile(xs, 97.5))]

    out = {"n_validos": len(saida),
           "nivel": {k: ic([s["nivel"][k] for s in saida]) for k in saida[0]["nivel"]},
           **{k: ic([s[k] for s in saida]) for k in saida[0] if k != "nivel"}}
    if grade is not None:
        c = np.array(curvas)
        out["faixa_grade"] = [np.percentile(c, 2.5, 0).tolist(), np.percentile(c, 97.5, 0).tolist()]
    return out


def ep_pareado_degraus(p: dict, n_por_run: dict, y_te: np.ndarray, rng: np.random.Generator,
                       n_boot: int = 1000) -> dict:
    """EP do degrau entre tamanhos vizinhos so pelo teste: as mesmas fotos reamostradas para
    os dois lados (as execucoes ficam fixas). E o ruido do TESTE na comparacao."""
    ok = ~np.isnan(y_te)
    y = (1 - y_te[ok]).astype(int)
    ns = sorted(set(n_por_run.values()))
    por_n = {n: [k for k, m in n_por_run.items() if m == n] for n in ns}
    difs = {f"{a}-{b}": [] for a, b in pairwise(ns)}
    for _ in range(n_boot):
        i = rng.integers(0, len(y), len(y))
        if y[i].min() == y[i].max():
            continue
        m = {n: np.mean([auroc(y[i], p[k][ok][i]) for k in por_n[n]]) for n in ns}
        for a, b in pairwise(ns):
            difs[f"{a}-{b}"].append(m[b] - m[a])
    return {k: float(np.std(v, ddof=1)) for k, v in difs.items()}


# ---------------------------------------------------------------- tabelas


METRICAS = ["teste_auroc", "teste_pr_auc", "teste_macro_f1", "teste_macro_f1_05", "val_auroc"]


def por_tamanho(df: pd.DataFrame) -> pd.DataFrame:
    return df.groupby("n").agg(
        execucoes=("semente", "size"), sorteios=("sorteio", "nunique"),
        sementes=("semente", "nunique"),
        **{f"{c}_media": (c, "mean") for c in METRICAS},
        **{f"{c}_desvio": (c, "std") for c in METRICAS},
        epoca_media=("melhor_epoca_2", "mean"), segundos_media=("segundos_estagio2", "mean"))


def decompor_variancia(df: pd.DataFrame) -> pd.DataFrame:
    """So o bloco balanceado (sorteio x as mesmas sementes). Desvio de semente = raiz da
    variancia media dentro do sorteio; componente de sorteio = raiz(var das medias por
    sorteio - var_semente / k), cortada em 0."""
    linhas = []
    for n, g in df.groupby("n"):
        if g["sorteio"].nunique() < 2:
            continue
        k = g.groupby("sorteio")["semente"].nunique().min()
        var_sem = g.groupby("sorteio")["teste_auroc"].var().mean()
        var_ent = g.groupby("sorteio")["teste_auroc"].mean().var()
        linhas.append({"n": n, "sorteios": g["sorteio"].nunique(), "sementes": int(k),
                       "desvio_semente": float(np.sqrt(var_sem)),
                       "desvio_entre_medias": float(np.sqrt(var_ent)),
                       "componente_sorteio": float(np.sqrt(max(0.0, var_ent - var_sem / k)))})
    colunas = ["n", "sorteios", "sementes", "desvio_semente", "desvio_entre_medias",
               "componente_sorteio"]
    return pd.DataFrame(linhas, columns=colunas).set_index("n")  # vazio com 1 sorteio por n


def teto_rotulador(repo: Path, rotulos_csv: Path, fotos: pd.Index) -> pd.DataFrame:
    """Um par por (foto do teste com >= 2 rotuladores, rotulador): o voto dele contra a
    maioria dos DEMAIS (empate entre os demais fica de fora). 1 = ilegivel."""
    cons = carregar_consolidar(repo)
    r = pd.read_csv(rotulos_csv, dtype=str, keep_default_na=False)
    r = r[(r["pulada"] != "1") & r["nome_arquivo"].isin(fotos) & r["legivel"].isin(["0", "1"])]
    pares = []
    for foto, g in r.groupby("nome_arquivo"):
        if len(g) < 2:
            continue
        for i in range(len(g)):
            demais = list(g["legivel"].iloc[[j for j in range(len(g)) if j != i]])
            ref, empate = cons.maioria(demais)
            if not empate:
                pares.append({"foto": foto, "n_rotuladores": len(g),
                              "humano": int(g["legivel"].iloc[i] == "0"), "ref": int(ref == "0")})
    return pd.DataFrame(pares, columns=["foto", "n_rotuladores", "humano", "ref"])


def _taxas(pred: np.ndarray, ref: np.ndarray) -> tuple[float, float, float]:
    """(acuracia balanceada, TPR, FPR), positivo = ilegivel."""
    tpr = float((pred[ref == 1] == 1).mean()) if (ref == 1).any() else np.nan
    fpr = float((pred[ref == 0] == 1).mean()) if (ref == 0).any() else np.nan
    return (tpr + 1 - fpr) / 2, tpr, fpr


def resumo_teto(pares: pd.DataFrame, p_modelo: list[np.ndarray], limiares: list[float],
                fotos_teste: pd.Index, y_te: np.ndarray, rng: np.random.Generator,
                n_boot: int) -> dict | None:
    """Humano e modelo no MESMO subconjunto e contra a MESMA referencia (a maioria dos
    demais rotuladores, par a par). IC do humano por bootstrap de fotos."""
    if pares.empty or not p_modelo or pares["ref"].nunique() < 2:
        return None  # sem as duas classes na referencia nao ha taxa a comparar
    bal_h, tpr_h, fpr_h = _taxas(pares["humano"].to_numpy(), pares["ref"].to_numpy())
    fotos = pares["foto"].unique()
    boot = []
    for _ in range(n_boot):
        sel = pd.concat([pares[pares["foto"] == f] for f in rng.choice(fotos, len(fotos))])
        if sel["ref"].nunique() == 2:
            boot.append(_taxas(sel["humano"].to_numpy(), sel["ref"].to_numpy())[0])
    pos = {f: i for i, f in enumerate(fotos_teste)}
    idx = pares["foto"].map(pos).to_numpy()
    ref = pares["ref"].to_numpy()
    bal_m, orac = [], []
    for p, t in zip(p_modelo, limiares):
        pp = p[idx]
        bal_m.append(_taxas((pp >= t).astype(int), ref)[0])
        orac.append(max(_taxas((pp >= c).astype(int), ref)[0] for c in np.unique(pp)))
    sub = np.array([pos[f] for f in fotos])
    ok = ~np.isnan(y_te[sub])
    y = (1 - y_te[sub][ok]).astype(int)
    au = [auroc(y, p[sub][ok]) for p in p_modelo] if 0 < y.sum() < len(y) else []
    return {"fotos": len(fotos), "pares": len(pares),
            "fotos_so_2": int(pares.groupby("foto")["n_rotuladores"].first().eq(2).sum()),
            "humano_acuracia_balanceada": bal_h, "humano_tpr": tpr_h, "humano_fpr": fpr_h,
            "humano_ic95": [float(np.percentile(boot, 2.5)), float(np.percentile(boot, 97.5))]
            if boot else None,
            "modelo_acuracia_balanceada": float(np.mean(bal_m)),
            "modelo_oraculo": float(np.mean(orac)),
            "modelo_auroc_fotos": float(np.mean(au)) if au else None,
            "fotos_com_legivel": int(ok.sum()), "execucoes_modelo": len(p_modelo)}


# ---------------------------------------------------------------- relatorio


def _lotes(desenho: dict, split: str) -> str:
    """Lotes de um conjunto como DD/MM (o lote e DDMMAA no nome da pasta)."""
    lotes = desenho.get("lotes", {}).get(split)
    if not lotes:
        return "lotes em `particao.py`"
    return " e ".join(f"{x[:2]}/{x[2:4]}" for x in lotes)


def _f(x, casas: int = 3, sinal: bool = False) -> str:
    """Numero no estilo dos relatorios (virgula decimal)."""
    if x is None or (isinstance(x, float) and np.isnan(x)):
        return "n/d"
    return f"{x:+.{casas}f}".replace(".", ",") if sinal else f"{x:.{casas}f}".replace(".", ",")


def _ic(par, casas: int = 3, sinal: bool = False) -> str:
    return f"{_f(par[0], casas, sinal)} a {_f(par[1], casas, sinal)}"


def _ep_media(t: pd.DataFrame, col: str = "teste_auroc") -> np.ndarray:
    return (t[f"{col}_desvio"].fillna(0) / np.sqrt(t["execucoes"])).to_numpy()


def _forma(t: pd.DataFrame, n_ref: int) -> dict | None:
    """a - b n^-c nas medias de uma tabela por tamanho (pesos 1/EP^2); None com < 3 pontos."""
    if len(t) < 3:
        return None
    ep = np.maximum(_ep_media(t), 1e-3)
    aj = perfil(t.index.to_numpy(float), t["teste_auroc_media"].to_numpy(), ep)
    return {"a": aj["a"], "b": aj["b"], "c": aj["c"], "tamanhos": [int(x) for x in t.index],
            **ganhos(prever(aj, np.array([n_ref, *EXTRAPOLAR], float)), n_ref)}


def _corr_sem_pior(topo: pd.DataFrame) -> dict:
    """Correlacoes sem a execucao que escolheu a epoca mais cedo (ela sozinha pode puxar r)."""
    if len(topo) < 4:
        return {"pior_semente": None, "corr_val_teste_sem_pior": np.nan,
                "corr_epoca_teste_sem_pior": np.nan, "n_sem_pior": 0}
    pior = topo.loc[topo["melhor_epoca_2"].idxmin()]
    t = topo.drop(index=pior.name)
    return {"pior_semente": int(pior["semente"]),
            "corr_val_teste_sem_pior": float(t["val_auroc"].corr(t["teste_auroc"])),
            "corr_epoca_teste_sem_pior": float(t["melhor_epoca_2"].corr(t["teste_auroc"])),
            "n_sem_pior": len(t)}


def degrau_pareado(df: pd.DataFrame, n_a: int, n_b: int) -> pd.Series:
    """AUROC(n_b) - AUROC(n_a) por semente, pareado no sorteio 0."""
    s0 = df[df["sorteio"] == 0].pivot_table(index="semente", columns="n", values="teste_auroc")
    if n_a not in s0 or n_b not in s0:
        return pd.Series(dtype=float)
    return (s0[n_b] - s0[n_a]).dropna()


def analisar(df: pd.DataFrame, p: dict, y_te: np.ndarray, heu: dict, pares: pd.DataFrame,
             fotos_teste: pd.Index, desenho: dict, m7: dict | None,
             n_boot: int = N_BOOTSTRAP) -> dict:
    """Todos os numeros do relatorio, a partir das execucoes, dos logits e do desenho."""
    cfg = desenho["config"]
    m = df[(df["variante"] == "epocas") & (df["criterio"] == "f1")]
    tab = por_tamanho(m)
    # n_total aqui e o MAIOR TAMANHO MEDIDO (referencia dos ajustes e do ultimo degrau); o
    # treino completo do desenho e n_pool. Numa rodada sem ele (--tamanhos 20 40 80 120) os
    # textos dizem que o completo nao foi medido.
    n_total = int(tab.index.max())
    n_pool = int(desenho.get("n_total", n_total))
    completo = n_total == n_pool
    ns = list(tab.index)
    viz = ns[-2] if len(ns) > 1 else None
    # sementes presentes em todos os tamanhos: o bloco balanceado
    base = sorted(set.intersection(*(set(g["semente"]) for _, g in m.groupby("n"))))
    mb = m[m["semente"].isin(base)]
    extras = sorted(set(m["semente"]) - set(base))
    tab_b = por_tamanho(mb)
    chaves = {k: k[2] for k in p if k[0] == "epocas" and k[1] == "f1"}
    rng = np.random.default_rng(SEMENTE_SORTEIO)
    grade = np.geomspace(min(ns), max(EXTRAPOLAR), 60)
    ep = np.maximum(_ep_media(tab), 1e-3)
    boot = bootstrap({k: p[k] for k in chaves}, chaves, ep, y_te, n_total, rng, n_boot, grade) \
        if len(ns) >= 3 else None
    formas = {}
    if len(ns) >= 3:
        formas = variantes_forma(tab.index.to_numpy(float), tab["teste_auroc_media"].to_numpy(),
                                 ep, n_total)
        if len(ns) < 4:
            formas.pop("potencia_sem_20", None)
    if extras:
        formas["total_so_base"] = _forma(tab_b, n_total)
    formas["sem_total"] = _forma(tab.drop(n_total), n_total)
    formas = {k: v for k, v in formas.items() if v is not None}

    # passos fixos x epocas fixas, no mesmo bloco (sorteios e sementes da variante passos)
    ps = df[(df["variante"] == "passos") & (df["criterio"] == "f1")]
    cmp = None
    if len(ps):
        sort_ps, sem_ps = set(ps["sorteio"]), set(ps["semente"])
        blk = m[m["sorteio"].isin(sort_ps) & m["semente"].isin(sem_ps)]
        # o treino completo ja tem os passos da variante: entra como ponto comum, so ele
        topo = m[(m["n"] == n_pool) & m["semente"].isin(sem_ps)] if completo else m.iloc[0:0]
        tep = por_tamanho(pd.concat([blk[blk["n"] < n_pool], topo]))
        tps = por_tamanho(pd.concat([ps[ps["n"] < n_pool], topo]))
        comuns = [x for x in tps.index if x in tep.index]
        menores = [x for x in comuns if x < n_pool]
    if len(ps) and len(menores) >= 2:
        n0, n1 = menores[0], menores[-1]

        def subida(t):
            v = t.loc[n1, "teste_auroc_media"] - t.loc[n0, "teste_auroc_media"]
            var = sum(t.loc[x, "teste_auroc_desvio"] ** 2 / t.loc[x, "execucoes"] for x in (n0, n1))
            return v, var

        se, ve = subida(tep)
        sp, vp = subida(tps)
        # Mesmo contraste pareado por unidade (sorteio, semente): passos e epocas dividem o
        # sorteio e o checkpoint do estagio 1, entao o EP nao pareado superestima o ruido.
        u = ["sorteio", "semente"]
        pe = blk.pivot_table(index=u, columns="n", values="teste_auroc")
        pp = ps.pivot_table(index=u, columns="n", values="teste_auroc")
        du = ((pe[n1] - pe[n0]) - (pp[n1] - pp[n0])).dropna() \
            if {n0, n1} <= set(pe.columns) & set(pp.columns) else pd.Series(dtype=float)
        cmp = {"epocas": tep, "passos": tps, "n0": n0, "n1": n1, "comuns": comuns,
               "sobe_epocas": se, "sobe_passos": sp, "dif": se - sp,
               "dif_ep": float(np.sqrt(ve + vp)),
               "dif_ep_pareado": float(du.std() / np.sqrt(len(du))) if len(du) > 1 else np.nan,
               "dif_unidades": len(du)}
        if completo and n_pool in tep.index and n_pool in tps.index and n1 < n_pool:
            cmp["ultimo_epocas"] = (tep.loc[n_pool, "teste_auroc_media"]
                                    - tep.loc[n1, "teste_auroc_media"])
            cmp["ultimo_passos"] = (tps.loc[n_pool, "teste_auroc_media"]
                                    - tps.loc[n1, "teste_auroc_media"])
        formas["passos_total_base"] = _forma(tps, n_total)
        formas = {k: v for k, v in formas.items() if v is not None}

    # experimento de criterio de parada (sorteio 0, viz e n_total)
    crit = []
    if viz is not None:
        for c, g in df[df["variante"] == "epocas"].groupby("criterio"):
            g0 = g[g["sorteio"] == 0]
            topo = g0[g0["n"] == n_total].sort_values("semente")
            if topo.empty:
                continue
            d = degrau_pareado(g0, viz, n_total)
            crit.append({
                "criterio": c, "sementes": topo["semente"].tolist(),
                "topo_media": topo["teste_auroc"].mean(), "topo_dp": topo["teste_auroc"].std(),
                "viz_media": g0[g0["n"] == viz]["teste_auroc"].mean(),
                "viz_dp": g0[g0["n"] == viz]["teste_auroc"].std(),
                "val_auroc_topo": topo["val_auroc"].mean(),
                "epocas": topo["melhor_epoca_2"].tolist(), "rodadas": topo["epocas_2"].tolist(),
                "degrau": d.tolist(), "degrau_media": float(d.mean()) if len(d) else np.nan,
                "degrau_ep": float(d.std() / np.sqrt(len(d))) if len(d) > 1 else np.nan,
                "corr_epoca_teste": float(topo["melhor_epoca_2"].corr(topo["teste_auroc"]))
                if len(topo) > 2 else np.nan,
                "corr_val_teste": float(topo["val_auroc"].corr(topo["teste_auroc"]))
                if len(topo) > 2 else np.nan,
                **_corr_sem_pior(topo)})
    crit = pd.DataFrame(crit)
    comp_crit, curvas_crit = [], {}
    if len(crit) > 1:
        e0 = df[(df["variante"] == "epocas") & (df["sorteio"] == 0)]
        f1_topo = e0[(e0["criterio"] == "f1") & (e0["n"] == n_total)].set_index("semente")
        pior_sem = int(f1_topo["melhor_epoca_2"].idxmin()) if len(f1_topo) else None
        for c1, c2 in [(x, y) for i, x in enumerate(crit["criterio"]) for y in
                       list(crit["criterio"])[i + 1:]]:
            for nn in (n_total, viz):
                t1 = e0[(e0["criterio"] == c1) & (e0["n"] == nn)].set_index("semente")
                t2 = e0[(e0["criterio"] == c2) & (e0["n"] == nn)].set_index("semente")
                comum = t1.index.intersection(t2.index)
                if len(comum) < 2:
                    continue
                dv = t1.loc[comum, "val_auroc"] - t2.loc[comum, "val_auroc"]
                dt = t1.loc[comum, "teste_auroc"] - t2.loc[comum, "teste_auroc"]
                linha = {"a": c1, "b": c2, "n": int(nn), "sementes": len(comum),
                         "val": float(dv.mean()), "val_ep": float(dv.std() / np.sqrt(len(dv))),
                         "teste": float(dt.mean()), "teste_ep": float(dt.std() / np.sqrt(len(dt))),
                         "teste_por_semente": dt.round(4).to_dict()}
                linha["empate_val"] = abs(linha["val"]) < 2 * linha["val_ep"]
                if pior_sem is not None and pior_sem in comum and len(comum) > 2:
                    sem = dt.drop(pior_sem)
                    linha["teste_sem_pior"] = float(sem.mean())
                    linha["teste_sem_pior_ep"] = float(sem.std() / np.sqrt(len(sem)))
                base_c = [x for x in comum if x in base]
                linha["teste_base"] = float(dt.loc[base_c].mean()) if base_c else np.nan
                comp_crit.append(linha)
        for c in crit["criterio"]:
            if c == "f1":
                continue
            g = df[(df["variante"] == "epocas") & (df["criterio"] == c)]
            if g["n"].nunique() < 3:
                continue
            sem_c = set.intersection(*(set(x["semente"]) for _, x in g.groupby("n")))
            sort_c = set.intersection(*(set(x["sorteio"]) for _, x in g[g["n"] < n_total].groupby("n")))
            gb = g[g["semente"].isin(sem_c) & (g["sorteio"].isin(sort_c) | (g["n"] == n_total))]
            blk = m[m["semente"].isin(sem_c) & (m["sorteio"].isin(sort_c) | (m["n"] == n_total))]
            tc, tf = por_tamanho(gb), por_tamanho(blk)
            curvas_crit[c] = {"curva": tc, "f1_mesmo_bloco": tf, "sementes": sorted(sem_c),
                              "sorteios": sorted(sort_c)}
            fc = _forma(tc, n_total)
            if fc is not None:
                formas[f"criterio_{c}"] = fc
    comp_crit = pd.DataFrame(comp_crit)
    # Um criterio so "vence" na validacao com |delta| >= 2 EP contra todos os outros.
    superiores_f1, vencedor = [], None
    if len(comp_crit):
        cc = comp_crit[comp_crit["n"] == n_total]
        for c in crit["criterio"]:
            if c == "f1":
                continue
            r = cc[((cc["a"] == c) & (cc["b"] == "f1")) | ((cc["a"] == "f1") & (cc["b"] == c))]
            if len(r):
                d = r.iloc[0]["val"] * (1 if r.iloc[0]["a"] == c else -1)
                if d >= 2 * r.iloc[0]["val_ep"]:
                    superiores_f1.append(c)
        for c in crit["criterio"]:
            r = cc[(cc["a"] == c) | (cc["b"] == c)]
            if len(r) == len(crit) - 1 and all(
                    (x["val"] * (1 if x["a"] == c else -1)) >= 2 * x["val_ep"] for _, x in r.iterrows()):
                vencedor = c

    topo = m[m["n"] == n_total]
    pior = topo.loc[topo["teste_auroc"].idxmin()]
    p_topo = [p[("epocas", "f1", r.n, r.sorteio, r.semente)] for r in
              topo[topo["semente"].isin(base)].itertuples()]
    lim_topo = topo[topo["semente"].isin(base)]["limiar_val"].tolist()
    teto = resumo_teto(pares, p_topo, lim_topo, fotos_teste, y_te,
                       np.random.default_rng(SEMENTE_SORTEIO + 2), n_boot)
    teto_ep = m[m["n"] == viz].assign(no_teto=lambda d: d["epocas_2"] >= cfg["epocas_2"]) \
        if viz is not None else None
    # criterios fora do f1 que empatam (|delta| < 2 EP) com algum superior ao f1
    empatados = []
    if len(comp_crit) and superiores_f1:
        cc = comp_crit[comp_crit["n"] == n_total]
        for c in crit["criterio"]:
            if c in ("f1", *superiores_f1):
                continue
            if any(len(cc[((cc["a"] == c) & (cc["b"] == s_)) | ((cc["a"] == s_) & (cc["b"] == c))]
                       .query("empate_val")) for s_ in superiores_f1):
                empatados.append(c)
    return {
        "empatados_com_superior": empatados, "n_pool": n_pool, "completo": completo,
        "cfg": cfg, "n_total": n_total, "viz": viz, "tab": tab, "tab_base": tab_b,
        "base": base, "extras": extras, "execucoes_epocas": m, "ep_media": ep, "boot": boot,
        "formas": formas, "grade": grade, "ganho": tab["teste_auroc_media"].diff(),
        "ganho_por_dobra": tab["teste_auroc_media"].diff() / np.log2(tab.index.to_series()).diff(),
        "decomposicao": decompor_variancia(mb),
        "ep_pareado": ep_pareado_degraus({k: p[k] for k in chaves}, chaves, y_te,
                                         np.random.default_rng(SEMENTE_SORTEIO + 1),
                                         max(50, n_boot // 2)),
        "comparacao": cmp, "criterios": crit, "comparacao_criterios": comp_crit,
        "superiores_f1": superiores_f1, "vencedor_validacao": vencedor, "curvas_criterio": curvas_crit,
        "pior": pior, "teto": teto, "heuristica": heu, "m7": m7,
        "teto_epocas": None if teto_ep is None else
        teto_ep.groupby("no_teto")["teste_auroc"].agg(["size", "mean"]),
        "reproducao": topo[topo["dif_logits_m7"].notna()][
            ["semente", "teste_auroc", "teste_macro_f1_05", "dif_logits_m7"]],
    }


def grafico(a: dict, arq: Path) -> None:
    tab, heu = a["tab"], a["heuristica"]
    fig, eixos = plt.subplots(1, 2, figsize=(12.5, 4.6))
    cores = {"epocas": "#1d3557", "passos": "#2a9d8f"}
    rotulos = {"epocas": "epocas fixas (M7), todas as execucoes",
               "passos": "passos fixos (6 por epoca), mesmo bloco da secao 4"}
    for ax, c, titulo in ((eixos[0], "teste_auroc", "AUROC no teste (positivo = ilegivel)"),
                          (eixos[1], "teste_macro_f1",
                           "macro-F1 de legivel no teste (limiar da validacao)")):
        if c == "teste_auroc" and a["boot"] is not None and "potencia" in a["formas"]:
            lo, hi = a["boot"]["faixa_grade"]
            ax.fill_between(a["grade"], lo, hi, color="#1d3557", alpha=0.10,
                            label="IC 95% do ajuste (bootstrap)")
            f = a["formas"]["potencia"]
            ax.plot(a["grade"], f["a"] - f["b"] * a["grade"] ** -f["c"], ":", color="#1d3557",
                    label=f"a - b n^-c (extrapolacao > {a['n_total']})")
            ax.axvspan(a["n_total"], max(EXTRAPOLAR), color="#999", alpha=0.07)
        pts = a["execucoes_epocas"]
        jit = np.exp(np.random.default_rng(0).uniform(-0.04, 0.04, len(pts)))
        ax.scatter(pts["n"] * jit, pts[c], s=10, alpha=0.3, color=cores["epocas"],
                   label="execucao, epocas fixas")
        series = {"epocas": tab}
        if a["comparacao"]:
            series["passos"] = a["comparacao"]["passos"]
        for var, t in series.items():
            desloc = 1.0 if var == "epocas" else 1.06
            ax.errorbar(t.index * desloc, t[f"{c}_media"], yerr=t[f"{c}_desvio"].fillna(0),
                        fmt="o-", color=cores[var], capsize=4, lw=2, label=rotulos[var])
        ax.axhline(heu[c], color="#c0392b", ls="--", lw=1.4, label=f"heuristica@v1 ({heu[c]:.3f})")
        ax.set_xscale("log")
        ticks = list(tab.index) + (list(EXTRAPOLAR) if c == "teste_auroc" else [])
        ax.set_xticks(ticks, [str(t) for t in ticks])
        ax.minorticks_off()
        ax.set_xlabel("rotulos humanos no treino (escala log)")
        ax.set_title(titulo, fontsize=10)
        ax.grid(alpha=0.3)
        ax.legend(fontsize=7, loc="lower right")
    fig.tight_layout()
    fig.savefig(arq, dpi=120)
    plt.close(fig)


ROTULO_FORMA = {
    "potencia": "**a − b·n^(−c), todas as execuções**",
    "perfil_c_95": "perfil em c (Δχ² ≤ 3,84)",
    "potencia_sem_20": "sem o menor tamanho",
    "sem_total": "sem o maior tamanho medido",
    "total_so_base": "maior tamanho só nas sementes do bloco balanceado",
    "passos_total_base": "curva de passos fixos (bloco balanceado)",
    "log_truncado_em_1": "a + b·ln n, truncado em 1",
}


def _ganho_max(formas: dict, boot: dict | None, chave: str, excluir=()) -> float:
    vals = []
    for k, f in formas.items():
        if k in excluir:
            continue
        v = f[chave]
        vals.append(max(v) if isinstance(v, list) else v)
    if boot is not None and "total_so_base" not in excluir:
        vals.append(boot[chave][1])
    return max(vals) if vals else np.nan


def _prever_forma(f: dict, n) -> np.ndarray:
    return f["a"] - f["b"] * np.asarray(n, float) ** -f["c"]


def _grupo_empate(a: dict) -> list[str]:
    """Criterios que os dados nao separam entre si: os superiores ao f1 e os que empatam com eles."""
    return list(a["superiores_f1"]) + list(a["empatados_com_superior"]) \
        if a["vencedor_validacao"] is None else []


def _apoio_validacao(cc: pd.DataFrame, nn) -> str:
    """Delta de validacao (criterio - f1) num segundo tamanho, como apoio."""
    if nn is None or not len(cc):
        return ""
    partes = []
    for x in cc[(cc["n"] == nn) & ((cc["a"] == "f1") | (cc["b"] == "f1"))].itertuples():
        novo, sinal = (x.b, -1) if x.a == "f1" else (x.a, 1)
        partes.append(f"`{novo}` − `f1` {_f(sinal * x.val, 4, True)} ± {_f(x.val_ep, 4)} "
                      f"({_f(sinal * x.val / x.val_ep, 1)} EP)")
    return (f" Em n = {nn}, a validação repete a vantagem: " + "; ".join(partes) + ".") if partes else ""


def _frase_validacao(a: dict, n: int) -> str:
    sup, emp = a["superiores_f1"], a["empatados_com_superior"]
    cc = a["comparacao_criterios"]
    cc = cc[cc["n"] == n]
    razoes = []
    for c in sup:
        r = cc[((cc["a"] == c) & (cc["b"] == "f1")) | ((cc["a"] == "f1") & (cc["b"] == c))]
        x = r.iloc[0]
        d = x["val"] * (1 if x["a"] == c else -1)
        razoes.append(f"`{c}` supera o macro-F1 por {_f(d / x['val_ep'], 1)} EP pareados"
                      + (", na fronteira da regra de 2 EP" if d / x["val_ep"] < 2.2 else ""))
    frase = "Na validação, " + "; ".join(razoes)
    for c in emp:
        r = cc[((cc["a"] == c) & (cc["b"] == "f1")) | ((cc["a"] == "f1") & (cc["b"] == c))]
        if len(r):
            x = r.iloc[0]
            d = x["val"] * (1 if x["a"] == c else -1)
            frase += f"; `{c}` fica a {_f(d / x['val_ep'], 1)} EP do macro-F1"
    grupo = _grupo_empate(a)
    if len(grupo) > 1:
        frase += (". Entre " + " e ".join(f"`{c}`" for c in grupo) + " há empate (|Δ| < 2 EP): estes dados "
                  "não escolhem entre eles")
    return frase + "."


def _degrau_txt(r) -> str:
    return f"{_f(r.degrau_media, 3, True)} ± {_f(r.degrau_ep)}"


def texto_relatorio(a: dict, df: pd.DataFrame, chave: str) -> str:
    tab, b, fo, n, viz, cfg = (a[k] for k in ("tab", "boot", "formas", "n_total", "viz", "cfg"))
    des = a.get("desenho", {})
    g500, gmil = f"ganho_{n}_500", "ganho_1000_2000"
    heu, dec, crit, cmp, teto = (a[k] for k in ("heuristica", "decomposicao", "criterios",
                                               "comparacao", "teto"))
    cc, curvas = a["comparacao_criterios"], a["curvas_criterio"]
    base, extras, pior = a["base"], a["extras"], a["pior"]
    ns = list(tab.index)
    meta_txt = f"{META_DISCUTIDA[0]:,}–{META_DISCUTIDA[1]:,}".replace(",", ".")
    max_gmil = _ganho_max(fo, b, gmil)
    sem_topo = {k: fo[k][gmil] for k in ("sem_total", "total_so_base") if k in fo}
    max_sem_topo = max(sem_topo.values()) if sem_topo else np.nan
    pot = fo.get("potencia")
    pot_500 = {k: f[g500] for k, f in fo.items()
               if not isinstance(f[g500], list) and k != "log_truncado_em_1"}
    log500 = fo.get("log_truncado_em_1", {}).get(g500)
    val_txt, tes_txt = _lotes(des, "validacao"), _lotes(des, "teste")
    tre_txt = _lotes(des, "treino")
    epp = np.array(list(a["ep_pareado"].values()))
    L = ["# Curva de aprendizado do modelo de qualidade (M7)\n"]

    # ---------------- conclusao
    if viz is None:
        L.append(f"> **Conclusão:** só há o tamanho {n} nesta rodada, então não há curva para ler. A tabela "
                 "da seção 3 é o que foi medido.\n")
    else:
        partes = [(f"de {ns[0]} para {viz} rótulos, a curva sobe forte (AUROC no teste de "
                   f"{_f(tab['teste_auroc_media'].iloc[0])} para {_f(tab.loc[viz, 'teste_auroc_media'])}).")]
        f1r = crit[crit["criterio"] == "f1"] if len(crit) else crit
        com_degrau = crit[crit["degrau_media"].notna()] if len(crit) else crit
        f1d = com_degrau[com_degrau["criterio"] == "f1"] if len(com_degrau) else com_degrau
        outd = com_degrau[com_degrau["criterio"] != "f1"] if len(com_degrau) else com_degrau
        if len(f1d) and len(outd):
            partes.append(
                f"O degrau de {viz} para {n} é **inconclusivo e depende da parada**: "
                f"{_degrau_txt(f1d.iloc[0])} com o critério do M7 (macro-F1) e "
                + "; ".join(f"{_degrau_txt(o)} com `{o.criterio}`" for o in outd.itertuples())
                + ". Por isso, o degrau final não serve de evidência de que o rótulo deixou de render.")
            if a["superiores_f1"]:
                partes.append(_frase_validacao(a, n))
        if not a["completo"]:
            partes.append(f"O treino completo ({a['n_pool']}) não foi medido nesta rodada; o maior tamanho "
                          f"é {n}, e \"ponto de {n}\" abaixo se refere a ele.")
        for c, cv in curvas.items():
            tc = cv["curva"]
            partes.append(
                f"Com `{c}` em todos os tamanhos (sementes {', '.join(map(str, cv['sementes']))}), o AUROC vai "
                f"de {_f(tc['teste_auroc_media'].iloc[0])} ({tc.index[0]}) a "
                f"{_f(tc['teste_auroc_media'].iloc[-1])} ({tc.index[-1]}).")
        if not np.isnan(max_gmil):
            partes.append(
                f"Contra uma meta de {meta_txt}, o argumento é outro: o ganho projetado de 1.000 para 2.000 é "
                f"≤ {_f(max_gmil, 3, True)} em todas as variantes"
                + (f", e ≤ {_f(max_sem_topo, 3, True)} sem depender do ponto de {n}" if sem_topo else "")
                + ".")
        if pot and b and pot_500:
            partes.append(
                f"De {n} para 500, a projeção vai de {_f(min(pot_500.values()), 3, True)} a "
                f"{_f(max(pot_500.values()), 3, True)} nas formas de potência (principal "
                f"{_f(pot[g500], 3, True)}, IC 95% de {_ic(b[g500], 3, True)})"
                + (f"; o log-linear dá {_f(log500, 3, True)}" if log500 is not None else "")
                + ". Esses números são **extrapolação**.")
        L.append("> **Conclusão:** " + " ".join(partes) + "\n")
    L.append(
        f"Gerado por `ml/src/mlinsp/curva_aprendizado.py`. Desenho `{chave}`, versão "
        f"{des.get('versao', VERSAO_DESENHO)}. Os números saem de `execucoes.csv` (uma linha por execução), "
        "`resumo.json`, `desenho.json` e `heuristica.json` desta pasta. \"Heurística\" é sempre a "
        "`heuristica@v1` do M5.\n")
    L.append(
        "**Reprodução.** O `--so-relatorio` lê os logits e as fotos do teste em `ml/artifacts/curva/`, que "
        "fica fora do git. **Um clone limpo não reproduz esta página sem retreinar.** Os comandos de treino "
        "são `make m7-curva`, `make m7-curva-passos`, `make m7-curva-parada CRITERIO=…` e "
        "`make m7-curva-criterio CRITERIO=perda`.\n")

    # ---------------- 1. desenho
    nr = des.get("n_rotuladas", {})
    n_tr = f", {nr['treino']} rotuladas" if "treino" in nr else ""
    n_va = f", {nr['validacao']} rotuladas" if "validacao" in nr else ""
    L.append("## 1. Desenho\n")
    L.append(
        "- **Pipeline do M7 sem mudança** (Config gravada em `desenho.json`):\n"
        f"  - estágio 1 sintético: {cfg['n_fontes_sinteticas']} fontes e {cfg['epocas_1']} épocas;\n"
        f"  - estágio 2: paciência {cfg['paciencia']}, mínimo de {cfg['min_epocas_2']} e teto de "
        f"{cfg['epocas_2']} épocas;\n"
        f"  - treino ({tre_txt}{n_tr}), validação ({val_txt}{n_va}) e "
        f"teste ({tes_txt}, {heu['n_teste']} com legível sem empate).")
    L.append(
        "- **Só muda o treino humano do estágio 2.** A subamostra é estratificada por legível e aninhada dentro "
        "de cada sorteio. Todos os tamanhos saem do mesmo pool, então os tamanhos grandes se sobrepõem muito "
        "entre sorteios.")
    L.append(
        "- **Variantes:**\n"
        "  - `epocas`, o protocolo do M7: uma passada pelo treino por época;\n"
        f"  - `passos`: toda época tem os passos do treino completo ({passos_m7(a['n_pool'], cfg['lote'])} lotes de "
        f"{cfg['lote']}).")
    L.append(
        "- **Critérios de parada** (coluna `criterio`):\n"
        "  - `f1`: macro-F1 de legível a 0,5 na validação, o do M7;\n"
        "  - `auroc`: AUROC de legível na validação;\n"
        "  - `perda`: BCE de legível na validação.\n"
        "  Paciência, mínimo e teto são os mesmos nos três.")
    L.append("- **Estágio 1** treinado uma vez por semente e reaproveitado por todos os tamanhos, variantes e "
             "critérios.\n")
    cont = df.groupby(["variante", "criterio", "n"]).agg(
        execucoes=("semente", "size"), sorteios=("sorteio", "nunique"),
        sementes=("semente", lambda s: ",".join(map(str, sorted(set(s))))))
    L.append("| Variante | Critério | n | Execuções | Sorteios | Sementes |\n| --- | --- | --- | --- | --- | --- |")
    for (v, c, nn), r in cont.iterrows():
        L.append(f"| {v} | {c} | {nn} | {r.execucoes} | {r.sorteios} | {r.sementes} |")
    me = a["execucoes_epocas"]
    srt = me[me["n"] < n].groupby("n")["sorteio"].nunique()
    curtos = {int(x): int(s) for x, s in srt.items() if s < srt.max()} if len(srt) else {}
    if curtos or extras:
        L.append("\n**Desenho desequilibrado:**\n"
                 + "".join(f"- n = {x} rodou com {s} sorteios, contra {int(srt.max())} nos demais;\n"
                           for x, s in curtos.items())
                 + (f"- as sementes {', '.join(map(str, extras))} rodaram só em n = "
                    f"{', '.join(map(str, sorted(set(me[me['semente'].isin(extras)]['n']))))}; o bloco "
                    f"balanceado usa as sementes {', '.join(map(str, base))}.\n" if extras else ""))
    L.append("")

    # ---------------- 2. reproducao
    rep = a["reproducao"]
    if len(rep):
        L.append(f"## 2. Reprodução do M7 (n = {n})\n")
        L.append(f"Diferença máxima de logits contra `ml/artifacts/m7/{RODADA_M7}/logits_s*.npz`: "
                 f"{_f(rep['dif_logits_m7'].max(), 1)}.\n")
        L.append("| Semente | AUROC teste | macro-F1 a 0,5 |\n| --- | --- | --- |")
        for r in rep.itertuples():
            L.append(f"| {r.semente} | {_f(r.teste_auroc)} | {_f(r.teste_macro_f1_05)} |")
        L.append(f"| média ± desvio | **{_f(rep['teste_auroc'].mean())} ± {_f(rep['teste_auroc'].std())}** | "
                 f"**{_f(rep['teste_macro_f1_05'].mean())} ± {_f(rep['teste_macro_f1_05'].std())}** |")
        if a["m7"]:
            def pt(x):
                return str(x).replace("+-", "±").replace(".", ",")
            L.append(f"\nO `avaliacao.json` do M7 dá AUROC {pt(a['m7']['legivel_auroc'])} e macro-F1 "
                     f"{pt(a['m7']['legivel_macro_f1'])} (média ± desvio).")
        if extras:
            topo = me[me["n"] == n]
            tb = a["tab_base"]
            L.append(f"\nCom as {len(topo)} sementes, o AUROC em {n} é {_f(tab['teste_auroc_media'].iloc[-1])} ± "
                     f"{_f(tab['teste_auroc_desvio'].iloc[-1])}. Nas sementes {', '.join(map(str, base))}, ele é "
                     f"{_f(tb['teste_auroc_media'].iloc[-1])} ± {_f(tb['teste_auroc_desvio'].iloc[-1])}; nas "
                     f"demais, {_f(topo[topo['semente'].isin(extras)]['teste_auroc'].mean())}.")
        L.append("")

    # ---------------- 3. curva
    L.append("## 3. Curva com épocas fixas e o critério do M7\n")
    L.append(f"Teste ({tes_txt}, {heu['n_teste']} fotos). Média ± desvio das execuções (sorteio × semente).\n")
    L.append("| Rótulos | Execuções | AUROC teste | PR-AUC teste | macro-F1 (limiar da validação) | "
             "macro-F1 a 0,5 | AUROC validação |\n| --- | --- | --- | --- | --- | --- | --- |")
    for nn, r in tab.iterrows():
        L.append(f"| {nn} | {int(r.execucoes)} | {_f(r.teste_auroc_media)} ± {_f(r.teste_auroc_desvio)} | "
                 f"{_f(r.teste_pr_auc_media)} ± {_f(r.teste_pr_auc_desvio)} | "
                 f"{_f(r.teste_macro_f1_media)} ± {_f(r.teste_macro_f1_desvio)} | "
                 f"{_f(r.teste_macro_f1_05_media)} ± {_f(r.teste_macro_f1_05_desvio)} | "
                 f"{_f(r.val_auroc_media)} ± {_f(r.val_auroc_desvio)} |")
    L.append(f"| heurística@v1 | | {_f(heu['teste_auroc'])} | {_f(heu['teste_pr_auc'])} | "
             f"{_f(heu['teste_macro_f1'])} | | |\n")
    L.append("![curva](curva_aprendizado.png)\n")

    if viz is not None:
        # ---------------- 4. passos
        if cmp:
            tep, tps = cmp["epocas"], cmp["passos"]
            L.append("## 4. Épocas fixas × passos fixos (bloco balanceado)\n")
            L.append("As duas colunas usam os mesmos sorteios e sementes da variante de passos."
                     + (f" O ponto de {n} (treino completo) é comum às duas e usa só essas sementes."
                        if a["completo"] else " O treino completo não foi medido nesta rodada.") + "\n")
            L.append("| Rótulos | AUROC, épocas fixas | AUROC, passos fixos | Δ (passos − épocas) | "
                     "macro-F1, épocas | macro-F1, passos |\n| --- | --- | --- | --- | --- | --- |")
            for nn in cmp["comuns"]:
                e, s_ = tep.loc[nn], tps.loc[nn]
                L.append(f"| {nn} | {_f(e.teste_auroc_media)} ± {_f(e.teste_auroc_desvio)} | "
                         f"{_f(s_.teste_auroc_media)} ± {_f(s_.teste_auroc_desvio)} | "
                         f"{_f(s_.teste_auroc_media - e.teste_auroc_media, 3, True)} | "
                         f"{_f(e.teste_macro_f1_media)} | {_f(s_.teste_macro_f1_media)} |")
            if "n0" in cmp:
                ep_ = cmp["dif_ep_pareado"] if not np.isnan(cmp["dif_ep_pareado"]) else cmp["dif_ep"]
                L.append(
                    f"\n- **Subida de {cmp['n0']} para {cmp['n1']}:** {_f(cmp['sobe_epocas'], 3, True)} com épocas "
                    f"fixas e {_f(cmp['sobe_passos'], 3, True)} com passos fixos. A diferença é "
                    f"{_f(cmp['dif'], 3, True)}, com EP pareado por sorteio × semente de {_f(ep_)} "
                    f"({cmp['dif_unidades']} unidades; o EP não pareado seria {_f(cmp['dif_ep'])}). "
                    + ("É indistinguível de zero: com os passos igualados, a subida continua sendo de rótulo."
                       if abs(cmp["dif"]) < 2 * ep_ else "Passa de 2 EP: parte da subida vem de mais passos.")
                    + (f"\n- **Último degrau ({cmp['n1']} → {n}):** {_f(cmp['ultimo_epocas'], 3, True)} com épocas "
                       f"fixas e {_f(cmp['ultimo_passos'], 3, True)} com passos fixos.\n"
                       if "ultimo_epocas" in cmp else "\n"))

        # ---------------- 5. criterio de parada
        if len(crit) > 1:
            L.append(f"## 5. Critério de parada: o degrau {viz} → {n}\n")
            f1r = crit[crit["criterio"] == "f1"]
            if len(f1r) and not np.isnan(f1r.iloc[0].corr_epoca_teste):
                r = f1r.iloc[0]
                L.append(
                    f"- **Com o critério do M7, em n = {n}:** a correlação entre a época escolhida e o AUROC de "
                    f"teste é {_f(r.corr_epoca_teste, 2)}, e entre o AUROC de validação e o de teste é "
                    f"{_f(r.corr_val_teste, 2)}.\n"
                    + (f"- **As duas correlações são puxadas pela semente {r.pior_semente}**, a que escolheu a "
                       f"época mais cedo. Sem ela, ficam em {_f(r.corr_epoca_teste_sem_pior, 2)} e "
                       f"{_f(r.corr_val_teste_sem_pior, 2)}, em {r.n_sem_pior} pontos. A validação separa a "
                       "execução que parou cedo, mas pouco ordena as demais.\n"
                       if r.pior_semente is not None else "")
                    + f"- **A semente {int(pior.semente)}** rodou {int(pior.epocas_2)} épocas e escolheu o "
                    f"checkpoint da época {int(pior.melhor_epoca_2)}, com AUROC de teste {_f(pior.teste_auroc)}.\n")
            L.append("Sorteio 0, mesmas sementes nos três critérios, épocas fixas. \"Época\" aparece como "
                     "escolhida/rodadas.\n")
            L.append(f"| Critério | AUROC {viz} | AUROC {n} | AUROC validação {n} | Época em {n} por semente | "
                     f"Degrau {viz}→{n} por semente | Degrau médio ± EP |\n"
                     "| --- | --- | --- | --- | --- | --- | --- |")
            for r in crit.itertuples():
                L.append(f"| {r.criterio} | {_f(r.viz_media)} ± {_f(r.viz_dp)} | {_f(r.topo_media)} ± "
                         f"{_f(r.topo_dp)} | {_f(r.val_auroc_topo)} | "
                         + ", ".join(f"{e}/{t}" for e, t in zip(r.epocas, r.rodadas))
                         + " | " + ", ".join(_f(x, 3, True) for x in r.degrau) + f" | {_degrau_txt(r)} |")
            if len(cc):
                L.append("\n**Comparação pareada por semente entre critérios** (A − B). Há empate quando "
                         "|Δ| < 2 EP.\n")
                L.append("| n | A − B | Sementes | Δ AUROC validação ± EP | Leitura | Δ AUROC teste ± EP |\n"
                         "| --- | --- | --- | --- | --- | --- |")
                for x in cc.itertuples():
                    L.append(f"| {x.n} | {x.a} − {x.b} | {x.sementes} | {_f(x.val, 4, True)} ± {_f(x.val_ep, 4)} | "
                             f"{'empate' if x.empate_val else ('A melhor' if x.val > 0 else 'B melhor')} | "
                             f"{_f(x.teste, 3, True)} ± {_f(x.teste_ep)} |")
                for x in cc[(cc["n"] == n) & ((cc["a"] == "f1") | (cc["b"] == "f1"))].itertuples():
                    novo, sinal = (x.b, -1) if x.a == "f1" else (x.a, 1)
                    por_sem = {k: sinal * v for k, v in x.teste_por_semente.items()}
                    ep_f1 = dict(zip(f1r.iloc[0].sementes, f1r.iloc[0].epocas)) if len(f1r) else {}
                    corte = cfg["epocas_2"] / 2
                    cedo = {k: v for k, v in por_sem.items() if ep_f1.get(int(k), corte) < corte}
                    tarde = [v for k, v in por_sem.items() if k not in cedo]
                    L.append(
                        f"\n- **`{novo}` − `f1` no teste, em n = {n}:** {_f(sinal * x.teste, 3, True)} ± "
                        f"{_f(x.teste_ep)} (EP pareado)."
                        + (f" Nas sementes em que o f1 escolheu checkpoint cedo (época < {_f(corte, 0)} de "
                           f"{cfg['epocas_2']}): "
                           + ", ".join(f"s{k} {_f(v, 3, True)} (época {ep_f1[int(k)]})" for k, v in cedo.items())
                           + (f"; nas demais, média de {_f(float(np.mean(tarde)), 3, True)}" if tarde else "")
                           + "." if cedo else "")
                        + f" Nas sementes {', '.join(map(str, base))}, é {_f(sinal * x.teste_base, 3, True)}"
                        + (f"; sem a semente {int(pior.semente)}, {_f(sinal * x.teste_sem_pior, 3, True)} ± "
                           f"{_f(x.teste_sem_pior_ep)}" if hasattr(x, "teste_sem_pior")
                           and not pd.isna(x.teste_sem_pior) else "")
                        + ". Isso mostra a **instabilidade do f1**, não o tamanho do ganho do critério.")
                if a["superiores_f1"]:
                    fv = _frase_validacao(a, n).removeprefix("Na validação, ")
                    L.append(f"- **Validação:** {fv} Nada aqui dá a um deles autoridade sobre o outro, nem à "
                             "projeção feita com um deles." if len(_grupo_empate(a)) > 1
                             else f"- **Validação:** {fv}")
            for c, cv in curvas.items():
                tc, tf = cv["curva"], cv["f1_mesmo_bloco"]
                L.append(f"\n**Curva com `{c}` contra `f1`, no mesmo bloco** (sementes "
                         f"{', '.join(map(str, cv['sementes']))}; sorteios {', '.join(map(str, cv['sorteios']))} nos "
                         f"tamanhos menores que {n}):\n")
                L.append(f"| Rótulos | AUROC, f1 | AUROC, {c} | Δ |\n| --- | --- | --- | --- |")
                for nn in tc.index:
                    if nn in tf.index:
                        L.append(f"| {nn} | {_f(tf.loc[nn, 'teste_auroc_media'])} ± {_f(tf.loc[nn, 'teste_auroc_desvio'])} | "
                                 f"{_f(tc.loc[nn, 'teste_auroc_media'])} ± {_f(tc.loc[nn, 'teste_auroc_desvio'])} | "
                                 f"{_f(tc.loc[nn, 'teste_auroc_media'] - tf.loc[nn, 'teste_auroc_media'], 3, True)} |")
            L.append("")

        # ---------------- 6. ganho marginal
        L.append("## 6. Ganho marginal e ruído do degrau (critério do M7)\n")
        L.append("| Degrau | ΔAUROC (média) | Por dobra | EP pareado do teste | EP das execuções |\n"
                 "| --- | --- | --- | --- | --- |")
        epe = []
        for i, (x, y) in enumerate(pairwise(ns)):
            e = float(np.sqrt(a["ep_media"][i] ** 2 + a["ep_media"][i + 1] ** 2))
            epe.append(e)
            L.append(f"| {x} → {y} | {_f(a['ganho'][y], 3, True)} | {_f(a['ganho_por_dobra'][y], 3, True)} | "
                     f"{_f(a['ep_pareado'].get(f'{x}-{y}'))} | {_f(e)} |")
        epe = np.array(epe)
        if len(epp):
            L.append(
                f"\n- **EP pareado do teste** ({_ic([epp.min(), epp.max()])}): as mesmas fotos são reamostradas "
                "para os dois tamanhos.\n"
                f"- **EP das execuções** ({_ic([epe.min(), epe.max()])}): é o ruído de semente e de parada. Ele é "
                f"maior que o do teste em {int((epe > epp).sum())} de {len(epe)} degraus.")
        if len(crit) > 1:
            L.append(f"- **O degrau {viz} → {n}** depende do critério de parada (seção 5). Não leia o degrau como "
                     "um platô medido.")
        L.append("")
        if len(dec):
            L.append("**Variância de sorteio × semente** (bloco balanceado). O componente de sorteio é "
                     "√(var das médias por sorteio − var de semente / k), cortado em 0.\n")
            L.append("| Rótulos | Sorteios | Desvio de semente | Desvio entre médias | Componente de sorteio |\n"
                     "| --- | --- | --- | --- | --- |")
            for nn, r in dec.iterrows():
                L.append(f"| {nn} | {int(r.sorteios)} | {_f(r.desvio_semente)} | {_f(r.desvio_entre_medias)} | "
                         f"{_f(r.componente_sorteio)} |")
            L.append("\n**Ressalva:** os sorteios dos tamanhos grandes dividem a maior parte do pool, então o "
                     "componente de sorteio é subestimado por construção.\n")
        else:
            L.append("Sem decomposição de variância: nenhum tamanho tem 2 ou mais sorteios.\n")

        # ---------------- 7. extrapolacao
        if fo:
            L.append("## 7. Extrapolação (NÃO medida)\n")
            L.append(
                "- **Estimador:** a − b·n^(−c) ajustado nas **médias por tamanho**, com pesos 1/EP², c numa grade "
                "de 0,05 a 3, a ≤ 1 e b ≥ 0.\n"
                + (f"- **IC por bootstrap** ({b['n_validos']} reamostragens): o mesmo estimador, reamostrando "
                   "juntas as fotos do teste (pareado) e as execuções dentro de cada tamanho.\n" if b else "")
                + "- **O peso dos tamanhos com muitas execuções está superestimado.** As execuções de um tamanho "
                "não são independentes: os sorteios dividem fotos do pool e as sementes dividem o checkpoint do "
                "estágio 1. O 1/EP² trata essas execuções como independentes.\n")
            L.append(f"| Forma | Parâmetros | AUROC 500 | AUROC 2.000 | Ganho {n}→500 | Ganho 1.000→2.000 |\n"
                     "| --- | --- | --- | --- | --- | --- |")
            for k, f in fo.items():
                if k.startswith("criterio_"):
                    cv = curvas.get(k.removeprefix("criterio_"), {})
                    rot = (f"curva com `{k.removeprefix('criterio_')}` (bloco: sementes "
                           f"{', '.join(map(str, cv.get('sementes', [])))})")
                else:
                    rot = ROTULO_FORMA.get(k, k)
                if k == "perfil_c_95":
                    L.append(f"| {rot} | c de {_ic(f['c'], 2)}; a de {_ic(f['a'])} | | {_ic(f['nivel_2000'])} | "
                             f"{_ic(f[g500], 3, True)} | {_ic(f[gmil], 3, True)} |")
                    continue
                par = (f"b = {_f(f['b'])} por ln" if k == "log_truncado_em_1"
                       else f"a = {_f(f['a'])}, c = {_f(f['c'], 2)}")
                L.append(f"| {rot} | {par} | {_f(f['nivel']['500'])} | {_f(f['nivel']['2000'])} | "
                         f"{_f(f[g500], 3, True)} | {_f(f[gmil], 3, True)} |")
                if k == "potencia" and b:
                    L.append(f"| IC 95% (bootstrap) | | {_ic(b['nivel']['500'])} | {_ic(b['nivel']['2000'])} | "
                             f"{_ic(b[g500], 3, True)} | {_ic(b[gmil], 3, True)} |")
            L.append(
                f"\n- **O nível absoluto não é firme:** ele muda com a forma e com o ponto de {n}. Não cite "
                "\"o AUROC em 2.000\" ou \"a assíntota\" como número.\n"
                f"- **O que é robusto:** de 1.000 para 2.000, todas as variantes dão ≤ {_f(max_gmil, 3, True)}.\n"
                "- **Limites do IC:**\n"
                "  - não reamostra o pool de treino nem os checkpoints do estágio 1, então é otimista;\n"
                "  - o log-linear foi truncado em 1;\n"
                "  - a incerteza da forma funcional fica nas linhas de variantes.\n")

    # ---------------- 8. teto humano
    if teto:
        L.append("## 8. Teto de leitura humana\n")
        L.append(
            f"- **Subconjunto e referência:** fotos do teste com 2 ou mais rotuladores ({teto['fotos']} fotos, "
            f"{teto['pares']} pares de rotulador contra a maioria dos demais). Em {teto['fotos_so_2']} fotos há "
            "só 2 rotuladores, e lá \"a maioria dos demais\" é o outro rotulador.\n"
            f"- **Humano:** acurácia balanceada de {_f(teto['humano_acuracia_balanceada'])} (IC 95% por "
            f"bootstrap de fotos: {_ic(teto['humano_ic95'], 2) if teto['humano_ic95'] else 'n/d'}), com TPR "
            f"{_f(teto['humano_tpr'])} e FPR {_f(teto['humano_fpr'])} (positivo = ilegível).\n"
            f"- **Modelo nos mesmos pares e contra a mesma referência** ({n} rótulos, média de "
            f"{teto['execucoes_modelo']} sementes do bloco balanceado): acurácia balanceada de "
            f"{_f(teto['modelo_acuracia_balanceada'])} no limiar da validação e de {_f(teto['modelo_oraculo'])} no "
            "melhor limiar do próprio subconjunto (oráculo).\n"
            f"- **AUROC do modelo nas {teto['fotos_com_legivel']} fotos com legível:** "
            f"{_f(teto['modelo_auroc_fotos'])}. Esse número usa outra referência: o rótulo do teste, que é a "
            "maioria de **todos** os rotuladores, não a referência par a par.\n"
            "- **Leitura:** é uma régua de leitura humana num subconjunto pequeno, não um limite do AUROC.\n")

    # ---------------- 9. limitacoes
    L.append("## 9. Limitações\n")
    te = a["teto_epocas"]
    lim = [
        (f"- **Teste de {heu['n_teste']} fotos de um lote só ({tes_txt}).** Na comparação entre tamanhos ele "
         "pesa pouco, porque é pareado. Pesa no nível absoluto e na generalização para outros lotes, que não "
         "foi medida."),
        ("- **Ruído de rótulo:** a métrica é medida contra a maioria dos rotuladores. A concordância entre eles "
         "está em `ml/reports/kappa.md`, e a régua humana na seção 8."),
        f"- **Treino de um só período ({tre_txt}).** A curva mede \"mais fotos dos mesmos lotes\".",
        "- **Estágio 1 fixo:** a curva mede o valor do rótulo humano dado o pré-treino sintético.",
    ]
    if te is not None and len(te) == 2:
        lim.append(
            f"- **Teto de {cfg['epocas_2']} épocas:** ele interage com n, e o sentido do efeito não foi "
            f"identificado. Em n = {viz}, as execuções que bateram no teto têm AUROC de "
            f"{_f(te.loc[True, 'mean'])} (n = {int(te.loc[True, 'size'])}), contra "
            f"{_f(te.loc[False, 'mean'])} (n = {int(te.loc[False, 'size'])}) das que pararam antes.")
    L.append("\n".join(lim) + "\n")

    # ---------------- 10. recomendacao
    L.append("## 10. O que fazer com isso (meta de rotulagem)\n")
    rec = []
    if viz is None:
        rec.append("Rodar ao menos três tamanhos antes de decidir a meta de rotulagem.")
    if not np.isnan(max_gmil):
        rec.append(
            f"**Não fixar meta de {meta_txt} de treino.** "
            + (f"O motivo não é o degrau {viz}→{n}, que é inconclusivo. " if len(crit) > 1 else "")
            + f"O ganho projetado de 1.000 para 2.000 é ≤ {_f(max_gmil, 3, True)} em todas as variantes"
            + (f", e ≤ {_f(max_sem_topo, 3, True)} sem depender do ponto de {n}" if sem_topo else "") + ".")
    if pot and b and pot_500:
        rec.append(
            f"**O ganho até ~500 de treino é pequeno e incerto:** de {_f(min(pot_500.values()), 3, True)} a "
            f"{_f(max(pot_500.values()), 3, True)} nas formas de potência (principal {_f(pot[g500], 3, True)}, IC "
            f"de {_ic(b[g500], 3, True)})"
            + (f"; o log-linear dá {_f(log500, 3, True)}" if log500 is not None else "") + ". É extrapolação.")
    for x in (cc[(cc["n"] == n) & ((cc["a"] == "f1") | (cc["b"] == "f1"))].itertuples() if len(cc) else []):
        novo, sinal = (x.b, -1) if x.a == "f1" else (x.a, 1)
        if novo in a["superiores_f1"]:
            rec.append(
                f"**Trocar o critério de parada antes de rotular mais.** Em n = {n}, `{novo}` − `f1` dá "
                f"{_f(sinal * x.teste, 3, True)} ± {_f(x.teste_ep)} no teste (pareado por semente). O ganho vem das "
                "execuções em que o f1 escolheu checkpoint cedo, então o que ele mostra é a instabilidade do f1."
                + _apoio_validacao(cc, viz)
                + " Adotar o critério novo exige uma rodada nova do M7 (`qualidade@v2`), e a decisão é do Davi.")
            break
    if len(_grupo_empate(a)) > 1:
        rec.append("**Entre " + " e ".join(f"`{c}`" for c in _grupo_empate(a)) + ", os dados não escolhem.** "
                   "Qualquer um dos dois resolve a parada precoce. A projeção feita com um deles não tem mais "
                   "autoridade que a feita com o outro.")
    if viz is not None and len(epp):
        ep_ult = float(a["ep_pareado"].get(f"{viz}-{n}", np.median(epp)))
        lim2 = 2 * ep_ult
        fator = (lim2 / 0.010) ** 2
        novo_tot = [n + x for x in TREINO_NOVO_PROPOSTO]
        proj = {}
        if pot:
            proj["principal"] = [float(_prever_forma(pot, t) - _prever_forma(pot, n)) for t in novo_tot]
        for k, f in fo.items():
            if k.startswith("criterio_"):
                proj[f"`{k.removeprefix('criterio_')}`"] = [float(_prever_forma(f, t) - _prever_forma(f, n))
                                                           for t in novo_tot]
        rec.append(
            f"**Poder da próxima medição.** O EP pareado do teste no degrau {viz}→{n} é de ~{_f(ep_ult)}, "
            f"então 2 EP ≈ {_f(lim2)}. Com {TREINO_NOVO_PROPOSTO[0]}–{TREINO_NOVO_PROPOSTO[1]} rótulos novos, o "
            f"treino iria a {novo_tot[0]}–{novo_tot[1]}. O ganho projetado de {n} para lá é de "
            + "; ".join(f"{_ic(v, 3, True)} ({k})" for k, v in proj.items())
            + f". **Com o teste atual, a medição só detecta ganhos ≥ ~{_f(lim2, 2)}**, e só se o ruído de "
            "semente também ficar abaixo disso. A regra \"subir a meta só se o degrau passar de 2 EP\" "
            "tende a responder não por falta de poder, não por falta de ganho. O "
            "EP do teste cai com 1/√n: para que 2 EP fique em ~0,010, o teste precisaria de "
            f"~{int(np.floor(fator))}–{int(np.ceil(fator))}× as fotos de hoje (({_f(lim2)}/0,010)² ≈ "
            f"{_f(fator, 1)}×).")
        npool = a["n_pool"]
        fr = [x / (npool + x) for x in TREINO_NOVO_PROPOSTO]
        nov_c = [round(npool * f_) for f_ in fr]
        rec.append(
            f"**Confusão de lote.** Rótulos de lotes novos no treino, medidos contra um teste de lote único "
            f"({tes_txt}), misturam o efeito de n com o efeito do lote. Para separar os dois, compare três "
            f"braços com as mesmas sementes:\n"
            f"   - (a) os {npool} atuais;\n"
            f"   - (b) os {npool} atuais mais os {TREINO_NOVO_PROPOSTO[0]}–{TREINO_NOVO_PROPOSTO[1]} novos "
            f"({npool + TREINO_NOVO_PROPOSTO[0]}–{npool + TREINO_NOVO_PROPOSTO[1]} fotos, das quais "
            f"{_f(100 * fr[0], 0)}–{_f(100 * fr[1], 0)}% novas);\n"
            f"   - (c) {npool} no total, com a **mesma fração** de novas que (b): ~{nov_c[0]}–{nov_c[1]} novas e o "
            "resto dos atuais.\n"
            "   A identidade (b) − (a) = [(b) − (c)] + [(c) − (a)] vale com qualquer fração. Ler a primeira "
            "parcela como \"efeito de n\" e a segunda como \"efeito de lote\" exige que (b) e (c) tenham a mesma "
            "fração. Para isso, a subamostra de (c) precisa ser estratificada por **lote × legível**. Hoje o "
            "código estratifica só por legível, e um `--tamanhos` sorteado do pool só atinge a fração em média. "
            "O estrato por lote precisa existir antes dessa medição.")
        rec.append(
            "**Proposta (é proposta, não medida):**\n"
            "   - fixar o critério de parada (um dos que empatam);\n"
            f"   - rotular {TREINO_NOVO_PROPOSTO[0]}–{TREINO_NOVO_PROPOSTO[1]} de treino de lotes novos e, se a "
            "decisão depender do degrau, um teste maior;\n"
            f"   - remedir com `--tamanhos {npool} <total>` ({npool + TREINO_NOVO_PROPOSTO[0]}–"
            f"{npool + TREINO_NOVO_PROPOSTO[1]}, conforme o que for rotulado) e os três braços acima, com ~10 "
            "sementes;\n"
            "   - se o teste não crescer, decidir a meta pelo custo, porque um degrau abaixo de 2 EP não será "
            "visto.")
    L.append("\n".join(f"{i}. {r}" for i, r in enumerate(rec, 1)) + "\n")
    return "\n".join(L)


def relatorio(args) -> None:
    dir_rep, dir_art = args.saida, args.artefatos / "curva"
    arq_csv = dir_rep / "execucoes.csv"
    if not arq_csv.exists() or not (dir_rep / "desenho.json").exists():
        raise SystemExit(f"{dir_rep}: sem execucoes.csv/desenho.json; rode o treino antes do "
                         "--so-relatorio (ou aponte --saida para a pasta da rodada)")
    df = ler_execucoes(arq_csv)
    if df.empty:
        raise SystemExit(f"{arq_csv}: sem execucoes")
    chave = df["chave_desenho"].iloc[0]
    desenho = json.loads((dir_rep / "desenho.json").read_text())
    if desenho["chave"] != chave:
        raise SystemExit(f"desenho.json ({desenho['chave']}) nao e o do csv ({chave})")
    if qualidade.sha256(args.rotulos) != desenho["rotulos"]:
        raise SystemExit(f"{args.rotulos}: conteudo difere do usado no treino (sha256 em desenho.json)")
    y_te = np.load(dir_art / f"y_teste_{chave}.npy")
    fotos_teste = pd.read_csv(dir_art / f"teste_{chave}.csv", index_col=0).index
    p = {}
    for r in df.itertuples():
        nome = nome_logits(chave, r.variante, r.criterio, r.n, r.sorteio, r.semente)
        with np.load(dir_art / nome) as z:
            p[(r.variante, r.criterio, r.n, r.sorteio, r.semente)] = 1 - expit(z["teste_legivel"])
    heu = json.loads((dir_rep / "heuristica.json").read_text())
    arq_m7 = dir_rep.parent / RODADA_M7 / "avaliacao.json"
    m7 = json.loads(arq_m7.read_text())["modelo_media_desvio"] if arq_m7.exists() else None
    pares = teto_rotulador(args.repo, args.rotulos, fotos_teste)
    n_boot = getattr(args, "n_bootstrap", N_BOOTSTRAP)
    a = analisar(df, p, y_te, heu, pares, fotos_teste, desenho, m7, n_boot)
    a["desenho"] = desenho
    grafico(a, dir_rep / "curva_aprendizado.png")
    crit = a["criterios"]
    resumo = {
        "desenho": desenho,
        "execucoes": df.groupby(["variante", "criterio", "n"]).size().rename("execucoes")
        .reset_index().to_dict(orient="records"),
        "heuristica": heu,
        "por_tamanho": a["tab"].reset_index().to_dict(orient="records"),
        "por_tamanho_bloco_balanceado": a["tab_base"].reset_index().to_dict(orient="records"),
        "sementes_bloco_balanceado": a["base"],
        "comparacao_epocas_passos": None if a["comparacao"] is None else {
            k: (v.reset_index().to_dict(orient="records") if isinstance(v, pd.DataFrame) else v)
            for k, v in a["comparacao"].items()},
        "criterios_de_parada": crit.to_dict(orient="records") if len(crit) else [],
        "comparacao_pareada_criterios": a["comparacao_criterios"].to_dict(orient="records")
        if len(a["comparacao_criterios"]) else [],
        "criterios_acima_do_f1_na_validacao": a["superiores_f1"],
        "vencedor_unico_na_validacao": a["vencedor_validacao"],
        "curvas_por_criterio": {c: {"curva": v["curva"].reset_index().to_dict(orient="records"),
                                    "f1_mesmo_bloco": v["f1_mesmo_bloco"].reset_index()
                                    .to_dict(orient="records"),
                                    "sementes": v["sementes"], "sorteios": v["sorteios"]}
                                for c, v in a["curvas_criterio"].items()},
        "ganho_auroc_entre_degraus": a["ganho"].dropna().to_dict(),
        "ep_pareado_teste_degraus": a["ep_pareado"],
        "ep_execucoes_por_tamanho": dict(zip(a["tab"].index.tolist(), a["ep_media"].tolist())),
        "decomposicao_variancia": a["decomposicao"].reset_index().to_dict(orient="records"),
        "formas_funcionais": a["formas"],
        "bootstrap_ic95": None if a["boot"] is None else
        {k: v for k, v in a["boot"].items() if k != "faixa_grade"},
        "teto_humano": a["teto"],
        "reproducao_m7": a["reproducao"].to_dict(orient="records"),
    }
    qualidade.salvar_json(dir_rep / "resumo.json", resumo)
    (dir_rep / "relatorio.md").write_text(texto_relatorio(a, df, chave), encoding="utf-8")
    print(f"relatorio: {dir_rep / 'relatorio.md'} ({len(df)} execucoes, desenho {chave})")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--base", type=Path)
    ap.add_argument("--exportacao", type=Path)
    ap.add_argument("--repo", type=Path, default=Path(".."))
    ap.add_argument("--rotulos", type=Path, default=Path("../lab-02/rotulos/rotulos.csv"))
    ap.add_argument("--artefatos", type=Path, default=Path("artifacts"))
    ap.add_argument("--saida", type=Path, default=Path("reports/curva_aprendizado"))
    ap.add_argument("--sementes", type=int, nargs="+", default=list(qualidade.Config.sementes))
    ap.add_argument("--tamanhos", type=int, nargs="+", default=list(TAMANHOS))
    ap.add_argument("--sorteios", type=int, default=SORTEIOS, help="sorteios por tamanho < todos")
    ap.add_argument("--variante", choices=VARIANTES, default="epocas",
                    help="epocas: protocolo do M7; passos: cada epoca com os passos do treino "
                         "completo (6), para separar mais rotulo de mais passo")
    ap.add_argument("--criterio", choices=qualidade.CRITERIOS_PARADA, default="f1",
                    help="o que escolhe a epoca na validacao (f1 = o M7)")
    ap.add_argument("--so-relatorio", action="store_true",
                    help="nao treina: so resumo.json, o grafico e o relatorio a partir do csv")
    ap.add_argument("--so-treino", action="store_true",
                    help="treina e grava o csv, sem refazer o relatorio (blocos em sequencia)")
    args = ap.parse_args(argv)
    args.rotulos = rotulos_lab2(args.rotulos)
    if not args.so_relatorio:
        if args.base is None or args.exportacao is None:
            ap.error("--base e --exportacao sao obrigatorios para treinar")
        executar(args)
    if not args.so_treino:
        relatorio(args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
