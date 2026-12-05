"""M9c: varredura de localizacao, pre-processamento e motores de OCR antes do veredito.

Protocolo pre-registrado em `ml/reports/ocr_m9c_protocolo.md`. Ordem:

    cd ml
    uv run --group ocr python scripts/m9c_ocr.py dev sortear      # conjunto de desenvolvimento
    uv run --group ocr python scripts/m9c_ocr.py dev localizar    # detectores na foto inteira
    uv run --group ocr python scripts/m9c_ocr.py dev aleatoria    # busca aleatoria (subconjunto busca)
    uv run --group ocr python scripts/m9c_ocr.py dev gulosa       # um eixo por vez a partir das 5 melhores
    uv run --group ocr python scripts/m9c_ocr.py dev motores      # psm e modelos do Tesseract, opcoes do ssocr
    uv run --group ocr python scripts/m9c_ocr.py dev vlm          # Ollama (qwen2.5vl:3b, qwen3-vl:4b)
    uv run --group ocr python scripts/m9c_ocr.py dev completo     # melhores x localizacoes no dev inteiro
    uv run --group ocr python scripts/m9c_ocr.py dev vlm_completo # melhor VLM no dev inteiro
    uv run --group ocr python scripts/m9c_ocr.py dev finalistas   # votacao + reports/ocr_m9c_finalistas.json
    # commitar o json das finalistas ANTES do teste
    uv run --group ocr python scripts/m9c_ocr.py teste            # uma vez, 92 fotos do gabarito
    uv run --group ocr python scripts/m9c_ocr.py relatorio        # agregados versionados

Toda etapa e retomavel: o resultado de cada (pipeline, foto) vai para um .jsonl por pipeline em
`<dados>/resultados/<conjunto>/`, e a localizacao de cada foto para um .json em
`<dados>/cache/loc/`. Uma etapa interrompida continua de onde parou.

Fora do git (tem leitura real ou foto): `<dados>` = --dados, M9C_DADOS ou "Base cliente/_m9c_ocr".
Versionados (so agregados): reports/ocr_m9c_dev.csv, ocr_m9c_teste.csv, ocr_m9c_erros.csv e
ocr_m9c_finalistas.json.

Fotos: --base ou M9_BASE. Gabarito do M9: M9_GABARITO (padrao "<base>/_m9_ocr/ocr_gabarito.csv").
Rotulos do Lab 2: M9C_ROTULOS. Modelo de qualidade: M9C_QUALIDADE (o .onnx; o .json ao lado).
"""

from __future__ import annotations

import argparse
import hashlib
import itertools
import json
import math
import os
import random
import sys
import time
from multiprocessing import get_context
from pathlib import Path

import cv2
import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import m9_ocr  # leitura dos CSVs dos lotes e das fotos, a mesma do M9

from mlinsp import ocr
from mlinsp import ocr_motores as om
from mlinsp import ocr_pre as pre

RAIZ = Path(__file__).resolve().parents[2]
REPORTS = RAIZ / "ml" / "reports"
FINALISTAS = REPORTS / "ocr_m9c_finalistas.json"
DEV_CSV = REPORTS / "ocr_m9c_dev.csv"
TESTE_CSV = REPORTS / "ocr_m9c_teste.csv"
ERROS_CSV = REPORTS / "ocr_m9c_erros.csv"
SEMENTE = 2027
N_DEV = {"digital": 240, "eletromecanico": 80}
P_LEGIVEL_MIN = 0.8
LOCALIZADORES = ("rapid", "easy", "contorno")
TESSDATA_MODELOS = {"eng": 1, "ssd": 1, "ssd_int": 1, "7seg": 1, "letsgodigital": 0}
SSOCR_OPCOES = ["-d -1 -T", "-d -1 -t 40", "-d -1 -t 55", "-d -1 -T -C -c digits",
                 "-d -1 -T -c digits remove_isolated"]
# qwen3-vl:4b ficou de fora: a tag instalada e a variante "thinking", o Ollama 0.32.7 ignora
# `think: false` para ela e o modelo passou de 1.500 tokens de raciocinio sem responder (minutos
# por foto). Ver o relatorio.
VLMS = ("qwen2.5vl:3b",)
FAMILIAS = ("tesseract", "ssocr", "rapid", "easy", "vlm")
# Pontos de partida do passo guloso por familia. O protocolo previa as 5 melhores de cada; com a
# maquina compartilhada (load 60-85) isso dava ~600 pipelines x 160 fotos. Ficaram mais pontos
# onde o pre-processamento pesa (Tesseract, PP-OCRv4) e um nas demais (desvio declarado).
GULOSA_TOP = {"tesseract": 3, "rapid": 2, "easy": 1, "ssocr": 1}
# A receita do M9 (`ocr.preparar_tesseract`): cinza, ampliar, CLAHE 2, blur 3x3, Otsu. O M9
# ampliava ate 120 px de altura; aqui o mais perto e 2x (mediana do recorte: 56 px).
RECEITA_M9 = pre.Config(fator=2.0, clahe=2.0, denoise="gauss", binarizacao="otsu")


# ---------------------------------------------------------------------------
# Caminhos e dados
# ---------------------------------------------------------------------------

def _base(args) -> Path:
    return Path(args.base or os.environ.get("M9_BASE") or RAIZ / "Base cliente")


def _dados(args) -> Path:
    d = Path(args.dados or os.environ.get("M9C_DADOS") or _base(args) / "_m9c_ocr")
    d.mkdir(parents=True, exist_ok=True)
    return d


def _repo_dados(args) -> Path:
    """Raiz do checkout que tem lab-02/rotulos e ml/artifacts (o worktree pode nao ter)."""
    return _base(args).resolve().parent


def _gabarito(args) -> pd.DataFrame:
    caminho = Path(os.environ.get("M9_GABARITO") or _base(args) / "_m9_ocr" / "ocr_gabarito.csv")
    return pd.read_csv(caminho, dtype=str, keep_default_na=False)


def conjunto_teste(gab: pd.DataFrame) -> pd.DataFrame:
    """As fotos do gabarito com leitura conferida (o teste final)."""
    t = gab[gab["leitura_conferida"].str.strip() != ""]
    return t[t["conferencia"].isin(["confere", "diverge"])].reset_index(drop=True)


def sha_lista(arquivos) -> str:
    return hashlib.sha256("\n".join(sorted(arquivos)).encode()).hexdigest()


# ---------------------------------------------------------------------------
# Conjunto de desenvolvimento
# ---------------------------------------------------------------------------

def pool_dev(csvs: pd.DataFrame, excluir: set[str]) -> pd.DataFrame:
    """Fotos candidatas ao dev: um medidor, `posicao_lida` so com digitos e != 0, fora das
    fotos de `excluir` (as 150 do gabarito do M9)."""
    p = csvs[~csvs.index.isin(excluir)]
    p = p[~p["medidores"].str.contains("/") & (p["medidores"] != "")]
    p = p[p["posicao_lida"].str.fullmatch(r"\d+")]
    return p[p["posicao_lida"].map(ocr.normalizar_leitura) != "0"].copy()


def sortear_dev(pool: pd.DataFrame, n_por_cena: dict[str, int], semente: int) -> pd.DataFrame:
    """Sorteio estratificado: dentro de cada cena, cota por lote proporcional ao pool do lote
    (maiores restos); dentro do lote, amostra aleatoria. Depois embaralha e marca a primeira
    metade de cada cena como `busca`.

    `pool` precisa de `lote`, `cena` e `legivel` (1 = entra) e ter o arquivo no indice.
    """
    elegiveis = pool[(pool["legivel"] == 1) & pool["cena"].isin(list(n_por_cena))]
    partes = []
    for cena, n in n_por_cena.items():
        pc = elegiveis[elegiveis["cena"] == cena]
        cota = ocr.cotas_maiores_restos(pc.groupby("lote").size(), n)
        for lote, g in pc.groupby("lote"):
            partes.append(g.sample(n=int(cota[lote]), random_state=semente))
    dev = pd.concat(partes).sample(frac=1.0, random_state=semente)
    dev["ordem"] = range(len(dev))
    dev["subconjunto"] = "resto"
    for cena, g in dev.groupby("cena"):
        dev.loc[g.index[: len(g) // 2], "subconjunto"] = "busca"
    return dev


def _qualidade_modelo(arquivos: list[str], caminhos: list[str], onnx: Path) -> pd.DataFrame:
    """cena (argmax) e p_legivel do qualidade@v1 com a temperatura do contrato."""
    import onnxruntime as ort
    from scipy.special import expit

    from mlinsp import qualidade

    contrato = json.loads(onnx.with_suffix(".json").read_text())
    cenas = contrato["saidas"]["cena"]
    sess = ort.InferenceSession(str(onnx), providers=["CPUExecutionProvider"])
    linhas = []
    for i in range(0, len(arquivos), 64):
        lote_arq = arquivos[i:i + 64]
        imgs = [qualidade.letterbox(m9_ocr._rgb(Path(c))) for c in caminhos[i:i + 64]]
        x = qualidade.normalizar(qualidade.para_tensor(imgs)).numpy()
        cena, _, legivel = sess.run(None, {"entrada": x})
        p_leg = expit(legivel.reshape(-1) / contrato["temperatura_legivel"])
        for a, c, p in zip(lote_arq, cena.argmax(1), p_leg, strict=True):
            linhas.append({"arquivo": a, "cena_modelo": cenas[int(c)], "p_legivel": float(p)})
        print(f"qualidade {i + len(lote_arq)}/{len(arquivos)}", flush=True)
    return pd.DataFrame(linhas).set_index("arquivo")


def dev_sortear(args) -> None:
    dados = _dados(args)
    destino = dados / "dev.csv"
    if destino.exists() and not args.forcar:
        sys.exit(f"{destino} ja existe. Use --forcar para sortear de novo.")
    base = _base(args)
    gab = _gabarito(args)
    csvs = m9_ocr._ler_csvs(base)
    pool = pool_dev(csvs, set(gab["arquivo"]))
    pool["lote"] = pool.index.str.split("_").str[2]
    print(f"pool (1 medidor, leitura numerica != 0, fora das 150): {len(pool)}")

    repo = _repo_dados(args)
    from mlinsp import qualidade
    from mlinsp.dados import rotulos_lab2

    rot_csv = rotulos_lab2(
        Path(os.environ.get("M9C_ROTULOS") or repo / "lab-02" / "rotulos" / "rotulos.csv"))
    hum = qualidade.rotulos_humanos(RAIZ, rot_csv)
    onnx = Path(os.environ.get("M9C_QUALIDADE") or repo / "ml" / "artifacts" / "qualidade@v1.onnx")
    cache_q = dados / "qualidade_pool.parquet"
    feito = pd.read_parquet(cache_q) if cache_q.exists() else pd.DataFrame()
    faltam = [a for a in pool.index if a not in feito.index]
    if faltam:
        novo = _qualidade_modelo(faltam, list(pool.loc[faltam, "caminho"]), onnx)
        feito = pd.concat([feito, novo])
        feito.to_parquet(cache_q)
    pool = pool.join(feito)
    pool["fonte"] = "modelo"
    pool["cena"] = pool["cena_modelo"]
    pool["legivel"] = (pool["p_legivel"] >= P_LEGIVEL_MIN).astype(int)
    com_humano = pool.index.intersection(hum.index)
    h = hum.loc[com_humano]
    pool.loc[com_humano, "fonte"] = "humano"
    pool.loc[com_humano, "cena"] = h["cena"].fillna("").to_numpy()
    pool.loc[com_humano, "legivel"] = (h["legivel"] == 1).astype(int).to_numpy()
    print(pd.crosstab([pool["fonte"], pool["cena"]], pool["legivel"], margins=True))

    dev = sortear_dev(pool, N_DEV, SEMENTE)
    dev["arquivo"] = dev.index
    cols = ["arquivo", "lote", "cena", "fonte", "p_legivel", "posicao_lida", "subconjunto", "ordem"]
    dev[cols].to_csv(destino, index=False)
    print(pd.crosstab([dev["cena"], dev["subconjunto"]], dev["lote"], margins=True))
    print(pd.crosstab(dev["cena"], dev["fonte"]))
    print(f"{len(dev)} fotos -> {destino} (fora do git); sha256 da lista {sha_lista(dev.index)}")


def _dev(args) -> pd.DataFrame:
    dev = pd.read_csv(_dados(args) / "dev.csv", dtype=str, keep_default_na=False)
    gab = _gabarito(args)
    if set(dev["arquivo"]) & set(gab["arquivo"]):
        sys.exit("dev.csv tem foto do gabarito do M9: sorteio contaminado")
    return dev


# ---------------------------------------------------------------------------
# Localizacao (cache por foto)
# ---------------------------------------------------------------------------

def _achados_json(achados: list[om.Achado]) -> list[dict]:
    return [{"t": a.texto, "c": a.confianca, "b": list(a.caixa) if a.caixa else None}
            for a in achados]


def _achados_de(lista: list[dict]) -> list[om.Achado]:
    return [om.Achado(d["t"], d["c"], tuple(d["b"]) if d["b"] else None) for d in lista]


_MOTORES: dict = {}


def _motor(nome: str, **kw):
    """Motores pesados, um por processo (carregados na primeira chamada)."""
    chave = (nome, tuple(sorted(kw.items())))
    if chave not in _MOTORES:
        if nome == "rapid":
            _MOTORES[chave] = om.LeitorRapid()
        elif nome == "easy":
            import torch

            torch.set_num_threads(1)
            _MOTORES[chave] = om.LeitorEasy()
        elif nome == "vlm":
            _MOTORES[chave] = om.LeitorVLM(**kw)
        else:
            raise ValueError(nome)
    return _MOTORES[chave]


def localizar_foto(rgb: np.ndarray) -> dict:
    saida = {}
    for nome in ("rapid", "easy"):
        t0 = time.perf_counter()
        ach = _motor(nome).achados(rgb)
        saida[nome] = {"achados": _achados_json(ach), "seg": time.perf_counter() - t0}
    t0 = time.perf_counter()
    caixa = om.caixa_contorno(rgb)
    saida["contorno"] = {"caixa": list(caixa) if caixa else None, "seg": time.perf_counter() - t0}
    return saida


def _arquivo_loc(dados: Path, arquivo: str) -> Path:
    return dados / "cache" / "loc" / f"{arquivo}.json"


def _gravar_json(destino: Path, obj) -> None:
    destino.parent.mkdir(parents=True, exist_ok=True)
    tmp = destino.with_suffix(destino.suffix + ".tmp")
    tmp.write_text(json.dumps(obj))
    tmp.rename(destino)  # atomico: arquivo parcial nunca vira cache


def _init_worker() -> None:
    """Um nucleo por processo: Tesseract (OpenMP), OpenCV e torch sem threads proprias."""
    os.environ["OMP_THREAD_LIMIT"] = "1"
    os.environ["OMP_NUM_THREADS"] = "1"
    cv2.setNumThreads(1)


def _loc_tarefa(tarefa) -> str:
    base, dados, arquivo = tarefa
    destino = _arquivo_loc(Path(dados), arquivo)
    if destino.exists():
        return arquivo
    rgb = m9_ocr._rgb(m9_ocr._caminho(Path(base), arquivo))
    _gravar_json(destino, localizar_foto(rgb))
    return arquivo


def localizar_todas(args, arquivos: list[str]) -> None:
    dados, base = _dados(args), _base(args)
    pend = [a for a in arquivos if not _arquivo_loc(dados, a).exists()]
    print(f"localizacao: {len(arquivos) - len(pend)} no cache, {len(pend)} pendentes", flush=True)
    tarefas = [(str(base), str(dados), a) for a in pend]
    with get_context("spawn").Pool(args.procs, initializer=_init_worker) as pool:
        for i, _ in enumerate(pool.imap_unordered(_loc_tarefa, tarefas), 1):
            if i % 20 == 0 or i == len(tarefas):
                print(f"localizacao {i}/{len(tarefas)}", flush=True)


def caixa_auto(loc: dict, localizador: str, forma: tuple[int, int]):
    if localizador == "contorno":
        c = loc["contorno"]["caixa"]
        return tuple(c) if c else None
    return om.escolher_caixa(_achados_de(loc[localizador]["achados"]), forma)


# ---------------------------------------------------------------------------
# Pipelines
# ---------------------------------------------------------------------------

def pid(p: dict) -> str:
    return hashlib.sha1(json.dumps(p, sort_keys=True).encode()).hexdigest()[:12]


def familia(p: dict) -> str:
    return p["motor"]


def descrever(p: dict) -> str:
    partes = [f"loc={p['loc']}", f"motor={p['motor']}"]
    partes += [f"{k}={v}" for k, v in sorted(p.get("opc", {}).items()) if k != "tessdata"]
    if p.get("pre"):
        padrao = pre.Config()
        cfg = pre.Config.da_chave(p["pre"])
        dif = [f"{k}={getattr(cfg, k)}" for k in pre.ESPACO if getattr(cfg, k) != getattr(padrao, k)]
        partes.append("pre[" + ",".join(dif) + "]")
    return " ".join(partes)


def rodar_pipeline(p: dict, rgb: np.ndarray, loc: dict | None,
                   caixa_manual=None) -> tuple[str, float, bool]:
    """(texto lido, segundos, achou_caixa). Os segundos incluem a localizacao (do cache)."""
    motor, opc = p["motor"], p.get("opc", {})
    if p["loc"] == "foto":
        if motor in ("rapid", "easy"):
            return om.leitura(_achados_de(loc[motor]["achados"])), loc[motor]["seg"], True
        if motor == "vlm":
            t0 = time.perf_counter()
            img = rgb
            if opc.get("ampliar"):
                img = cv2.resize(rgb, None, fx=opc["ampliar"], fy=opc["ampliar"],
                                 interpolation=cv2.INTER_CUBIC)
            texto = om.leitura(_motor("vlm", modelo=opc["modelo"]).achados(img))
            return texto, time.perf_counter() - t0, True
        raise ValueError(f"motor sem modo foto inteira: {motor}")

    seg_loc = 0.0
    if p["loc"] == "manual":
        caixa = caixa_manual
    else:
        caixa = caixa_auto(loc, p["loc"], rgb.shape[:2])
        seg_loc = loc[p["loc"]]["seg"]
    achou = caixa is not None
    t0 = time.perf_counter()
    recorte = (ocr.recortar_caixa(rgb, caixa, margem=opc.get("margem", 0.1)) if achou
               else ocr.recorte_central(rgb, 0.5))
    img = pre.aplicar(recorte, pre.Config.da_chave(p["pre"])) if p.get("pre") else recorte
    if opc.get("ampliar"):
        img = cv2.resize(img, None, fx=opc["ampliar"], fy=opc["ampliar"],
                         interpolation=cv2.INTER_CUBIC)
    if motor == "tesseract":
        ach = om.tesseract_achados(img, lang=opc["lang"], psm=opc["psm"],
                                   oem=TESSDATA_MODELOS[opc["lang"]], tessdata=opc["tessdata"])
    elif motor == "ssocr":
        ach = om.ssocr_achados(img, opc["opcoes"])
    elif motor == "rapid":
        ach = _motor("rapid").achados(img, det=opc["det"], pad=opc["det"])
    elif motor == "easy":
        ach = _motor("easy").achados(img)
    elif motor == "vlm":
        ach = _motor("vlm", modelo=opc["modelo"]).achados(img)
    else:
        raise ValueError(motor)
    return om.leitura(ach), seg_loc + time.perf_counter() - t0, achou


def _resultados_dir(dados: Path, conjunto: str) -> Path:
    return dados / "resultados" / conjunto


def _feitos(arquivo_jsonl: Path) -> dict[str, dict]:
    """Linhas validas do .jsonl (uma linha cortada por queda e ignorada)."""
    saida = {}
    if arquivo_jsonl.exists():
        for linha in arquivo_jsonl.read_text().splitlines():
            try:
                d = json.loads(linha)
            except json.JSONDecodeError:
                continue
            saida[d["arquivo"]] = d
    return saida


def _registrar(dados: Path, conjunto: str, pipelines: list[dict]) -> None:
    indice = _resultados_dir(dados, conjunto) / "pipelines.json"
    atual = json.loads(indice.read_text()) if indice.exists() else {}
    for p in pipelines:
        atual[pid(p)] = p
    _gravar_json(indice, atual)


def _tarefa_foto(tarefa):
    base, dados, arquivo, pipelines, caixa_manual = tarefa
    rgb = m9_ocr._rgb(m9_ocr._caminho(Path(base), arquivo))
    loc_path = _arquivo_loc(Path(dados), arquivo)
    loc = json.loads(loc_path.read_text()) if loc_path.exists() else None
    saida = []
    for p in pipelines:
        texto, seg, achou = rodar_pipeline(p, rgb, loc, caixa_manual)
        saida.append((pid(p), {"arquivo": arquivo, "texto": texto, "seg": seg, "caixa": achou}))
    return saida


def executar(args, conjunto: str, pipelines: list[dict], arquivos: list[str],
             caixas_manuais: dict | None = None, procs: int | None = None) -> None:
    """Roda cada pipeline em cada foto que ainda nao tem resultado. Uma tarefa por foto."""
    dados, base = _dados(args), _base(args)
    pipelines = list({pid(p): p for p in pipelines}.values())
    _registrar(dados, conjunto, pipelines)
    pasta = _resultados_dir(dados, conjunto)
    feitos = {pid(p): set(_feitos(pasta / f"{pid(p)}.jsonl")) for p in pipelines}
    tarefas = []
    for a in arquivos:
        pend = [p for p in pipelines if a not in feitos[pid(p)]]
        if pend:
            tarefas.append((str(base), str(dados), a, pend, (caixas_manuais or {}).get(a)))
    total = sum(len(t[3]) for t in tarefas)
    print(f"{conjunto}: {len(pipelines)} pipelines x {len(arquivos)} fotos, {total} pendentes",
          flush=True)
    if not tarefas:
        return
    procs = procs or args.procs
    abertos: dict[str, object] = {}

    def gravar(lote):
        for k, d in lote:
            if k not in abertos:
                abertos[k] = open(pasta / f"{k}.jsonl", "a")  # noqa: SIM115 (fechados no finally)
            abertos[k].write(json.dumps(d) + "\n")
            abertos[k].flush()

    try:
        if procs == 1:
            for i, t in enumerate(tarefas, 1):
                gravar(_tarefa_foto(t))
                if i % 10 == 0:
                    print(f"{conjunto} {i}/{len(tarefas)} fotos", flush=True)
        else:
            with get_context("spawn").Pool(procs, initializer=_init_worker) as pool:
                for i, lote in enumerate(pool.imap_unordered(_tarefa_foto, tarefas), 1):
                    gravar(lote)
                    if i % 20 == 0 or i == len(tarefas):
                        print(f"{conjunto} {i}/{len(tarefas)} fotos", flush=True)
    finally:
        for f in abertos.values():
            f.close()


# ---------------------------------------------------------------------------
# Metricas
# ---------------------------------------------------------------------------

def metricas(df: pd.DataFrame, n_boot: int = 2000, semente: int = SEMENTE) -> dict:
    """Agrega o resultado por foto (`texto`, `rotulo`, `seg`). Proporcoes com Wilson; CER com
    bootstrap por foto (os caracteres da mesma foto nao sao independentes)."""
    n = len(df)
    comp = [ocr.comparar(t, r) for t, r in zip(df["texto"], df["rotulo"], strict=True)]
    exato = np.array([c["exato"] for c in comp])
    ult4 = np.array([c["ultimos4"] for c in comp])
    sem = np.array([c["previsto_norm"] == "" for c in comp])
    dist = np.array([c["distancia"] for c in comp], float)
    comp_rot = np.array([len(ocr.normalizar_leitura(r)) for r in df["rotulo"]], float)
    saida = {"n": n}
    for nome, v in (("exato", exato), ("ultimos4", ult4), ("sem_leitura", sem)):
        k = int(v.sum())
        lo, hi = ocr.wilson(k, n)
        saida.update({f"{nome}_n": k, nome: k / n if n else math.nan,
                      f"{nome}_ic95_inf": lo, f"{nome}_ic95_sup": hi})
    cer = dist.sum() / comp_rot.sum() if n else math.nan
    if n and n_boot:
        rng = np.random.default_rng(semente)
        idx = rng.integers(0, n, size=(n_boot, n))
        boots = dist[idx].sum(1) / comp_rot[idx].sum(1)
        lo, hi = np.percentile(boots, [2.5, 97.5])
    else:
        lo = hi = math.nan
    saida.update({"cer": cer, "cer_ic95_inf": lo, "cer_ic95_sup": hi,
                  "seg_p50": float(df["seg"].median()) if n else math.nan,
                  "seg_p95": float(df["seg"].quantile(0.95)) if n else math.nan})
    return saida


def tabela(dados: Path, conjunto: str, rotulos: pd.DataFrame, pids: list[str] | None = None,
           por_cena: bool = True, n_boot: int = 0) -> pd.DataFrame:
    """Uma linha por (pipeline, cena) com as metricas no conjunto. `rotulos`: arquivo, rotulo,
    cena. So entra o pipeline com resultado em todas as fotos de `rotulos`."""
    pasta = _resultados_dir(dados, conjunto)
    indice = json.loads((pasta / "pipelines.json").read_text())
    linhas = []
    for k, p in indice.items():
        if pids is not None and k not in pids:
            continue
        feitos = _feitos(pasta / f"{k}.jsonl")
        if not set(rotulos["arquivo"]) <= set(feitos):
            continue
        df = rotulos.assign(texto=[feitos[a]["texto"] for a in rotulos["arquivo"]],
                            seg=[feitos[a]["seg"] for a in rotulos["arquivo"]])
        grupos = [("todas", df)]
        if por_cena:
            grupos += list(df.groupby("cena"))
        for cena, g in grupos:
            linhas.append({"pid": k, "familia": familia(p), "loc": p["loc"], "cena": cena,
                           "pipeline": descrever(p), **metricas(g, n_boot=n_boot)})
    t = pd.DataFrame(linhas)
    if t.empty:
        return t
    return t.sort_values(["cena", "exato", "ultimos4", "cer", "seg_p50"],
                         ascending=[True, False, False, True, True], kind="stable")


def ranking(t: pd.DataFrame, familia_: str | None = None, top: int = 5) -> list[str]:
    """pids das `top` melhores (todas as cenas) pela regra do protocolo."""
    r = t[t["cena"] == "todas"]
    if familia_:
        r = r[r["familia"] == familia_]
    return list(r["pid"].head(top))


# ---------------------------------------------------------------------------
# Etapas do desenvolvimento
# ---------------------------------------------------------------------------

def _rotulos_dev(dev: pd.DataFrame) -> pd.DataFrame:
    return dev.rename(columns={"posicao_lida": "rotulo"})[["arquivo", "rotulo", "cena"]]


def _busca(dev):
    return dev[dev["subconjunto"] == "busca"]


def _tess(cfg: pre.Config, lang: str, psm: int, loc: str, tessdata: str) -> dict:
    return {"loc": loc, "motor": "tesseract", "pre": cfg.chave(),
            "opc": {"lang": lang, "psm": psm, "tessdata": tessdata}}


def _tessdata(args) -> str:
    return str(os.environ.get("M9C_TESSDATA") or _dados(args) / "tessdata")


def pipelines_aleatoria(args) -> list[dict]:
    td = _tessdata(args)
    cfgs_t = [RECEITA_M9] + pre.sortear(59, SEMENTE)
    ps = [_tess(c, lang, 7, "rapid", td) for c in cfgs_t for lang in ("eng", "ssd", "letsgodigital")]
    rng = random.Random(SEMENTE + 1)
    cfgs_s = pre.sortear(40, SEMENTE + 2)
    ps += [{"loc": "rapid", "motor": "ssocr", "pre": c.chave(),
            "opc": {"opcoes": rng.choice(SSOCR_OPCOES)}} for c in cfgs_s]
    # Neurais: sem binarizacao local agressiva demais, e sempre com a identidade (sem pre).
    cfgs_n = [pre.Config()] + pre.sortear(29, SEMENTE + 3)
    ps += [{"loc": "rapid", "motor": "rapid", "pre": c.chave(), "opc": {"det": det}}
           for c in cfgs_n for det in (False, True)]
    ps += [{"loc": "rapid", "motor": "easy", "pre": c.chave(), "opc": {}} for c in cfgs_n[:20]]
    ps.append({"loc": "rapid", "motor": "rapid", "pre": "", "opc": {"det": False}})
    ps.append({"loc": "rapid", "motor": "easy", "pre": "", "opc": {}})
    return ps


def dev_localizar(args) -> None:
    localizar_todas(args, list(_dev(args)["arquivo"]))


def _tabela_busca(args, dev) -> pd.DataFrame:
    return tabela(_dados(args), "dev", _rotulos_dev(_busca(dev)), por_cena=False)


def dev_aleatoria(args) -> None:
    dev = _dev(args)
    localizar_todas(args, list(dev["arquivo"]))
    executar(args, "dev", pipelines_aleatoria(args), list(_busca(dev)["arquivo"]))
    _mostrar(_tabela_busca(args, dev), 40)


def _indice(args) -> dict:
    return json.loads((_resultados_dir(_dados(args), "dev") / "pipelines.json").read_text())


def dev_gulosa(args) -> None:
    dev = _dev(args)
    t = _tabela_busca(args, dev)
    idx = _indice(args)
    novos = []
    for fam, top in GULOSA_TOP.items():
        for k in ranking(t, fam, top=top):
            p = idx[k]
            if not p.get("pre"):
                continue
            for viz in pre.vizinhas(pre.Config.da_chave(p["pre"])):
                novos.append({**p, "pre": viz.chave()})
    executar(args, "dev", novos, list(_busca(dev)["arquivo"]))
    _mostrar(_tabela_busca(args, dev), 40)


def dev_motores(args) -> None:
    """Variantes de motor sobre as 3 melhores configuracoes de pre de cada familia."""
    dev = _dev(args)
    t = _tabela_busca(args, dev)
    idx = _indice(args)
    td = _tessdata(args)
    novos = []
    for k in ranking(t, "tesseract", top=3):
        cfg = pre.Config.da_chave(idx[k]["pre"])
        novos += [_tess(cfg, lang, psm, "rapid", td)
                  for lang in TESSDATA_MODELOS for psm in (6, 7, 8, 13)]
    for k in ranking(t, "ssocr", top=3):
        novos += [{**idx[k], "opc": {"opcoes": o}} for o in SSOCR_OPCOES]
    for k in ranking(t, "rapid", top=3):
        novos += [{**idx[k], "opc": {"det": d}} for d in (False, True)]
    executar(args, "dev", novos, list(_busca(dev)["arquivo"]))
    _mostrar(_tabela_busca(args, dev), 40)


def pipelines_vlm() -> list[dict]:
    """Variantes de imagem (o prompt e fixo): foto inteira 1x e 2x (o qwen2.5-VL corta a imagem
    em blocos de 14 px; a 1x o display tem ~4 blocos de altura), recorte justo do detector
    ampliado 3x e recorte com contexto (margem de 60%) ampliado 2x. Sempre em cor."""
    ps = []
    for modelo in VLMS:
        ps += [{"loc": "foto", "motor": "vlm", "pre": "", "opc": {"modelo": modelo}},
               {"loc": "rapid", "motor": "vlm", "pre": "", "opc": {"modelo": modelo, "ampliar": 3}},
               {"loc": "foto", "motor": "vlm", "pre": "", "opc": {"modelo": modelo, "ampliar": 2}},
               {"loc": "rapid", "motor": "vlm", "pre": "",
                "opc": {"modelo": modelo, "ampliar": 2, "margem": 0.6}}]
    return ps


def dev_vlm(args) -> None:
    dev = _dev(args)
    arquivos = list(_busca(dev)["arquivo"])
    if args.n:
        arquivos = arquivos[: args.n]
    executar(args, "dev", pipelines_vlm(), arquivos, procs=1)
    t = tabela(_dados(args), "dev", _rotulos_dev(dev[dev["arquivo"].isin(arquivos)]),
               por_cena=False)
    _mostrar(t[t["familia"] == "vlm"], 10)


def melhores_por_familia(t: pd.DataFrame, top: int) -> list[str]:
    return [k for fam in FAMILIAS for k in ranking(t, fam, top)]


def dev_completo(args) -> None:
    """As 5 melhores de cada familia no busca, com cada localizador, no dev inteiro; mais a
    foto inteira do PP-OCRv4 e do EasyOCR. O VLM vai no `vlm_completo`."""
    dev = _dev(args)
    t = _tabela_busca(args, dev)
    idx = _indice(args)
    novos = [{"loc": "foto", "motor": "rapid", "pre": "", "opc": {}},
             {"loc": "foto", "motor": "easy", "pre": "", "opc": {}}]
    for fam in ("tesseract", "ssocr", "rapid", "easy"):
        for k in ranking(t, fam, top=5):
            novos += [{**idx[k], "loc": loc} for loc in LOCALIZADORES]
    executar(args, "dev", novos, list(dev["arquivo"]))
    _mostrar(tabela(_dados(args), "dev", _rotulos_dev(dev), por_cena=False), 40)


def dev_vlm_completo(args) -> None:
    """A melhor variante de VLM no busca, no dev inteiro (separada do `completo` porque o VLM
    roda na GPU, em serie, e pode andar em paralelo com a CPU)."""
    dev = _dev(args)
    t = _tabela_busca(args, dev)
    vlm = ranking(t, "vlm", top=1)
    if not vlm:
        sys.exit("nenhuma variante de VLM completa no subconjunto busca")
    executar(args, "dev", [_indice(args)[vlm[0]]], list(dev["arquivo"]), procs=1)
    t = tabela(_dados(args), "dev", _rotulos_dev(dev), por_cena=False)
    _mostrar(t[t["familia"] == "vlm"], 5)


def escolher_votacao(t: pd.DataFrame, dados: Path, dev: pd.DataFrame, candidatos: list[str],
                     tamanho: int = 3) -> tuple[list[str], dict]:
    """Melhor combinacao de `tamanho` pipelines (ordem = ranking individual) por acerto exato
    da maioria no dev."""
    pasta = _resultados_dir(dados, "dev")
    textos = {k: _feitos(pasta / f"{k}.jsonl") for k in candidatos}
    rot = _rotulos_dev(dev)
    melhor, melhor_m = None, None
    for combo in itertools.combinations(candidatos, tamanho):
        df = rot.assign(
            texto=[om.votar([textos[k][a]["texto"] for k in combo]) for a in rot["arquivo"]],
            seg=[sum(textos[k][a]["seg"] for k in combo) for a in rot["arquivo"]])
        m = metricas(df, n_boot=0)
        chave = (m["exato"], m["ultimos4"], -m["cer"])
        if melhor_m is None or chave > melhor_m[0]:
            melhor, melhor_m = list(combo), (chave, m)
    return melhor, melhor_m[1]


def dev_finalistas(args) -> None:
    dev = _dev(args)
    dados = _dados(args)
    t = tabela(dados, "dev", _rotulos_dev(dev), por_cena=True, n_boot=2000)
    idx = _indice(args)
    tt = t[t["cena"] == "todas"]
    melhor = {fam: ranking(t, fam, 1) for fam in FAMILIAS}
    neural = tt[tt["familia"].isin(["rapid", "easy"])]["pid"].head(1).tolist()
    candidatos = [k for fam in FAMILIAS for k in ranking(t, fam, 2)]
    candidatos = sorted(candidatos, key=lambda k: list(tt["pid"]).index(k))
    combo, m_voto = escolher_votacao(t, dados, dev, candidatos)
    finalistas = []
    if melhor["tesseract"]:
        finalistas.append(("F1_tesseract", [melhor["tesseract"][0]]))
    if neural:
        finalistas.append(("F2_ocr_neural", neural))
    if melhor["vlm"]:
        finalistas.append(("F3_vlm", [melhor["vlm"][0]]))
    finalistas.append(("F4_votacao", combo))
    ss = tt[tt["familia"] == "ssocr"].head(1)
    if len(ss) and float(ss["exato"].iloc[0]) > 0.05:
        finalistas.append(("F5_ssocr", [ss["pid"].iloc[0]]))
    else:
        usados = {k for _, ks in finalistas for k in ks if len(ks) == 1}
        resto = [k for k in tt["pid"] if k not in usados]
        finalistas.append(("F5_melhor_restante", resto[:1]))
    saida = {"protocolo": "ml/reports/ocr_m9c_protocolo.md", "semente": SEMENTE,
             "dev_n": len(dev), "dev_sha256": sha_lista(dev["arquivo"]),
             "finalistas": []}
    for nome, ks in finalistas:
        ps = [idx[k] for k in ks]
        linha = tt[tt["pid"] == ks[0]].iloc[0] if len(ks) == 1 else None
        saida["finalistas"].append({
            "nome": nome, "pipelines": ps, "descricao": [descrever(p) for p in ps],
            "dev_exato": float(linha["exato"]) if linha is not None else m_voto["exato"],
        })
    FINALISTAS.write_text(json.dumps(saida, indent=1, ensure_ascii=False) + "\n")
    _salvar_dev(t)
    for f in saida["finalistas"]:
        print(f["nome"], round(f["dev_exato"], 4), "|", " + ".join(f["descricao"]))
    print(f"-> {FINALISTAS} (commitar antes do teste) e {DEV_CSV}")


def _salvar_dev(t: pd.DataFrame) -> None:
    """Agregado versionado: as 10 melhores de cada familia (todas as cenas) e as linhas por
    cena delas. So taxas e contagens, sem leitura."""
    top = [k for fam in FAMILIAS for k in ranking(t, fam, 10)]
    sel = t[t["pid"].isin(top)].copy()
    sel.to_csv(DEV_CSV, index=False, float_format="%.4f")


def _mostrar(t: pd.DataFrame, n: int) -> None:
    cols = ["familia", "loc", "n", "exato", "ultimos4", "cer", "sem_leitura", "seg_p50", "pipeline"]
    with pd.option_context("display.width", 250, "display.max_colwidth", 140,
                           "display.max_rows", 500):
        r = t[t["cena"] == "todas"] if "cena" in t else t
        print(r[cols].head(n).round(3).to_string(index=False))


# ---------------------------------------------------------------------------
# Teste (uma vez)
# ---------------------------------------------------------------------------

def _selo(dados: Path) -> Path:
    return dados / "teste_selo.json"


def pipelines_teste(finalistas: dict) -> list[tuple[str, str, list[dict]]]:
    """(nome, localizacao, pipelines) de cada medida do teste: a localizacao automatica da
    finalista e, para as que leem um recorte, tambem o recorte manual (teto)."""
    saida = []
    for f in finalistas["finalistas"]:
        ps = f["pipelines"]
        saida.append((f["nome"], "auto", ps))
        if any(p["loc"] != "foto" for p in ps):
            saida.append((f["nome"], "manual",
                          [{**p, "loc": "manual"} if p["loc"] != "foto" else p for p in ps]))
    return saida


def teste(args) -> None:
    dados = _dados(args)
    if not FINALISTAS.exists():
        sys.exit(f"{FINALISTAS} nao existe: rode `dev finalistas` e commite antes do teste")
    if _selo(dados).exists() and not args.forcar:
        sys.exit(f"o teste ja rodou ({_selo(dados)}). Rodar de novo exige --forcar e vira desvio "
                 "declarado no relatorio.")
    finalistas = json.loads(FINALISTAS.read_text())
    gab = _gabarito(args)
    te = conjunto_teste(gab)
    print(f"teste: {len(te)} fotos com leitura conferida")
    arquivos = list(te["arquivo"])
    caixas = {r.arquivo: ocr.ler_caixa(r.recorte) for r in te.itertuples()}
    os.environ["OMP_THREAD_LIMIT"] = "1"
    localizar_todas(args, arquivos)
    todos = [p for _, _, ps in pipelines_teste(finalistas) for p in ps]
    executar(args, "teste", todos, arquivos, caixas_manuais=caixas, procs=1)
    _gravar_json(_selo(dados), {"quando": time.strftime("%Y-%m-%d %H:%M:%S"),
                                "finalistas_sha256": hashlib.sha256(FINALISTAS.read_bytes()).hexdigest(),
                                "forcado": bool(args.forcar)})
    relatorio(args)


def _texto_medida(dados: Path, conjunto: str, ps: list[dict], arquivos: list[str]):
    pasta = _resultados_dir(dados, conjunto)
    res = [_feitos(pasta / f"{pid(p)}.jsonl") for p in ps]
    if len(ps) == 1:
        return [res[0][a]["texto"] for a in arquivos], [res[0][a]["seg"] for a in arquivos]
    return ([om.votar([r[a]["texto"] for r in res]) for a in arquivos],
            [sum(r[a]["seg"] for r in res) for a in arquivos])


def confusoes(previsto: str, rotulo: str) -> list[tuple[str, str]]:
    """Pares (rotulo, previsto) digito a digito quando os dois tem o mesmo comprimento."""
    p, r = ocr.normalizar_leitura(previsto), ocr.normalizar_leitura(rotulo)
    if not p or len(p) != len(r):
        return []
    return [(a, b) for a, b in zip(r, p, strict=True)]


def tipo_erro(previsto: str, rotulo: str) -> str:
    """Classe do resultado de uma foto: exato, sem_leitura, 1_troca / 2+_trocas (mesmo
    comprimento), digito_a_mais_no_fim (casa decimal colada), outro_comprimento."""
    p, r = ocr.normalizar_leitura(previsto), ocr.normalizar_leitura(rotulo)
    if p == r:
        return "exato"
    if not p:
        return "sem_leitura"
    if len(p) == len(r):
        return "1_troca" if sum(a != b for a, b in zip(p, r, strict=True)) == 1 else "2+_trocas"
    if len(p) == len(r) + 1 and p.startswith(r):
        return "digito_a_mais_no_fim"
    return "outro_comprimento"


BUSCA_CSV = REPORTS / "ocr_m9c_busca.csv"
TIPOS_CSV = REPORTS / "ocr_m9c_erros_tipo.csv"


def _salvar_busca(args) -> None:
    """Agregado versionado do subconjunto busca (160 fotos do dev): as 10 melhores de cada
    familia, inclusive as variantes que nao foram ao dev inteiro (ssocr, recortes do VLM)."""
    dev = _dev(args)
    t = tabela(_dados(args), "dev", _rotulos_dev(_busca(dev)), por_cena=False, n_boot=2000)
    top = [k for fam in FAMILIAS for k in ranking(t, fam, 10)]
    t[t["pid"].isin(top)].to_csv(BUSCA_CSV, index=False, float_format="%.4f")


def relatorio(args) -> None:
    """Tabela do teste (finalistas x localizacao x cena) e analise de erros agregada."""
    dados = _dados(args)
    if not _selo(dados).exists():
        sys.exit("o teste ainda nao rodou")
    finalistas = json.loads(FINALISTAS.read_text())
    te = conjunto_teste(_gabarito(args))
    rot = te.rename(columns={"leitura_conferida": "rotulo"})[["arquivo", "rotulo", "cena"]]
    linhas, erros, por_foto, tipos = [], [], [], []
    for nome, loc, ps in pipelines_teste(finalistas):
        textos, segs = _texto_medida(dados, "teste", ps, list(rot["arquivo"]))
        df = rot.assign(texto=textos, seg=segs)
        for cena, g in [("todas", df)] + list(df.groupby("cena")):
            linhas.append({"finalista": nome, "localizacao": loc, "cena": cena, **metricas(g)})
        for r in df.itertuples():
            c = ocr.comparar(r.texto, r.rotulo)
            por_foto.append({"finalista": nome, "localizacao": loc, "arquivo": r.arquivo,
                             "cena": r.cena, "rotulo": ocr.normalizar_leitura(r.rotulo),
                             "previsto": c["previsto_norm"], "exato": c["exato"],
                             "distancia": c["distancia"]})
            tipos.append({"finalista": nome, "localizacao": loc, "cena": r.cena,
                          "tipo": tipo_erro(r.texto, r.rotulo)})
            for a, b in confusoes(r.texto, r.rotulo):
                erros.append({"finalista": nome, "localizacao": loc, "rotulo": a, "previsto": b})
    tab = pd.DataFrame(linhas)
    tab.to_csv(TESTE_CSV, index=False, float_format="%.4f")
    pd.DataFrame(por_foto).to_csv(dados / "teste_por_foto.csv", index=False)
    er = pd.DataFrame(erros)
    if len(er):
        er = (er[er["rotulo"] != er["previsto"]]
              .groupby(["finalista", "localizacao", "rotulo", "previsto"]).size()
              .rename("n").reset_index().sort_values("n", ascending=False))
    er.to_csv(ERROS_CSV, index=False)
    tp = (pd.DataFrame(tipos).groupby(["finalista", "localizacao", "tipo"]).size()
          .rename("n").reset_index())
    tp.to_csv(TIPOS_CSV, index=False)
    _salvar_busca(args)
    cols = ["finalista", "localizacao", "cena", "n", "exato_n", "exato", "exato_ic95_inf",
            "exato_ic95_sup", "ultimos4", "cer", "sem_leitura", "seg_p50", "seg_p95"]
    with pd.option_context("display.width", 250, "display.max_rows", 200):
        print(tab[cols].round(3).to_string(index=False))
        print(er.head(30).to_string(index=False))
        print(tp.pivot_table(index=["finalista", "localizacao"], columns="tipo", values="n",
                             fill_value=0).to_string())
    print(f"-> {TESTE_CSV}, {ERROS_CSV}; por foto em {dados / 'teste_por_foto.csv'} (fora do git)")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--base", help='pasta com os lotes (padrao: M9_BASE ou "Base cliente/")')
    p.add_argument("--dados", help="pasta fora do git para dev, caches e resultados")
    p.add_argument("--procs", type=int, default=8)
    sub = p.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("dev")
    d.add_argument("etapa", choices=["sortear", "localizar", "aleatoria", "gulosa", "motores",
                                     "vlm", "completo", "vlm_completo", "finalistas"])
    d.add_argument("--forcar", action="store_true")
    d.add_argument("--n", type=int, default=0, help="vlm: limita o numero de fotos")
    t = sub.add_parser("teste")
    t.add_argument("--forcar", action="store_true")
    sub.add_parser("relatorio")
    args = p.parse_args()
    if args.cmd == "dev":
        {"sortear": dev_sortear, "localizar": dev_localizar, "aleatoria": dev_aleatoria,
         "gulosa": dev_gulosa, "motores": dev_motores, "vlm": dev_vlm, "completo": dev_completo,
         "vlm_completo": dev_vlm_completo,
         "finalistas": dev_finalistas}[args.etapa](args)
    elif args.cmd == "teste":
        teste(args)
    else:
        relatorio(args)


if __name__ == "__main__":
    main()
