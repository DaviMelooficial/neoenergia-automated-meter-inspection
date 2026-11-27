#!/usr/bin/env python3
"""Pagina local para a reuniao de calibracao do piloto (rotulador v2). So para o Davi.

    python3 -I rotulador_v2/revisao.py                 # caminhos padrao em "Base cliente/_rotulador_v2/"
    python3 -I rotulador_v2/revisao.py --copiar-fotos  # copia as fotos para a pasta da pagina

So o piloto: a pagina compara as respostas de dois ou mais rotuladores (piloto_desacordos.csv) e o
principal tem um rotulador por foto e nenhum arquivo de desacordos, entao --conjunto aceita so piloto.

Gera <saida>/index.html (padrao "Base cliente/_rotulador_v2/piloto/revisao/", fora do git): tem
fotos do cliente e leituras reais, nunca publicar nem versionar. Abra direto no navegador
(file://); a pagina nao usa rede.

Dois grupos:
  1. desacordos   as fotos de piloto_desacordos.csv (saida do consolidar.py), por tipo: cena
                  (com x sem display; digital x eletromecanico), legivel, leitura (so zeros a
                  esquerda; mesmo tamanho com N digitos diferentes; tamanhos diferentes),
                  motivos (um subtipo por motivo_* da v2.0 e um para o motivo principal da
                  v2.1/v2.2) e quadro.
  2. declarada    todos os rotuladores marcaram legivel com a mesma leitura e ela difere da
                  leitura declarada no CSV do lote (comparando sem zeros a esquerda).

Por foto: imagem inteira com a caixa do detector (coordenadas em pixel da foto original, as
mesmas do amostra.csv), zoom no recorte, respostas lado a lado com os campos divergentes
destacados, declarada oculta por padrao no grupo 1 e campos para o rotulo acordado e a regra.
O estado fica no localStorage do navegador; "exportar CSV" baixa as decisoes (campo que comeca com
=, +, -, @, tab ou CR sai com um apostrofo na frente, para a planilha nao executar como formula; o
importar tira o apostrofo). O motivo acordado usa o vocabulario da v2.2; "partir de" converte
enquadramento (v2.0) em distancia.
"""

import argparse
import csv
import difflib
import glob
import html
import json
import os
import shutil
import sys
from urllib.parse import quote

MOTIVOS = ["reflexo", "foco", "obstrucao", "enquadramento", "display_apagado", "outro"]
CAMPOS_MOTIVO = ["motivo_" + m for m in MOTIVOS]
# Motivo principal unico do rotulo acordado, no vocabulario da v2.2 (enquadramento virou distancia).
MOTIVOS_PRINCIPAIS = ["reflexo", "foco", "obstrucao", "display_apagado", "distancia", "outro"]
DE_V20 = {"enquadramento": "distancia"}
COM_DISPLAY = ("digital", "eletromecanico")
CENAS = ["digital", "eletromecanico", "sem_display"]
CAMPOS = ["cena", "legivel", "leitura", "quadro", "motivo", "esquema"] + CAMPOS_MOTIVO
CONJUNTOS = ("piloto",)

ROTULO_FILTRO = {
    "g1": "1. Desacordos",
    "cena": "Cena",
    "cena_display": "com display x sem display",
    "cena_tipo": "digital x eletromecânico",
    "legivel": "Legível",
    "leitura": "Leitura",
    "leitura_zeros": "só zeros à esquerda",
    "leitura_digitos": "mesmo tamanho, dígitos diferentes",
    "leitura_tamanho": "tamanhos diferentes",
    "motivos": "Motivos",
    "motivo_principal": "motivo principal (v2.1/v2.2)",
    "quadro": "Quadro",
    "g2": "2. Concordam, diferem da declarada",
}
for _m in MOTIVOS:
    ROTULO_FILTRO["motivo_" + _m] = _m.replace("_", " ")
# Ordem e nivel (0 grupo, 1 tipo, 2 subtipo) na barra lateral.
ARVORE = ([("g1", 0), ("cena", 1), ("cena_display", 2), ("cena_tipo", 2), ("legivel", 1),
           ("leitura", 1), ("leitura_zeros", 2), ("leitura_digitos", 2), ("leitura_tamanho", 2),
           ("motivos", 1)] + [("motivo_" + m, 2) for m in MOTIVOS]
          + [("motivo_principal", 2), ("quadro", 1), ("g2", 0)])


def sem_zeros(leitura):
    leitura = leitura.strip()
    return leitura.lstrip("0") or ("0" if leitura else "")


def marcar(a, b, ignorar_zeros=False):
    """Onde a e b diferem: listas de bool (marcas_a, marcas_b) do tamanho de cada string.

    Mesmo tamanho: posicao a posicao. Tamanhos diferentes: alinhamento do difflib, que marca so
    o digito a mais, a menos ou trocado (alinhar pela direita marcaria tudo quando falta o ultimo
    digito). Com ignorar_zeros, os zeros a esquerda ficam fora da comparacao e sem marca."""
    if ignorar_zeros:
        za, zb = len(a) - len(a.lstrip("0")), len(b) - len(b.lstrip("0"))
        ma, mb = marcar(a[za:], b[zb:])
        return [False] * za + ma, [False] * zb + mb
    if len(a) == len(b):
        dif = [x != y for x, y in zip(a, b)]
        return dif, list(dif)
    ma, mb = [True] * len(a), [True] * len(b)
    for op, i0, i1, j0, j1 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if op == "equal":
            ma[i0:i1] = [False] * (i1 - i0)
            mb[j0:j1] = [False] * (j1 - j0)
    return ma, mb


def classificar_leitura(a, b):
    """(subtipo, rotulo) de um desacordo de leitura entre a e b."""
    if sem_zeros(a) == sem_zeros(b):
        return "leitura_zeros", "só zeros à esquerda (%d × %d dígitos)" % (len(a), len(b))
    if len(a) == len(b):
        pos = [i + 1 for i in range(len(a)) if a[i] != b[i]]
        return "leitura_digitos", "mesmo tamanho (%d), %d dígito%s diferente%s: posição %s" % (
            len(a), len(pos), "s" if len(pos) > 1 else "", "s" if len(pos) > 1 else "",
            ", ".join(str(p) for p in pos))
    return "leitura_tamanho", "tamanhos diferentes (%d × %d dígitos)" % (len(a), len(b))


def classificar_cena(ca, cb):
    if (ca in COM_DISPLAY) != (cb in COM_DISPLAY):
        return "cena_display"
    return "cena_tipo"


def filtros_do_desacordo(campos, ra, rb):
    """Filtros (tipo e subtipo) de uma foto do grupo 1. campos: lista de campos em desacordo."""
    saida = ["g1"]
    if "cena" in campos:
        saida += ["cena", classificar_cena(ra["cena"], rb["cena"])]
    if "legivel" in campos:
        saida.append("legivel")
    if "leitura" in campos:
        saida += ["leitura", classificar_leitura(ra["leitura"], rb["leitura"])[0]]
    motivos = [c for c in campos if c in CAMPOS_MOTIVO] + (["motivo_principal"] if "motivo" in campos else [])
    if motivos:
        saida += ["motivos"] + motivos
    if "quadro" in campos:
        saida.append("quadro")
    return saida


# ---------------------------------------------------------------------------
# Leitura das entradas


def achar_base(inicio):
    """Primeira pasta "Base cliente" subindo a partir de inicio (funciona em worktree)."""
    pasta = os.path.abspath(inicio)
    while True:
        candidata = os.path.join(pasta, "Base cliente")
        if os.path.isdir(candidata):
            return candidata
        pai = os.path.dirname(pasta)
        if pai == pasta:
            return None
        pasta = pai


def ler_rotulos(pasta):
    """{nome_arquivo: {rotulador: linha}} de <pasta>/<rotulador>/<conjunto>.csv, sem as puladas."""
    por_foto = {}
    for caminho in sorted(glob.glob(os.path.join(pasta, "*", "*.csv"))):
        with open(caminho, encoding="utf-8", newline="") as f:
            for r in csv.DictReader(f):
                if r.get("pulada") == "1":
                    continue
                por_foto.setdefault(r["nome_arquivo"], {})[r["rotulador"]] = r
    return por_foto


def ler_desacordos(caminho):
    with open(caminho, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def lado(linha, sufixo):
    """Resposta de um rotulador a partir de uma linha do piloto_desacordos.csv (_a ou _b)."""
    r = {"rotulador": linha["rotulador" + sufixo]}
    for c in CAMPOS:
        r[c] = linha.get(c + sufixo, "")
    return r


def ler_amostra(caminho):
    """{arquivo: (ordem, lote, caixa ou None)}; caixa em pixel da foto original."""
    saida = {}
    with open(caminho, encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            caixa = None
            if all(r.get(k, "").strip() for k in ("x0", "y0", "x1", "y1")):
                caixa = [int(float(r[k])) for k in ("x0", "y0", "x1", "y1")]
            saida[r["arquivo"]] = (int(r["ordem"]) if r.get("ordem") else 0, r.get("lote", ""), caixa)
    return saida


def ler_declaradas(base):
    """{nome da foto: (leitura declarada, nota de leitura)} dos BaseExtracao_*.csv dos lotes.

    CSV ';' em latin-1: Numero do medidor; Posicao do medidor lida; Nota de Leitura Atual; Foto."""
    saida = {}
    for caminho in sorted(glob.glob(os.path.join(base, "PSP_EXTRATLEITIMPL_*", "BaseExtracao_*.csv"))):
        with open(caminho, encoding="latin-1", newline="") as f:
            leitor = csv.reader(f, delimiter=";")
            next(leitor, None)
            for linha in leitor:
                if len(linha) < 4 or not linha[3].strip():
                    continue
                nome = os.path.basename(linha[3].strip().replace("\\", "/"))
                saida[nome] = (linha[1].strip(), linha[2].strip())
    return saida


def caminho_foto(base, arquivo):
    return os.path.join(base, "_".join(arquivo.split("_")[:4]), arquivo)


# ---------------------------------------------------------------------------
# Montagem


def resposta_publica(r):
    """Motivos da resposta: os motivo_* marcados (v2.0) ou o motivo principal (v2.1/v2.2)."""
    motivos = [m for m in MOTIVOS if r.get("motivo_" + m) == "1"]
    if r.get("motivo"):
        motivos.append(r["motivo"])
    return {"rotulador": r["rotulador"], "cena": r.get("cena", ""), "legivel": r.get("legivel", ""),
            "leitura": r.get("leitura", "").strip(), "quadro": r.get("quadro", ""), "motivos": motivos}


def grupo_declarada(por_foto, declaradas):
    """Fotos em que todos (>= 2) marcaram legivel com a mesma leitura e ela difere da declarada
    sem zeros a esquerda. Devolve ({foto: leitura}, n fotos sem declarada que ficaram de fora)."""
    saida, sem_decl = {}, 0
    for foto, rots in por_foto.items():
        if len(rots) < 2 or any(r["legivel"] != "1" for r in rots.values()):
            continue
        leituras = {r["leitura"].strip() for r in rots.values()}
        if len(leituras) != 1 or "" in leituras:
            continue
        leitura = leituras.pop()
        if foto not in declaradas or not declaradas[foto][0]:
            sem_decl += 1
            continue
        if sem_zeros(leitura) != sem_zeros(declaradas[foto][0]):
            saida[foto] = leitura
    return saida, sem_decl


def montar(desacordos, por_foto, amostra, declaradas, url_foto):
    """Lista de fotos para a pagina e as contagens por filtro.

    url_foto(arquivo) -> URL relativa da imagem."""
    fotos = {}
    for d in desacordos:
        ra, rb = lado(d, "_a"), lado(d, "_b")
        campos = d["campos"].split()
        f = {"nome": d["nome_arquivo"], "respostas": [resposta_publica(ra), resposta_publica(rb)],
             "campos": campos, "filtros": filtros_do_desacordo(campos, ra, rb), "leitura_rotulo": "",
             "marcas": None, "marcas_decl": None}
        if "leitura" in campos:
            f["leitura_rotulo"] = classificar_leitura(ra["leitura"], rb["leitura"])[1]
            ma, mb = marcar(ra["leitura"].strip(), rb["leitura"].strip())
            f["marcas"] = [ma, mb]
        fotos[f["nome"]] = f

    g2, sem_decl = grupo_declarada(por_foto, declaradas)
    for nome, leitura in g2.items():
        if nome not in fotos:
            rots = por_foto[nome]
            fotos[nome] = {"nome": nome, "respostas": [resposta_publica(rots[k]) for k in sorted(rots)],
                           "campos": [], "filtros": [], "leitura_rotulo": "", "marcas": None,
                           "marcas_decl": None}
        f = fotos[nome]
        f["filtros"].append("g2")
        mr, md = marcar(leitura, declaradas[nome][0], ignorar_zeros=True)
        f["marcas_decl"] = {"leitura": mr, "declarada": md}

    ordem_tipo = {k: i for i, (k, _) in enumerate(ARVORE)}
    for f in fotos.values():
        ordem, lote, caixa = amostra.get(f["nome"], (0, "", None))
        decl = declaradas.get(f["nome"], ("", ""))
        f.update({"ordem": ordem, "lote": lote or f["nome"].split("_")[2], "caixa": caixa,
                  "img": url_foto(f["nome"]), "declarada": decl[0], "nota": decl[1]})
        f["tipos"] = [ROTULO_FILTRO[k] for k in f["filtros"] if k not in ("g1",)]
    lista = sorted(fotos.values(), key=lambda f: (
        min(ordem_tipo[k] for k in f["filtros"] if k != "g1") if [k for k in f["filtros"] if k != "g1"]
        else 0, f["ordem"], f["nome"]))
    contagem = {k: sum(k in f["filtros"] for f in lista) for k, _ in ARVORE}
    return lista, contagem, sem_decl


def json_para_script(dados):
    """JSON seguro dentro de <script type="application/json">: sem '<', '>' ou '&' literais."""
    texto = json.dumps(dados, ensure_ascii=False, separators=(",", ":"))
    return (texto.replace("&", "\\u0026").replace("<", "\\u003c").replace(">", "\\u003e")
            .replace("\u2028", "\\u2028").replace("\u2029", "\\u2029"))


def gerar_html(lista, contagem, titulo, conjunto="piloto"):
    dados = {"fotos": lista,
             "filtros": [{"id": k, "rotulo": ROTULO_FILTRO[k], "nivel": nivel, "n": contagem[k]}
                         for k, nivel in ARVORE],
             "cenas": CENAS, "motivos": MOTIVOS_PRINCIPAIS, "de_v20": DE_V20, "titulo": titulo,
             "conjunto": conjunto}
    return (MODELO.replace("__TITULO__", html.escape(titulo))
            .replace("__DADOS__", json_para_script(dados)))


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--base", help='pasta "Base cliente" (padrao: a primeira subindo a partir daqui)')
    p.add_argument("--conjunto", default="piloto", choices=CONJUNTOS,
                   help="so piloto: a pagina compara rotuladores, e o principal nao tem desacordos")
    p.add_argument("--rotulos", help="padrao: <base>/_rotulador_v2/<conjunto>/rotulos_v2")
    p.add_argument("--desacordos", help="padrao: <base>/_rotulador_v2/<conjunto>/saida/<conjunto>_desacordos.csv")
    p.add_argument("--amostra", help="padrao: <base>/_rotulador_v2/amostra.csv")
    p.add_argument("--saida", help="padrao: <base>/_rotulador_v2/<conjunto>/revisao")
    p.add_argument("--copiar-fotos", action="store_true",
                   help="copia as fotos para <saida>/fotos/ (senao a pagina aponta para as originais)")
    a = p.parse_args(argv)

    base = a.base or achar_base(os.path.dirname(os.path.abspath(__file__)))
    if not base or not os.path.isdir(base):
        sys.exit('Pasta "Base cliente" nao encontrada; passe --base.')
    dados = os.path.join(base, "_rotulador_v2")
    rotulos = a.rotulos or os.path.join(dados, a.conjunto, "rotulos_v2")
    desacordos = a.desacordos or os.path.join(dados, a.conjunto, "saida", a.conjunto + "_desacordos.csv")
    amostra = a.amostra or os.path.join(dados, "amostra.csv")
    saida = a.saida or os.path.join(dados, a.conjunto, "revisao")
    for c in (rotulos, desacordos, amostra):
        if not os.path.exists(c):
            sys.exit("Nao encontrado: %s" % c)

    os.makedirs(saida, exist_ok=True)

    def url_foto(arquivo):
        origem = caminho_foto(base, arquivo)
        if a.copiar_fotos:
            os.makedirs(os.path.join(saida, "fotos"), exist_ok=True)
            destino = os.path.join(saida, "fotos", arquivo)
            if os.path.exists(origem) and not os.path.exists(destino):
                shutil.copy2(origem, destino)
            return "fotos/" + quote(arquivo)
        return quote(os.path.relpath(origem, saida).replace(os.sep, "/"))

    lista, contagem, sem_decl = montar(ler_desacordos(desacordos), ler_rotulos(rotulos),
                                       ler_amostra(amostra), ler_declaradas(base), url_foto)
    faltando = [f["nome"] for f in lista if not os.path.exists(caminho_foto(base, f["nome"]))]
    destino = os.path.join(saida, "index.html")
    with open(destino, "w", encoding="utf-8") as f:
        f.write(gerar_html(lista, contagem, "Calibração do %s" % a.conjunto, a.conjunto))

    print("Pagina: %s" % destino)
    print("Fotos na pagina: %d" % len(lista))
    for k, nivel in ARVORE:
        print("%s%s: %d" % ("  " * nivel, ROTULO_FILTRO[k], contagem[k]))
    if sem_decl:
        print("Fotos com leitura igual entre todos mas sem declarada no CSV do lote: %d" % sem_decl)
    if faltando:
        print("AVISO: %d foto(s) nao encontradas no disco" % len(faltando))


MODELO = r"""<!doctype html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex">
<title>__TITULO__</title>
<style>
:root {
  --fundo: #f6f7f9; --painel: #ffffff; --texto: #1d2330; --suave: #5d6677; --borda: #dde1e8;
  --acento: #2f5bd3; --acento-claro: #e8eefc; --diverge: #fff4d6; --diverge-borda: #e0a800;
  --marca: #ffd54a; --marca-texto: #3a2a00; --caixa: #00d27a; --ok: #1f8a4c; --ok-claro: #e3f4ea;
  --perigo: #b42318;
}
* { box-sizing: border-box; }
html, body { margin: 0; height: 100%; }
body { background: var(--fundo); color: var(--texto); font: 14px/1.45 -apple-system, BlinkMacSystemFont,
  "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif; display: grid;
  grid-template-columns: 250px 1fr; height: 100vh; overflow: hidden; }
button, input, select, textarea { font: inherit; color: inherit; }
button { cursor: pointer; border: 1px solid var(--borda); background: var(--painel); border-radius: 6px;
  padding: 5px 10px; }
button:hover { border-color: var(--acento); }
button.primario { background: var(--acento); color: #fff; border-color: var(--acento); }
button:disabled { opacity: .45; cursor: default; }
aside { border-right: 1px solid var(--borda); background: var(--painel); display: flex;
  flex-direction: column; min-height: 0; }
aside header { padding: 14px 14px 8px; }
aside h1 { font-size: 15px; margin: 0 0 2px; }
aside .sub { color: var(--suave); font-size: 12px; }
#filtros { list-style: none; margin: 0; padding: 4px 6px; border-bottom: 1px solid var(--borda); }
#filtros li { display: flex; justify-content: space-between; gap: 8px; padding: 3px 8px; border-radius: 5px;
  cursor: pointer; }
#filtros li:hover { background: var(--fundo); }
#filtros li.ativo { background: var(--acento-claro); color: var(--acento); font-weight: 600; }
#filtros li.n0 { font-weight: 600; margin-top: 4px; }
#filtros li.n1 { padding-left: 18px; }
#filtros li.n2 { padding-left: 32px; color: var(--suave); font-size: 13px; }
#filtros li.vazio { opacity: .45; }
#filtros .cont { font-variant-numeric: tabular-nums; color: var(--suave); font-weight: 400; }
.opcoes { padding: 8px 14px; border-bottom: 1px solid var(--borda); font-size: 13px; }
.rolagem { overflow-y: auto; flex: 1; min-height: 0; }
#lista { list-style: none; margin: 0; padding: 4px 6px; font-size: 12px; }
#lista li { padding: 3px 8px; border-radius: 4px; cursor: pointer; display: flex; gap: 6px;
  font-variant-numeric: tabular-nums; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
#lista li:hover { background: var(--fundo); }
#lista li.atual { background: var(--acento-claro); }
#lista .bola { width: 8px; height: 8px; border-radius: 50%; border: 1px solid var(--suave); flex: none;
  margin-top: 5px; }
#lista li.feita .bola { background: var(--ok); border-color: var(--ok); }
aside footer { padding: 10px 14px; border-top: 1px solid var(--borda); display: flex; flex-wrap: wrap; gap: 6px; }
#aviso { color: var(--perigo); font-size: 12px; width: 100%; }
main { display: flex; flex-direction: column; min-width: 0; min-height: 0; }
.topo { display: flex; align-items: center; gap: 10px; padding: 10px 16px; border-bottom: 1px solid var(--borda);
  background: var(--painel); flex-wrap: wrap; }
.topo .pos { font-weight: 600; font-variant-numeric: tabular-nums; }
.topo .nome { color: var(--suave); font-size: 12px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
  min-width: 0; flex: 1; }
.chip { display: inline-block; padding: 1px 8px; border-radius: 10px; font-size: 12px; background: var(--fundo);
  border: 1px solid var(--borda); margin: 0 4px 2px 0; }
.chip.g2 { background: var(--acento-claro); border-color: var(--acento); color: var(--acento); }
.corpo { display: grid; grid-template-columns: minmax(0, 1fr) 430px; gap: 16px; padding: 14px 16px;
  min-height: 0; flex: 1; overflow: hidden; }
.foto { min-width: 0; min-height: 0; display: flex; flex-direction: column; align-items: center; gap: 8px; }
.moldura { position: relative; display: inline-block; line-height: 0; background: #000; border-radius: 4px;
  max-width: 100%; }
.moldura img { display: block; max-width: 100%; max-height: calc(100vh - 150px); }
.moldura svg { position: absolute; inset: 0; width: 100%; height: 100%; pointer-events: none; }
.caixa { fill: none; stroke: var(--caixa); stroke-width: 2.5; vector-effect: non-scaling-stroke; }
.acoes-foto { display: flex; gap: 8px; align-items: center; color: var(--suave); font-size: 12px; }
.lado { overflow-y: auto; min-height: 0; padding-right: 4px; }
section.bloco { background: var(--painel); border: 1px solid var(--borda); border-radius: 8px; padding: 10px 12px;
  margin-bottom: 12px; }
section.bloco h2 { font-size: 13px; margin: 0 0 8px; color: var(--suave); text-transform: uppercase;
  letter-spacing: .04em; }
table { width: 100%; border-collapse: collapse; }
th, td { text-align: left; padding: 4px 6px; border-bottom: 1px solid var(--borda); vertical-align: top; }
th { font-weight: 600; font-size: 12px; color: var(--suave); }
tr:last-child td { border-bottom: 0; }
tr.diverge td { background: var(--diverge); }
tr.diverge td:first-child { box-shadow: inset 3px 0 0 var(--diverge-borda); font-weight: 600; }
.leit { font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 17px; letter-spacing: .08em; }
.leit mark { background: var(--marca); color: var(--marca-texto); border-radius: 2px; padding: 0 1px; }
.explica { font-size: 12px; color: var(--suave); margin-top: 6px; }
.decl { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; }
.decl .valor { display: none; }
.decl.aberta .valor { display: block; }
.form-linha { display: grid; grid-template-columns: 90px 1fr; gap: 8px; align-items: center; margin-bottom: 8px; }
.form-linha label.t { color: var(--suave); font-size: 13px; }
.radios { display: flex; flex-wrap: wrap; gap: 4px 12px; }
.radios label { display: inline-flex; gap: 4px; align-items: center; font-size: 13px; }
select, input[type=text], textarea { border: 1px solid var(--borda); border-radius: 6px; padding: 5px 8px;
  background: var(--painel); width: 100%; }
input.leit { font-size: 16px; }
textarea { min-height: 64px; resize: vertical; }
.copiar { display: flex; gap: 6px; flex-wrap: wrap; margin-bottom: 10px; }
.salvo { font-size: 12px; color: var(--ok); min-height: 1em; }
.nav { display: flex; justify-content: space-between; gap: 8px; }
kbd { border: 1px solid var(--borda); border-bottom-width: 2px; border-radius: 4px; padding: 0 4px; font-size: 11px; }
#zoom { position: fixed; inset: 0; background: rgba(10, 14, 22, .88); display: none; align-items: center;
  justify-content: center; z-index: 10; flex-direction: column; gap: 10px; }
#zoom.aberto { display: flex; }
#zoom svg { width: 92vw; height: 84vh; }
#zoom .barra { color: #fff; font-size: 13px; display: flex; gap: 12px; align-items: center; }
#zoom .barra button { background: #fff; color: var(--texto); }
.vazia { padding: 40px; color: var(--suave); }
@media (max-width: 1250px) { .corpo { grid-template-columns: minmax(0, 1fr) 380px; } body { grid-template-columns: 220px 1fr; } }
</style>
</head>
<body>
<aside>
  <header><h1 id="titulo"></h1><div class="sub">Local: fotos e leituras reais, não publicar.</div></header>
  <div class="rolagem">
    <ul id="filtros"></ul>
    <div class="opcoes"><label><input type="checkbox" id="pendentes"> só sem decisão</label></div>
    <ul id="lista"></ul>
  </div>
  <footer>
    <button class="primario" id="exportar">Exportar CSV</button>
    <button id="importar">Importar CSV</button>
    <input type="file" id="arquivo" accept=".csv,text/csv" hidden>
    <div id="aviso"></div>
  </footer>
</aside>
<main id="principal"></main>
<div id="zoom" role="dialog" aria-modal="true">
  <svg id="zoom-svg" preserveAspectRatio="xMidYMid meet"></svg>
  <div class="barra"><span id="zoom-txt"></span><button id="zoom-fechar">Fechar (Esc)</button></div>
</div>
<script type="application/json" id="dados">__DADOS__</script>
<script>
"use strict";
const D = JSON.parse(document.getElementById("dados").textContent);
const FOTOS = D.fotos;
const CHAVE = "rotulador_v2_revisao_" + D.titulo;
const CAMPOS_DEC = ["cena", "legivel", "leitura", "motivo", "regra"];
const SVGNS = "http://www.w3.org/2000/svg";
let decisoes = {};
let filtro = "g1", soPendentes = false, nomeAtual = null;
const declAberta = new Set();
const tamanho = {};

function el(tag, attrs, ...filhos) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k === "class") e.className = v;
    else if (k === "text") e.textContent = v;
    else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else e.setAttribute(k, v);
  }
  for (const f of filhos) if (f != null) e.append(f);
  return e;
}
function sv(tag, attrs) {
  const e = document.createElementNS(SVGNS, tag);
  for (const [k, v] of Object.entries(attrs || {})) e.setAttribute(k, v);
  return e;
}

// --- estado (localStorage pode falhar: aba privada, file:// em alguns navegadores)
function carregar() {
  try { decisoes = JSON.parse(localStorage.getItem(CHAVE) || "{}") || {}; }
  catch (e) { decisoes = {}; aviso("Sem localStorage: exporte o CSV antes de fechar a página."); }
}
function salvar() {
  try { localStorage.setItem(CHAVE, JSON.stringify(decisoes)); return true; }
  catch (e) { aviso("Não consegui salvar no navegador: exporte o CSV antes de fechar."); return false; }
}
function aviso(t) { document.getElementById("aviso").textContent = t; }
function dec(nome) { return decisoes[nome] || {}; }
function feita(nome) { const d = dec(nome); return !!(d.cena && (d.cena === "sem_display" || d.legivel)); }

// --- filtros e lista
function visiveis() {
  return FOTOS.filter(f => f.filtros.includes(filtro) && (!soPendentes || !feita(f.nome) || f.nome === nomeAtual));
}
function desenharFiltros() {
  const ul = document.getElementById("filtros");
  ul.replaceChildren();
  for (const f of D.filtros) {
    const feitas = FOTOS.filter(x => x.filtros.includes(f.id) && feita(x.nome)).length;
    const li = el("li", {class: "n" + f.nivel + (f.id === filtro ? " ativo" : "") + (f.n ? "" : " vazio"),
      title: feitas + " de " + f.n + " com decisão",
      onclick: () => { if (f.n) { filtro = f.id; nomeAtual = null; desenhar(); } }},
      el("span", {text: f.rotulo}), el("span", {class: "cont", text: (f.n ? feitas + "/" : "") + f.n}));
    ul.append(li);
  }
}
function desenharLista(vis) {
  const ul = document.getElementById("lista");
  ul.replaceChildren();
  vis.forEach((f, i) => {
    const li = el("li", {class: (f.nome === nomeAtual ? "atual " : "") + (feita(f.nome) ? "feita" : ""),
      title: f.nome, onclick: () => { nomeAtual = f.nome; desenhar(); }},
      el("span", {class: "bola"}), el("span", {text: (i + 1) + ". " + f.lote + " · " + f.nome.split("_")[4]}));
    ul.append(li);
    if (f.nome === nomeAtual) setTimeout(() => li.scrollIntoView({block: "nearest"}), 0);
  });
}

// --- pedacos da ficha
function leituraMarcada(texto, marcas) {
  const s = el("span", {class: "leit"});
  if (!texto) { s.textContent = "—"; return s; }
  [...texto].forEach((c, i) => s.append(marcas && marcas[i] ? el("mark", {text: c}) : document.createTextNode(c)));
  return s;
}
function simNao(v, cena) {
  if (cena === "sem_display") return "Não (sem display)";
  return v === "1" ? "Sim" : v === "0" ? "Não" : "—";
}
function tabelaRespostas(f) {
  const rs = f.respostas;
  const dif = new Set(f.campos);
  const motivoDiverge = f.campos.some(c => c === "motivo" || c.startsWith("motivo_"));
  const linhas = [
    ["Cena", dif.has("cena"), r => r.cena || "—"],
    ["Legível", dif.has("legivel"), r => simNao(r.legivel, r.cena)],
    ["Leitura", dif.has("leitura"), (r, i) => leituraMarcada(r.leitura,
      f.marcas ? f.marcas[i] : (f.marcas_decl ? f.marcas_decl.leitura : null))],
    ["Motivos", motivoDiverge, r => r.motivos.length ? r.motivos.map(m => m.replace("_", " ")).join(", ") : "—"],
    ["Quadro", dif.has("quadro"), r => (r.quadro || "—").replace("_", " ")],
  ];
  const tb = el("tbody");
  for (const [rot, d, fn] of linhas) {
    tb.append(el("tr", {class: d ? "diverge" : ""}, el("td", {text: rot}),
      ...rs.map((r, i) => { const v = fn(r, i); return el("td", {}, typeof v === "string" ? document.createTextNode(v) : v); })));
  }
  return el("table", {}, el("thead", {}, el("tr", {}, el("th", {text: ""}), ...rs.map(r => el("th", {text: r.rotulador})))), tb);
}
function blocoDeclarada(f) {
  const g2 = f.filtros.includes("g2");
  const aberta = g2 || declAberta.has(f.nome);
  const marcas = f.marcas_decl ? f.marcas_decl.declarada : null;
  const valor = el("div", {class: "valor"},
    el("div", {}, leituraMarcada(f.declarada, marcas)),
    f.nota ? el("div", {class: "explica", text: "Nota de leitura: " + f.nota}) : null);
  const box = el("div", {class: "decl" + (aberta ? " aberta" : "")});
  if (!g2) box.append(el("button", {text: aberta ? "ocultar declarada" : "mostrar declarada", onclick: () => {
    if (declAberta.has(f.nome)) declAberta.delete(f.nome); else declAberta.add(f.nome);
    desenhar();
  }}));
  box.append(valor);
  if (!f.declarada) valor.replaceChildren(el("span", {class: "explica", text: "sem leitura declarada no CSV do lote"}));
  return el("section", {class: "bloco"}, el("h2", {text: "Leitura declarada" + (g2 ? " (comparada sem zeros à esquerda)" : "")}), box);
}
// Motivo para "partir de": o primeiro da resposta que existe na v2.2 (enquadramento -> distancia).
function motivoInicial(r) { return r.motivos.map(x => D.de_v20[x] || x).find(x => D.motivos.includes(x)) || ""; }
function formulario(f) {
  const d = Object.assign({}, dec(f.nome));
  const salvo = el("div", {class: "salvo"});
  function mudar(campo, valor) {
    d[campo] = valor;
    decisoes[f.nome] = Object.assign({}, d);
    if (CAMPOS_DEC.every(c => !decisoes[f.nome][c])) delete decisoes[f.nome];
    salvo.textContent = salvar() ? "salvo neste navegador" : "";
    desenharFiltros(); desenharLista(visiveis());
  }
  const cena = el("select", {id: "f-cena", onchange: e => mudar("cena", e.target.value)},
    el("option", {value: "", text: "—"}), ...D.cenas.map(c => el("option", {value: c, text: c.replace("_", " ")})));
  cena.value = d.cena || "";
  function radios(nome, opcoes, campo) {
    const box = el("div", {class: "radios"});
    for (const [v, t] of opcoes) {
      const inp = el("input", {type: "radio", name: nome, value: v, onchange: () => mudar(campo, v)});
      if ((d[campo] || "") === v) inp.checked = true;
      box.append(el("label", {}, inp, document.createTextNode(t)));
    }
    return box;
  }
  const leitura = el("input", {type: "text", class: "leit", inputmode: "numeric", autocomplete: "off",
    oninput: e => mudar("leitura", e.target.value.trim())});
  leitura.value = d.leitura || "";
  const regra = el("textarea", {placeholder: "ex.: display com reflexo parcial e dígitos inferidos pelo contexto conta como...",
    oninput: e => mudar("regra", e.target.value)});
  regra.value = d.regra || "";
  const copiar = el("div", {class: "copiar"}, el("span", {class: "explica", text: "partir de:"}),
    ...f.respostas.map(r => el("button", {text: r.rotulador, onclick: () => {
      const m = motivoInicial(r);
      decisoes[f.nome] = Object.assign({}, dec(f.nome), {cena: r.cena, legivel: r.cena === "sem_display" ? "0" : r.legivel,
        leitura: r.legivel === "1" ? r.leitura : "", motivo: r.legivel === "0" && r.cena !== "sem_display" ? m : ""});
      salvar(); desenhar();
    }})),
    el("button", {text: "limpar", onclick: () => { delete decisoes[f.nome]; salvar(); desenhar(); }}));
  return el("section", {class: "bloco"}, el("h2", {text: "Rótulo acordado"}), copiar,
    el("div", {class: "form-linha"}, el("label", {class: "t", for: "f-cena", text: "Cena"}), cena),
    el("div", {class: "form-linha"}, el("label", {class: "t", text: "Legível"}),
      radios("leg", [["1", "Sim"], ["0", "Não"], ["", "—"]], "legivel")),
    el("div", {class: "form-linha"}, el("label", {class: "t", text: "Leitura"}), leitura),
    el("div", {class: "form-linha"}, el("label", {class: "t", text: "Motivo"}),
      radios("mot", [["", "nenhum"]].concat(D.motivos.map(m => [m, m.replace("_", " ")])), "motivo")),
    el("div", {class: "form-linha"}, el("label", {class: "t", text: "Regra decidida"}), regra), salvo);
}
function desenharFoto(f, img, svg) {
  const W = img.naturalWidth, H = img.naturalHeight;
  tamanho[f.nome] = [W, H];
  svg.setAttribute("viewBox", "0 0 " + W + " " + H);
  svg.setAttribute("preserveAspectRatio", "none");
  if (f.caixa) {
    const [x0, y0, x1, y1] = f.caixa;
    svg.append(sv("rect", {class: "caixa", x: x0, y: y0, width: x1 - x0, height: y1 - y0}));
  }
}
function abrirZoom(f) {
  const t = tamanho[f.nome];
  if (!t) return;
  const [W, H] = t;
  let vb = [0, 0, W, H];
  if (f.caixa) {
    const [x0, y0, x1, y1] = f.caixa;
    const m = Math.max(x1 - x0, y1 - y0) * 0.6;
    const a = Math.max(0, x0 - m), b = Math.max(0, y0 - m);
    vb = [a, b, Math.min(W, x1 + m) - a, Math.min(H, y1 + m) - b];
  }
  const svg = document.getElementById("zoom-svg");
  svg.replaceChildren(sv("image", {href: f.img, x: 0, y: 0, width: W, height: H}));
  if (f.caixa) {
    const [x0, y0, x1, y1] = f.caixa;
    svg.append(sv("rect", {class: "caixa", x: x0, y: y0, width: x1 - x0, height: y1 - y0}));
  }
  svg.setAttribute("viewBox", vb.join(" "));
  document.getElementById("zoom-txt").textContent = f.caixa ? "Recorte em volta da caixa do detector" : "Foto inteira (sem caixa do detector)";
  document.getElementById("zoom").classList.add("aberto");
}
function fecharZoom() { document.getElementById("zoom").classList.remove("aberto"); }

// --- pagina
function desenhar() {
  document.getElementById("titulo").textContent = D.titulo;
  const vis = visiveis();
  if (!vis.some(f => f.nome === nomeAtual)) nomeAtual = vis.length ? vis[0].nome : null;
  desenharFiltros();
  desenharLista(vis);
  const main = document.getElementById("principal");
  main.replaceChildren();
  if (!nomeAtual) { main.append(el("div", {class: "vazia", text: "Nenhuma foto neste filtro."})); return; }
  const i = vis.findIndex(f => f.nome === nomeAtual);
  const f = vis[i];
  const ant = el("button", {text: "← anterior", onclick: () => mover(-1)});
  const prox = el("button", {text: "próxima →", onclick: () => mover(1)});
  ant.disabled = i === 0; prox.disabled = i === vis.length - 1;
  main.append(el("div", {class: "topo"},
    el("span", {class: "pos", text: (i + 1) + " / " + vis.length}),
    el("span", {}, ...f.tipos.map(t => el("span", {class: "chip" + (t.startsWith("2.") ? " g2" : ""), text: t}))),
    el("span", {class: "nome", text: "lote " + f.lote + " · " + f.nome}), ant, prox));

  const img = el("img", {alt: f.nome});
  const svg = sv("svg", {});
  const zoom = el("button", {text: f.caixa ? "zoom no recorte (Z)" : "ampliar (Z)", onclick: () => abrirZoom(f)});
  zoom.disabled = true;
  img.addEventListener("load", () => { desenharFoto(f, img, svg); zoom.disabled = false; });
  img.addEventListener("error", () => { main.querySelector(".foto").prepend(el("div", {class: "vazia", text: "Foto não encontrada: " + decodeURIComponent(f.img)})); });
  img.src = f.img;
  const foto = el("div", {class: "foto"}, el("div", {class: "moldura"}, img, svg),
    el("div", {class: "acoes-foto"}, zoom, el("span", {text: f.caixa ? "verde = caixa do detector" : "detector não achou caixa"}),
      el("a", {href: f.img, target: "_blank", text: "abrir original"})));

  const respostas = el("section", {class: "bloco"}, el("h2", {text: "Respostas"}), tabelaRespostas(f));
  if (f.leitura_rotulo) respostas.append(el("div", {class: "explica", text: "Leitura: " + f.leitura_rotulo}));
  if (f.marcas_decl) respostas.append(el("div", {class: "explica", text: "Os dois leram igual; dígitos marcados diferem da declarada."}));
  const nav = el("div", {class: "explica"}, el("kbd", {text: "←"}), " ", el("kbd", {text: "→"}), " navegam · ",
    el("kbd", {text: "Z"}), " zoom · ", el("kbd", {text: "Esc"}), " fecha");
  main.append(el("div", {class: "corpo"}, foto, el("div", {class: "lado"}, respostas, blocoDeclarada(f), formulario(f), nav)));
}
function mover(d) {
  const vis = visiveis();
  const i = vis.findIndex(f => f.nome === nomeAtual);
  const j = i + d;
  if (j >= 0 && j < vis.length) { nomeAtual = vis[j].nome; desenhar(); }
}

// --- CSV
// Campo que a planilha leria como formula (=, +, -, @, tab, CR no inicio) sai com um apostrofo.
function semFormula(v) { return /^[=+\-@\t\r]/.test(v) ? "'" + v : v; }
function comFormula(v) { return /^'[=+\-@\t\r]/.test(v) ? v.slice(1) : v; }
function campoCsv(v) {
  v = semFormula(v == null ? "" : String(v));
  return /[",\n\r]/.test(v) ? '"' + v.replace(/"/g, '""') + '"' : v;
}
function exportar() {
  const cab = ["nome_arquivo", "grupos", "tipos", "cena", "legivel", "leitura", "motivo_principal", "regra"];
  const linhas = [cab.join(",")];
  for (const f of FOTOS) {
    const d = dec(f.nome);
    const grupos = f.filtros.filter(x => x === "g1" || x === "g2").map(x => x === "g1" ? "desacordo" : "declarada").join(" ");
    linhas.push([f.nome, grupos, f.filtros.filter(x => x !== "g1" && x !== "g2").join(" "), d.cena, d.legivel,
      d.leitura, d.motivo, d.regra].map(campoCsv).join(","));
  }
  const blob = new Blob(["\ufeff" + linhas.join("\r\n") + "\r\n"], {type: "text/csv;charset=utf-8"});
  const a = el("a", {href: URL.createObjectURL(blob), download: "revisao_" + D.conjunto + "_decisoes.csv"});
  document.body.append(a); a.click(); a.remove();
}
function lerCsv(texto) {
  const linhas = []; let linha = [], campo = "", aspas = false;
  texto = texto.replace(/^\ufeff/, "");
  for (let i = 0; i < texto.length; i++) {
    const c = texto[i];
    if (aspas) {
      if (c === '"' && texto[i + 1] === '"') { campo += '"'; i++; }
      else if (c === '"') aspas = false;
      else campo += c;
    } else if (c === '"') aspas = true;
    else if (c === ",") { linha.push(campo); campo = ""; }
    else if (c === "\n" || c === "\r") {
      if (c === "\r" && texto[i + 1] === "\n") i++;
      linha.push(campo); linhas.push(linha); linha = []; campo = "";
    } else campo += c;
  }
  if (campo || linha.length) { linha.push(campo); linhas.push(linha); }
  return linhas;
}
function importar(texto) {
  const [cab, ...resto] = lerCsv(texto);
  const ix = n => cab.indexOf(n);
  if (ix("nome_arquivo") < 0) { aviso("CSV sem a coluna nome_arquivo."); return; }
  const nomes = new Set(FOTOS.map(f => f.nome));
  let n = 0;
  for (const l of resto) {
    const nome = l[ix("nome_arquivo")];
    if (!nomes.has(nome)) continue;
    const v = (col) => comFormula(l[ix(col)] || "");
    const d = {cena: v("cena"), legivel: v("legivel"), leitura: v("leitura"), motivo: v("motivo_principal"),
      regra: v("regra")};
    if (CAMPOS_DEC.some(c => d[c])) { decisoes[nome] = d; n++; }
  }
  salvar(); aviso(n + " decisões importadas."); desenhar();
}

document.getElementById("exportar").addEventListener("click", exportar);
document.getElementById("importar").addEventListener("click", () => document.getElementById("arquivo").click());
document.getElementById("arquivo").addEventListener("change", e => {
  const arq = e.target.files[0]; if (!arq) return;
  const r = new FileReader(); r.onload = () => importar(r.result); r.readAsText(arq, "utf-8"); e.target.value = "";
});
document.getElementById("pendentes").addEventListener("change", e => { soPendentes = e.target.checked; desenhar(); });
document.getElementById("zoom-fechar").addEventListener("click", fecharZoom);
document.getElementById("zoom").addEventListener("click", e => { if (e.target.id === "zoom") fecharZoom(); });
document.addEventListener("keydown", e => {
  if (e.key === "Escape") { fecharZoom(); return; }
  const t = e.target.tagName;
  if (t === "INPUT" || t === "TEXTAREA" || t === "SELECT" || e.metaKey || e.ctrlKey || e.altKey) return;
  if (e.key === "ArrowRight") { fecharZoom(); mover(1); e.preventDefault(); }
  else if (e.key === "ArrowLeft") { fecharZoom(); mover(-1); e.preventDefault(); }
  else if (e.key === "z" || e.key === "Z") {
    const f = FOTOS.find(x => x.nome === nomeAtual);
    if (f) { if (document.getElementById("zoom").classList.contains("aberto")) fecharZoom(); else abrirZoom(f); }
  }
});
carregar();
const inicio = new URLSearchParams(location.hash.slice(1));
if (inicio.get("filtro") && D.filtros.some(f => f.id === inicio.get("filtro"))) filtro = inicio.get("filtro");
desenhar();
</script>
</body>
</html>
"""


if __name__ == "__main__":
    main()
