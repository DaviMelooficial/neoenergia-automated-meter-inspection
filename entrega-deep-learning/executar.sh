#!/usr/bin/env bash
# Executa a entrega final de DL do zero (equivale a "Reiniciar e executar tudo").
#
#   bash entrega-deep-learning/executar.sh        (ou: make entrega)
#
# 1. Sem as copias dos rotulos com o nome real da foto (rotulos/*_real.csv, fora do git), gera as
#    duas a partir de "Base cliente/_rotulador_v2/" (exige a base do cliente).
# 2. Executa entrega_final.ipynb no lugar, com as saidas gravadas no proprio .ipynb. Leva ~25 min
#    num Apple M5 (MPS): treina as 3 sementes do qualidade@v2, estagio 1 e estagio 2.
# 3. Confere que nenhuma saida do notebook tem nome de foto do cliente nem imagem JPEG.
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

inicio=$(date +%s)
ENTREGA_BASE="$BASE" uv run --directory "$RAIZ/ml" jupyter nbconvert --to notebook --execute --inplace \
  --ExecutePreprocessor.timeout=3600 "$PASTA/entrega_final.ipynb"
echo "notebook executado em $(( $(date +%s) - inicio )) s"

python3 - "$PASTA/entrega_final.ipynb" <<'PY'
import json, re, sys
nb = json.load(open(sys.argv[1], encoding="utf-8"))
proibido = re.compile(r"PSP_EXTRATLEITIMPL|\.jpe?g\b", re.I)
erros, figuras = [], 0
for i, c in enumerate(nb["cells"]):
    for o in c.get("outputs", []):
        if "image/jpeg" in o.get("data", {}):
            erros.append(f"celula {i}: imagem JPEG na saida")
        figuras += "image/png" in o.get("data", {})
        textos = [o.get("text", "")] + [v for k, v in o.get("data", {}).items() if k.startswith("text/")]
        for t in textos:
            t = "".join(t) if isinstance(t, list) else t
            if proibido.search(t):
                erros.append(f"celula {i}: nome de foto do cliente na saida")
        if o.get("output_type") == "error":
            erros.append(f"celula {i}: erro na execucao")
if erros:
    sys.exit("saidas reprovadas:\n" + "\n".join(erros))
print(f"saidas conferidas: sem nome de foto, sem JPEG; {figuras} graficos")
PY
