#!/usr/bin/env bash
# Executa a entrega final de DL do zero (equivale a "Reiniciar e executar tudo").
#
#   bash entrega-deep-learning/executar.sh        (ou: make entrega)
#
# 1. Sem as copias dos rotulos com o nome real da foto (rotulos/*_real.csv, fora do git), gera as
#    duas a partir de "Base cliente/_rotulador_v2/" (exige a base do cliente).
# 2. Apaga ml/artifacts/entrega_final/ e executa uma copia de entrega_final.ipynb, com as saidas
#    gravadas no .ipynb. Leva ~9 min num Apple M5 (MPS): treina as 3 sementes do qualidade@v2,
#    estagio 1 e estagio 2.
# 3. Confere as saidas (mlinsp.dado_cliente: nome ou id de foto do cliente, cruzado com os ids da
#    base; JPEG; erro). So entao a copia substitui entrega_final.ipynb.
#
# Variavel opcional: ENTREGA_BASE (pasta da base do cliente; padrao "Base cliente/" na raiz).
set -euo pipefail
RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
PASTA="$RAIZ/entrega-deep-learning"
BASE="${ENTREGA_BASE:-$RAIZ/Base cliente}"

if [ ! -f "$PASTA/rotulos/piloto_adjudicado_real.csv" ] || [ ! -f "$PASTA/rotulos/principal_real.csv" ]; then
  if [ ! -d "$BASE/_rotulador_v2" ]; then
    echo "rotulos/*_real.csv ausentes e sem $BASE/_rotulador_v2 para gera-los: o notebook precisa" \
         "da base do cliente (fotos e nomes reais)." >&2
    exit 1
  fi
  echo "gerando rotulos/*_real.csv a partir de $BASE/_rotulador_v2 ..."
  uv run --directory "$RAIZ/ml" python -m mlinsp.rotulos_entrega gerar \
    --rotulador-v2 "$BASE/_rotulador_v2" --destino "$PASTA/rotulos"
fi

# "do zero" vale a cada execucao: o estagio 1 e os modelos do notebook ficam em
# ml/artifacts/entrega_final/, e o notebook reaproveitaria um checkpoint que ja existisse
rm -rf "$RAIZ/ml/artifacts/entrega_final"

# executa uma copia ao lado (o notebook usa caminhos relativos a esta pasta) e so troca o .ipynb
# versionado depois que as saidas passam na conferencia; se algo falhar, a copia e apagada
TMP="$PASTA/.entrega_final.executando.ipynb"
trap 'rm -f "$TMP"' EXIT
cp "$PASTA/entrega_final.ipynb" "$TMP"
inicio=$(date +%s)
ENTREGA_BASE="$BASE" uv run --directory "$RAIZ/ml" jupyter nbconvert --to notebook --execute --inplace \
  --ExecutePreprocessor.timeout=3600 "$TMP"
echo "notebook executado em $(( $(date +%s) - inicio )) s"

# nome ou id de foto (cruzado com os ids de Base cliente/), JPEG ou erro nas saidas: reprova
uv run --directory "$RAIZ/ml" python -m mlinsp.dado_cliente notebook "$TMP" --base "$BASE"
mv "$TMP" "$PASTA/entrega_final.ipynb"
