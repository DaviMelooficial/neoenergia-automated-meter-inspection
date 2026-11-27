#!/usr/bin/env python3
"""Junta os rotulos v2, mede a concordancia do piloto e consolida cada conjunto.

Copie a pasta de cada pessoa para rotulos_v2/<nome>/ e rode:

    python3 consolidar.py
    python3 consolidar.py --amostra "../Base cliente/_rotulador_v2/amostra.csv"   # + estrato e pesos
    python3 consolidar.py --adjudicacao decisoes_calibracao.csv  # + rotulo decidido na reuniao

Saidas em saida_v2/ (fora do git; tem leituras digitadas):
    todos_os_rotulos.csv           todas as linhas validas (sem as puladas), todos os conjuntos
    <conjunto>_consolidado.csv     uma linha por foto, rotulo por maioria (empate -> vazio) ou, com
                                   --adjudicacao, o decidido na reuniao; colunas origem e origem_motivo
    adjudicacao.md                 (so com --adjudicacao) contagens por origem, cena, legivel, motivo
    piloto_concordancia.md         kappa por campo com IC95%, matrizes de confusao, leitura
    piloto_desacordos.csv          fotos com algum campo em desacordo, lado a lado (calibracao)

Kappa de Cohen por par de rotuladores. IC95% por bootstrap percentil de fotos (2.000
reamostras, semente fixa); reamostra em que o kappa fica indefinido e descartada e a contagem das
validas vai no relatorio. Cada campo e comparado so onde faz sentido para os dois:
    cena               todas as fotos em comum
    legivel            os dois marcaram cena com display (em "sem display" o Nao e automatico)
    motivo             (v2.1/v2.2, motivo principal unico, multiclasse) os dois no mesmo esquema
                       (v2.1 x v2.1 ou v2.2 x v2.2), com display e legivel = Nao
    motivo_*           (v2.0, varios motivos por foto) os dois no esquema v2.0, com display e
                       legivel = Nao
    quadro             os dois marcaram cena com display e o detector achou caixa
    leitura            os dois marcaram legivel = Sim (concordancia exata, IC de Wilson)

Esquemas: cada CSV e lido pelo cabecalho. v2.0 tem as colunas motivo_reflexo...motivo_outro; v2.1
e v2.2 tem `motivo` e `esquema` (o mesmo cabecalho; a coluna esquema de cada linha diz qual). Um par
com esquemas diferentes compara cena, legivel, quadro e leitura (as definicoes de cena e legivel
ficaram mais estritas na v2.1, e a cena mudou de novo na v2.2: o relatorio avisa) e nao compara
motivo nenhum: varios motivos e um motivo principal nao sao a mesma pergunta, e a v2.2 tem
`distancia`, que na v2.1 caia em `outro`.

Adjudicacao (--adjudicacao, CSV exportado da pagina de revisao do piloto): cada foto com grupo
"desacordo" e cena preenchida recebe o rotulo decidido na reuniao (cena, legivel, leitura, motivo),
com origem "adjudicado". As outras seguem pela maioria, com origem "consenso" (todos iguais nos
campos do rotulo), "maioria", "empate" ou "um_rotulador". O kappa e sempre entre os rotuladores,
antes da adjudicacao. Ver `aplicar_decisao` e `ler_adjudicacao`.
Cena e legivel saem tambem separados por foto com e sem caixa do detector (caixa lida da amostra
ou do manifesto.csv): "sem quadro" na tela pode induzir a resposta, e isso precisa ser medido.

Pesos (com --amostra): `peso` e o do conjunto (N/n da celula lote x estrato do conjunto);
`peso_unido` e o de piloto + principal tratados como uma amostra so (ver `peso_unido` e
NOTA_PESO_UNIDO, que o script tambem imprime).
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
# Esquema v2.0 (piloto): varios motivos por foto, um 0/1 por coluna.
MOTIVOS = ["reflexo", "foco", "obstrucao", "enquadramento", "display_apagado", "outro"]
CAMPOS_MOTIVO = ["motivo_" + m for m in MOTIVOS]
# Esquema v2.1: um motivo principal na coluna `motivo` (enquadramento saiu e virou outro).
MOTIVOS_V21 = ["reflexo", "foco", "obstrucao", "display_apagado", "outro"]
# Esquema v2.2: enquadramento voltou como `distancia` (medidor longe ou cortado no quadro).
MOTIVOS_V22 = ["reflexo", "foco", "obstrucao", "display_apagado", "distancia", "outro"]
# Motivo da v2.0 (um so marcado) para o vocabulario da v2.2.
MOTIVO_V20_PARA_V22 = {m: ("distancia" if m == "enquadramento" else m) for m in MOTIVOS}
ESQUEMAS_MOTIVO_UNICO = ("v2.1", "v2.2")
CENAS = ("digital", "eletromecanico", "sem_display")
COM_DISPLAY = ("digital", "eletromecanico")
CONJUNTOS = ("piloto", "principal")
CAMPOS_COMPARADOS = ["cena", "legivel", "leitura", "quadro", "motivo"] + CAMPOS_MOTIVO
COLUNAS = (["nome_arquivo", "lote", "conjunto", "rotulador", "cena", "legivel", "leitura", "motivo"]
           + CAMPOS_MOTIVO + ["quadro", "pulada", "segundos_na_foto", "gravado_em", "esquema"])
LIMIAR_KAPPA = 0.6
NOTA_PESO_UNIDO = (
    "peso_unido so vale com piloto e principal empilhados (as linhas dos dois *_consolidado.csv "
    "juntas) e so sobre as fotos sorteadas: num conjunto sozinho ele subestima o pool. Foto pulada "
    "por todos ou com empate fica sem rotulo, e entao a soma dos pesos das fotos rotuladas nao "
    "chega ao N do pool; trate essa nao-resposta (ex.: repartir o peso dentro da celula) antes de "
    "estimar proporcoes ou totais.")


def esquema_do_cabecalho(cabecalho, caminho):
    """'v2.1' (coluna motivo: v2.1 ou v2.2, a coluna esquema da linha decide), 'v2.0' (colunas
    motivo_*); outro cabecalho para o script."""
    if "motivo" in cabecalho:
        return "v2.1"
    if all(c in cabecalho for c in CAMPOS_MOTIVO):
        return "v2.0"
    raise SystemExit("Cabecalho desconhecido em %s: nem v2.0 (motivo_*) nem v2.1/v2.2 (motivo)." % caminho)


def esquema_da_linha(esquema_cabecalho, r, caminho):
    """No cabecalho com `motivo`, a coluna esquema da linha diz se e v2.1 ou v2.2."""
    if esquema_cabecalho == "v2.0":
        return "v2.0"
    esquema = (r.get("esquema") or "").strip()
    if esquema not in ESQUEMAS_MOTIVO_UNICO:
        raise SystemExit("Esquema '%s' desconhecido numa linha de %s (esperado v2.1 ou v2.2)." % (esquema, caminho))
    return esquema


def ler_todos(pasta_rotulos):
    """{conjunto: [linhas validas]}, {conjunto: {rotulador: fotos puladas}}. Mesma pessoa em duas
    pastas para o script."""
    linhas, puladas, pasta_de = defaultdict(list), defaultdict(lambda: defaultdict(set)), {}
    for caminho in sorted(glob.glob(os.path.join(pasta_rotulos, "*", "*.csv"))):
        conjunto = os.path.splitext(os.path.basename(caminho))[0]
        if conjunto not in CONJUNTOS:
            continue
        pasta = os.path.basename(os.path.dirname(caminho))
        with open(caminho, encoding="utf-8", newline="") as f:
            leitor = csv.DictReader(f)
            esquema = esquema_do_cabecalho(leitor.fieldnames or [], caminho)
            for r in leitor:
                # As colunas do outro esquema ficam vazias: nunca entram em comparacao (comparaveis).
                r["esquema"] = esquema_da_linha(esquema, r, caminho)
                r.setdefault("motivo", "")
                for c in CAMPOS_MOTIVO:
                    r.setdefault(c, "")
                # A mesma pessoa em duas pastas (zip copiado duas vezes) contaria como dois
                # rotuladores concordando consigo mesmos: inflaria o kappa.
                if pasta_de.setdefault(r["rotulador"], pasta) != pasta:
                    raise SystemExit("Rotulador '%s' aparece nas pastas '%s' e '%s'. Deixe so uma." % (
                        r["rotulador"], pasta_de[r["rotulador"]], pasta))
                if r["pulada"] == "1":
                    puladas[conjunto][r["rotulador"]].add(r["nome_arquivo"])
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
    if campo == "cena":
        return True
    ambos_display = ra["cena"] in COM_DISPLAY and rb["cena"] in COM_DISPLAY
    if campo == "legivel":
        return ambos_display
    ambos_ilegiveis = ambos_display and ra["legivel"] == "0" and rb["legivel"] == "0"
    if campo in CAMPOS_MOTIVO:
        return ambos_ilegiveis and ra.get("esquema", "v2.0") == rb.get("esquema", "v2.0") == "v2.0"
    if campo == "motivo":
        return ambos_ilegiveis and ra.get("esquema") == rb.get("esquema") and ra.get("esquema") in ESQUEMAS_MOTIVO_UNICO
    if campo == "quadro":
        return ambos_display and ra["quadro"] in ("certo", "errado") and rb["quadro"] in ("certo", "errado")
    if campo == "leitura":
        return ra["legivel"] == "1" and rb["legivel"] == "1"
    raise ValueError(campo)


def campos_em_desacordo(ra, rb):
    return [c for c in CAMPOS_COMPARADOS if comparaveis(c, ra, rb) and ra[c] != rb[c]]


def matriz(a, b, rotulo_a, rotulo_b):
    cats = sorted(set(a) | set(b))
    cont = Counter(zip(a, b))
    md = ["| %s \\ %s | %s |" % (rotulo_a, rotulo_b, " | ".join(cats)), "|---|" + "---|" * len(cats)]
    for x in cats:
        md.append("| %s | %s |" % (x, " | ".join(str(cont[(x, y)]) for y in cats)))
    return md


def fmt(v):
    return "n/d" if v is None else "%.2f" % v


def linha_kappa(rotulo, va, vb, reamostras):
    k, lo, hi, nv = kappa_ic(va, vb, reamostras)
    conc = sum(x == y for x, y in zip(va, vb)) / len(va) if va else None
    alerta = "sem dado" if k is None else ("kappa < %.1f" % LIMIAR_KAPPA if k < LIMIAR_KAPPA else "")
    ic = "%s a %s" % (fmt(lo), fmt(hi)) if lo is not None else "n/d"
    return "| %s | %d | %s | %s | %d | %s | %s |" % (
        rotulo, len(va), fmt(k), ic, nv, "n/d" if conc is None else "%.1f%%" % (100 * conc), alerta)


def concordancia_piloto(linhas, saida, reamostras, puladas=None, tem_caixa=None):
    """Relatorio do piloto. puladas: {rotulador: fotos puladas}; tem_caixa: {arquivo: bool}."""
    puladas = puladas or {}
    por_foto = defaultdict(dict)
    for r in linhas:
        por_foto[r["nome_arquivo"]][r["rotulador"]] = r
    rotuladores = sorted({r["rotulador"] for r in linhas})
    md = ["# Piloto: concordancia entre rotuladores", "",
          "Rotuladores: %s. Fotos com rotulo valido: %d." % (", ".join(rotuladores), len(por_foto)),
          "Kappa de Cohen; IC95%% por bootstrap percentil de fotos (%d reamostras, semente 2026). "
          "Leitura: concordancia exata com IC de Wilson." % reamostras, "",
          "Puladas por rotulador: %s." % (", ".join(
              "%s %d" % (r, len(puladas.get(r, ()))) for r in sorted(set(rotuladores) | set(puladas))) or "nenhuma"),
          ""]
    desacordos = []
    for a, b in combinations(rotuladores, 2):
        comuns = sorted(f for f, v in por_foto.items() if a in v and b in v)
        vistas = ({f for f, v in por_foto.items() if a in v or b in v}
                  | set(puladas.get(a, ())) | set(puladas.get(b, ())))
        pa, pb = set(puladas.get(a, ())), set(puladas.get(b, ()))
        so_um = {f for f in vistas - pa - pb if (a in por_foto.get(f, {})) != (b in por_foto.get(f, {}))}
        esquemas = {r: sorted({por_foto[f][r]["esquema"] for f in comuns}) for r in (a, b)}
        misto = len(set(esquemas[a]) | set(esquemas[b])) > 1
        ilegiveis_misto = sum(1 for f in comuns if comparaveis("legivel", por_foto[f][a], por_foto[f][b])
                              and por_foto[f][a]["legivel"] == por_foto[f][b]["legivel"] == "0"
                              and por_foto[f][a]["esquema"] != por_foto[f][b]["esquema"])
        md += ["## %s x %s (%d fotos em comum)" % (a, b, len(comuns)), "",
               "Esquema: %s %s; %s %s." % (a, "+".join(esquemas[a]) or "-", b, "+".join(esquemas[b]) or "-"), ""]
        if misto:
            todos = set(esquemas[a]) | set(esquemas[b])
            md += ["**Esquemas misturados neste par.** Motivo nao e comparado nas %d fotos em que os dois "
                   "marcaram ilegivel com esquemas diferentes (varios motivos x motivo principal, ou motivo "
                   "da v2.1 x da v2.2, que tem distancia). Cena, legivel, quadro e leitura sao comparados." % ilegiveis_misto]
            if "v2.0" in todos:
                md.append("A v2.1 endureceu as regras de \"sem display\" e de legivel: o kappa desses campos "
                          "mistura as duas definicoes.")
            if "v2.2" in todos and len(todos) > 1:
                md.append("**Regra de cena diferente:** na v2.2 \"sem display\" e \"nao da para identificar o "
                          "tipo do medidor\" (antes: \"nenhum display aparece\"); o kappa de cena entre a v2.2 e "
                          "esquemas anteriores mistura as duas regras.")
            md.append("")
        md += [
               "Fora do par: %d fotos (pulada por %s: %d; pulada por %s: %d; rotulada so por um: %d). "
               "Por campo, o n abaixo ja exclui as fotos em que o campo nao se aplica aos dois." % (
                   len(vistas) - len(comuns), a, len(pa), b, len(pb), len(so_um)), "",
               "| campo | n | kappa | IC95% | reamostras validas | concordancia | alerta |",
               "|---|---|---|---|---|---|---|"]
        matrizes = []
        campos_kappa = ["cena", "legivel"]
        if set(esquemas[a]) & set(esquemas[b]) & set(ESQUEMAS_MOTIVO_UNICO):
            campos_kappa.append("motivo")
        if "v2.0" in esquemas[a] and "v2.0" in esquemas[b]:
            campos_kappa += CAMPOS_MOTIVO
        for campo in campos_kappa + ["quadro"]:
            fotos = [f for f in comuns if comparaveis(campo, por_foto[f][a], por_foto[f][b])]
            va = [por_foto[f][a][campo] for f in fotos]
            vb = [por_foto[f][b][campo] for f in fotos]
            md.append(linha_kappa(campo, va, vb, reamostras))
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
        md += ["", "### Com e sem caixa do detector (%s x %s)" % (a, b), ""]
        if tem_caixa is None:
            md += ["Sem a amostra nem o manifesto.csv: nao sei quais fotos tinham caixa.", ""]
        else:
            md += ["| campo, fotos | n | kappa | IC95% | reamostras validas | concordancia | alerta |",
                   "|---|---|---|---|---|---|---|"]
            for campo in ("cena", "legivel"):
                for rotulo, com in (("com caixa", True), ("sem caixa", False)):
                    fotos = [f for f in comuns if tem_caixa.get(f) is com
                             and comparaveis(campo, por_foto[f][a], por_foto[f][b])]
                    md.append(linha_kappa("%s, %s" % (campo, rotulo), [por_foto[f][a][campo] for f in fotos],
                                          [por_foto[f][b][campo] for f in fotos], reamostras))
            md.append("")
        md += ["### Matrizes de confusao (linhas: %s; colunas: %s)" % (a, b)] + matrizes + [""]
        for f in comuns:
            campos = campos_em_desacordo(por_foto[f][a], por_foto[f][b])
            if campos:
                linha = {"nome_arquivo": f, "rotulador_a": a, "rotulador_b": b, "campos": " ".join(campos)}
                for c in ["esquema"] + CAMPOS_COMPARADOS:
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
        c + s for c in ["esquema"] + CAMPOS_COMPARADOS for s in ("_a", "_b")]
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


def origem_dos_votos(valores, empate):
    """Como um campo chegou ao valor final: um_rotulador, consenso, empate ou maioria."""
    if len(valores) == 1:
        return "um_rotulador"
    if len(set(valores)) == 1:
        return "consenso"
    return "empate" if empate else "maioria"


def unanimes(votos):
    """Todos os votos iguais nos campos do rotulo final (cena, legivel, leitura de quem leu, motivo
    entre os do mesmo tipo de esquema). O quadro fica de fora: nao entra no rotulo adjudicado."""
    def igual(valores):
        return len(set(valores)) <= 1
    ilegiveis = [v for v in votos if v["cena"] in COM_DISPLAY and v["legivel"] == "0"]
    return (igual(v["cena"] for v in votos) and igual(v["legivel"] for v in votos)
            and igual(v["leitura"] for v in votos if v["legivel"] == "1")
            and igual(v["motivo"] for v in ilegiveis if v.get("esquema") in ESQUEMAS_MOTIVO_UNICO)
            and all(igual(v[c] for v in ilegiveis if v.get("esquema", "v2.0") == "v2.0") for c in CAMPOS_MOTIVO))


def consolidar_foto(votos):
    """Uma linha por foto a partir dos votos (linhas validas de cada rotulador).

    Cena e legivel por maioria de todos; leitura por maioria de quem marcou legivel; motivo
    (v2.1/v2.2) e motivo_* (v2.0) por maioria de quem marcou ilegivel com display naquele esquema;
    quadro por maioria de quem julgou certo/errado. Depois a regra do app: sem display -> legivel 0
    e o resto vazio; legivel 1 -> sem motivo. `esquema` lista os esquemas dos votos.

    `motivo` sai sempre no vocabulario da v2.2. Sem voto v2.1/v2.2, vem dos motivo_* da v2.0: se o
    resultado tem exatamente um motivo marcado, ele (enquadramento -> distancia); se tem mais de um ou
    nenhum, vazio com origem_motivo "ambiguo_v20" (varios problemas nao dizem qual e o principal).
    `origem`: um_rotulador, consenso (todos iguais em cena, legivel, leitura e motivo), empate ou
    maioria. `origem_motivo`: o mesmo para o motivo (vazio quando a foto nao pede motivo).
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
    unicos = [v["motivo"] for v in ilegiveis if v.get("esquema") in ESQUEMAS_MOTIVO_UNICO]
    antigos = [v for v in ilegiveis if v.get("esquema", "v2.0") == "v2.0"]
    saida["motivo"], e = maioria(unicos)
    if e:
        empates.append("motivo")
    for campo in CAMPOS_MOTIVO:
        saida[campo], e = maioria([v[campo] for v in antigos])
        if e:
            empates.append(campo)
    julgados = [v["quadro"] for v in votos if v["cena"] in COM_DISPLAY and v["quadro"]]
    saida["quadro"], e = maioria(julgados)
    if e:
        empates.append("quadro")
    if saida["cena"] == "sem_display":
        saida["legivel"] = "0"
        for campo in ["leitura", "quadro", "motivo"] + CAMPOS_MOTIVO:
            saida[campo] = ""
        empates = [c for c in empates if c == "cena"]
    if saida["legivel"] != "1":
        saida["leitura"] = ""
        empates = [c for c in empates if c != "leitura"]
    if saida["legivel"] != "0":
        for campo in ["motivo"] + CAMPOS_MOTIVO:
            saida[campo] = ""
        empates = [c for c in empates if c != "motivo" and c not in CAMPOS_MOTIVO]

    saida["origem_motivo"] = ""
    if saida["cena"] in COM_DISPLAY and saida["legivel"] == "0":
        if unicos:
            saida["origem_motivo"] = origem_dos_votos(unicos, "motivo" in empates)
        elif antigos:
            marcados = [m for m in MOTIVOS if saida["motivo_" + m] == "1"]
            assinaturas = [tuple(v[c] for c in CAMPOS_MOTIVO) for v in antigos]
            if any(c in empates for c in CAMPOS_MOTIVO):
                saida["origem_motivo"] = "empate"
            elif len(marcados) == 1:
                saida["motivo"] = MOTIVO_V20_PARA_V22[marcados[0]]
                saida["origem_motivo"] = origem_dos_votos(assinaturas, False)
            else:
                saida["origem_motivo"] = "ambiguo_v20"
    if len(votos) == 1:
        saida["origem"] = "um_rotulador"
    elif unanimes(votos):
        saida["origem"] = "consenso"
    else:
        saida["origem"] = "empate" if [c for c in empates if c != "quadro"] else "maioria"
    saida["empate"] = " ".join(empates)
    saida["esquema"] = "+".join(sorted({v.get("esquema", "v2.0") for v in votos}))
    return saida


COLUNAS_DECISAO = ("nome_arquivo", "grupos", "cena", "legivel", "leitura", "motivo_principal")


def ler_adjudicacao(caminho):
    """Decisoes da reuniao de calibracao (CSV exportado pela pagina do revisao.py).

    Vale a linha com "desacordo" em `grupos` e cena preenchida; as outras sao ignoradas e contadas
    (o grupo "declarada" e outra conversa e a reuniao pode nao ter decidido todas). Devolve
    ({foto: {cena, legivel, leitura, motivo}}, Counter das ignoradas). Erros de conteudo param o
    script sem mostrar a leitura."""
    with open(caminho, encoding="utf-8-sig", newline="") as f:
        leitor = csv.DictReader(f)
        faltam = [c for c in COLUNAS_DECISAO if c not in (leitor.fieldnames or [])]
        if faltam:
            raise SystemExit("Faltam colunas em %s: %s" % (caminho, ", ".join(faltam)))
        decisoes, ignoradas = {}, Counter()
        for r in leitor:
            foto = r["nome_arquivo"].strip()
            if "desacordo" not in r["grupos"].split():
                ignoradas["sem o grupo desacordo"] += 1
                continue
            cena = r["cena"].strip()
            if not cena:
                ignoradas["desacordo sem cena decidida"] += 1
                continue
            if foto in decisoes:
                raise SystemExit("Foto repetida nas decisoes: %s" % foto)
            motivo = r["motivo_principal"].strip()
            motivo = MOTIVO_V20_PARA_V22.get(motivo, motivo)
            legivel, leitura = r["legivel"].strip(), r["leitura"].strip()
            if cena not in CENAS:
                raise SystemExit("Cena '%s' invalida na decisao de %s." % (cena, foto))
            if motivo and motivo not in MOTIVOS_V22:
                raise SystemExit("Motivo '%s' invalido na decisao de %s." % (motivo, foto))
            if cena != "sem_display" and legivel not in ("0", "1"):
                raise SystemExit("Legivel deve ser 0 ou 1 na decisao de %s (cena com display)." % foto)
            if cena != "sem_display" and legivel == "1" and not leitura.isdigit():
                raise SystemExit("Decisao de %s: legivel 1 exige leitura so com digitos." % foto)
            decisoes[foto] = {"cena": cena, "legivel": legivel, "leitura": leitura, "motivo": motivo}
    return decisoes, ignoradas


def aplicar_decisao(linha, decisao, ajustes):
    """Troca o rotulo final (cena, legivel, leitura, motivo) da linha consolidada pelo decidido.

    Mesmas regras do app: sem display -> legivel 0 e nada mais; legivel 1 -> leitura e sem motivo;
    legivel 0 -> motivo e sem leitura. O que a decisao trouxer fora disso e descartado e contado em
    `ajustes`. Ilegivel com display e sem motivo vira `distancia`: na reuniao do piloto a opcao
    distancia/enquadramento nao existia (saiu na v2.1) e as fotos ilegiveis em que o problema era
    esse ficaram com o motivo vazio; origem_motivo "adjudicado_distancia" marca essas. O quadro nao
    e adjudicado: fica o da maioria (vazio se a cena final e sem display). Os motivo_* da v2.0 ficam
    vazios: o motivo final e a coluna `motivo`."""
    cena, legivel, leitura, motivo = (decisao[c] for c in ("cena", "legivel", "leitura", "motivo"))
    linha.update({c: "" for c in CAMPOS_MOTIVO})
    linha.update({"cena": cena, "origem": "adjudicado", "origem_motivo": "", "motivo": "", "leitura": ""})
    if cena == "sem_display":
        if legivel == "1" or leitura or motivo:
            ajustes["sem display com legivel, leitura ou motivo: descartados"] += 1
        linha.update({"legivel": "0", "quadro": ""})
    elif legivel == "1":
        if motivo:
            ajustes["legivel Sim com motivo: motivo descartado"] += 1
        linha.update({"legivel": "1", "leitura": leitura})
    else:
        if leitura:
            ajustes["legivel Nao com leitura: leitura descartada"] += 1
        linha["legivel"] = "0"
        if motivo:
            linha.update({"motivo": motivo, "origem_motivo": "adjudicado"})
        else:
            linha.update({"motivo": "distancia", "origem_motivo": "adjudicado_distancia"})
    linha["empate"] = " ".join(c for c in linha["empate"].split() if c == "quadro" and cena != "sem_display")
    return linha


def peso_unido(amostra):
    """Peso de cada foto quando piloto e principal sao analisados juntos, como uma amostra so.

    peso_unido = N da celula no pool / (n do piloto + n do principal na celula), com a celula =
    lote x categoria prevista (sem_display, eletromecanico, comum): a particao mais fina comum aos
    dois sorteios (no piloto o eletromecanico estava dentro do comum). Usa as colunas lote,
    categoria e n_categoria_pool da amostra.csv. {arquivo: peso}.
    """
    n = Counter((r["lote"], r["categoria"]) for r in amostra.values())
    return {a: int(r["n_categoria_pool"]) / n[(r["lote"], r["categoria"])] for a, r in amostra.items()}


def ler_caixas(amostra, manifesto):
    """{arquivo: tem caixa do detector}, da amostra (x0) ou do manifesto.csv; None sem nenhum dos dois."""
    if amostra:
        return {a: bool(r["x0"]) for a, r in amostra.items()}
    if manifesto and os.path.exists(manifesto):
        with open(manifesto, encoding="utf-8", newline="") as f:
            return {r["arquivo"]: bool(r.get("x0")) for r in csv.DictReader(f)}
    return None


def ler_amostra(caminho):
    if not caminho:
        return {}
    with open(caminho, encoding="utf-8", newline="") as f:
        return {r["arquivo"]: r for r in csv.DictReader(f)}


def consolidar_conjunto(conjunto, linhas, amostra, saida, decisoes=None, ajustes=None):
    """Grava <conjunto>_consolidado.csv; com `decisoes` ({foto: decisao}) aplica a adjudicacao.
    Devolve (caminho, linhas gravadas)."""
    decisoes = decisoes or {}
    ajustes = Counter() if ajustes is None else ajustes
    por_foto = defaultdict(list)
    for r in linhas:
        por_foto[r["nome_arquivo"]].append(r)
    cols = (["nome_arquivo", "lote", "conjunto", "n_rotuladores", "esquema", "origem", "cena", "legivel",
             "leitura", "motivo", "origem_motivo"] + CAMPOS_MOTIVO + ["quadro", "empate"]
            + (["estrato", "peso", "peso_unido"] if amostra else []))
    unido = peso_unido(amostra) if amostra else {}
    caminho = os.path.join(saida, "%s_consolidado.csv" % conjunto)
    gravadas = []
    with open(caminho, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        for foto in sorted(por_foto):
            votos = por_foto[foto]
            linha = {"nome_arquivo": foto, "lote": votos[0]["lote"], "conjunto": conjunto,
                     "n_rotuladores": len(votos), **consolidar_foto(votos)}
            if foto in decisoes:
                aplicar_decisao(linha, decisoes[foto], ajustes)
            if amostra:
                linha["estrato"] = amostra.get(foto, {}).get("estrato", "")
                linha["peso"] = amostra.get(foto, {}).get("peso", "")
                linha["peso_unido"] = "%.6f" % unido[foto] if foto in unido else ""
            w.writerow(linha)
            gravadas.append(linha)
    return caminho, gravadas


def contagem_md(titulo, contagem):
    return ["| %s | n |" % titulo, "|---|---|"] + [
        "| %s | %d |" % (k or "(vazio)", n) for k, n in sorted(contagem.items(), key=lambda kv: (-kv[1], kv[0]))]


def relatorio_adjudicacao(por_conjunto, decisoes, ignoradas, ajustes, caminho_decisoes):
    """Contagens da adjudicacao (nunca leituras): por origem, cena, legivel e motivo finais."""
    aplicadas = {l["nome_arquivo"] for linhas in por_conjunto.values() for l in linhas} & set(decisoes)
    md = ["# Adjudicacao da calibracao", "",
          "Decisoes lidas de %s: %d aplicadas; %d sem foto rotulada nos conjuntos; ignoradas: %s." % (
              os.path.basename(caminho_decisoes), len(aplicadas), len(set(decisoes) - aplicadas),
              ", ".join("%s %d" % kv for kv in sorted(ignoradas.items())) or "nenhuma"),
          "Ajustes as regras do app: %s." % (", ".join("%s %d" % kv for kv in sorted(ajustes.items())) or "nenhum"),
          "O kappa do piloto_concordancia.md e entre os rotuladores, antes da adjudicacao.", ""]
    for conjunto, linhas in por_conjunto.items():
        ilegiveis = [l for l in linhas if l["cena"] in COM_DISPLAY and l["legivel"] == "0"]
        md += ["## %s (%d fotos)" % (conjunto, len(linhas)), ""]
        md += contagem_md("origem", Counter(l["origem"] for l in linhas)) + [""]
        md += contagem_md("cena final", Counter(l["cena"] for l in linhas)) + [""]
        md += contagem_md("legivel final", Counter(l["legivel"] for l in linhas)) + [""]
        md += contagem_md("motivo final (ilegivel com display)", Counter(l["motivo"] for l in ilegiveis)) + [""]
        md += contagem_md("origem_motivo (ilegivel com display)", Counter(l["origem_motivo"] for l in ilegiveis)) + [""]
    return md


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--rotulos", default=os.path.join(AQUI, "rotulos_v2"))
    ap.add_argument("--saida", default=os.path.join(AQUI, "saida_v2"))
    ap.add_argument("--amostra", default="", help="amostra.csv do preparar.py (estrato, pesos e caixa)")
    ap.add_argument("--manifesto", default=os.path.join(AQUI, "manifesto.csv"),
                    help="sem --amostra, de onde vem a caixa do detector (com/sem caixa no kappa)")
    ap.add_argument("--reamostras", type=int, default=2000)
    ap.add_argument("--adjudicacao", default="",
                    help="CSV de decisoes da reuniao de calibracao (exportado pela pagina do revisao.py)")
    args = ap.parse_args()

    linhas, puladas = ler_todos(args.rotulos)
    if not linhas:
        raise SystemExit("Nenhum rotulo em %s/*/<conjunto>.csv" % args.rotulos)
    os.makedirs(args.saida, exist_ok=True)
    amostra = ler_amostra(args.amostra)
    decisoes, ignoradas = ler_adjudicacao(args.adjudicacao) if args.adjudicacao else ({}, Counter())
    ajustes, por_conjunto = Counter(), {}

    with open(os.path.join(args.saida, "todos_os_rotulos.csv"), "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLUNAS, extrasaction="ignore")
        w.writeheader()
        for conjunto in CONJUNTOS:
            w.writerows(linhas.get(conjunto, []))

    for conjunto in CONJUNTOS:
        if conjunto not in linhas:
            continue
        caminho, gravadas = consolidar_conjunto(conjunto, linhas[conjunto], amostra, args.saida, decisoes, ajustes)
        por_conjunto[conjunto] = gravadas
        n_pul = sum(len(v) for v in puladas[conjunto].values())
        print("%s: %d fotos consolidadas, %d puladas -> %s" % (conjunto, len(gravadas), n_pul, caminho))
        print("  origem: " + ", ".join("%s %d" % kv for kv in sorted(Counter(l["origem"] for l in gravadas).items())))
    if args.adjudicacao:
        md = relatorio_adjudicacao(por_conjunto, decisoes, ignoradas, ajustes, args.adjudicacao)
        with open(os.path.join(args.saida, "adjudicacao.md"), "w", encoding="utf-8") as f:
            f.write("\n".join(md))
        print("\n" + "\n".join(md))
    if amostra:
        print("\nATENCAO: " + NOTA_PESO_UNIDO)
    if "piloto" in linhas:
        md = concordancia_piloto(linhas["piloto"], args.saida, args.reamostras, puladas["piloto"],
                                 ler_caixas(amostra, args.manifesto))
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
