"""Confere que um notebook executado ou o zip da entrega nao levam dado do cliente.

    uv run python -m mlinsp.dado_cliente notebook ../entrega-deep-learning/entrega_final.ipynb \
        [--base "../Base cliente"]
    uv run python -m mlinsp.dado_cliente zip ../dist/korvian_entrega_dl_<commit>.zip \
        [--base "../Base cliente"]

O que reprova:
- nome de foto do cliente (`PSP_EXTRATLEITIMPL_<lote>_<hora>_<id>`), em qualquer texto;
- id de foto de 20 digitos solto (o `id_externo` do nome da foto), em qualquer texto, exceto os
  ficticios dos testes (`1000...000N`, `12345678901234567890`); com `--base`,
  tambem qualquer id real da base que apareca dentro de uma sequencia maior de digitos;
- imagem JPEG (saida `image/jpeg` no notebook, arquivo `.jpg`/`.jpeg` no zip);
- no notebook, celula com erro;
- no zip, copia de rotulos com nome real (`*_real.csv`) e CSV com coluna de leitura de medidor
  (`leitura`, `leitura_*`, `*_leitura`, `rotulo`, `previsto`, `lido`, `declarada`). A unica
  excecao e `ml/reports/ocr_m9c_erros.csv`, cuja coluna `rotulo`/`previsto` e o digito isolado da
  matriz de confusao do OCR: ali so passa valor de um caractere.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import re
import zipfile
from pathlib import Path

NOME_FOTO = re.compile(r"PSP_EXTRATLEITIMPL_\d{6}_\d{4}_(\d{20})")
# 20 digitos que nao sao a mantissa de um decimal (0.00011157989501953125 passa)
ID_SOLTO = re.compile(r"(?<![\d.])\d{20}(?!\d)")
# ids ficticios dos testes (lote 990101): 1000...000N e 12345678901234567890
FICTICIO = re.compile(r"^(10{15}\d{4}|12345678901234567890)$")
SEQ_LONGA = re.compile(r"\d{20,}")
JPEG = re.compile(r"\.jpe?g$", re.IGNORECASE)
# sem_leitura* e a taxa de fotos sem leitura do OCR (metrica), nao uma leitura
COLUNA_LEITURA = re.compile(r"^(?!sem_leitura)(leitura\w*|\w+_leitura|rotulo|previsto|lido|declarada)$",
                            re.IGNORECASE)
# matriz de confusao por digito do OCR (M9c): rotulo e previsto sao um digito cada
LEITURA_POR_DIGITO = {"ml/reports/ocr_m9c_erros.csv"}


def ids_da_base(base: Path | None) -> set[str]:
    """Os ids de 20 digitos dos nomes das fotos em `base` (vazio sem a base)."""
    if base is None or not Path(base).is_dir():
        return set()
    ids = set()
    for p in Path(base).rglob("*"):
        m = re.search(r"_(\d{20})_", p.name)
        if m and JPEG.search(p.name):
            ids.add(m.group(1))
    return ids


def achados_texto(texto: str, ids: set[str] = frozenset()) -> list[str]:
    """Motivos pelos quais o texto expoe dado do cliente (lista vazia = limpo)."""
    achados = []
    if any(not FICTICIO.match(m) for m in NOME_FOTO.findall(texto)):
        achados.append("nome de foto do cliente")
    if any(not FICTICIO.match(m) for m in ID_SOLTO.findall(texto)):
        achados.append("id de foto de 20 digitos")
    if ids:
        for seq in SEQ_LONGA.findall(texto):
            if any(seq[i:i + 20] in ids for i in range(len(seq) - 19)):
                achados.append("id real de foto da base")
                break
    return achados


def conferir_notebook(caminho: Path, ids: set[str] = frozenset()) -> tuple[list[str], int]:
    """(erros, numero de figuras PNG) das saidas de um .ipynb."""
    nb = json.loads(Path(caminho).read_text(encoding="utf-8"))
    erros, figuras = [], 0
    for i, c in enumerate(nb["cells"]):
        for o in c.get("outputs", []):
            dados = o.get("data", {})
            if "image/jpeg" in dados:
                erros.append(f"celula {i}: imagem JPEG na saida")
            figuras += "image/png" in dados
            if o.get("output_type") == "error":
                erros.append(f"celula {i}: erro na execucao")
            textos = [o.get("text", "")] + [v for k, v in dados.items() if k.startswith("text/")]
            for t in textos:
                t = "".join(t) if isinstance(t, list) else t
                erros += [f"celula {i}: {a}" for a in achados_texto(t, ids)]
    return erros, figuras


def _colunas_de_leitura(nome: str, dados: bytes) -> list[str]:
    linhas = list(csv.reader(io.StringIO(dados.decode("utf-8-sig", "replace"))))
    if not linhas:
        return []
    cab = [c.strip() for c in linhas[0]]
    ruins = [j for j, c in enumerate(cab) if COLUNA_LEITURA.match(c)]
    if not ruins:
        return []
    if any(nome.endswith(p) for p in LEITURA_POR_DIGITO):
        longos = [cab[j] for j in ruins for r in linhas[1:] if j < len(r) and len(r[j].strip()) > 1]
        return sorted(set(longos))
    return [cab[j] for j in ruins]


def conferir_zip(caminho: Path, ids: set[str] = frozenset()) -> tuple[list[str], int]:
    """(erros, numero de arquivos) de um zip."""
    erros, n = [], 0
    with zipfile.ZipFile(caminho) as z:
        for nome in z.namelist():
            if nome.endswith("/"):
                continue
            n += 1
            dados = z.read(nome)
            if JPEG.search(nome):
                erros.append(f"{nome}: imagem JPEG")
            if nome.endswith("_real.csv"):
                erros.append(f"{nome}: copia de rotulos com nome real")
            erros += [f"{nome}: {a}" for a in achados_texto(dados.decode("utf-8", "replace"), ids)]
            if nome.lower().endswith(".csv"):
                cols = _colunas_de_leitura(nome, dados)
                if cols:
                    erros.append(f"{nome}: coluna de leitura {cols}")
    return erros, n


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("tipo", choices=["notebook", "zip"])
    ap.add_argument("caminho", type=Path)
    ap.add_argument("--base", type=Path, default=None,
                    help="pasta Base cliente/ para cruzar com os ids reais (opcional)")
    args = ap.parse_args(argv)
    ids = ids_da_base(args.base)
    if args.tipo == "notebook":
        erros, figuras = conferir_notebook(args.caminho, ids)
        resumo = f"{figuras} graficos"
    else:
        erros, n = conferir_zip(args.caminho, ids)
        resumo = f"{n} arquivos"
    if erros:
        print("reprovado:\n" + "\n".join(erros))
        return 1
    cruzado = f", cruzado com {len(ids)} ids da base" if ids else ", sem a base para cruzar ids"
    print(f"{args.caminho.name}: sem nome/id de foto, JPEG, copia real ou leitura; {resumo}{cruzado}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
