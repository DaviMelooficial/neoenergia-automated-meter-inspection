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
# .gitignore; para gravar fora do repositorio, passe um caminho de fora). Depois de montar, confere
# o zip com mlinsp.dado_cliente e o apaga se achar nome ou id de foto do cliente, imagem JPEG,
# copia real de rotulos ou coluna de leitura.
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

# nome ou id de foto (cruzado com os ids de Base cliente/ quando ela existe), JPEG, copia real de
# rotulos ou coluna de leitura no zip: apaga o zip e falha (regras em ml/src/mlinsp/dado_cliente.py)
BASE="${ENTREGA_BASE:-$RAIZ/Base cliente}"
ARGS=()
[ -d "$BASE" ] && ARGS=(--base "$BASE")
if ! uv run --directory "$RAIZ/ml" python -m mlinsp.dado_cliente zip "$DESTINO" ${ARGS[@]+"${ARGS[@]}"}; then
  rm -f "$DESTINO"
  echo "zip recusado e apagado" >&2
  exit 1
fi
echo "$DESTINO ($(du -h "$DESTINO" | cut -f1))"
