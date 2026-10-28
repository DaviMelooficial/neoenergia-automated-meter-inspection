#!/usr/bin/env python3
"""Junta os rotulos v2, mede a concordancia do piloto e consolida cada conjunto.

Copie a pasta de cada pessoa para rotulos_v2/<nome>/ e rode:

    python3 consolidar.py
    python3 consolidar.py --amostra "../Base cliente/_rotulador_v2/amostra.csv"   # + estrato e peso

Saidas em saida_v2/ (fora do git; tem leituras digitadas):
    todos_os_rotulos.csv           todas as linhas validas (sem as puladas), todos os conjuntos
    <conjunto>_consolidado.csv     uma linha por foto, rotulo por maioria (empate -> vazio)
    piloto_concordancia.md         kappa por campo com IC95%, matrizes de confusao, leitura
    piloto_desacordos.csv          fotos com algum campo em desacordo, lado a lado (calibracao)

Kappa de Cohen por par de rotuladores. IC95% por bootstrap percentil de fotos (2.000
reamostras, semente fixa); reamostra em que o kappa fica indefinido e descartada e a contagem das
validas vai no relatorio. Cada campo e comparado so onde faz sentido para os dois:
    cena, legivel      todas as fotos em comum
    motivo_*           os dois marcaram cena com display e legivel = Nao
    quadro             os dois marcaram cena com display e o detector achou caixa
    leitura            os dois marcaram legivel = Sim (concordancia exata, IC de Wilson)
"""

import argparse
import csv
import glob
import math
import os
import random
from collections import Counter, defaultdict
from itertools import combinations

AQUI = os.path.dirname(os.path.abspath(__file__))
MOTIVOS = ["reflexo", "foco", "obstrucao", "enquadramento", "display_apagado", "outro"]
CAMPOS_MOTIVO = ["motivo_" + m for m in MOTIVOS]
COM_DISPLAY = ("digital", "eletromecanico")
CONJUNTOS = ("piloto", "principal")
COLUNAS = (["nome_arquivo", "lote", "conjunto", "rotulador", "cena", "legivel", "leitura"]
           + CAMPOS_MOTIVO + ["quadro", "pulada", "segundos_na_foto", "gravado_em"])
LIMIAR_KAPPA = 0.6


def ler_todos(pasta_rotulos):
    """{conjunto: [linhas validas]}, {conjunto: n puladas}. Mesma pessoa em duas pastas para."""
    linhas, puladas, pasta_de = defaultdict(list), Counter(), {}
    for caminho in sorted(glob.glob(os.path.join(pasta_rotulos, "*", "*.csv"))):
        conjunto = os.path.splitext(os.path.basename(caminho))[0]
        if conjunto not in CONJUNTOS:
            continue
        pasta = os.path.basename(os.path.dirname(caminho))
        with open(caminho, encoding="utf-8", newline="") as f:
            for r in csv.DictReader(f):
                # A mesma pessoa em duas pastas (zip copiado duas vezes) contaria como dois
                # rotuladores concordando consigo mesmos: inflaria o kappa.
                if pasta_de.setdefault(r["rotulador"], pasta) != pasta:
                    raise SystemExit("Rotulador '%s' aparece nas pastas '%s' e '%s'. Deixe so uma." % (
                        r["rotulador"], pasta_de[r["rotulador"]], pasta))
                if r["pulada"] == "1":
                    puladas[conjunto] += 1
                    continue
                linhas[conjunto].append(r)
    return linhas, puladas


def kappa_cohen(a, b):
    """Kappa de Cohen entre duas listas alinhadas. None se vazio ou pe == 1 (uma categoria so)."""
    n = len(a)
    if n == 0:
        return None
    po = sum(x == y for x, y in zip(a, b)) / n
    ca, cb = Counter(a), Counter(b)
    pe = sum(ca[c] * cb[c] for c in set(ca) | set(cb)) / (n * n)
    if pe >= 1:
        return None
    return (po - pe) / (1 - pe)


def kappa_ic(a, b, reamostras=2000, semente=2026):
    """(kappa, ic_inf, ic_sup, n_reamostras_validas): bootstrap percentil sobre os pares."""
    k = kappa_cohen(a, b)
    n = len(a)
    if k is None or n < 2:
        return k, None, None, 0
    rng = random.Random(semente)
    valores = []
    for _ in range(reamostras):
        idx = [rng.randrange(n) for _ in range(n)]
        kb = kappa_cohen([a[i] for i in idx], [b[i] for i in idx])
        if kb is not None:
            valores.append(kb)
    if not valores:
        return k, None, None, 0
    valores.sort()
    ultimo = len(valores) - 1
    return k, valores[int(0.025 * ultimo)], valores[math.ceil(0.975 * ultimo)], len(valores)


def wilson(acertos, n, z=1.96):
    if n == 0:
        return None, None
    p = acertos / n
    centro = (p + z * z / (2 * n)) / (1 + z * z / n)
    meia = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return centro - meia, centro + meia


def sem_zeros(leitura):
    return leitura.lstrip("0") or ("0" if leitura else "")


def comparaveis(campo, ra, rb):
    """A foto entra na comparacao deste campo para o par (ra, rb)?"""
    if campo in ("cena", "legivel"):
        return True
    ambos_display = ra["cena"] in COM_DISPLAY and rb["cena"] in COM_DISPLAY
    if campo in CAMPOS_MOTIVO:
        return ambos_display and ra["legivel"] == "0" and rb["legivel"] == "0"
    if campo == "quadro":
        return ambos_display and ra["quadro"] in ("certo", "errado") and rb["quadro"] in ("certo", "errado")
    if campo == "leitura":
        return ra["legivel"] == "1" and rb["legivel"] == "1"
    raise ValueError(campo)


def campos_em_desacordo(ra, rb):
    return [c for c in ["cena", "legivel", "leitura", "quadro"] + CAMPOS_MOTIVO
            if comparaveis(c, ra, rb) and ra[c] != rb[c]]


def matriz(a, b, rotulo_a, rotulo_b):
    cats = sorted(set(a) | set(b))
    cont = Counter(zip(a, b))
    md = ["| %s \\ %s | %s |" % (rotulo_a, rotulo_b, " | ".join(cats)), "|---|" + "---|" * len(cats)]
    for x in cats:
        md.append("| %s | %s |" % (x, " | ".join(str(cont[(x, y)]) for y in cats)))
    return md


def fmt(v):
    return "n/d" if v is None else "%.2f" % v


def concordancia_piloto(linhas, saida, reamostras):
    por_foto = defaultdict(dict)
    for r in linhas:
        por_foto[r["nome_arquivo"]][r["rotulador"]] = r
    rotuladores = sorted({r["rotulador"] for r in linhas})
    md = ["# Piloto: concordancia entre rotuladores", "",
          "Rotuladores: %s. Fotos com rotulo valido: %d." % (", ".join(rotuladores), len(por_foto)),
          "Kappa de Cohen; IC95%% por bootstrap percentil de fotos (%d reamostras, semente 2026). "
          "Leitura: concordancia exata com IC de Wilson." % reamostras, ""]
    desacordos = []
    for a, b in combinations(rotuladores, 2):
        comuns = sorted(f for f, v in por_foto.items() if a in v and b in v)
        md += ["## %s x %s (%d fotos em comum)" % (a, b, len(comuns)), "",
               "| campo | n | kappa | IC95% | reamostras validas | concordancia | alerta |",
               "|---|---|---|---|---|---|---|"]
        matrizes = []
        for campo in ["cena", "legivel"] + CAMPOS_MOTIVO + ["quadro"]:
            fotos = [f for f in comuns if comparaveis(campo, por_foto[f][a], por_foto[f][b])]
            va = [por_foto[f][a][campo] for f in fotos]
            vb = [por_foto[f][b][campo] for f in fotos]
            k, lo, hi, nv = kappa_ic(va, vb, reamostras)
            conc = sum(x == y for x, y in zip(va, vb)) / len(fotos) if fotos else None
            alerta = "sem dado" if k is None else ("kappa < %.1f" % LIMIAR_KAPPA if k < LIMIAR_KAPPA else "")
            ic = "%s a %s" % (fmt(lo), fmt(hi)) if lo is not None else "n/d"
            md.append("| %s | %d | %s | %s | %d | %s | %s |" % (
                campo, len(fotos), fmt(k), ic, nv, "n/d" if conc is None else "%.1f%%" % (100 * conc), alerta))
            if fotos:
                matrizes += ["", "**%s** (n = %d)" % (campo, len(fotos)), ""] + matriz(va, vb, a, b)
        fotos = [f for f in comuns if comparaveis("leitura", por_foto[f][a], por_foto[f][b])]
        iguais = sum(por_foto[f][a]["leitura"] == por_foto[f][b]["leitura"] for f in fotos)
        iguais_sz = sum(sem_zeros(por_foto[f][a]["leitura"]) == sem_zeros(por_foto[f][b]["leitura"]) for f in fotos)
        md.append("")
        for rotulo, x in (("exata (com zeros a esquerda)", iguais), ("sem zeros a esquerda", iguais_sz)):
            lo, hi = wilson(x, len(fotos))
            md.append("Leitura, %s, nas %d fotos em que os dois marcaram legivel: %d = %s (IC95%% %s a %s)." % (
                rotulo, len(fotos), x, "n/d" if not fotos else "%.1f%%" % (100 * x / len(fotos)),
                "n/d" if lo is None else "%.1f%%" % (100 * lo), "n/d" if hi is None else "%.1f%%" % (100 * hi)))
        md += ["", "### Matrizes de confusao (linhas: %s; colunas: %s)" % (a, b)] + matrizes + [""]
        for f in comuns:
            campos = campos_em_desacordo(por_foto[f][a], por_foto[f][b])
            if campos:
                linha = {"nome_arquivo": f, "rotulador_a": a, "rotulador_b": b, "campos": " ".join(campos)}
                for c in ["cena", "legivel", "leitura", "quadro"] + CAMPOS_MOTIVO:
                    linha[c + "_a"] = por_foto[f][a][c]
                    linha[c + "_b"] = por_foto[f][b][c]
                desacordos.append(linha)
    if len(rotuladores) < 2:
        md += ["Menos de dois rotuladores no piloto: sem concordancia a medir.", ""]
    por_campo = Counter(c for d in desacordos for c in d["campos"].split())
    md += ["## Desacordos", "",
           "Fotos (pares) com algum campo diferente: %d. Por campo: %s. Lista em piloto_desacordos.csv." % (
               len(desacordos), ", ".join("%s %d" % kv for kv in sorted(por_campo.items())) or "nenhum"), ""]
    with open(os.path.join(saida, "piloto_concordancia.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(md))
    cols = ["nome_arquivo", "rotulador_a", "rotulador_b", "campos"] + [
        c + s for c in ["cena", "legivel", "leitura", "quadro"] + CAMPOS_MOTIVO for s in ("_a", "_b")]
    with open(os.path.join(saida, "piloto_desacordos.csv"), "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(desacordos)
    return md


def maioria(valores):
    """Valor mais votado; empate entre os mais votados -> ('', True); lista vazia -> ('', False)."""
    contagem = Counter(valores).most_common()
    if not contagem:
        return "", False
    if len(contagem) > 1 and contagem[0][1] == contagem[1][1]:
        return "", True
    return contagem[0][0], False


def consolidar_foto(votos):
    """Uma linha por foto a partir dos votos (linhas validas de cada rotulador).

    Cena e legivel por maioria de todos; leitura por maioria de quem marcou legivel; motivos por
    maioria de quem marcou ilegivel com display; quadro por maioria de quem julgou certo/errado.
    Depois a regra do app: sem display -> legivel 0 e o resto vazio; legivel 1 -> sem motivo.
    """
    saida, empates = {}, []
    for campo in ("cena", "legivel"):
        saida[campo], e = maioria([v[campo] for v in votos])
        if e:
            empates.append(campo)
    saida["leitura"], e = maioria([v["leitura"] for v in votos if v["legivel"] == "1"])
    if e:
        empates.append("leitura")
    ilegiveis = [v for v in votos if v["cena"] in COM_DISPLAY and v["legivel"] == "0"]
    for campo in CAMPOS_MOTIVO:
        saida[campo], e = maioria([v[campo] for v in ilegiveis])
        if e:
            empates.append(campo)
    julgados = [v["quadro"] for v in votos if v["cena"] in COM_DISPLAY and v["quadro"]]
    saida["quadro"], e = maioria(julgados)
    if e:
        empates.append("quadro")
    if saida["cena"] == "sem_display":
        saida["legivel"] = "0"
        for campo in ["leitura", "quadro"] + CAMPOS_MOTIVO:
            saida[campo] = ""
        empates = [c for c in empates if c == "cena"]
    if saida["legivel"] != "1":
        saida["leitura"] = ""
        empates = [c for c in empates if c != "leitura"]
    if saida["legivel"] != "0":
        for campo in CAMPOS_MOTIVO:
            saida[campo] = ""
        empates = [c for c in empates if c not in CAMPOS_MOTIVO]
    saida["empate"] = " ".join(empates)
    return saida


def ler_amostra(caminho):
    if not caminho:
        return {}
    with open(caminho, encoding="utf-8", newline="") as f:
        return {r["arquivo"]: r for r in csv.DictReader(f)}


def consolidar_conjunto(conjunto, linhas, amostra, saida):
    por_foto = defaultdict(list)
    for r in linhas:
        por_foto[r["nome_arquivo"]].append(r)
    cols = (["nome_arquivo", "lote", "conjunto", "n_rotuladores", "cena", "legivel", "leitura"]
            + CAMPOS_MOTIVO + ["quadro", "empate"] + (["estrato", "peso"] if amostra else []))
    caminho = os.path.join(saida, "%s_consolidado.csv" % conjunto)
    with open(caminho, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        for foto in sorted(por_foto):
            votos = por_foto[foto]
            linha = {"nome_arquivo": foto, "lote": votos[0]["lote"], "conjunto": conjunto,
                     "n_rotuladores": len(votos), **consolidar_foto(votos)}
            if amostra:
                linha["estrato"] = amostra.get(foto, {}).get("estrato", "")
                linha["peso"] = amostra.get(foto, {}).get("peso", "")
            w.writerow(linha)
    return caminho, len(por_foto)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--rotulos", default=os.path.join(AQUI, "rotulos_v2"))
    ap.add_argument("--saida", default=os.path.join(AQUI, "saida_v2"))
    ap.add_argument("--amostra", default="", help="amostra.csv do preparar.py (estrato e peso)")
    ap.add_argument("--reamostras", type=int, default=2000)
    args = ap.parse_args()

    linhas, puladas = ler_todos(args.rotulos)
    if not linhas:
        raise SystemExit("Nenhum rotulo em %s/*/<conjunto>.csv" % args.rotulos)
    os.makedirs(args.saida, exist_ok=True)
    amostra = ler_amostra(args.amostra)

    with open(os.path.join(args.saida, "todos_os_rotulos.csv"), "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLUNAS, extrasaction="ignore")
        w.writeheader()
        for conjunto in CONJUNTOS:
            w.writerows(linhas.get(conjunto, []))

    for conjunto in CONJUNTOS:
        if conjunto not in linhas:
            continue
        caminho, n = consolidar_conjunto(conjunto, linhas[conjunto], amostra, args.saida)
        print("%s: %d fotos consolidadas, %d puladas -> %s" % (conjunto, n, puladas[conjunto], caminho))
    if "piloto" in linhas:
        md = concordancia_piloto(linhas["piloto"], args.saida, args.reamostras)
        # No terminal so o resumo (sem as matrizes, que ficam no relatorio).
        resumo, nas_matrizes = [], False
        for linha in md:
            if linha.startswith("#"):
                nas_matrizes = linha.startswith("### Matrizes")
            if not nas_matrizes:
                resumo.append(linha)
        print("\n".join(resumo))
    print("\nArquivos em %s" % args.saida)


if __name__ == "__main__":
    main()
