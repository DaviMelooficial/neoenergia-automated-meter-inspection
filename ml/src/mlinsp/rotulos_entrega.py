"""Rotulos do esquema v2.2 para a entrega final de DL: CSVs com id anonimo e o kappa do piloto.

    uv run python -m mlinsp.rotulos_entrega gerar --rotulador-v2 "../Base cliente/_rotulador_v2" \
        --destino ../entrega-deep-learning/rotulos
    uv run python -m mlinsp.rotulos_entrega kappa --destino ../entrega-deep-learning/rotulos

`gerar` le os rotulos humanos de `Base cliente/_rotulador_v2/` (fora do git) e grava em `destino`:
- versionados, com `foto_<sha256[:12]>` no lugar do nome da foto e SEM a leitura digitada:
  `piloto_por_rotulador.csv` (as duas rotulagens cegas do piloto, uma linha por foto x pessoa),
  `piloto_adjudicado.csv` (rotulo final do piloto: consenso ou decisao da reuniao de calibracao) e
  `principal.csv` (1.000 fotos, um rotulador);
- fora do git (`*_real.csv`, no .gitignore): `piloto_adjudicado_real.csv` e `principal_real.csv`,
  as mesmas linhas na mesma ordem com o nome real da foto, no formato que o treino le
  (`qualidade_v2.ler_rotulos_v2`). A ordem das linhas decide os lotes do treino.

`kappa` le so o `piloto_por_rotulador.csv` versionado (quem nao tem a base do cliente refaz a conta)
e grava `kappa.md`: kappa de Cohen por campo com IC 95% por bootstrap (o mesmo calculo do
`rotulador_v2/consolidar.py`: 2.000 reamostras, semente 2026) e as matrizes de confusao.

Nenhum rotulo e criado ou mudado aqui: so colunas sao tiradas e o nome da foto vira o id.
"""

from __future__ import annotations

import argparse
import csv
import importlib.util
import re
from pathlib import Path

from mlinsp.dados import id_foto, lote_curto

RAIZ = Path(__file__).resolve().parents[3]
REAMOSTRAS = 2000

PILOTO_ROTULADOR = "piloto_por_rotulador.csv"
PILOTO_ADJ = "piloto_adjudicado.csv"
PRINCIPAL = "principal.csv"
REAIS = {PILOTO_ADJ: "piloto_adjudicado_real.csv", PRINCIPAL: "principal_real.csv"}

# origem no Base cliente/_rotulador_v2/
ORIG_ROTULADORES = "piloto/rotulos_v2"
ORIG_PILOTO = "piloto/saida_adjudicada/piloto_consolidado.csv"
ORIG_PRINCIPAL = "principal/saida/principal_consolidado.csv"
ORIG_PRINCIPAL_BRUTO = "principal/rotulos_v2"
ORIG_AMOSTRA = "amostra.csv"

MOTIVOS_V20 = ["motivo_reflexo", "motivo_foco", "motivo_obstrucao", "motivo_enquadramento",
               "motivo_display_apagado", "motivo_outro"]
COLS_ROTULADOR = (["id_foto", "lote", "rotulador", "esquema", "cena", "legivel"] + MOTIVOS_V20
                  + ["quadro", "caixa_detector", "pulada", "segundos_na_foto"])
COLS_FINAL = ["id_foto", "lote", "conjunto", "rotulador", "esquema", "origem", "cena", "legivel",
              "motivo", "origem_motivo", "quadro", "estrato", "peso"]
# o que nunca pode sair da base: a leitura digitada (leitura real do medidor) e o nome da foto
PROIBIDAS = ("leitura", "nome_arquivo", "arquivo")
# valor que denuncia a foto do cliente: prefixo do nome, extensao de imagem ou o id de 20 digitos
VALOR_PROIBIDO = re.compile(r"^PSP_|\.jpe?g$|(?<!\d)\d{20}(?!\d)", re.IGNORECASE)


def carregar_consolidar_v2(repo: Path = RAIZ):
    """Importa rotulador_v2/consolidar.py (kappa_ic, comparaveis, matriz) sem duplicar o codigo."""
    caminho = Path(repo) / "rotulador_v2" / "consolidar.py"
    spec = importlib.util.spec_from_file_location("consolidar_v2", caminho)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _ler(caminho: Path) -> tuple[list[str], list[dict]]:
    with open(caminho, encoding="utf-8", newline="") as f:
        leitor = csv.DictReader(f)
        return list(leitor.fieldnames or []), list(leitor)


def _gravar(caminho: Path, colunas: list[str], linhas: list[dict]) -> None:
    with open(caminho, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=colunas, extrasaction="ignore", lineterminator="\n")
        w.writeheader()
        w.writerows(linhas)


def _tem_caixa(amostra: list[dict]) -> dict[str, str]:
    """nome da foto -> '1' se o detector achou caixa (x0 preenchido), senao '0'."""
    return {a["arquivo"]: "1" if (a.get("x0") or "").strip() else "0" for a in amostra}


def linhas_rotulador(orig: Path, caixa: dict[str, str]) -> list[dict]:
    """As rotulagens cegas do piloto, uma linha por foto x rotulador, sem leitura."""
    saida = []
    for arq in sorted((orig / ORIG_ROTULADORES).glob("*/piloto.csv")):
        cab, linhas = _ler(arq)
        esquema = "v2.0" if "motivo_reflexo" in cab else None
        # ordem do nome real: a mesma em que o consolidar.py percorre as fotos no bootstrap, para
        # o IC sair igual ao do relatorio do piloto
        for r in sorted(linhas, key=lambda r: r["nome_arquivo"]):
            saida.append({**{c: r.get(c, "") for c in COLS_ROTULADOR},
                          "id_foto": id_foto(r["nome_arquivo"]), "lote": lote_curto(r["lote"]),
                          "esquema": esquema or r.get("esquema", ""),
                          "caixa_detector": caixa[r["nome_arquivo"]]})
    return saida


def linhas_finais(consolidado: Path, rotulador: str | None) -> list[dict]:
    """Rotulo final por foto (na ordem do consolidado), com o nome real em `nome_arquivo`."""
    _, linhas = _ler(consolidado)
    saida = []
    for r in linhas:
        saida.append({**{c: r.get(c, "") for c in COLS_FINAL},
                      "nome_arquivo": r["nome_arquivo"], "id_foto": id_foto(r["nome_arquivo"]),
                      "lote": lote_curto(r["lote"]),
                      "rotulador": rotulador or "adjudicado (2 rotuladores)"})
    return saida


def _rotulador_unico(pasta: Path) -> str:
    nomes = {r["rotulador"] for arq in pasta.glob("*/principal.csv") for r in _ler(arq)[1]}
    if not nomes:
        raise SystemExit(f"nenhuma rotulagem em {pasta}/*/principal.csv")
    if len(nomes) != 1:
        raise SystemExit(f"principal com {len(nomes)} rotuladores; esperado 1")
    return nomes.pop()


def gerar(orig: Path, destino: Path) -> dict[str, int]:
    """Grava os CSVs versionados e as copias reais. Devolve as contagens por arquivo."""
    destino.mkdir(parents=True, exist_ok=True)
    caixa = _tem_caixa(_ler(orig / ORIG_AMOSTRA)[1])
    rot = linhas_rotulador(orig, caixa)
    piloto = linhas_finais(orig / ORIG_PILOTO, None)
    principal = linhas_finais(orig / ORIG_PRINCIPAL, _rotulador_unico(orig / ORIG_PRINCIPAL_BRUTO))
    for nome, linhas in ((PILOTO_ROTULADOR, rot), (PILOTO_ADJ, piloto), (PRINCIPAL, principal)):
        if not linhas:
            raise SystemExit(f"{nome}: 0 linhas lidas de {orig}; nada foi gravado")
    ids = [r["id_foto"] for r in piloto + principal]
    if len(set(ids)) != len(ids):
        raise SystemExit("id_foto repetido entre piloto e principal (colisao ou foto em dois "
                         "conjuntos)")
    # confere o anonimato ANTES de gravar qualquer arquivo versionado
    conferir_linhas(PILOTO_ROTULADOR, COLS_ROTULADOR, rot)
    for nome, linhas in ((PILOTO_ADJ, piloto), (PRINCIPAL, principal)):
        conferir_linhas(nome, COLS_FINAL, linhas)
    _gravar(destino / PILOTO_ROTULADOR, COLS_ROTULADOR, rot)
    for nome, linhas in ((PILOTO_ADJ, piloto), (PRINCIPAL, principal)):
        _gravar(destino / nome, COLS_FINAL, linhas)
        # formato do consolidado que o treino le: nome_arquivo + as colunas do rotulo
        _gravar(destino / REAIS[nome], ["nome_arquivo"] + COLS_FINAL[1:], linhas)
    return {PILOTO_ROTULADOR: len(rot), PILOTO_ADJ: len(piloto), PRINCIPAL: len(principal)}


def conferir_linhas(nome: str, colunas: list[str], linhas: list[dict]) -> None:
    """Para (SystemExit) se as colunas gravadas incluem leitura ou nome da foto, ou se alguma
    celula parece nome de foto do cliente (PSP_..., .jpg/.jpeg em qualquer caixa, id de 20
    digitos)."""
    ruins = sorted(c for c in colunas if c in PROIBIDAS or c.startswith("leitura"))
    if ruins:
        raise SystemExit(f"{nome}: coluna proibida {ruins}")
    for r in linhas:
        if any(VALOR_PROIBIDO.search(str(r.get(c, "") or "")) for c in colunas):
            raise SystemExit(f"{nome}: nome de foto do cliente numa celula")


def conferir_anonimo(destino: Path) -> None:
    """Confere os CSVs versionados ja gravados (ver `conferir_linhas`)."""
    for nome in (PILOTO_ROTULADOR, PILOTO_ADJ, PRINCIPAL):
        cab, linhas = _ler(destino / nome)
        conferir_linhas(nome, cab, linhas)


def caminhos_reais(destino: Path) -> list[Path]:
    """As copias com nome real, na ordem em que o treino do v2 as empilha (piloto, principal).
    Sem elas, para: o versionado tem id anonimo e nao casa com as fotos de Base cliente/."""
    reais = [destino / REAIS[PILOTO_ADJ], destino / REAIS[PRINCIPAL]]
    faltam = [str(p) for p in reais if not p.is_file()]
    if faltam:
        raise SystemExit(f"copia real ausente: {', '.join(faltam)}. O versionado tem id anonimo "
                         "(foto_<hash>) e nao casa com as fotos de Base cliente/. Gere com "
                         "`make entrega-rotulos` (exige a base do cliente).")
    return reais


# ---------------------------------------------------------------- kappa


def _por_foto(linhas: list[dict]) -> tuple[dict, list[str]]:
    """{id_foto: {rotulador: linha}} na ordem do arquivo (a ordem das fotos muda o bootstrap)."""
    por_foto: dict[str, dict] = {}
    for r in linhas:
        if r["pulada"] == "1":
            continue
        por_foto.setdefault(r["id_foto"], {})[r["rotulador"]] = r
    return por_foto, sorted({r["rotulador"] for r in linhas})


def kappas(linhas: list[dict], reamostras: int = REAMOSTRAS, cons=None) -> list[dict]:
    """Kappa por campo para cada par de rotuladores, com as regras de comparacao do
    consolidar.py (`comparaveis`): legivel so com display para os dois, motivo so ilegivel."""
    cons = cons or carregar_consolidar_v2()
    por_foto, rotuladores = _por_foto(linhas)
    if len(rotuladores) != 2:
        # o piloto do v2 tem exatamente dois rotuladores; o texto (kappa.md) descreve um par
        raise SystemExit(f"piloto com {len(rotuladores)} rotulador(es) ({', '.join(rotuladores)}); "
                         "o kappa de Cohen aqui compara exatamente 2")
    saida = []
    for i, a in enumerate(rotuladores):
        for b in rotuladores[i + 1:]:
            comuns = [f for f, v in por_foto.items() if a in v and b in v]
            esquemas = {por_foto[f][x]["esquema"] for f in comuns for x in (a, b)}
            campos = ["cena", "legivel"] + (MOTIVOS_V20 if esquemas == {"v2.0"} else []) + ["quadro"]
            recortes = [(c, None) for c in campos] + [(c, cx) for c in ("cena", "legivel")
                                                      for cx in ("1", "0")]
            for campo, cx in recortes:
                fotos = [f for f in comuns if cons.comparaveis(campo, por_foto[f][a], por_foto[f][b])
                         and (cx is None or por_foto[f][a]["caixa_detector"] == cx)]
                va = [por_foto[f][a][campo] for f in fotos]
                vb = [por_foto[f][b][campo] for f in fotos]
                k, lo, hi, nv = cons.kappa_ic(va, vb, reamostras)
                saida.append({"par": (a, b), "campo": campo, "caixa": cx, "n": len(fotos),
                              "kappa": k, "ic": (lo, hi), "validas": nv,
                              "concordancia": (sum(x == y for x, y in zip(va, vb)) / len(va)
                                               if va else None),
                              "va": va, "vb": vb})
    return saida


def _f(v, casas=2):
    return "n/d" if v is None else f"{v:.{casas}f}".replace(".", ",")


def texto_kappa(linhas: list[dict], ks: list[dict], cons) -> str:
    por_foto, rotuladores = _por_foto(linhas)
    a, b = rotuladores[:2]
    nome_campo = {"cena": "cena", "legivel": "legível", "quadro": "quadro do detector"}
    md = [
        "# Concordância entre rotuladores: piloto do esquema v2",
        "",
        (f"Gerado por `ml/src/mlinsp/rotulos_entrega.py` (`make entrega-kappa`) a partir de "
        f"[`{PILOTO_ROTULADOR}`]({PILOTO_ROTULADOR}), que está no git: a conta roda sem a base do "
        "cliente. Mesmo cálculo do `rotulador_v2/consolidar.py`: kappa de Cohen, IC 95% por "
        f"bootstrap percentil de fotos ({REAMOSTRAS} reamostras, semente 2026)."),
        "",
        (f"- **Rotuladores:** {a} e {b}, às cegas: as mesmas {len(por_foto)} fotos, na mesma ordem, "
        "sem conversar até os dois terminarem (`rotulador_v2/LEIAME.md`, \"Regras\")."),
        ("- **Esquema na hora da rotulagem cega:** v2.0, com vários motivos por foto (uma coluna "
        "`motivo_*` por motivo). O motivo principal único e a opção distância/enquadramento vieram "
        "depois, na reunião de calibração (esquema v2.2; ver [`esquema.md`](esquema.md))."),
        ("- **O que é comparado:** cena em todas as fotos; legível só quando os dois marcaram uma cena "
        "com display (em sem_display o \"não\" é regra do app); cada motivo só quando os dois "
        "marcaram ilegível com display; quadro só quando os dois viram o quadro do detector."),
        "- **Régua:** kappa < 0,6 recebe alerta (a mesma do Lab 2).",
        "",
        "## Kappa por campo",
        "",
        "| campo | n | kappa | IC 95% | concordância | alerta |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for k in ks:
        if k["caixa"] is not None:
            continue
        nome = nome_campo.get(k["campo"], k["campo"].replace("motivo_", "motivo: "))
        alerta = "kappa < 0,6" if k["kappa"] is not None and k["kappa"] < 0.6 else ""
        md.append(f"| {nome} | {k['n']} | {_f(k['kappa'])} | {_f(k['ic'][0])} a {_f(k['ic'][1])} | "
                  f"{_f(100 * k['concordancia'], 1) if k['concordancia'] is not None else 'n/d'}% "
                  f"| {alerta} |")
    md += ["", "Reamostras com kappa indefinido (uma categoria só) são descartadas; o IC usa as "
           "válidas: " + ", ".join(f"{nome_campo.get(k['campo'], k['campo'])} {k['validas']}"
                                   for k in ks if k["caixa"] is None and k["validas"] < REAMOSTRAS)
           + ".", "",
           "## Com e sem o quadro do detector na tela", "",
           ("O app mostra o quadro de um detector automático do display quando ele acha um. O quadro "
           "não pré-preenche nenhum rótulo. Se ele ancorasse a resposta, os dois rotuladores "
           "concordariam mais nas fotos com quadro; essa comparação não separa ancoragem de "
           "dificuldade (foto em que o detector acha o display tende a ser mais fácil)."), "",
           "| campo, fotos | n | kappa | IC 95% | concordância |",
           "| --- | --- | --- | --- | --- |"]
    for k in ks:
        if k["caixa"] is None:
            continue
        rot = "com quadro" if k["caixa"] == "1" else "sem quadro"
        conc = "n/d" if k["concordancia"] is None else f"{_f(100 * k['concordancia'], 1)}%"
        md.append(f"| {nome_campo[k['campo']]}, {rot} | {k['n']} | {_f(k['kappa'])} | "
                  f"{_f(k['ic'][0])} a {_f(k['ic'][1])} | {conc} |")
    md += ["", f"## Matrizes de confusão (linhas: {a}; colunas: {b})"]
    for k in ks:
        if k["caixa"] is None and k["n"]:
            md += ["", f"**{nome_campo.get(k['campo'], k['campo'])}** (n = {k['n']})", ""]
            md += cons.matriz(k["va"], k["vb"], a, b)
    md += [
        "",
        "## Lab 2 (esquema v1)",
        "",
        ("No Lab 2, 3 rotuladores (Davi, Elizabete e Ivan), 500 rótulos em 329 fotos, 117 fotos com "
        "dupla rotulagem às cegas, entre elas 50 fotos de controle vistas por todos. Kappa médio "
        "ponderado pelos pares: cena 0,744, legível 0,817; os defeitos ficaram entre 0,148 e 0,410. "
        "Fonte: [`ml/reports/kappa.md`](../../ml/reports/kappa.md) e "
        "[`lab-02/rotulos/esquema.md`](../../lab-02/rotulos/esquema.md)."),
        "",
    ]
    return "\n".join(md)


def gravar_kappa(destino: Path, reamostras: int = REAMOSTRAS) -> list[dict]:
    _, linhas = _ler(destino / PILOTO_ROTULADOR)
    cons = carregar_consolidar_v2()
    ks = kappas(linhas, reamostras, cons)
    (destino / "kappa.md").write_text(texto_kappa(linhas, ks, cons), encoding="utf-8")
    return ks


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("gerar", help="CSVs anonimos (git) e copias reais (fora do git)")
    g.add_argument("--rotulador-v2", type=Path, required=True)
    g.add_argument("--destino", type=Path, required=True)
    k = sub.add_parser("kappa", help="kappa.md a partir do piloto_por_rotulador.csv versionado")
    k.add_argument("--destino", type=Path, required=True)
    k.add_argument("--reamostras", type=int, default=REAMOSTRAS)
    args = ap.parse_args(argv)
    if args.cmd == "gerar":
        cont = gerar(args.rotulador_v2, args.destino)
        conferir_anonimo(args.destino)
        print(", ".join(f"{n}: {c} linhas" for n, c in cont.items()))
    else:
        conferir_anonimo(args.destino)
        ks = gravar_kappa(args.destino, args.reamostras)
        print("; ".join(f"{k['campo']} {_f(k['kappa'])}" for k in ks if k["caixa"] is None))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
