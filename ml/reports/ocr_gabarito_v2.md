# O pipeline do M9c contra o gabarito humano cego v2

Data: 2026-11-07. Protocolo pré-registrado em `ml/reports/ocr_gabarito_v2_protocolo.md`, escrito antes
de qualquer execução. Código: `ml/scripts/ocr_gabarito_v2.py` (testes em
`ml/tests/test_ocr_gabarito_v2.py`). Todos os números deste relatório saem do `relatorio` e estão em
`ocr_gabarito_v2_metricas.csv` (contagens k/n). As taxas e os ICs foram recalculados das contagens,
não do CSV arredondado. Selo, caches e resultado por foto ficam fora do git, em
`Base cliente/_ocr_gabarito_v2/`.

Os itens marcados **[exploratório]** não estavam no protocolo. São análise de erros feita depois de
ver o resultado e servem para orientar o próximo passo, não como resultado do teste.

## Conclusão (vale só para o que foi testado)

O que foi testado: **o pipeline do M9c congelado**, sem nenhum ajuste. É a votação VLM
`qwen2.5vl:3b` (foto inteira 2×) + PP-OCRv4 só-rec na caixa do CRAFT + Tesseract `eng` psm 6, com
localização automática, mais as outras 4 finalistas. O conjunto são **504 fotos com display** do
gabarito v2 (piloto adjudicado e principal), das quais **287 legíveis**, com rótulo humano cego para a
leitura declarada.

1. **Neste conjunto, o pipeline do M9c fica na zona cinzenta.** Nas 287 legíveis, a votação acerta
   **97/287 = 33,8% (IC95% 28,6% a 39,5%)**. Pela régua do M9, é zona cinzenta, e o IC inteiro fica
   abaixo de 40%. No M9c foi 40/92 = 43,5%, com conjunto e gabarito diferentes. A diferença entre os
   dois testes não é significativa a 5% (z ≈ 1,7, p ≈ 0,09). O pipeline é idêntico: ao rodar de novo
   as 92, as saídas foram iguais nas 92. [exploratório] Onde o rotulador marcou o quadro do detector
   do app como certo, a votação faz 44/87 = 50,6% (IC95% 40,3% a 60,8%). Esse corte se confunde com a
   legibilidade e não isola a localização.
2. **Badge "confere": quase nunca dá conforto falso.** Quando o badge diria "confere", o humano
   discorda da declarada em **2 de 86 (2,3%, IC95% 0,6% a 8,1%)**. Mas ele só aparece em 84 das 231
   legíveis em que humano e declarada batem (36,4%).
3. **Badge "dígitos diferentes": a divergência é real em só 51 de 181 (28,2%, IC95% 22,1% a
   35,1%).** Ele pega 51 das 56 divergências reais (91,1%, IC95% 80,7% a 96,1%), com 130 alarmes
   falsos.
4. **Nas fotos ilegíveis, o OCR devolve número mesmo assim.** A votação devolve leitura em **74 das
   217 ilegíveis com display (34,1%, IC95% 28,1% a 40,6%)**. Nenhuma virou "confere"; todas viraram
   "dígitos diferentes".
5. **O leiturista declarou diferente do que o humano leu em 56 das 287 legíveis (19,5%, IC95% 15,3% a
   24,5%).** Ponderado para o pool, também 19,5%. Desses 56, 25 têm tamanho diferente, 18 diferem em
   um dígito (8 só no último) e 13 em dois ou mais. É humano × declarada, sem OCR. Ainda não está
   separado do erro do rotulador: o principal, 201 das 287, tem um rotulador só.

### Proposta para decisão do grupo (não é resultado do teste)

O protocolo não tinha régua para o badge. O que segue é proposta, não veredito:

- Mostrar só o "confere", como sinal de baixa prioridade ("OCR concorda com o declarado"). A favor:
  2 de 86, com limite superior de 8,1%. Contra: ele cobre 84 das 231 legíveis sem divergência; os
  números vêm de um rotulador só no principal; e o badge em fotos **sem display que o sistema
  classificasse como display** não foi medido (aqui entraram só fotos que o humano disse ter
  display).
- Não usar "dígitos diferentes" como alerta do jeito que está: 130 dos 181 são falsos, e nas
  ilegíveis ele aparece sem base.
- O que poderia mudar isso é uma regra de abstenção: sem badge quando o modelo de qualidade disser
  ilegível, ou quando VLM e PP-OCRv4 discordarem. Ela teria de ser escolhida em outro conjunto (o dev
  do M9c, com rótulo fraco) e medida neste. Não foi testado aqui.

## Execução e congelamento

| Item | Valor |
| --- | --- |
| Commit base (pipeline) | `0162401` (`exp/m9c-ocr`); finalistas de `ocr_m9c_finalistas.json` sem alteração |
| VLM | `qwen2.5vl:3b`, digest `fb90415c…07e71a1`, Ollama 0.32.7 |
| Selo | início 2026-11-07 00:45:44, fim 02:46:55, `forcado: false`, sem retomadas |
| Hashes | o selo guarda o sha256 do protocolo, do script, de `m9c_ocr.py`, `m9_ocr.py`, `ocr.py`, `ocr_motores.py` e `ocr_pre.py`, das finalistas e dos 2 CSVs do gabarito. No `relatorio`, todos conferem, **exceto o do próprio script**. Ele mudou depois da execução: análise do relatório, controles do selo (`--forcar` arquiva e mede do zero, a retomada confere digest e Ollama, o relatório recusa hash diferente) e aviso de CSV pulado. O código que mede (`m9c_ocr.py`, módulos e finalistas) é o do selo. |
| Ambiente | este selo não gravou `uv.lock` nem as versões de rapidocr, easyocr e tesseract; a partir de agora o `rodar` grava |
| Carga | load average 2,0 no início e 3,8 no fim; em série, 1 thread de CPU por motor |

**Conjunto.** São 700 fotos rotuladas: piloto com 200 adjudicadas e principal com 500 de um rotulador.

- **Com display:** 504 (piloto 145, principal 359).
- **Legíveis com leitura:** 287 (236 digitais e 51 eletromecânicas).
- **Ilegíveis com display:** 217.
- **Interseção com o M9 e o M9c: zero.** Conferido contra o dev do M9c, o gabarito do M9, o cache de
  localização do M9c e todo CSV com coluna `arquivo` em `_m9_ocr/` e `_m9c_ocr/`. Nenhum CSV foi
  pulado.
- Todas as 504 têm declarada numérica. 45 vêm de linha com mais de um medidor.

## 1. Acerto nas legíveis (n = 287)

| Finalista | Exato | IC95% | Exato com zeros | Últimos 4 | Não leu |
| --- | --- | --- | --- | --- | --- |
| **F4 votação** | **97 = 33,8%** | **28,6% a 39,5%** | 90 = 31,4% | 137 = 47,7% | 20 = 7,0% |
| F3 VLM | 92 = 32,1% | 26,9% a 37,7% | 85 = 29,6% | 128 = 44,6% | 48 = 16,7% |
| F5 PP-OCRv4 (2×, blur, deskew) | 58 = 20,2% | 16,0% a 25,2% | 50 = 17,4% | 86 = 30,0% | 112 = 39,0% |
| F2 PP-OCRv4 (caixa do CRAFT) | 54 = 18,8% | 14,7% a 23,7% | 47 = 16,4% | 79 = 27,5% | 111 = 38,7% |
| F1 Tesseract | 1 = 0,3% | 0,1% a 1,9% | 0 | 4 = 1,4% | 255 = 88,9% |

"Exato com zeros" exige também os zeros à esquerda que o display mostra. Na votação, a diferença (97
→ 90) é o OCR perdendo ou inventando zero à esquerda.

Cortes da votação (exato, sem zeros):

| Corte | Valor | Acerto | IC95% |
| --- | --- | --- | --- |
| Cena | digital | 75/236 = 31,8% | 26,2% a 38,0% |
| | eletromecânico | 22/51 = 43,1% | 30,5% a 56,7% |
| Conjunto | piloto | 24/86 = 27,9% | 19,5% a 38,2% |
| | principal | 73/201 = 36,3% | 30,0% a 43,2% |
| Lote | 030726 | 30/75 = 40,0% | 29,7% a 51,3% |
| | 200526 | 25/75 = 33,3% | 23,7% a 44,6% |
| | 210526 | 20/65 = 30,8% | 20,9% a 42,8% |
| | 220526 | 22/72 = 30,6% | 21,1% a 42,0% |
| Quadro do detector do app (exploratório no protocolo) | certo | 44/87 = 50,6% | 40,3% a 60,8% |
| | errado | 44/158 = 27,8% | 21,4% a 35,3% |
| | sem quadro | 4/27 = 14,8% | 5,9% a 32,5% |
| | não marcado (piloto) | 5/15 = 33,3% | 15,2% a 58,3% |

- Por cena, o VLM faz 69/236 = 29,2% nas digitais e 23/51 = 45,1% nas eletromecânicas. O PP-OCRv4
  (F2) faz 53/236 = 22,5% e 1/51 = 2,0%.
- Lotes e conjuntos não se separam: os ICs se sobrepõem.
- O quadro é o do detector mostrado no app de rotulação, não a caixa do CRAFT da F2. A F2 vai de
  10/158 = 6,3% com quadro errado a 42/87 = 48,3% com quadro certo. O quadro errado é mais frequente
  em foto difícil, então o corte mistura localização com legibilidade e não mostra qual das duas
  pesa.

**[exploratório] Acerto por número de dígitos significativos da leitura humana** (votação):

| Dígitos | Acerto |
| --- | --- |
| 1 a 3 | 6/45 = 13,3% |
| 4 | 27/89 = 30,3% |
| 5 | 58/141 = 41,1% |
| 6 | 6/12 = 50,0% |

**[exploratório] Tipo de resultado da votação** (n = 287):

| Resultado | Fotos |
| --- | --- |
| Exato | 97 |
| Comprimento errado | 107 |
| 1 dígito trocado | 33 |
| 2 ou mais trocados | 26 |
| Sem leitura | 20 |
| Dígito a mais no fim | 4 |

Como no M9c, o erro mais comum é de comprimento.

**Ponderado para o pool** (peso lote × categoria prevista, sem IC; secundário no protocolo): exato da
votação 33,9%.

## 2. Abstenção

| Finalista | Legíveis: não leu | Ilegíveis com display: devolve número | IC95% |
| --- | --- | --- | --- |
| F4 votação | 20/287 = 7,0% | **74/217 = 34,1%** | 28,1% a 40,6% |
| F3 VLM | 48/287 = 16,7% | 58/217 = 26,7% | 21,3% a 33,0% |
| F2 PP-OCRv4 | 111/287 = 38,7% | 25/217 = 11,5% | 7,9% a 16,5% |
| F5 PP-OCRv4 | 112/287 = 39,0% | 26/217 = 12,0% | 8,3% a 17,0% |
| F1 Tesseract | 255/287 = 88,9% | 4/217 = 1,8% | 0,7% a 4,6% |

Votação nas ilegíveis, por motivo do rotulador (n = 217):

| Motivo | Devolve número |
| --- | --- |
| Reflexo | 28/62 = 45,2% |
| Foco | 25/57 = 43,9% |
| Distância | 9/51 = 17,6% |
| Obstrução | 3/32 = 9,4% |
| Display apagado | 4/9 |
| Outro | 0/1 |
| Sem motivo (piloto) | 5/5 |

O VLM devolve leitura em foto com reflexo ou desfoque. A votação devolve número em mais ilegíveis que
o VLM sozinho (74 contra 58), porque o PP-OCRv4 entra quando o VLM não responde.

## 3. Badge (o que o produto mostraria), votação

Legíveis (n = 287), badge OCR × declarada contra humano × declarada:

| Badge | Humano = declarada | Humano ≠ declarada | Total |
| --- | --- | --- | --- |
| confere | 84 | 2 | 86 |
| dígitos diferentes | 130 | 51 | 181 |
| não leu | 17 | 3 | 20 |
| Total | 231 | 56 | 287 |

| Pergunta | Votação | IC95% | VLM sozinho | PP-OCRv4 (F2) |
| --- | --- | --- | --- | --- |
| Falso conforto: P(humano ≠ declarada \| confere) | 2/86 = 2,3% | 0,6% a 8,1% | 2/83 = 2,4% | 4/53 = 7,5% |
| Alerta real: P(humano ≠ declarada \| dígitos diferentes) | 51/181 = 28,2% | 22,1% a 35,1% | 44/156 = 28,2% | 26/123 = 21,1% |
| Sensibilidade: P(dígitos diferentes \| humano ≠ declarada) | 51/56 = 91,1% | 80,7% a 96,1% | 44/56 = 78,6% | 26/56 = 46,4% |
| P(confere \| humano = declarada) | 84/231 = 36,4% | 30,4% a 42,7% | 81/231 = 35,1% | 49/231 = 21,2% |

**[exploratório] Composição:**

- **Os 2 casos de falso conforto** são do tipo "tamanho diferente" (2/2). Neles OCR e declarada
  concordam entre si e discordam do humano. Pode ser erro do rotulador; não foi conferido.
- **Os 130 alarmes falsos** são erro do OCR em foto onde humano e declarada batem: comprimento errado
  em 77, um dígito trocado em 28, dois ou mais em 22, dígito a mais no fim em 3.
- **Nos 51 alertas verdadeiros**, o OCR leu o mesmo que o humano em 13 (25,5%). Nos outros 38 ele
  diverge da declarada e também do humano.
- **Por cena:**
  - digitais: falso conforto 2/65, alerta real 47/156 = 30,1%, sensibilidade 47/50;
  - eletromecânicos: falso conforto 0/21, alerta real 4/25 = 16,0%, sensibilidade 4/6.

**Ilegíveis com display (n = 217):** confere 0, dígitos diferentes 74 (34,1%), não leu 143. Todo badge
ali é sem base humana.

## 4. Humano × declarada nas legíveis

| Recorte | Diverge | IC95% | Último dígito | 1 dígito (outro) | 2+ dígitos | Tamanho diferente |
| --- | --- | --- | --- | --- | --- | --- |
| Total (n = 287) | **56 = 19,5%** | 15,3% a 24,5% | 8 | 10 | 13 | 25 |
| Digital (236) | 50 = 21,2% | 16,5% a 26,8% | 4 | 9 | 13 | 24 |
| Eletromecânico (51) | 6 = 11,8% | 5,5% a 23,4% | 4 | 1 | 0 | 1 |
| Piloto, adjudicado (86) | 14 = 16,3% | 10,0% a 25,5% | 1 | 2 | 5 | 6 |
| Principal, 1 rotulador (201) | 42 = 20,9% | 15,8% a 27,0% | 7 | 8 | 8 | 19 |
| [exploratório] Linha com 1 medidor (256) | 51 = 19,9% | 15,5% a 25,2% | 8 | 10 | 12 | 21 |
| [exploratório] Linha com 2+ medidores (31) | 5 = 16,1% | 7,1% a 32,6% | 0 | 0 | 1 | 4 |

A comparação é feita sem zeros à esquerda. Ponderado para o pool: 19,5%.

**[exploratório] Estrutura:**

- Nas 56 divergências, a declarada é maior que a leitura humana em 30.
- Dos 25 de tamanho diferente:
  - em 3, a declarada é a leitura humana com dígito a mais no fim;
  - em 2, as duas diferem só no início;
  - em 20, não há prefixo nem sufixo comum.

O gabarito do M9 (conferido com IA, outro conjunto) tinha 7/92 = 7,6% de divergência entre display e
declarada. Os conjuntos e a forma de rotular são diferentes, então a comparação não diz se 19,5% é
divergência real ou erro do rotulador.

## 5. Tempo por foto (504 fotos com display, em série)

| Etapa | p50 | p95 |
| --- | --- | --- |
| Detector PP-OCRv4 na foto inteira (localização da F1) | 0,86 s | 3,94 s |
| Detector CRAFT na foto inteira (localização da F2/F5) | 1,14 s | 3,90 s |
| F1 Tesseract (inclui localização) | 0,99 s | 4,06 s |
| F2 PP-OCRv4 (inclui CRAFT) | 1,16 s | 3,92 s |
| F5 PP-OCRv4 com pré (inclui CRAFT) | 1,17 s | 3,93 s |
| F3 VLM (Metal) | 9,41 s | 12,29 s |
| F4 votação (soma das três) | 12,23 s | 17,59 s |

Os tempos ficaram cerca de 2× os do teste do M9c (VLM 5,6 s, PP-OCRv4 0,46 s), com a máquina menos
carregada (load 2 a 4, contra 40 a 85). Outro agente treinava em paralelo; não foi investigado se ele
usou o Metal. Servem como ordem de grandeza. A execução inteira (504 + 92 fotos) levou 2 h.

## 6. Repetição do 40/92 do M9c

| Finalista | M9c (2026-10-28) | Agora (2026-11-07) | Saída idêntica por foto |
| --- | --- | --- | --- |
| F4 votação | 40/92 = 43,5% | 40/92 = 43,5% | 92/92 |
| F3 VLM | 33/92 = 35,9% | 33/92 = 35,9% | 92/92 |
| F5 PP-OCRv4 | 26/92 = 28,3% | 26/92 = 28,3% | 92/92 |
| F2 PP-OCRv4 | 25/92 = 27,2% | 25/92 = 27,2% | 92/92 |
| F1 Tesseract | 3/92 = 3,3% | 3/92 = 3,3% | 92/92 |

- **O pipeline é idêntico** (92/92 saídas iguais, com cache de localização refeito do zero e mesmo
  digest do VLM).
- **Conjunto e gabarito são diferentes:** 92 fotos contra `leitura_conferida` com ajuda de IA, contra
  287 legíveis de rotulador humano cego.
- **A diferença entre os dois testes (43,5% × 33,8%) não é significativa a 5%:** z ≈ 1,7, p ≈ 0,09,
  pelo teste de duas proporções.
- O que explica a diferença não foi medido.

## O que não foi testado, e limitações

- **Nenhuma variação do pipeline.** Por protocolo, ficaram de fora prompt, VLM maior
  (`qwen2.5vl:7b`), regra de abstenção e reconhecedor treinado. A "zona cinzenta" é **desse
  pipeline**, não do OCR nestas fotos.
- **Badge sem régua prévia.** A seção de proposta acima é para decisão do grupo.
- **Badge em foto sem display classificada como display:** não medido. Só entraram fotos com display
  segundo o humano.
- **Rotulador único no principal** (201 das 287 legíveis). O piloto foi adjudicado, o principal não.
  Parte dos 19,5% e dos 2 casos de falso conforto pode ser erro do rotulador. Recomendado, antes de
  citar o 19,5% fora do grupo: segunda leitura cega das 56 divergências (sem ver a declarada nem o
  OCR).
- **O badge compara sem zeros à esquerda**, porque a declarada vem como número. Se o produto comparar
  de outro jeito, a tabela muda.
- **45 fotos de linha com mais de um medidor** entram em tudo. A declarada pode ser de outro medidor.
- **Tempo:** latência mais alta que no M9c, sem causa investigada.
- **Estimativa ponderada sem IC**, e secundária.
- O pedido citava cerca de 650 fotos com display. O gabarito tem 504: 700 rotuladas menos 196 sem
  display. O principal tem 500 das 1.000 sorteadas rotuladas.

## Como reproduzir

```bash
cd ml
export M9_BASE="../Base cliente"   # ou --base; dados em "$M9_BASE/_ocr_gabarito_v2"
uv run --group ocr python scripts/ocr_gabarito_v2.py --base "$M9_BASE" conjunto
uv run --group ocr python scripts/ocr_gabarito_v2.py --base "$M9_BASE" rodar      # uma vez
uv run --group ocr python scripts/ocr_gabarito_v2.py --base "$M9_BASE" relatorio
```

- `rodar` recusa execução concluída. Execução interrompida retoma só com os mesmos hashes, o mesmo
  digest do VLM, a mesma versão do Ollama e o mesmo ambiente.
- `rodar --forcar` move o selo, os resultados e o cache de localização para `arquivo_<inicio>/` e
  mede do zero.
- `relatorio` recusa hash diferente do selo, exceto o do próprio script, a menos que se passe
  `--aceitar-hash-diferente`, que é desvio declarado.
- Pré-requisitos: os do M9c (`ocr_m9c.md`, Como reproduzir), com o `qwen2.5vl:3b` no Ollama e o
  `tessdata` em `Base cliente/_m9c_ocr/tessdata`.
