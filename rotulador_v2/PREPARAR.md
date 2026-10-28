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
# teste de front (Chrome headless; Node 20/21 precisa da flag, Node 22+ nao)
node --experimental-websocket rotulador_v2/testes/front_e2e.mjs
```

- **Pool:** fotos dos 4 lotes que estão no CSV do lote e no disco, menos as 150 do gabarito do M9, as 320 do dev do M9c e todas as do Lab 2 (manifesto e rótulos). Semente `20261028` em `preparar.py`.
- **Estratos:** cota por lote proporcional ao pool. Piloto: 25% de fotos que o `qualidade@v1` prevê sem display (ocorrência ou não é medidor). Principal: 25% sem display + 10% eletromecânico previsto. O resto é o estrato `comum` (no piloto, o eletromecânico está dentro dele). O pedido original era reforçar "ilegíveis ou sem display"; mudou porque ilegível previsto é 47% do pool (não é raro) e o primeiro principal tinha só 19 eletromecânicos previstos legíveis (registro em `sorteio.md`). O piloto não muda quando o principal muda: o gerador consome as mesmas chamadas até o fim dele.
- **Peso de um conjunto:** `peso` = N da célula no pool / n da célula no conjunto (célula = lote × estrato do conjunto). Soma N do pool.
- **Faixa do aviso de tamanho da leitura:** `FAIXA_DIGITOS` no `rotulador.py` = percentis 1 e 99 do número de dígitos sem zeros à esquerda das leituras dos CSVs de lote (13.669 leituras, todas só dígitos, nenhuma com zero à esquerda: 1 a 6). Recalcular com `python3 rotulador_v2/preparar.py faixa-digitos` (imprime só contagens por tamanho, nunca leitura).
- **Esquema v2.1 (principal):** motivo principal único (`motivo`) no lugar dos seis `motivo_*`, regra de "sem display" e de legível mais estritas, coluna `esquema`. O rotulador recusa continuar num CSV v2.0 com rótulos (não reescreve; CSV só com cabeçalho é atualizado). O `consolidar.py` lê os dois esquemas e não compara motivo entre esquemas diferentes.
- **Peso de piloto + principal juntos:** `peso_unido` = N da célula no pool / (n do piloto + n do principal na célula), com a célula = lote × categoria prevista (`sem_display`, `eletromecanico`, `comum`), a partição mais fina comum aos dois sorteios. Vem das colunas `categoria` e `n_categoria_pool` da `amostra.csv`; o `consolidar.py --amostra` grava as duas colunas (`peso`, `peso_unido`) nos consolidados (função `consolidar.peso_unido`). No piloto o eletromecânico foi sorteado dentro do comum, então nas células comum e eletromecânico o peso unido é uma pós-estratificação, não o inverso exato da probabilidade de inclusão. **Só vale com os dois conjuntos empilhados** (num consolidado sozinho subestima o pool) **e só sobre as fotos sorteadas**; foto pulada por todos ou com empate fica sem rótulo, e a soma dos pesos das rotuladas deixa de dar N: trate a não-resposta (ex.: repartir o peso dentro da célula) antes de estimar. O `consolidar.py --amostra` imprime este aviso.
- **Quadro:** caixa do detector CRAFT (EasyOCR) na foto inteira, escolhida por `ocr_motores.escolher_caixa`, o localizador da F4 do M9c.
- **Cegueira:** o manifesto do pacote só tem `arquivo, conjunto, ordem, x0, y0, x1, y1`. Leitura declarada, nota, CSV de lote e previsão do modelo ficam em `Base cliente/` e nunca vão no pacote.
- `imagens/`, `manifesto.csv`, `rotulos_v2/` e `saida_v2/` ficam fora do git. O rotulador do Lab 2 continua em `rotulador/`, intacto (o `ml/` lê o `consolidar.py` dele).
