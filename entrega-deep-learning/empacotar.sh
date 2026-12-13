#!/usr/bin/env bash
# Monta o zip da entrega final de DL a partir do commit atual (HEAD), so com arquivos versionados.
#
#   bash entrega-deep-learning/empacotar.sh        (ou: make entrega-zip)
#
# Conteudo: entrega-deep-learning/ (README, ARQUITETURA, USO-DE-IA, rotulos/ anonimos, notebook
# executado, executar.sh, figuras/, documentos de apoio), o codigo e os relatorios agregados de ml/
# (src, tests, scripts, reports, pyproject.toml, uv.lock), o codigo do rotulador_v2/, o lab-02/
# (linkado pelo README), o leitor ONNX do backend, o README da raiz e o Makefile.
# Fica de fora tudo o que nao esta no git: Base cliente/, ml/artifacts/ (pesos, logits, .onnx),
# .venv, caches e as copias de rotulos com o nome real (rotulos/*_real.csv).
#
# Destino: ENTREGA_ZIP (padrao dist/korvian_entrega_dl_<commit>.zip; dist/ e *.zip estao no
# .gitignore). Depois de montar, confere o zip e o apaga se achar nome de foto do cliente, imagem
# JPEG, copia real de rotulos ou coluna de leitura.
set -euo pipefail
RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
cd "$RAIZ"
COMMIT="$(git rev-parse --short HEAD)"
DESTINO="${ENTREGA_ZIP:-$RAIZ/dist/korvian_entrega_dl_$COMMIT.zip}"
CAMINHOS=(entrega-deep-learning ml/src ml/tests ml/scripts ml/reports ml/pyproject.toml ml/uv.lock
          rotulador_v2 lab-02 app/backend/src/inspecao/inference/qualidade_onnx.py README.md Makefile)

if [ -n "$(git status --porcelain -- "${CAMINHOS[@]}")" ]; then
  echo "aviso: ha mudancas nao commitadas nesses caminhos; o zip leva o que esta no commit $COMMIT" >&2
fi
mkdir -p "$(dirname "$DESTINO")"
rm -f "$DESTINO"
git archive --format=zip --prefix=korvian_entrega_dl/ -o "$DESTINO" HEAD -- "${CAMINHOS[@]}"

python3 - "$DESTINO" <<'PY'
import csv, io, os, re, sys, zipfile
caminho = sys.argv[1]
# lotes reais da base (os testes usam o lote ficticio 990101)
nome_foto = re.compile(rb"PSP_EXTRATLEITIMPL_(?:200526|210526|220526|030726)_\d{4}_\d{20}")
erros = []
with zipfile.ZipFile(caminho) as z:
    nomes = z.namelist()
    for n in nomes:
        if n.endswith("/"):
            continue
        dados = z.read(n)
        if re.search(r"\.jpe?g$", n, re.I):
            erros.append(f"{n}: imagem JPEG")
        if n.endswith("_real.csv"):
            erros.append(f"{n}: copia de rotulos com nome real")
        if nome_foto.search(dados):
            erros.append(f"{n}: nome de foto do cliente")
        if n.endswith(".csv"):
            cab = next(csv.reader(io.StringIO(dados.decode("utf-8", "replace"))), [])
            if any(c.strip().lower() in ("leitura", "leitura_humana", "leitura_declarada") for c in cab):
                erros.append(f"{n}: coluna de leitura")
if erros:
    os.remove(caminho)
    sys.exit("zip recusado e apagado:\n" + "\n".join(erros))
print(f"{caminho}: {sum(not n.endswith('/') for n in nomes)} arquivos, "
      f"{os.path.getsize(caminho) / 1e6:.1f} MB; sem foto, nome de foto, copia real ou leitura")
PY
