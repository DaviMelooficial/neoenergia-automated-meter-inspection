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
# 4. calibracao do piloto: pagina de revisao (so piloto) e consolidado com as decisoes da reuniao
python3 -I rotulador_v2/revisao.py
python3 -I rotulador_v2/consolidar.py --rotulos "Base cliente/_rotulador_v2/piloto/rotulos_v2" \
  --amostra "Base cliente/_rotulador_v2/amostra.csv" \
  --adjudicacao "Base cliente/_rotulador_v2/piloto/decisoes_calibracao.csv" \
  --saida "Base cliente/_rotulador_v2/piloto/saida_adjudicada"
# testes (biblioteca padrão)
python3 -m unittest discover -s rotulador_v2/testes
# teste de front (Chrome headless; Node 20/21 precisa da flag, Node 22+ nao)
node --experimental-websocket rotulador_v2/testes/front_e2e.mjs
```

- **Pool:** fotos dos 4 lotes que estão no CSV do lote e no disco, menos as 150 do gabarito do M9, as 320 do dev do M9c e todas as do Lab 2 (manifesto e rótulos). Semente `20261028` em `preparar.py`.
- **Estratos:** cota por lote proporcional ao pool. Piloto: 25% de fotos que o `qualidade@v1` prevê sem display (ocorrência ou não é medidor). Principal: 25% sem display + 10% eletromecânico previsto. O resto é o estrato `comum` (no piloto, o eletromecânico está dentro dele). O pedido original era reforçar "ilegíveis ou sem display"; mudou porque ilegível previsto é 47% do pool (não é raro) e o primeiro principal tinha só 19 eletromecânicos previstos legíveis (registro em `sorteio.md`). O piloto não muda quando o principal muda: o gerador consome as mesmas chamadas até o fim dele.
- **Peso de um conjunto:** `peso` = N da célula no pool / n da célula no conjunto (célula = lote × estrato do conjunto). Soma N do pool.
- **Faixa do aviso de tamanho da leitura:** `FAIXA_DIGITOS = (1, 6)` no `rotulador.py`, do número de dígitos sem zeros à esquerda das leituras dos CSVs de lote (13.669 leituras, todas só dígitos, nenhuma com zero à esquerda). O critério efetivo é **"> máximo observado (6)"**, não um percentil: o limite de cima é o máximo (o percentil 99 coincide com ele) e o de baixo (1) nunca dispara, porque leitura digitada tem ao menos um dígito significativo. Conferir com `python3 rotulador_v2/preparar.py faixa-digitos` (imprime só contagens por tamanho, percentis e o máximo, nunca leitura).
- **Esquema v2.1:** motivo principal único (`motivo`) no lugar dos seis `motivo_*`, regra de "sem display" e de legível mais estritas, coluna `esquema`.
- **Esquema v2.2 (calibração do piloto, 06/11):** mesmas colunas da v2.1. Sem display passa a ser "não dá para identificar o tipo do medidor"; o motivo ganha `distancia` (tecla `Y`; Q W E R T não mudaram); legível, leitura com dois números e quadro "certo só com 100% dos dígitos" ficaram explícitos (regras 1 a 5 no LEIAME). O rotulador recusa continuar num CSV com linhas de outro esquema (v2.0, ou v2.1 pela coluna `esquema`; não reescreve; CSV só com cabeçalho é atualizado). O `consolidar.py` lê v2.0, v2.1 e v2.2: compara motivo só dentro do mesmo esquema (v2.1 × v2.1, v2.2 × v2.2) e avisa no relatório quando um par mistura a regra de cena da v2.2 com a anterior.
- **Adjudicação (`consolidar.py --adjudicacao`):** lê o CSV exportado pela página do `revisao.py`; cada foto com grupo `desacordo` e cena preenchida recebe cena, legível, leitura e motivo decididos, com `origem = adjudicado` (as outras: `consenso`, `maioria`, `empate` ou `um_rotulador`). O que contraria as regras do app é descartado e contado (legível Sim com motivo perde o motivo; legível Não com leitura perde a leitura). Ilegível com display e sem motivo vira `distancia` (`origem_motivo = adjudicado_distancia`): na reunião a opção não existia e as fotos de medidor longe ou cortado ficaram com o motivo vazio. O quadro não é adjudicado (fica o da maioria). Nas fotos de consenso da v2.0, motivo = o único `motivo_*` marcado (enquadramento → distancia); com mais de um ou nenhum, vazio e `origem_motivo = ambiguo_v20`. O kappa é sempre entre rotuladores, antes da adjudicação. Contagens em `adjudicacao.md` (nunca leituras).
- **Revisão:** `revisao.py` só aceita `--conjunto piloto` (compara rotuladores; o principal tem um por foto e não tem arquivo de desacordos). No CSV exportado, campo que começa com `=`, `+`, `-`, `@`, tab ou CR sai com apóstrofo (a planilha não executa como fórmula); o importar tira.
- **Peso de piloto + principal juntos:** `peso_unido` = N da célula no pool / (n do piloto + n do principal na célula), com a célula = lote × categoria prevista (`sem_display`, `eletromecanico`, `comum`), a partição mais fina comum aos dois sorteios. Vem das colunas `categoria` e `n_categoria_pool` da `amostra.csv`; o `consolidar.py --amostra` grava as duas colunas (`peso`, `peso_unido`) nos consolidados (função `consolidar.peso_unido`). No piloto o eletromecânico foi sorteado dentro do comum, então nas células comum e eletromecânico o peso unido é uma pós-estratificação, não o inverso exato da probabilidade de inclusão. **Só vale com os dois conjuntos empilhados** (num consolidado sozinho subestima o pool) **e só sobre as fotos sorteadas**; foto pulada por todos ou com empate fica sem rótulo, e a soma dos pesos das rotuladas deixa de dar N: trate a não-resposta (ex.: repartir o peso dentro da célula) antes de estimar. O `consolidar.py --amostra` imprime este aviso.
- **Quadro:** caixa do detector CRAFT (EasyOCR) na foto inteira, escolhida por `ocr_motores.escolher_caixa`, o localizador da F4 do M9c.
- **Cegueira:** o manifesto do pacote só tem `arquivo, conjunto, ordem, x0, y0, x1, y1`. Leitura declarada, nota, CSV de lote e previsão do modelo ficam em `Base cliente/` e nunca vão no pacote.
- `imagens/`, `manifesto.csv`, `rotulos_v2/` e `saida_v2/` ficam fora do git. O rotulador do Lab 2 continua em `rotulador/`, intacto (o `ml/` lê o `consolidar.py` dele).
