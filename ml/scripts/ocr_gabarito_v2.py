"""O pipeline do M9c, congelado, contra o gabarito humano cego v2.

Protocolo pre-registrado em `ml/reports/ocr_gabarito_v2_protocolo.md`. Ordem:

    cd ml
    uv run --group ocr python scripts/ocr_gabarito_v2.py conjunto    # contagens e intersecoes
    uv run --group ocr python scripts/ocr_gabarito_v2.py rodar       # selo + OCR (uma vez)
    uv run --group ocr python scripts/ocr_gabarito_v2.py relatorio   # metricas

As finalistas sao as de `reports/ocr_m9c_finalistas.json`, so com localizacao automatica, rodadas
pelas funcoes do `m9c_ocr.py` sem alteracao. `rodar` grava o selo antes de medir e recusa rodar de
novo sem `--forcar`; tambem roda as mesmas finalistas nas 92 fotos do teste do M9c (repeticao).

Fora do git (tem leitura): `<dados>` = --dados, OCR_V2_DADOS ou "Base cliente/_ocr_gabarito_v2":
selo, caches, resultados e `por_foto.csv`. Versionado: `reports/ocr_gabarito_v2_metricas.csv`
(so contagens e taxas).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import m9_ocr  # leitura dos CSVs dos lotes (declarada), a mesma do M9/M9c
import m9c_ocr as m9c

from mlinsp import ocr
from mlinsp import ocr_motores as om

RAIZ = Path(__file__).resolve().parents[2]
REPORTS = RAIZ / "ml" / "reports"
PROTOCOLO = REPORTS / "ocr_gabarito_v2_protocolo.md"
METRICAS_CSV = REPORTS / "ocr_gabarito_v2_metricas.csv"
CENAS_DISPLAY = ("digital", "eletromecanico")
PRINCIPAL = "F4_votacao"
CONJ_V2, CONJ_REP = "v2", "m9c_teste_repeticao"
BADGES = ("confere", "digitos_diferentes", "nao_leu")
TIPOS_DIV = ("igual", "ultimo_digito", "um_digito_outro", "dois_ou_mais", "tamanho_diferente")


# ---------------------------------------------------------------------------
# Funcoes puras (testadas com dados sinteticos)
# ---------------------------------------------------------------------------

def carregar_gabarito(piloto: pd.DataFrame, principal: pd.DataFrame) -> pd.DataFrame:
    """Uma linha por foto: arquivo, conjunto, lote, cena, legivel (int), leitura (str, zeros
    mantidos), motivo, quadro. Foto repetida entre os conjuntos e erro."""
    cols = ["nome_arquivo", "lote", "cena", "legivel", "leitura", "motivo", "quadro"]
    partes = []
    for nome, d in (("piloto", piloto), ("principal", principal)):
        p = d[cols].rename(columns={"nome_arquivo": "arquivo"}).copy()
        p["conjunto"] = nome
        partes.append(p)
    g = pd.concat(partes, ignore_index=True)
    if g["arquivo"].duplicated().any():
        raise ValueError("foto repetida entre piloto e principal")
    g["legivel"] = g["legivel"].astype(int)
    g["leitura"] = g["leitura"].fillna("").astype(str).str.strip()
    ruim = g[(g["legivel"] == 1) & ~g["leitura"].str.fullmatch(r"\d+")]
    if len(ruim):
        raise ValueError(f"{len(ruim)} legiveis sem leitura numerica")
    return g


def com_display(g: pd.DataFrame) -> pd.DataFrame:
    return g[g["cena"].isin(CENAS_DISPLAY)].reset_index(drop=True)


def digitos_brutos(texto: str | None) -> str:
    """Digitos da parte inteira, zeros a esquerda mantidos ('' sem digito)."""
    return ocr._digitos_inteiros(texto or "")


def votar_bruto(leituras: list[str]) -> str:
    """O texto bruto (parte inteira, zeros mantidos) do primeiro pipeline, na ordem de
    prioridade, cuja leitura normalizada e a vencedora de `om.votar`. A normalizacao do retorno e
    sempre igual a `om.votar(leituras)`."""
    vencedora = om.votar(leituras)
    if not vencedora:
        return ""
    return next(digitos_brutos(t) for t in leituras if ocr.normalizar_leitura(t) == vencedora)


def declarada_valida(texto: str | None) -> str:
    """A declarada normalizada, ou '' se vazia, NA ou sem digito."""
    t = (texto or "").strip()
    if t.upper() == "NA" or not any(ch.isdigit() for ch in t):
        return ""
    return ocr.normalizar_leitura(t)


def badge(leitura_ocr: str | None, declarada: str) -> str:
    """O que a fila mostraria: OCR x declarada, sem zeros a esquerda."""
    o = ocr.normalizar_leitura(leitura_ocr)
    if not o:
        return "nao_leu"
    return "confere" if o == ocr.normalizar_leitura(declarada) else "digitos_diferentes"


def tipo_divergencia(humano: str, declarada: str) -> str:
    """Humano x declarada sem zeros a esquerda, classes mutuamente exclusivas (TIPOS_DIV)."""
    h, d = ocr.normalizar_leitura(humano), ocr.normalizar_leitura(declarada)
    if h == d:
        return "igual"
    if len(h) != len(d):
        return "tamanho_diferente"
    dif = [i for i, (a, b) in enumerate(zip(h, d, strict=True)) if a != b]
    if len(dif) == 1:
        return "ultimo_digito" if dif[0] == len(h) - 1 else "um_digito_outro"
    return "dois_ou_mais"


def taxa(k: int, n: int) -> dict:
    lo, hi = ocr.wilson(int(k), int(n))
    return {"k": int(k), "n": int(n), "taxa": k / n if n else float("nan"),
            "ic95_inf": lo, "ic95_sup": hi}


def pesos_celula(amostra: pd.DataFrame, arquivos: list[str]) -> pd.Series:
    """Peso de cada foto rotulada = N da celula (lote x categoria) no pool / n rotulado na celula.
    `amostra`: arquivo, lote, categoria, n_categoria_pool (a amostra.csv do rotulador)."""
    a = amostra.set_index("arquivo").loc[arquivos, ["lote", "categoria", "n_categoria_pool"]]
    n = a.groupby(["lote", "categoria"])["n_categoria_pool"].transform("size")
    return a["n_categoria_pool"].astype(float) / n


def media_ponderada(valores, pesos) -> float:
    v, p = np.asarray(valores, float), np.asarray(pesos, float)
    return float((v * p).sum() / p.sum()) if p.sum() else float("nan")


def tabela_badge(df: pd.DataFrame, col_badge: str) -> pd.DataFrame:
    """Contagens badge (linhas) x humano vs declarada (colunas igual/diferente). `df` precisa de
    `col_badge` e `humano_difere` (bool)."""
    t = pd.crosstab(df[col_badge], df["humano_difere"].map({False: "igual", True: "diferente"}))
    return t.reindex(index=list(BADGES), columns=["igual", "diferente"], fill_value=0)


def derivadas_badge(t: pd.DataFrame) -> dict[str, dict]:
    """Falso conforto, valor preditivo e sensibilidade do alerta a partir de `tabela_badge`."""
    dif = int(t["diferente"].sum())
    return {
        "falso_conforto": taxa(t.loc["confere", "diferente"], t.loc["confere"].sum()),
        "vpp_alerta": taxa(t.loc["digitos_diferentes", "diferente"],
                           t.loc["digitos_diferentes"].sum()),
        "sensibilidade_alerta": taxa(t.loc["digitos_diferentes", "diferente"], dif),
        "confere_quando_igual": taxa(t.loc["confere", "igual"], t["igual"].sum()),
        "nao_leu_quando_diferente": taxa(t.loc["nao_leu", "diferente"], dif),
    }


def leituras_finalista(ps: list[dict], res: dict[str, dict], arquivo: str) -> tuple[str, float]:
    """(texto bruto, segundos) de uma finalista numa foto, a partir dos resultados por pid."""
    textos = [res[m9c.pid(p)][arquivo]["texto"] for p in ps]
    seg = sum(res[m9c.pid(p)][arquivo]["seg"] for p in ps)
    if len(ps) == 1:
        return textos[0], seg
    return votar_bruto(textos), seg


# ---------------------------------------------------------------------------
# Caminhos e dados
# ---------------------------------------------------------------------------

def _base(args) -> Path:
    return Path(args.base or os.environ.get("M9_BASE") or RAIZ / "Base cliente")


def _dados(args) -> Path:
    d = Path(args.dados or os.environ.get("OCR_V2_DADOS") or _base(args) / "_ocr_gabarito_v2")
    d.mkdir(parents=True, exist_ok=True)
    return d


def _v2(args) -> Path:
    return _base(args) / "_rotulador_v2"


def _csvs_gabarito(args) -> tuple[Path, Path]:
    v2 = _v2(args)
    return (v2 / "piloto" / "saida_adjudicada" / "piloto_consolidado.csv",
            v2 / "principal" / "rotulos_v2" / "davi_melo" / "principal.csv")


def _ler(caminho: Path) -> pd.DataFrame:
    return pd.read_csv(caminho, dtype=str, keep_default_na=False)


def _args_m9c(args) -> argparse.Namespace:
    """Namespace para as funcoes do m9c_ocr apontando para a pasta nova (em serie)."""
    return argparse.Namespace(base=str(_base(args)), dados=str(_dados(args)), procs=1,
                              forcar=False)


def _arquivos_usados_antes(base: Path) -> set[str]:
    """Fotos citadas pelo M9 e pelo M9c: CSVs com coluna `arquivo` e o cache de localizacao.
    CSV que nao abre ou sem a coluna `arquivo` e listado na saida (nao some calado)."""
    usados: set[str] = set()
    for pasta in (base / "_m9_ocr", base / "_m9c_ocr"):
        for p in sorted(pasta.rglob("*.csv")):
            try:
                c = pd.read_csv(p, dtype=str, usecols=lambda col: col == "arquivo")
            except (ValueError, pd.errors.ParserError, UnicodeDecodeError) as e:
                print(f"intersecao: CSV pulado (erro de leitura: {type(e).__name__}): {p}")
                continue
            if "arquivo" not in c:
                print(f"intersecao: CSV pulado (sem coluna arquivo): {p}")
                continue
            usados |= set(c["arquivo"].dropna())
    loc = base / "_m9c_ocr" / "cache" / "loc"
    usados |= {p.name[: -len(".json")] for p in loc.glob("*.json")}
    return usados


def montar(args) -> tuple[pd.DataFrame, dict]:
    """Gabarito com display, declarada e exclusoes. Devolve (conjunto, contagens)."""
    base = _base(args)
    pil, pri = (_ler(c) for c in _csvs_gabarito(args))
    g = carregar_gabarito(pil, pri)
    cont = {"fotos": len(g), "com_display": int(g["cena"].isin(CENAS_DISPLAY).sum())}
    g = com_display(g)
    usados = _arquivos_usados_antes(base)
    inter = sorted(set(g["arquivo"]) & usados)
    cont["intersecao_m9_m9c"] = len(inter)
    g = g[~g["arquivo"].isin(inter)].reset_index(drop=True)
    csvs = m9_ocr._ler_csvs(base)
    g["declarada"] = [declarada_valida(csvs.at[a, "posicao_lida"]) if a in csvs.index else ""
                      for a in g["arquivo"]]
    g["multimedidor"] = [a in csvs.index and "/" in csvs.at[a, "medidores"] for a in g["arquivo"]]
    cont["sem_declarada"] = int((g["declarada"] == "").sum())
    cont["multimedidor"] = int(g["multimedidor"].sum())
    cont["legiveis"] = int((g["legivel"] == 1).sum())
    cont["ilegiveis_com_display"] = int((g["legivel"] == 0).sum())
    return g, cont


def _sha(caminho: Path) -> str:
    return hashlib.sha256(caminho.read_bytes()).hexdigest()


def _ollama_digest(modelo: str) -> str:
    with urllib.request.urlopen("http://localhost:11434/api/tags", timeout=10) as r:
        tags = json.loads(r.read())["models"]
    return next((m["digest"] for m in tags if m["name"] == modelo), "")


def _ollama_versao() -> str:
    with urllib.request.urlopen("http://localhost:11434/api/version", timeout=10) as r:
        return json.loads(r.read()).get("version", "")


def hashes(args) -> dict:
    src = RAIZ / "ml" / "src" / "mlinsp"
    arquivos = {
        "protocolo": PROTOCOLO,
        "script": Path(__file__).resolve(),
        "m9c_ocr.py": RAIZ / "ml" / "scripts" / "m9c_ocr.py",
        "m9_ocr.py": RAIZ / "ml" / "scripts" / "m9_ocr.py",
        "ocr.py": src / "ocr.py",
        "ocr_motores.py": src / "ocr_motores.py",
        "ocr_pre.py": src / "ocr_pre.py",
        "finalistas": m9c.FINALISTAS,
    }
    pil, pri = _csvs_gabarito(args)
    arquivos["piloto_consolidado.csv"] = pil
    arquivos["principal.csv"] = pri
    return {k: _sha(v) for k, v in arquivos.items()}


def _versao_pacote(nome: str) -> str:
    from importlib.metadata import PackageNotFoundError, version

    try:
        return version(nome)
    except PackageNotFoundError:
        return ""


def _versao_tesseract() -> str:
    try:
        p = subprocess.run(["tesseract", "--version"], capture_output=True, text=True,
                           check=False, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    linhas = (p.stdout or p.stderr).splitlines()
    return linhas[0].strip() if linhas else ""


def ambiente() -> dict:
    """Dependencias que mudam a saida sem mudar o codigo: uv.lock e as versoes dos motores."""
    lock = RAIZ / "ml" / "uv.lock"
    return {"uv.lock": _sha(lock) if lock.exists() else "",
            "rapidocr-onnxruntime": _versao_pacote("rapidocr-onnxruntime"),
            "easyocr": _versao_pacote("easyocr"),
            "tesseract": _versao_tesseract()}


def _commit() -> str:
    return subprocess.run(["git", "-C", str(RAIZ), "rev-parse", "HEAD"], capture_output=True,
                          text=True, check=True).stdout.strip()


def _finalistas() -> list[tuple[str, list[dict]]]:
    f = json.loads(m9c.FINALISTAS.read_text())
    return [(x["nome"], x["pipelines"]) for x in f["finalistas"]]


# ---------------------------------------------------------------------------
# Etapas
# ---------------------------------------------------------------------------

def conjunto(args) -> None:
    g, cont = montar(args)
    print(json.dumps(cont, indent=1))
    print(pd.crosstab([g["conjunto"], g["cena"]], g["legivel"], margins=True))


def _aquecer_vlm(ps: list[dict]) -> None:
    modelos = {p["opc"]["modelo"] for p in ps if p["motor"] == "vlm"}
    sintetica = np.full((480, 360, 3), 200, np.uint8)
    for m in modelos:
        m9c._motor("vlm", modelo=m).responder(sintetica)


def _load() -> list[float]:
    return [round(x, 2) for x in os.getloadavg()]


def diferencas_retomada(anterior: dict, atual: dict) -> list[str]:
    """O que impede retomar uma execucao interrompida: hashes de codigo e dados, digest do VLM,
    versao do Ollama e, se o selo anterior gravou, o ambiente (uv.lock e versoes dos motores)."""
    dif = [f"sha256:{k}" for k in sorted(set(anterior["sha256"]) | set(atual["sha256"]))
           if anterior["sha256"].get(k) != atual["sha256"].get(k)]
    dif += [k for k in ("vlm_digest", "ollama") if anterior.get(k) != atual.get(k)]
    if "ambiente" in anterior:
        dif += [f"ambiente:{k}" for k in sorted(set(anterior["ambiente"]) | set(atual["ambiente"]))
                if anterior["ambiente"].get(k) != atual["ambiente"].get(k)]
    return dif


def arquivar_execucao(dados: Path, selo: dict) -> Path:
    """--forcar: move o selo, os resultados e o cache de localizacao da execucao anterior para
    `arquivo_<inicio>/` (nada e apagado) e deixa a pasta pronta para medir do zero."""
    carimbo = selo.get("inicio", "sem_inicio").replace(" ", "_").replace(":", "")
    destino = dados / f"arquivo_{carimbo}"
    if destino.exists():
        sys.exit(f"{destino} ja existe: arquivamento recusado para nao misturar execucoes")
    destino.mkdir(parents=True)
    (dados / "selo.json").rename(destino / f"selo_{carimbo}.json")
    for rel in ("resultados", "cache/loc"):
        origem = dados / rel
        if origem.exists():
            (destino / rel).parent.mkdir(parents=True, exist_ok=True)
            origem.rename(destino / rel)
    return destino


def rodar(args) -> None:
    dados = _dados(args)
    selo = dados / "selo.json"
    anterior = json.loads(selo.read_text()) if selo.exists() else None
    if anterior and "fim" in anterior and not args.forcar:
        sys.exit(f"ja rodou ({selo}). Rodar de novo exige --forcar (arquiva a execucao anterior, "
                 "mede do zero) e vira desvio declarado.")
    g, cont = montar(args)
    fin = _finalistas()
    todos = [p for _, ps in fin for p in ps]
    vlm = next(p["opc"]["modelo"] for p in todos if p["motor"] == "vlm")
    atual = {"sha256": hashes(args), "vlm_digest": _ollama_digest(vlm), "ollama": _ollama_versao(),
             "ambiente": ambiente()}
    if anterior and args.forcar:
        print(f"execucao anterior arquivada em {arquivar_execucao(dados, anterior)}")
        anterior = None
    if anterior:
        # Execucao interrompida: retoma do cache por (pipeline, foto) se nada mudou.
        dif = diferencas_retomada(anterior, atual)
        if dif:
            sys.exit(f"execucao interrompida com diferencas ({', '.join(dif)}): nao retoma")
        anterior["retomadas"] = anterior.get("retomadas", 0) + 1
        m9c._gravar_json(selo, anterior)
    else:
        m9c._gravar_json(selo, {
            "inicio": time.strftime("%Y-%m-%d %H:%M:%S"), "commit_base": _commit(),
            "vlm": vlm, **atual, "contagens": cont, "load_inicio": _load(),
            "forcado": bool(args.forcar)})
    os.environ["OMP_THREAD_LIMIT"] = "1"
    a = _args_m9c(args)
    _aquecer_vlm(todos)
    arquivos = list(g["arquivo"])
    m9c.localizar_todas(a, arquivos)
    m9c.executar(a, CONJ_V2, todos, arquivos, procs=1)
    rep = list(m9c.conjunto_teste(m9c._gabarito(a))["arquivo"])
    m9c.localizar_todas(a, rep)
    m9c.executar(a, CONJ_REP, todos, rep, procs=1)
    s = json.loads(selo.read_text())
    s.update({"fim": time.strftime("%Y-%m-%d %H:%M:%S"), "load_fim": _load()})
    m9c._gravar_json(selo, s)
    print(f"selo: {selo}")


# ---------------------------------------------------------------------------
# Relatorio
# ---------------------------------------------------------------------------

def _resultados(dados: Path, conj: str, ps: list[dict]) -> dict[str, dict]:
    pasta = m9c._resultados_dir(dados, conj)
    return {m9c.pid(p): m9c._feitos(pasta / f"{m9c.pid(p)}.jsonl") for p in ps}


def por_foto(args, g: pd.DataFrame) -> pd.DataFrame:
    """Uma linha por foto com a saida bruta e o tempo de cada finalista e da localizacao."""
    dados = _dados(args)
    fin = _finalistas()
    res = _resultados(dados, CONJ_V2, [p for _, ps in fin for p in ps])
    df = g.copy()
    for nome, ps in fin:
        out = [leituras_finalista(ps, res, a) for a in df["arquivo"]]
        df[f"{nome}_texto"] = [digitos_brutos(t) for t, _ in out]
        df[f"{nome}_seg"] = [s for _, s in out]
    for loc in ("rapid", "easy"):
        df[f"loc_{loc}_seg"] = [json.loads(m9c._arquivo_loc(dados, a).read_text())[loc]["seg"]
                                for a in df["arquivo"]]
    return df


def _linha(metrica: str, recorte: str, valor: str, finalista: str, t: dict) -> dict:
    return {"metrica": metrica, "finalista": finalista, "recorte": recorte, "valor": valor, **t}


def metricas_v2(df: pd.DataFrame) -> list[dict]:
    linhas = []
    leg = df[df["legivel"] == 1]
    ileg = df[df["legivel"] == 0]
    recortes = [("total", "todas", leg)]
    for col in ("cena", "lote", "conjunto", "quadro"):
        recortes += [(col, str(v), sub) for v, sub in leg.groupby(col)]
    for nome, _ in _finalistas():
        col = f"{nome}_texto"
        for rec, val, sub in recortes:
            norm = sub[col].map(ocr.normalizar_leitura)
            hum = sub["leitura"].map(ocr.normalizar_leitura)
            n = len(sub)
            linhas.append(_linha("exato", rec, val, nome, taxa((norm == hum).sum(), n)))
            linhas.append(_linha("exato_zeros", rec, val, nome,
                                 taxa((sub[col] == sub["leitura"]).sum(), n)))
            ult4 = [ocr.comparar(t, h)["ultimos4"] for t, h in zip(sub[col], sub["leitura"],
                                                                    strict=True)]
            linhas.append(_linha("ultimos4", rec, val, nome, taxa(sum(ult4), n)))
            linhas.append(_linha("nao_leu", rec, val, nome, taxa((norm == "").sum(), n)))
        leu = ileg[col].map(ocr.normalizar_leitura) != ""
        linhas.append(_linha("ilegivel_devolve_numero", "total", "todas", nome,
                             taxa(leu.sum(), len(ileg))))
        for col_r in ("motivo", "cena"):
            for v, sub in ileg.groupby(col_r):
                leu_s = sub[col].map(ocr.normalizar_leitura) != ""
                linhas.append(_linha("ilegivel_devolve_numero", col_r, v or "(vazio)", nome,
                                     taxa(leu_s.sum(), len(sub))))
    return linhas


def metricas_badge(df: pd.DataFrame) -> tuple[list[dict], dict[str, pd.DataFrame]]:
    linhas, tabelas = [], {}
    com_dec = df[df["declarada"] != ""].copy()
    com_dec["humano_difere"] = (com_dec["leitura"].map(ocr.normalizar_leitura)
                                != com_dec["declarada"])
    leg = com_dec[com_dec["legivel"] == 1]
    ileg = com_dec[com_dec["legivel"] == 0]
    for nome in (PRINCIPAL, "F3_vlm", "F2_ocr_neural"):
        colb = f"badge_{nome}"
        leg = leg.assign(**{colb: [badge(t, d) for t, d in zip(leg[f"{nome}_texto"],
                                                                 leg["declarada"], strict=True)]})
        ileg = ileg.assign(**{colb: [badge(t, d) for t, d in zip(ileg[f"{nome}_texto"],
                                                                   ileg["declarada"], strict=True)]})
        t = tabela_badge(leg, colb)
        tabelas[f"legiveis_{nome}"] = t
        for chave, v in derivadas_badge(t).items():
            linhas.append(_linha(chave, "legiveis", "todas", nome, v))
        for b in BADGES:
            for hd in ("igual", "diferente"):
                linhas.append(_linha("badge_contagem", f"legiveis_humano_{hd}", b, nome,
                                     taxa(t.loc[b, hd], len(leg))))
            linhas.append(_linha("badge_ilegiveis", "ilegiveis", b, nome,
                                 taxa((ileg[colb] == b).sum(), len(ileg))))
        for cena, sub in leg.groupby("cena"):
            for chave, v in derivadas_badge(tabela_badge(sub, colb)).items():
                linhas.append(_linha(chave, "cena", cena, nome, v))
    return linhas, tabelas


def metricas_humano(df: pd.DataFrame) -> list[dict]:
    leg = df[(df["legivel"] == 1) & (df["declarada"] != "")].copy()
    leg["tipo"] = [tipo_divergencia(h, d) for h, d in zip(leg["leitura"], leg["declarada"],
                                                           strict=True)]
    linhas = []
    recortes = [("total", "todas", leg)]
    for col in ("cena", "conjunto", "multimedidor"):
        recortes += [(col, str(v), sub) for v, sub in leg.groupby(col)]
    for rec, val, sub in recortes:
        linhas.append(_linha("humano_difere_declarada", rec, val, "-",
                             taxa((sub["tipo"] != "igual").sum(), len(sub))))
        for tp in TIPOS_DIV[1:]:
            linhas.append(_linha(f"tipo_{tp}", rec, val, "-", taxa((sub["tipo"] == tp).sum(),
                                                                   len(sub))))
    return linhas


def estrutura_tamanho(humano: str, declarada: str) -> str:
    """Para divergencia de tamanho (sem zeros a esquerda): como as duas leituras se relacionam."""
    h, d = ocr.normalizar_leitura(humano), ocr.normalizar_leitura(declarada)
    if d.startswith(h):
        return "declarada_com_digitos_a_mais_no_fim"
    if h.startswith(d):
        return "humano_com_digitos_a_mais_no_fim"
    if d.endswith(h) or h.endswith(d):
        return "diferem_so_no_inicio"
    return "sem_prefixo_nem_sufixo_comum"


def faixa_digitos(leitura: str) -> str:
    """Faixa do numero de digitos significativos da leitura humana."""
    n = len(ocr.normalizar_leitura(leitura))
    return "1-3" if n <= 3 else str(n)


def metricas_analise(df: pd.DataFrame) -> list[dict]:
    """Analise de erros da votacao nas legiveis: acerto por numero de digitos, tipo de erro,
    composicao dos alertas e das divergencias humano x declarada. So contagens."""
    leg = df[df["legivel"] == 1].copy()
    ocr_n = leg[f"{PRINCIPAL}_texto"].map(ocr.normalizar_leitura)
    hum_n = leg["leitura"].map(ocr.normalizar_leitura)
    leg["ok"] = ocr_n == hum_n
    leg["faixa"] = leg["leitura"].map(faixa_digitos)
    leg["erro"] = [m9c.tipo_erro(o, h) for o, h in zip(leg[f"{PRINCIPAL}_texto"], leg["leitura"],
                                                        strict=True)]
    linhas = []
    for faixa, sub in leg.groupby("faixa"):
        linhas.append(_linha("exato_por_digitos", "digitos_humano", faixa, PRINCIPAL,
                             taxa(sub["ok"].sum(), len(sub))))
    for tp, k in leg["erro"].value_counts().items():
        linhas.append(_linha("tipo_erro", "legiveis", tp, PRINCIPAL, taxa(k, len(leg))))

    dec = leg[leg["declarada"] != ""].copy()
    o = dec[f"{PRINCIPAL}_texto"].map(ocr.normalizar_leitura)
    h = dec["leitura"].map(ocr.normalizar_leitura)
    difere = h != dec["declarada"]
    alerta = (o != "") & (o != dec["declarada"])
    falsos = dec[alerta & ~difere]
    for tp, k in falsos["erro"].value_counts().items():
        linhas.append(_linha("alerta_falso_tipo_erro", "legiveis", tp, PRINCIPAL,
                             taxa(k, len(falsos))))
    verd = alerta & difere
    linhas.append(_linha("alerta_verdadeiro_ocr_igual_humano", "legiveis", "todas", PRINCIPAL,
                         taxa((verd & (o == h)).sum(), verd.sum())))
    conforto_falso = dec[(o == dec["declarada"]) & difere]
    for tp in conforto_falso.apply(lambda r: tipo_divergencia(r["leitura"], r["declarada"]),
                                   axis=1).value_counts().items():
        linhas.append(_linha("falso_conforto_tipo", "legiveis", tp[0], PRINCIPAL,
                             taxa(tp[1], len(conforto_falso))))

    div = dec[difere]
    linhas.append(_linha("declarada_maior_que_humano", "humano_difere", "todas", "-",
                         taxa((div["declarada"].astype(int)
                               > div["leitura"].map(ocr.normalizar_leitura).astype(int)).sum(),
                              len(div))))
    tam = div[[tipo_divergencia(a, b) == "tamanho_diferente"
               for a, b in zip(div["leitura"], div["declarada"], strict=True)]]
    est = pd.Series([estrutura_tamanho(a, b) for a, b in zip(tam["leitura"], tam["declarada"],
                                                              strict=True)], dtype=str)
    for e, k in est.value_counts().items():
        linhas.append(_linha("estrutura_tamanho_diferente", "humano_difere", e, "-",
                             taxa(k, len(tam))))
    return linhas


def z_duas_proporcoes(k1: int, n1: int, k2: int, n2: int) -> tuple[float, float]:
    """Teste z de duas proporcoes (variancia agrupada), bicaudal: (z, p)."""
    p = (k1 + k2) / (n1 + n2)
    ep = math.sqrt(p * (1 - p) * (1 / n1 + 1 / n2))
    z = (k1 / n1 - k2 / n2) / ep if ep else float("nan")
    return z, math.erfc(abs(z) / math.sqrt(2))


def metricas_tempo(df: pd.DataFrame) -> list[dict]:
    linhas = []
    cols = ["loc_rapid_seg", "loc_easy_seg"] + [f"{n}_seg" for n, _ in _finalistas()]
    for c in cols:
        s = df[c]
        linhas.append({"metrica": "segundos", "finalista": c.removesuffix("_seg"),
                       "recorte": "com_display", "valor": "por_foto", "n": len(s),
                       "p50": float(s.median()), "p95": float(s.quantile(0.95))})
    return linhas


def metricas_repeticao(args) -> list[dict]:
    """As finalistas de novo nas 92 do M9c: acerto agora x no M9c e saidas identicas."""
    dados = _dados(args)
    a = _args_m9c(args)
    te = m9c.conjunto_teste(m9c._gabarito(a))
    arquivos = list(te["arquivo"])
    fin = _finalistas()
    todos = [p for _, ps in fin for p in ps]
    agora = _resultados(dados, CONJ_REP, todos)
    antes_dir = _base(args) / "_m9c_ocr"
    antes = _resultados(antes_dir, "teste", todos)
    linhas = []
    for nome, ps in fin:
        t_ag = [leituras_finalista(ps, agora, f)[0] for f in arquivos]
        t_an = [leituras_finalista(ps, antes, f)[0] for f in arquivos]
        ex_ag = sum(ocr.comparar(t, r)["exato"] for t, r in zip(t_ag, te["leitura_conferida"],
                                                                strict=True))
        ex_an = sum(ocr.comparar(t, r)["exato"] for t, r in zip(t_an, te["leitura_conferida"],
                                                                strict=True))
        iguais = sum(ocr.normalizar_leitura(x) == ocr.normalizar_leitura(y)
                     for x, y in zip(t_ag, t_an, strict=True))
        n = len(arquivos)
        linhas.append(_linha("repeticao_exato_agora", "m9c_teste", "auto", nome, taxa(ex_ag, n)))
        linhas.append(_linha("repeticao_exato_m9c", "m9c_teste", "auto", nome, taxa(ex_an, n)))
        linhas.append(_linha("repeticao_saida_identica", "m9c_teste", "auto", nome,
                             taxa(iguais, n)))
    return linhas


def metricas_ponderadas(args, df: pd.DataFrame) -> list[dict]:
    amostra = _ler(_v2(args) / "amostra.csv")
    pil, pri = (_ler(c) for c in _csvs_gabarito(args))
    rotuladas = list(pil["nome_arquivo"]) + list(pri["nome_arquivo"])
    peso = pesos_celula(amostra, rotuladas)
    leg = df[df["legivel"] == 1]
    w = peso.loc[leg["arquivo"]].to_numpy()
    acerto = (leg[f"{PRINCIPAL}_texto"].map(ocr.normalizar_leitura)
              == leg["leitura"].map(ocr.normalizar_leitura))
    linhas = [{"metrica": "exato_ponderado", "finalista": PRINCIPAL, "recorte": "legiveis",
               "valor": "pool", "n": len(leg), "taxa": media_ponderada(acerto, w)}]
    ld = leg[leg["declarada"] != ""]
    wd = peso.loc[ld["arquivo"]].to_numpy()
    dif = ld["leitura"].map(ocr.normalizar_leitura) != ld["declarada"]
    linhas.append({"metrica": "humano_difere_declarada_ponderado", "finalista": "-",
                   "recorte": "legiveis", "valor": "pool", "n": len(ld),
                   "taxa": media_ponderada(dif, wd)})
    w_all = peso.loc[df["arquivo"]].to_numpy()
    linhas.append({"metrica": "fracao_legivel_ponderada", "finalista": "-",
                   "recorte": "com_display", "valor": "pool", "n": len(df),
                   "taxa": media_ponderada(df["legivel"] == 1, w_all)})
    return linhas


def hashes_mudados(selo: dict, atual: dict) -> list[str]:
    """Hashes do selo que nao batem com os atuais, exceto o do proprio script (o relatorio pode
    mudar sem mudar a medida; o codigo que mede esta em m9c_ocr e nos modulos)."""
    return [k for k in sorted(set(selo["sha256"]) | set(atual))
            if k != "script" and selo["sha256"].get(k) != atual.get(k)]


def conferir_selo(args) -> None:
    selo = json.loads((_dados(args) / "selo.json").read_text())
    if "fim" not in selo:
        sys.exit("a execucao do selo nao terminou: rode `rodar` para retomar")
    atual = hashes(args)
    dif = hashes_mudados(selo, atual)
    if dif and not args.aceitar_hash_diferente:
        sys.exit(f"mudou desde o selo: {dif}. O relatorio nao atesta resultados de outro codigo ou "
                 "gabarito; use --aceitar-hash-diferente so para analise declarada como desvio.")
    if dif:
        print(f"DESVIO ACEITO: mudou desde o selo: {dif}")
    if atual["script"] != selo["sha256"]["script"]:
        print("script mudou desde o selo (so o relatorio; a medida e do m9c_ocr e dos modulos)")
    print({k: selo[k] for k in ("inicio", "fim", "commit_base", "vlm", "vlm_digest", "ollama",
                                "ambiente", "load_inicio", "load_fim", "forcado", "retomadas")
           if k in selo})


def relatorio(args) -> None:
    dados = _dados(args)
    if not (dados / "selo.json").exists():
        sys.exit("ainda nao rodou")
    conferir_selo(args)
    g, cont = montar(args)
    print(json.dumps(cont))
    df = por_foto(args, g)
    df.to_csv(dados / "por_foto.csv", index=False)
    linhas = metricas_v2(df)
    lb, tabelas = metricas_badge(df)
    linhas += lb + metricas_humano(df) + metricas_analise(df) + metricas_tempo(df)
    rep = metricas_repeticao(args)
    linhas += rep
    m9c_f4 = next(r for r in rep if r["metrica"] == "repeticao_exato_m9c"
                  and r["finalista"] == PRINCIPAL)
    v2_f4 = next(r for r in linhas if r["metrica"] == "exato" and r["finalista"] == PRINCIPAL
                 and r["recorte"] == "total")
    z, pz = z_duas_proporcoes(m9c_f4["k"], m9c_f4["n"], v2_f4["k"], v2_f4["n"])
    linhas.append({"metrica": "diferenca_m9c_v2_z", "finalista": PRINCIPAL,
                   "recorte": "m9c_teste_x_v2_legiveis", "valor": "z_duas_proporcoes",
                   "taxa": z, "p": pz})
    linhas += metricas_ponderadas(args, df)
    m = pd.DataFrame(linhas)
    m.to_csv(METRICAS_CSV, index=False, float_format="%.4f")
    with pd.option_context("display.width", 250, "display.max_rows", 1000):
        print(m.round(4).to_string(index=False))
        for k, t in tabelas.items():
            print(k)
            print(t.to_string())
    print(f"-> {METRICAS_CSV}; por foto em {dados / 'por_foto.csv'} (fora do git)")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--base", help='pasta com os lotes (padrao: M9_BASE ou "Base cliente/")')
    p.add_argument("--dados", help="pasta fora do git para selo, caches e resultados")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("conjunto")
    r = sub.add_parser("rodar")
    r.add_argument("--forcar", action="store_true")
    rel = sub.add_parser("relatorio")
    rel.add_argument("--aceitar-hash-diferente", action="store_true",
                     help="gera o relatorio mesmo com hash diferente do selo (desvio declarado)")
    args = p.parse_args()
    {"conjunto": conjunto, "rodar": rodar, "relatorio": relatorio}[args.cmd](args)


if __name__ == "__main__":
    main()
