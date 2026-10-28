# Rotulador v2: preparar, empacotar e consolidar (só para o Davi)

Este arquivo não vai nos pacotes: descreve o sorteio, e quem rotula não deve saber como as fotos foram escolhidas.

```bash
# Rodar da raiz do checkout que tem "Base cliente/", rotulador/rotulos/ e ml/artifacts/ (em worktree,
# passe --base e --repo-dados apontando para o checkout principal).
# 1. sorteio + detector (uma vez; ambiente ml/ com o grupo ocr). Grava em "Base cliente/_rotulador_v2/":
#    qualidade.csv, caixas.jsonl, amostra.csv (conjunto, ordem, lote, estrato, peso, caixa) e sorteio.md
uv run --project ml --group ocr python rotulador_v2/preparar.py sortear
# 2. pacotes (biblioteca padrão)
python3 rotulador_v2/preparar.py empacotar --destino rotulador_v2_pacotes/rotulador_davi --conjuntos piloto,principal
python3 rotulador_v2/preparar.py empacotar --destino rotulador_v2_pacotes/rotulador_piloto --conjuntos piloto --zip
# 3. colegas devolvem rotulos_v2/<nome>/ -> copiar para rotulador_v2/rotulos_v2/ e rodar
python3 rotulador_v2/consolidar.py --amostra "Base cliente/_rotulador_v2/amostra.csv"
# testes (biblioteca padrão)
python3 -m unittest discover -s rotulador_v2/testes
```

- **Pool:** fotos dos 4 lotes que estão no CSV do lote e no disco, menos as 150 do gabarito do M9, as 320 do dev do M9c e todas as do Lab 2 (manifesto e rótulos). Semente `20261028` em `preparar.py`.
- **Estratos:** cota por lote proporcional ao pool; 25% de cada conjunto vem de fotos que o `qualidade@v1` prevê sem display (ocorrência ou não é medidor). `peso` = N da célula no pool / n da célula no conjunto (célula = lote × estrato); use-o para voltar estimativas à distribuição do pool.
- **Quadro:** caixa do detector CRAFT (EasyOCR) na foto inteira, escolhida por `ocr_motores.escolher_caixa`, o localizador da F4 do M9c.
- **Cegueira:** o manifesto do pacote só tem `arquivo, conjunto, ordem, x0, y0, x1, y1`. Leitura declarada, nota, CSV de lote e previsão do modelo ficam em `Base cliente/` e nunca vão no pacote.
- `imagens/`, `manifesto.csv`, `rotulos_v2/` e `saida_v2/` ficam fora do git. O rotulador do Lab 2 continua em `rotulador/`, intacto (o `ml/` lê o `consolidar.py` dele).
