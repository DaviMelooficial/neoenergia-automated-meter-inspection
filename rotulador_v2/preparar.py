#!/usr/bin/env python3
"""Sorteia as fotos do rotulador v2 (piloto e principal) e monta os pacotes.

Duas etapas, rodadas na maquina do Davi com a pasta "Base cliente" ao lado do repo:

    # 1. sorteio + detector (precisa do ambiente ml/ com o grupo ocr: onnxruntime e EasyOCR)
    uv run --project ml --group ocr python rotulador_v2/preparar.py sortear

    # 2. pacote (so biblioteca padrao): app + fotos + manifesto, sem nada do sorteio
    python3 rotulador_v2/preparar.py empacotar --destino <pasta> --conjuntos piloto,principal
    python3 rotulador_v2/preparar.py empacotar --destino <pasta> --conjuntos piloto --zip

`sortear` grava em <dados> (padrao: "Base cliente/_rotulador_v2", fora do git):
    qualidade.csv   cena e p_legivel do qualidade@v1 para cada foto do pool (cache)
    caixas.jsonl    caixa do display achada pelo detector, uma linha por foto (cache)
    amostra.csv     uma linha por foto sorteada: conjunto, ordem, lote, estrato, peso, caixa
    sorteio.md      semente, exclusoes e contagens por lote e estrato

O pool sao as fotos dos lotes PSP_EXTRATLEITIMPL_* que estao no CSV do lote e no disco, menos
as 150 do gabarito do M9, as 320 do dev do M9c e todas as ja rotuladas no Lab 2 (o rotulador nao
pode ter memoria da foto). Fotos que o OpenCV nao abre tambem saem.

Estratificacao: cota por lote proporcional ao pool do lote (maiores restos) nos dois conjuntos, e
FRACAO_REFORCO de cada conjunto vinda do estrato "reforco": fotos que o qualidade@v1 preve sem
display (ocorrencia ou nao_medidor), 12% do pool. Ilegivel previsto nao entra no reforco porque
nao e raro (p_legivel < 0,5 em 47% do pool): com ele o estrato ja passaria de 25% sem reforco. O peso de cada foto e N_celula / n_celula
(celula = conjunto x lote x estrato), o inverso da probabilidade de inclusao: com ele as
estimativas do conjunto voltam para a distribuicao do pool.

O pacote nunca leva leitura declarada, nota de leitura, CSV de lote nem previsao de modelo: o
manifesto do pacote so tem arquivo, conjunto, ordem e a caixa do detector (a unica ajuda visual).
"""

import argparse
import csv
import json
import math
import os
import random
import shutil
import sys
import zipfile
from collections import Counter
from pathlib import Path

SEMENTE = 20261028
TAMANHOS = (("piloto", 200), ("principal", 1000))  # o piloto sai primeiro; os dois sao disjuntos
FRACAO_REFORCO = 0.25
# Estrato "reforco": o qualidade@v1 (esquema do Lab 2) preve uma destas cenas, que no esquema
# v2 sao "sem display".
CENAS_SEM_DISPLAY = ("ocorrencia", "nao_medidor")

AQUI = Path(__file__).resolve().parent
REPO = AQUI.parent
BASE_PADRAO = REPO / "Base cliente"
ARQUIVOS_APP = ("rotulador.py", "pagina.html", "LEIAME.md", "ABRIR_MAC.command", "ABRIR_WINDOWS.bat")
COLUNAS_MANIFESTO = ("arquivo", "conjunto", "ordem", "x0", "y0", "x1", "y1")
COLUNAS_AMOSTRA = ("arquivo", "conjunto", "ordem", "lote", "estrato", "peso", "n_celula_pool",
                   "n_celula_amostra", "cena_modelo", "p_legivel", "x0", "y0", "x1", "y1")


# ---------------------------------------------------------------------------
# Pool e exclusoes (biblioteca padrao)
# ---------------------------------------------------------------------------

def lote_do_arquivo(arquivo):
    """PSP_EXTRATLEITIMPL_<lote>_<seq>_... -> <lote>; '' se o nome nao seguir o padrao."""
    partes = arquivo.split("_")
    return partes[2] if len(partes) > 3 and partes[0] == "PSP" else ""


def fotos_do_lote(pasta):
    """Nomes de foto do CSV do lote que existem no disco (CSV ';', coluna 'Foto do medidor')."""
    csvs = sorted(pasta.glob("BaseExtracao_*.csv")) or sorted(pasta.glob("*.csv"))
    if not csvs:
        sys.exit("Sem CSV em %s" % pasta)
    no_disco = {p.name for p in pasta.glob("*.jpg")}
    no_csv = set()
    for caminho in csvs:
        with open(caminho, encoding="utf-8-sig", newline="") as f:
            for linha in csv.DictReader(f, delimiter=";"):
                foto = (linha.get("Foto do medidor") or "").strip()
                if foto:
                    no_csv.add(foto)
    return no_csv & no_disco, no_csv - no_disco, no_disco - no_csv


def nomes_de_csv(caminho, coluna):
    if not caminho.exists():
        return set()
    with open(caminho, encoding="utf-8-sig", newline="") as f:
        return {(r.get(coluna) or "").strip() for r in csv.DictReader(f)} - {""}


def exclusoes_padrao(base, repo):
    """{motivo: conjunto de nomes} das fotos que nao podem entrar no sorteio.

    `repo` e o checkout que tem os rotulos do Lab 2 (rotulador/manifesto.csv e rotulos/, fora do
    git): num worktree eles nao existem, entao uma fonte vazia para o script em vez de passar."""
    lab2 = nomes_de_csv(repo / "rotulador" / "manifesto.csv", "arquivo")
    for caminho in sorted((repo / "rotulador" / "rotulos").glob("*/*.csv")):
        lab2 |= nomes_de_csv(caminho, "nome_arquivo")
    lab2 |= nomes_de_csv(repo / "lab-02" / "rotulos" / "rotulos.csv", "nome_arquivo")
    exclusoes = {
        "gabarito_m9": nomes_de_csv(base / "_m9_ocr" / "ocr_gabarito.csv", "arquivo"),
        "dev_m9c": nomes_de_csv(base / "_m9c_ocr" / "dev.csv", "arquivo"),
        "lab2": lab2,
    }
    vazias = [m for m, nomes in exclusoes.items() if not nomes]
    if vazias:
        sys.exit("Fonte de exclusao vazia ou ausente: %s (confira --base e --repo-dados)." % ", ".join(vazias))
    return exclusoes


def montar_pool(lotes, exclusoes):
    """lotes: {lote: conjunto de fotos validas}. Devolve ({arquivo: lote}, {motivo: n excluido})."""
    excluir = set().union(*exclusoes.values()) if exclusoes else set()
    pool, removidas = {}, Counter()
    for lote, fotos in lotes.items():
        for foto in fotos:
            motivos = [m for m, nomes in sorted(exclusoes.items()) if foto in nomes]
            if motivos:
                removidas[motivos[0]] += 1  # cada foto conta uma vez, no primeiro motivo
                continue
            if foto in pool:
                sys.exit("Foto %s aparece em dois lotes." % foto)
            pool[foto] = lote
    assert not (set(pool) & excluir)
    return pool, removidas


# ---------------------------------------------------------------------------
# Sorteio (biblioteca padrao)
# ---------------------------------------------------------------------------

def maiores_restos(pesos, n):
    """Divide n entre as chaves proporcionalmente a `pesos` (maiores restos; empate no resto
    pela ordem das chaves). Mesmo metodo de mlinsp.ocr.cotas_maiores_restos."""
    chaves = sorted(pesos)
    total = sum(pesos.values())
    n = min(n, total)
    if total <= 0 or n <= 0:
        return {k: 0 for k in chaves}
    bruto = {k: pesos[k] / total * n for k in chaves}
    cota = {k: math.floor(bruto[k]) for k in chaves}
    sobra = n - sum(cota.values())
    for k in sorted(chaves, key=lambda c: -(bruto[c] - cota[c]))[:sobra]:
        cota[k] += 1
    return cota


def eh_reforco(cena_modelo):
    return cena_modelo in CENAS_SEM_DISPLAY


def sortear(pool, reforco, tamanhos=TAMANHOS, fracao=FRACAO_REFORCO, semente=SEMENTE):
    """Sorteio estratificado por lote e estrato, conjuntos disjuntos.

    pool: {arquivo: lote}; reforco: conjunto de arquivos do estrato de reforco.
    Para cada conjunto (na ordem de `tamanhos`): cota por lote proporcional ao pool do lote;
    o total do reforco (round(n * fracao)) dividido entre os lotes proporcionalmente as cotas;
    amostra aleatoria simples dentro de cada celula entre as fotos ainda nao sorteadas. Falta de
    foto num estrato e completada pelo outro estrato do mesmo lote. A ordem de apresentacao e um
    embaralhamento do conjunto com o mesmo gerador.

    Devolve uma lista de dicts: arquivo, conjunto, ordem, lote, estrato, peso, n_celula_pool,
    n_celula_amostra.
    """
    rng = random.Random(semente)
    por_lote = {}
    for arquivo, lote in pool.items():
        por_lote.setdefault(lote, []).append(arquivo)
    for fotos in por_lote.values():
        fotos.sort()
    tamanho_lote = {lote: len(fotos) for lote, fotos in por_lote.items()}
    n_celula_pool = Counter((pool[a], "reforco" if a in reforco else "comum") for a in pool)

    usadas, saida = set(), []
    for conjunto, n in tamanhos:
        cota = maiores_restos(tamanho_lote, n)
        cota_reforco = maiores_restos(cota, round(n * fracao))
        escolhidas = []
        for lote in sorted(cota):
            livres = [a for a in por_lote[lote] if a not in usadas]
            raras = [a for a in livres if a in reforco]
            comuns = [a for a in livres if a not in reforco]
            if cota[lote] > len(livres):
                sys.exit("Lote %s sem fotos livres suficientes para o %s." % (lote, conjunto))
            k_raro = min(cota_reforco[lote], len(raras))
            k_comum = min(cota[lote] - k_raro, len(comuns))
            k_raro = cota[lote] - k_comum
            escolhidas += [(a, lote, "reforco") for a in rng.sample(raras, k_raro)]
            escolhidas += [(a, lote, "comum") for a in rng.sample(comuns, k_comum)]
        rng.shuffle(escolhidas)
        n_celula = Counter((lote, estrato) for _, lote, estrato in escolhidas)
        for ordem, (a, lote, estrato) in enumerate(escolhidas, start=1):
            usadas.add(a)
            npool = n_celula_pool[(lote, estrato)]
            namostra = n_celula[(lote, estrato)]
            saida.append({"arquivo": a, "conjunto": conjunto, "ordem": ordem, "lote": lote,
                          "estrato": estrato, "peso": round(npool / namostra, 6),
                          "n_celula_pool": npool, "n_celula_amostra": namostra})
    return saida


# ---------------------------------------------------------------------------
# Modelos (ambiente ml/, importados so na etapa sortear)
# ---------------------------------------------------------------------------

def _mlinsp():
    sys.path.insert(0, str(REPO / "ml" / "src"))


def caminho_foto(base, arquivo):
    return base / "_".join(arquivo.split("_")[:4]) / arquivo


def prever_qualidade(base, arquivos, destino, onnx):
    """cena (argmax) e p_legivel (sigmoide com a temperatura do contrato) do qualidade@v1, com
    cache em CSV: so as fotos que faltam sao processadas. Foto que nao abre -> cena 'ilegivel_arquivo'."""
    feito = {}
    if destino.exists():
        with open(destino, encoding="utf-8", newline="") as f:
            feito = {r["arquivo"]: r for r in csv.DictReader(f)}
    faltam = [a for a in arquivos if a not in feito]
    if faltam:
        _mlinsp()
        import cv2
        import numpy as np
        import onnxruntime as ort
        from mlinsp import qualidade

        contrato = json.loads(onnx.with_suffix(".json").read_text())
        cenas = contrato["saidas"]["cena"]
        sess = ort.InferenceSession(str(onnx), providers=["CPUExecutionProvider"])
        for i in range(0, len(faltam), 64):
            bloco, imgs = [], []
            for a in faltam[i:i + 64]:
                bgr = cv2.imread(str(caminho_foto(base, a)), cv2.IMREAD_COLOR)
                if bgr is None:
                    feito[a] = {"arquivo": a, "cena_modelo": "ilegivel_arquivo", "p_legivel": ""}
                    continue
                bloco.append(a)
                imgs.append(qualidade.letterbox(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)))
            if bloco:
                x = qualidade.normalizar(qualidade.para_tensor(imgs)).numpy()
                cena, _, legivel = sess.run(None, {"entrada": x})
                z = legivel.reshape(-1) / contrato["temperatura_legivel"]
                p = 1.0 / (1.0 + np.exp(-z))
                for a, c, pl in zip(bloco, cena.argmax(1), p):
                    feito[a] = {"arquivo": a, "cena_modelo": cenas[int(c)], "p_legivel": "%.6f" % pl}
            print("qualidade %d/%d" % (min(i + 64, len(faltam)), len(faltam)), flush=True)
        tmp = destino.with_suffix(".tmp")
        with open(tmp, "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=["arquivo", "cena_modelo", "p_legivel"])
            w.writeheader()
            w.writerows(feito[a] for a in sorted(feito))
        os.replace(tmp, destino)
    return feito


def detectar_caixas(base, arquivos, destino):
    """Caixa do display pelo localizador da F4 do M9c: o detector CRAFT (EasyOCR) na foto
    inteira e `ocr_motores.escolher_caixa` sobre os textos achados. Cache em jsonl, uma linha
    por foto, gravada a cada foto (retoma de onde parou). None = detector nao achou."""
    feito = {}
    if destino.exists():
        with open(destino, encoding="utf-8") as f:
            for linha in f:
                if linha.strip():
                    d = json.loads(linha)
                    feito[d["arquivo"]] = d["caixa"]
    faltam = [a for a in arquivos if a not in feito]
    if faltam:
        _mlinsp()
        import cv2
        import torch
        from mlinsp import ocr_motores as om

        torch.set_num_threads(1)
        leitor = om.LeitorEasy()
        with open(destino, "a", encoding="utf-8") as f:
            for i, a in enumerate(faltam, start=1):
                bgr = cv2.imread(str(caminho_foto(base, a)), cv2.IMREAD_COLOR)
                rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
                caixa = om.escolher_caixa(leitor.achados(rgb), rgb.shape[:2])
                feito[a] = [int(v) for v in caixa] if caixa else None
                f.write(json.dumps({"arquivo": a, "caixa": feito[a]}) + "\n")
                f.flush()
                if i % 50 == 0 or i == len(faltam):
                    print("detector %d/%d" % (i, len(faltam)), flush=True)
    return feito


# ---------------------------------------------------------------------------
# Etapas
# ---------------------------------------------------------------------------

def etapa_sortear(args):
    base, dados = args.base, args.dados
    dados.mkdir(parents=True, exist_ok=True)
    destino = dados / "amostra.csv"
    if destino.exists() and not args.forcar:
        sys.exit("%s ja existe (os rotulos dependem dele). Use --forcar para sortear de novo." % destino)

    pastas = sorted(p for p in base.glob("PSP_EXTRATLEITIMPL_*") if p.is_dir())
    if not pastas:
        sys.exit("Nenhum lote PSP_EXTRATLEITIMPL_* em %s" % base)
    lotes, orfas = {}, Counter()
    for pasta in pastas:
        validas, sem_foto, sem_csv = fotos_do_lote(pasta)
        lote = pasta.name.split("_")[2]
        lotes[lote] = validas
        orfas["no CSV sem foto no disco"] += len(sem_foto)
        orfas["no disco fora do CSV"] += len(sem_csv)
    exclusoes = exclusoes_padrao(base, args.repo_dados)
    pool, removidas = montar_pool(lotes, exclusoes)

    q = prever_qualidade(base, sorted(pool), dados / "qualidade.csv", args.onnx)
    nao_abre = sorted(a for a in pool if q[a]["cena_modelo"] == "ilegivel_arquivo")
    for a in nao_abre:
        del pool[a]
    reforco = {a for a in pool if eh_reforco(q[a]["cena_modelo"])}

    amostra = sortear(pool, reforco)
    caixas = detectar_caixas(base, [r["arquivo"] for r in amostra], dados / "caixas.jsonl")
    for r in amostra:
        r["cena_modelo"] = q[r["arquivo"]]["cena_modelo"]
        r["p_legivel"] = q[r["arquivo"]]["p_legivel"]
        c = caixas[r["arquivo"]]
        r.update(dict(zip(("x0", "y0", "x1", "y1"), c)) if c else {k: "" for k in ("x0", "y0", "x1", "y1")})
    with open(destino, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLUNAS_AMOSTRA)
        w.writeheader()
        w.writerows(amostra)

    md = relatorio_sorteio(pool, reforco, amostra, removidas, orfas, len(nao_abre), q)
    (dados / "sorteio.md").write_text(md, encoding="utf-8")
    print(md)
    print("Amostra: %s" % destino)


def relatorio_sorteio(pool, reforco, amostra, removidas, orfas, n_nao_abre, q):
    lotes = sorted(set(pool.values()))
    md = ["# Sorteio do rotulador v2", "",
          "Semente %d. Reforco: %.0f%% de cada conjunto vindo de fotos que o qualidade@v1 preve "
          "sem display (%s)." % (SEMENTE, 100 * FRACAO_REFORCO, " ou ".join(CENAS_SEM_DISPLAY)),
          "Peso = N da celula no pool / n da celula no conjunto (celula = lote x estrato).", "",
          "## Pool", "",
          "Fotos no pool: %d. Excluidas: %s. Orfas fora do pool: %s. Arquivo que nao abre: %d." % (
              len(pool), ", ".join("%s %d" % kv for kv in sorted(removidas.items())) or "nenhuma",
              ", ".join("%s %d" % kv for kv in sorted(orfas.items())), n_nao_abre), "",
          "| lote | pool | reforco | % reforco |", "|---|---|---|---|"]
    for lote in lotes:
        n = sum(1 for v in pool.values() if v == lote)
        r = sum(1 for a, v in pool.items() if v == lote and a in reforco)
        md.append("| %s | %d | %d | %.1f%% |" % (lote, n, r, 100 * r / n))
    md.append("| total | %d | %d | %.1f%% |" % (len(pool), len(reforco), 100 * len(reforco) / len(pool)))
    cena_pool = Counter(q[a]["cena_modelo"] for a in pool)
    md += ["", "Cena prevista no pool: " + ", ".join("%s %d" % kv for kv in sorted(cena_pool.items())), ""]
    for conjunto, _ in TAMANHOS:
        linhas = [r for r in amostra if r["conjunto"] == conjunto]
        sem_caixa = sum(1 for r in linhas if r["x0"] == "")
        md += ["## %s (%d fotos)" % (conjunto, len(linhas)), "",
               "| lote | comum | reforco | total | peso comum | peso reforco |", "|---|---|---|---|---|---|"]
        for lote in lotes:
            c = [r for r in linhas if r["lote"] == lote]
            com = [r for r in c if r["estrato"] == "comum"]
            ref = [r for r in c if r["estrato"] == "reforco"]
            md.append("| %s | %d | %d | %d | %s | %s |" % (
                lote, len(com), len(ref), len(c), com[0]["peso"] if com else "-", ref[0]["peso"] if ref else "-"))
        md.append("| total | %d | %d | %d | | |" % (
            sum(r["estrato"] == "comum" for r in linhas), sum(r["estrato"] == "reforco" for r in linhas), len(linhas)))
        cena = Counter(r["cena_modelo"] for r in linhas)
        md += ["", "Cena prevista: " + ", ".join("%s %d" % kv for kv in sorted(cena.items())) + ".",
               "Sem caixa do detector: %d de %d (%.1f%%)." % (sem_caixa, len(linhas), 100 * sem_caixa / len(linhas)), ""]
    return "\n".join(md)


def ler_amostra(caminho):
    with open(caminho, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def etapa_empacotar(args):
    """Copia o app, as fotos dos conjuntos pedidos e um manifesto so com o que o app usa.
    rotulos_v2/ do destino nunca e tocado (retomar depois de reempacotar continua valendo)."""
    conjuntos = [c.strip() for c in args.conjuntos.split(",") if c.strip()]
    amostra = [r for r in ler_amostra(args.dados / "amostra.csv") if r["conjunto"] in conjuntos]
    faltando = set(conjuntos) - {r["conjunto"] for r in amostra}
    if faltando:
        sys.exit("Conjunto(s) sem fotos na amostra: %s" % ", ".join(sorted(faltando)))
    destino = args.destino
    destino.mkdir(parents=True, exist_ok=True)
    for nome in ARQUIVOS_APP:
        shutil.copy2(AQUI / nome, destino / nome)
    imagens = destino / "imagens"
    if imagens.exists():
        shutil.rmtree(imagens)
    imagens.mkdir()
    for r in amostra:
        shutil.copy2(caminho_foto(args.base, r["arquivo"]), imagens / r["arquivo"])
    with open(destino / "manifesto.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLUNAS_MANIFESTO, extrasaction="ignore")
        w.writeheader()
        w.writerows(sorted(amostra, key=lambda r: (conjuntos.index(r["conjunto"]), int(r["ordem"]))))
    contagem = Counter(r["conjunto"] for r in amostra)
    print("Pacote %s: %s" % (destino, ", ".join("%s %d" % (c, contagem[c]) for c in conjuntos)))
    if args.zip:
        zipar(destino, destino.with_suffix(".zip"))


def zipar(pasta, destino):
    """Zip da pasta sem rotulos_v2/ nem saida_v2/ (o pacote vai limpo para quem rotula)."""
    with zipfile.ZipFile(destino, "w", zipfile.ZIP_DEFLATED) as z:
        for raiz, dirs, arquivos in os.walk(pasta):
            dirs[:] = sorted(d for d in dirs if d not in ("rotulos_v2", "saida_v2", "__pycache__"))
            for nome in sorted(arquivos):
                if nome == ".DS_Store":
                    continue
                caminho = Path(raiz) / nome
                info = zipfile.ZipInfo.from_file(caminho, Path(pasta.name) / caminho.relative_to(pasta))
                if nome.endswith(".command"):
                    info.external_attr = 0o100755 << 16  # o Mac abre com duplo clique
                with open(caminho, "rb") as f:
                    z.writestr(info, f.read(), zipfile.ZIP_DEFLATED)
    print("Zip: %s" % destino)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("etapa", choices=("sortear", "empacotar"))
    ap.add_argument("--base", type=Path, default=BASE_PADRAO, help="pasta 'Base cliente'")
    ap.add_argument("--dados", type=Path, default=None, help="padrao: <base>/_rotulador_v2")
    ap.add_argument("--repo-dados", type=Path, default=REPO,
                    help="checkout com rotulador/rotulos e lab-02/rotulos do Lab 2 (fora do git)")
    ap.add_argument("--onnx", type=Path, default=None, help="padrao: <repo-dados>/ml/artifacts/qualidade@v1.onnx")
    ap.add_argument("--forcar", action="store_true", help="sortear de novo mesmo com amostra existente")
    ap.add_argument("--destino", type=Path, help="pasta do pacote (empacotar)")
    ap.add_argument("--conjuntos", default="piloto,principal", help="empacotar: lista separada por virgula")
    ap.add_argument("--zip", action="store_true", help="empacotar: gera tambem <destino>.zip")
    args = ap.parse_args()
    args.dados = args.dados or args.base / "_rotulador_v2"
    args.onnx = args.onnx or args.repo_dados / "ml" / "artifacts" / "qualidade@v1.onnx"
    if args.etapa == "sortear":
        etapa_sortear(args)
    else:
        if not args.destino:
            sys.exit("--destino obrigatorio")
        etapa_empacotar(args)


if __name__ == "__main__":
    main()
