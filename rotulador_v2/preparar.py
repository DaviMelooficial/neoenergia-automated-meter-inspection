#!/usr/bin/env python3
"""Sorteia as fotos do rotulador v2 (piloto e principal) e monta os pacotes.

Duas etapas, rodadas na maquina do Davi com a pasta "Base cliente" ao lado do repo:

    # 1. sorteio + detector (precisa do ambiente ml/ com o grupo ocr: onnxruntime e EasyOCR)
    uv run --project ml --group ocr python rotulador_v2/preparar.py sortear

    # 2. pacote (so biblioteca padrao): app + fotos + manifesto, sem nada do sorteio
    python3 rotulador_v2/preparar.py empacotar --destino <pasta> --conjuntos piloto,principal
    python3 rotulador_v2/preparar.py empacotar --destino <pasta> --conjuntos piloto --zip

    # faixa de digitos do aviso de tamanho da leitura (FAIXA_DIGITOS do rotulador.py)
    python3 rotulador_v2/preparar.py faixa-digitos

`sortear` grava em <dados> (padrao: "Base cliente/_rotulador_v2", fora do git):
    qualidade.csv   cena e p_legivel do qualidade@v1 para cada foto do pool (cache)
    caixas.jsonl    caixa do display achada pelo detector, uma linha por foto (cache)
    amostra.csv     uma linha por foto sorteada: conjunto, ordem, lote, estrato, peso, categoria,
                    n da categoria no lote do pool (para o peso unido) e caixa
    sorteio.md      semente, exclusoes e contagens por lote e estrato

O pool sao as fotos dos lotes PSP_EXTRATLEITIMPL_* que estao no CSV do lote e no disco, menos
as 150 do gabarito do M9, as 320 do dev do M9c e todas as ja rotuladas no Lab 2 (o rotulador nao
pode ter memoria da foto). Fotos que o OpenCV nao abre tambem saem.

Estratificacao: cota por lote proporcional ao pool do lote (maiores restos) nos dois conjuntos e,
dentro de cada conjunto, uma fracao vinda de categorias raras previstas pelo qualidade@v1 (PLANO):
    piloto     25% sem display (ocorrencia ou nao_medidor, 12% do pool)
    principal  25% sem display + 10% eletromecanico (9,9% do pool, so 19 legiveis previstas no
               sorteio anterior, que nao tinha este estrato)
O resto do conjunto e o estrato "comum" (no piloto, o eletromecanico esta dentro do comum).
Ilegivel previsto nao e estrato de reforco: nao e raro (p_legivel < 0,5 em 47% do pool), e 25%
dele seria sub-amostrar. O peso de cada foto e N_celula / n_celula (celula = conjunto x lote x
estrato), o inverso da probabilidade de inclusao: com ele as estimativas do conjunto voltam para a
distribuicao do pool. Para piloto + principal juntos, ver `consolidar.peso_unido`.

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
# (conjunto, tamanho, ((categoria de reforco, fracao), ...)); o piloto sai primeiro e os conjuntos
# sao disjuntos. Mudar o principal nao muda o piloto: o gerador consome as mesmas chamadas ate o
# fim do piloto.
PLANO = (
    ("piloto", 200, (("sem_display", 0.25),)),
    ("principal", 1000, (("sem_display", 0.25), ("eletromecanico", 0.10))),
)
# Categoria prevista pelo qualidade@v1 (esquema do Lab 2): ocorrencia e nao_medidor sao "sem display"
# no esquema v2.
CENAS_SEM_DISPLAY = ("ocorrencia", "nao_medidor")
CATEGORIAS = ("sem_display", "eletromecanico", "comum")

AQUI = Path(__file__).resolve().parent
REPO = AQUI.parent
BASE_PADRAO = REPO / "Base cliente"
ARQUIVOS_APP = ("rotulador.py", "pagina.html", "LEIAME.md", "ABRIR_MAC.command", "ABRIR_WINDOWS.bat")
COLUNAS_MANIFESTO = ("arquivo", "conjunto", "ordem", "x0", "y0", "x1", "y1")
COLUNAS_AMOSTRA = ("arquivo", "conjunto", "ordem", "lote", "estrato", "peso", "n_celula_pool",
                   "n_celula_amostra", "categoria", "n_categoria_pool", "cena_modelo", "p_legivel",
                   "x0", "y0", "x1", "y1")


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
    # O lab-02/rotulos/rotulos.csv versionado tem foto_<hash> no lugar do nome; o que casa com as
    # fotos e a copia com nomes reais, fora do git, ao lado dele.
    real = repo / "lab-02" / "rotulos" / "rotulos_real.csv"
    if not real.exists():
        print("aviso: %s ausente; os rotulos do Lab 2 nao entram na exclusao (o rotulos.csv "
              "versionado tem foto_<hash> e nao casa com as fotos)." % real, file=sys.stderr)
    lab2 |= nomes_de_csv(real, "nome_arquivo")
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


def categoria(cena_modelo):
    """Categoria de reforco de uma foto a partir da cena prevista pelo qualidade@v1."""
    if cena_modelo in CENAS_SEM_DISPLAY:
        return "sem_display"
    return "eletromecanico" if cena_modelo == "eletromecanico" else "comum"


def sortear(pool, categorias, plano=PLANO, semente=SEMENTE):
    """Sorteio estratificado por lote e estrato, conjuntos disjuntos.

    pool: {arquivo: lote}; categorias: {arquivo: 'sem_display' | 'eletromecanico' | 'comum'}.
    Para cada conjunto (na ordem do plano): cota por lote proporcional ao pool do lote; cada
    estrato de reforco leva round(n * fracao), dividido entre os lotes proporcionalmente as cotas;
    o estrato "comum" (todas as categorias que nao sao reforco no conjunto) fica com o resto do lote.
    Amostra aleatoria simples por celula, entre as fotos ainda nao sorteadas, na ordem: estratos de
    reforco do plano, depois o comum. Falta de foto num estrato de reforco vai para o comum; falta
    no comum volta para os reforcos, na ordem do plano. A ordem de apresentacao e um embaralhamento
    do conjunto com o mesmo gerador.

    Devolve dicts: arquivo, conjunto, ordem, lote, estrato, peso, n_celula_pool, n_celula_amostra,
    categoria, n_categoria_pool.
    """
    rng = random.Random(semente)
    por_lote = {}
    for arquivo, lote in pool.items():
        por_lote.setdefault(lote, []).append(arquivo)
    for fotos in por_lote.values():
        fotos.sort()
    tamanho_lote = {lote: len(fotos) for lote, fotos in por_lote.items()}
    n_categoria_pool = Counter((pool[a], categorias[a]) for a in pool)

    usadas, saida = set(), []
    for conjunto, n, reforcos in plano:
        nomes = [c for c, _ in reforcos]

        def estrato(a, nomes=nomes):
            return categorias[a] if categorias[a] in nomes else "comum"

        n_celula_pool = Counter((pool[a], estrato(a)) for a in pool)
        cota = maiores_restos(tamanho_lote, n)
        cota_estrato = {c: maiores_restos(cota, round(n * f)) for c, f in reforcos}
        escolhidas = []
        for lote in sorted(cota):
            livres = [a for a in por_lote[lote] if a not in usadas]
            if cota[lote] > len(livres):
                sys.exit("Lote %s sem fotos livres suficientes para o %s." % (lote, conjunto))
            grupos = {e: [a for a in livres if estrato(a) == e] for e in nomes + ["comum"]}
            k = {c: min(cota_estrato[c][lote], len(grupos[c])) for c in nomes}
            k["comum"] = min(cota[lote] - sum(k.values()), len(grupos["comum"]))
            for c in nomes:  # comum curto: completa com os reforcos
                k[c] += min(cota[lote] - sum(k.values()), len(grupos[c]) - k[c])
            for e in nomes + ["comum"]:
                escolhidas += [(a, lote, e) for a in rng.sample(grupos[e], k[e])]
        rng.shuffle(escolhidas)
        n_celula = Counter((lote, e) for _, lote, e in escolhidas)
        for ordem, (a, lote, e) in enumerate(escolhidas, start=1):
            usadas.add(a)
            npool, namostra = n_celula_pool[(lote, e)], n_celula[(lote, e)]
            saida.append({"arquivo": a, "conjunto": conjunto, "ordem": ordem, "lote": lote,
                          "estrato": e, "peso": round(npool / namostra, 6),
                          "n_celula_pool": npool, "n_celula_amostra": namostra,
                          "categoria": categorias[a],
                          "n_categoria_pool": n_categoria_pool[(lote, categorias[a])]})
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
    categorias = {a: categoria(q[a]["cena_modelo"]) for a in pool}

    amostra = sortear(pool, categorias)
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

    md = relatorio_sorteio(pool, categorias, amostra, removidas, orfas, len(nao_abre), q)
    (dados / "sorteio.md").write_text(md, encoding="utf-8")
    print(md)
    print("Amostra: %s" % destino)


MUDANCA_DE_CRITERIO = (
    "## Criterio de reforco (mudou em relacao ao pedido original)", "",
    ("O pedido original era reforcar ~25% de fotos previstas **ilegiveis ou sem display**. Ficou "
     "**sem display (25%) e, no principal, eletromecanico (10%)**, aprovado pelo Davi em 2026-10-28:"),
    "",
    ("- ilegivel previsto (p_legivel < 0,5) e 47% do pool: nao e raro, e fixar o estrato em 25% "
     "sub-amostraria em vez de reforcar;"),
    ("- eletromecanico previsto e 9,9% do pool, e o primeiro sorteio do principal (so com o reforco de "
     "sem display) tinha 74 eletromecanicos, dos quais so 19 previstos legiveis (p_legivel >= 0,5): "
     "pouco para medir leitura de rolete. O piloto nao mudou (mesmas 200 fotos e mesma ordem)."),
    "",
)


def relatorio_sorteio(pool, categorias, amostra, removidas, orfas, n_nao_abre, q):
    lotes = sorted(set(pool.values()))
    md = ["# Sorteio do rotulador v2", "",
          "Semente %d. Plano: %s." % (SEMENTE, "; ".join(
              "%s %d (%s)" % (c, n, ", ".join("%s %.0f%%" % (e, 100 * f) for e, f in r)) for c, n, r in PLANO)),
          "Categoria prevista pelo qualidade@v1: sem_display = %s; eletromecanico; comum = o resto." % (
              " ou ".join(CENAS_SEM_DISPLAY)),
          ("Peso = N da celula no pool / n da celula no conjunto (celula = lote x estrato do conjunto; no "
           "piloto o eletromecanico esta no comum)."),
          ("Peso de piloto + principal juntos: N de lote x categoria no pool / (n do piloto + n do principal "
           "na mesma celula); `consolidar.peso_unido`."), ""]
    md += list(MUDANCA_DE_CRITERIO)
    md += ["## Pool", "",
           "Fotos no pool: %d. Excluidas: %s. Orfas fora do pool: %s. Arquivo que nao abre: %d." % (
               len(pool), ", ".join("%s %d" % kv for kv in sorted(removidas.items())) or "nenhuma",
               ", ".join("%s %d" % kv for kv in sorted(orfas.items())), n_nao_abre), "",
           "| lote | pool | sem_display | eletromecanico | comum |", "|---|---|---|---|---|"]
    for lote in lotes + ["total"]:
        no = [a for a, v in pool.items() if lote in ("total", v)]
        c = Counter(categorias[a] for a in no)
        md.append("| %s | %d | %s |" % (lote, len(no), " | ".join(
            "%d (%.1f%%)" % (c[k], 100 * c[k] / len(no)) for k in CATEGORIAS)))
    cena_pool = Counter(q[a]["cena_modelo"] for a in pool)
    md += ["", "Cena prevista no pool: " + ", ".join("%s %d" % kv for kv in sorted(cena_pool.items())), ""]
    for conjunto, _, reforcos in PLANO:
        linhas = [r for r in amostra if r["conjunto"] == conjunto]
        estratos = [e for e, _ in reforcos] + ["comum"]
        sem_caixa = sum(1 for r in linhas if r["x0"] == "")
        md += ["## %s (%d fotos)" % (conjunto, len(linhas)), "",
               "| lote | " + " | ".join(estratos) + " | total | " + " | ".join("peso " + e for e in estratos) + " |",
               "|---|" + "---|" * (2 * len(estratos) + 1)]
        for lote in lotes + ["total"]:
            c = [r for r in linhas if lote in ("total", r["lote"])]
            por = {e: [r for r in c if r["estrato"] == e] for e in estratos}
            pesos = ["" if lote == "total" else (str(por[e][0]["peso"]) if por[e] else "-") for e in estratos]
            md.append("| %s | %s | %d | %s |" % (lote, " | ".join(str(len(por[e])) for e in estratos), len(c),
                                                 " | ".join(pesos)))
        cena = Counter(r["cena_modelo"] for r in linhas)
        leg_el = sum(1 for r in linhas if r["categoria"] == "eletromecanico" and float(r["p_legivel"]) >= 0.5)
        md += ["", "Cena prevista: " + ", ".join("%s %d" % kv for kv in sorted(cena.items())) + ".",
               "Eletromecanico previsto legivel (p_legivel >= 0,5): %d." % leg_el,
               "Sem caixa do detector: %d de %d (%.1f%%)." % (sem_caixa, len(linhas), 100 * sem_caixa / len(linhas)), ""]
    return "\n".join(md)


def ler_amostra(caminho):
    with open(caminho, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


COLUNA_LEITURA = "Posicao do medidor lida"


def faixa_digitos(base, inferior=1, superior=99):
    """Percentis (rank mais proximo) do numero de digitos sem zeros a esquerda das leituras
    declaradas dos CSVs de lote (';', latin-1). Devolve (p_inf, p_sup, n, Counter de tamanhos,
    n de valores que nao sao so digitos). Nunca devolve nem imprime leitura: so tamanhos."""
    tamanhos, nao_digito = [], 0
    for caminho in sorted(base.glob("PSP_EXTRATLEITIMPL_*/BaseExtracao_*.csv")):
        with open(caminho, encoding="latin-1", newline="") as f:
            for linha in csv.DictReader(f, delimiter=";"):
                valor = (linha.get(COLUNA_LEITURA) or "").strip()
                if not valor.isdigit():
                    nao_digito += 1
                    continue
                tamanhos.append(len(valor.lstrip("0") or "0"))
    if not tamanhos:
        sys.exit("Nenhuma leitura em %s/PSP_EXTRATLEITIMPL_*/BaseExtracao_*.csv" % base)
    tamanhos.sort()
    n = len(tamanhos)

    def rank(p):
        return tamanhos[max(math.ceil(p / 100 * n), 1) - 1]

    return rank(inferior), rank(superior), n, Counter(tamanhos), nao_digito


def etapa_faixa_digitos(args):
    p_inf, p_sup, n, contagem, nao_digito = faixa_digitos(args.base)
    print("Leituras com so digitos: %d (fora: %d)." % (n, nao_digito))
    print("Digitos sem zeros a esquerda: " + ", ".join("%d: %d" % kv for kv in sorted(contagem.items())))
    print("Percentis 1 e 99: %d e %d; maximo observado: %d." % (p_inf, p_sup, max(contagem)))
    print("FAIXA_DIGITOS = (1, %d)  # o aviso dispara acima do maximo observado" % max(contagem))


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
    ap.add_argument("etapa", choices=("sortear", "empacotar", "faixa-digitos"))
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
    elif args.etapa == "faixa-digitos":
        etapa_faixa_digitos(args)
    else:
        if not args.destino:
            sys.exit("--destino obrigatorio")
        etapa_empacotar(args)


if __name__ == "__main__":
    main()
