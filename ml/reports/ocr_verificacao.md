# Verificação da leitura declarada: o display confirma o que o leiturista digitou? (M9b)

> **Escopo revisto pelo M9c (`ocr_m9c.md`, 2026-10-28).** O "inviável" abaixo vale para a
> verificação feita com o EasyOCR (probabilidades CTC do reconhecedor do EasyOCR, sobre recorte
> manual e foto inteira). O M9c mostrou que, nas mesmas 92 fotos, outros leitores tiram bem mais do
> display (votação VLM `qwen2.5vl:3b` + PP-OCRv4: 43,5% de acerto exato na leitura cega, contra 12,0%
> do EasyOCR no M9). A verificação da leitura declarada precisa ser reavaliada com o leitor do M9c.
> Isso **ainda não foi medido**: não há número de verificação com esses motores. Os números deste
> relatório ficam como estão, como registro do M9b.

Data: 2026-10-28. Código: `ml/src/mlinsp/verificacao.py` e `ml/scripts/m9b_verificacao.py`.
Mesmas 150 fotos e mesmo gabarito do spike M9 (`ocr_viabilidade.md`).

## Pergunta

O M9 respondeu "qual é a leitura?" (leitura cega) e deu 12% de acerto. O problema de negócio é
outro: o leiturista já declara o número (`posicao_lida`). A pergunta aqui é **"o display confirma
a leitura declarada?"**. Verificar é mais fácil que ler: tolera um dígito ambíguo (se o OCR hesita
entre 1 e 7 e o declarado tem 7, isso é compatível).

Saída por foto: `confirma`, `contradiz` ou `inconclusivo`, mais um score. O valor de negócio está
no `confirma`: é a fração das leituras que poderia ser validada sem olho humano. O `contradiz` só
serve se for raro nas leituras certas (falso alarme).

## Régua, declarada antes de medir

Viável se, nas 85 fotos em que o display bate com o declarado, o verificador **confirma pelo menos
50%**, com **falso "confirma" ≈ 0 nas divergências sintéticas não-compatíveis** (limite superior do
IC95% de no máximo 5%). Parcial se confirma entre 20% e 50% com o mesmo falso "confirma":
auto-valida uma fração pequena e não muda o processo. Inviável abaixo de 20% ou com falso
"confirma" acima disso.

Regras dos limiares, também fixadas antes de olhar o resultado:

- **Limiar de `confirma`**: o menor que dá **zero falso "confirma"** nas divergências sintéticas
  não-compatíveis (troca por dígito não-compatível, dígito a mais, dígito a menos, transposição)
  das fotos de seleção.
- **Limiar de `contradiz`**: o maior que deixa no máximo **5% das leituras certas** das fotos de
  seleção com score abaixo dele. Além do score, `contradiz` exige uma linha com cara de leitura
  (4 dígitos ou mais) e nenhuma linha compatível com o declarado pela regra de sete segmentos.
- **Seleção x medida**: validação cruzada em 2 dobras nas 85 (semente 2026). O limiar é escolhido
  em uma metade (42 ou 43 fotos, com as sintéticas delas) e medido na outra. Os números das 85 e
  das sintéticas são todos fora da dobra de seleção. Para as 7 discrepâncias e as 58 ilegíveis,
  que não entram na seleção, vale o limiar escolhido nas 85 inteiras.

Esta seção e a anterior foram gravadas no branch antes de rodar a medida: commit `c51bae8`
(`wip(m9b): regua e regras de limiar declaradas antes da medida`, 2026-10-28 09:07:39 -0300).
A extração das 150 fotos começou depois desse commit. O histórico do branch foi reescrito depois
da revisão para tirar leituras reais dos testes; a reescrita manteve a ordem e as datas dos
commits, e o hash acima é o novo.

**Os números deste relatório só devem ser citados fora do spike depois de uma revisão humana por
amostragem do gabarito.** O gabarito é o do M9, conferido pelo agente de IA (Claude) e não por um
integrante do grupo; a lista de revisão prioritária está em `ocr_viabilidade.md`, seção Gabarito.

## Veredito: inviável com o EasyOCR (recorte manual e foto inteira)

O escopo do "inviável" é o verificador medido aqui, construído sobre o EasyOCR. Ele não diz se a
verificação é inviável com outro leitor (ver a nota no topo sobre o M9c).

Pela régua acima, **a verificação com o EasyOCR não salva o OCR nestas fotos.** Com a regra declarada antes
(v1), o verificador **não confirma nenhuma** das 85 leituras certas: 0/85, IC95% 0% a 4,3%. O
melhor resultado de todas as variantes, obtido com uma correção de formato feita depois de ver o
resultado (v2, foto inteira), confirma **11/85 = 12,9%** (IC95% 7,4% a 21,7%) com 1 falso
"confirma" em 313 divergências sintéticas não-compatíveis. Contado por foto, que é a unidade
independente, isso é 1 das 85 fotos com algum falso "confirma" (1,2%, IC95% 0,2% a 6,4%). O IC
sobre as 313 (0,3%, IC95% 0,1% a 1,8%) trata as até 4 sintéticas de cada foto como
independentes e fica estreito demais (pseudo-replicação). É o mesmo
patamar do acerto exato do M9 (12,0%), e 8 das 11 também são confirmadas pela linha de base
discreta (alguma linha lida igual ao declarado), ou seja, são as fotos que o OCR já lia certo.

Mesmo escolhendo o limiar nas próprias 85 fotos (teto otimista), a cobertura só passa de 20% se
o verificador puder deixar passar 1% a 5% das divergências não-compatíveis; com 5% tolerado ela
fica em 26% a 32%, e o limite superior do IC95% não chega a 45% em nenhuma variante. Os 50% da
régua ficam fora de alcance.

O motivo é o mesmo do M9, visto por outro ângulo: **a massa de probabilidade do reconhecedor não
está perto da leitura certa.** Na mediana das 85, a forma mais provável do declarado é de 1,46
a 1,87 nat por caractere menos provável que a leitura gulosa, conforme a variante (v1 recorte
1,46; v1 foto 1,73; v2 recorte 1,70; v2 foto 1,87). O OCR vê outro número, com convicção. A tolerância a 1/7, 0/8 etc. só ajuda quando o OCR erra por um segmento, e o erro
típico aqui é de vários dígitos. Enquanto isso, um número errado às vezes coincide com o que o
OCR leu errado (por exemplo, o OCR perde um dígito e a perturbação "dígito a menos" remove o
mesmo dígito), e isso empurra o limiar de zero falso "confirma" para cima de quase todas as
leituras certas.

## Tabela principal

Validação cruzada em 2 dobras (limiar escolhido numa metade das 85, medido na outra). Taxas sobre
as 85 que batem e sobre as divergências sintéticas dessas mesmas fotos. Sintéticas
não-compatíveis: tipo não-compatível **e** número perturbado que não é compatível, por sete
segmentos, com o que o display mostra (313 das 330; ver "Sintéticas compatíveis pelo display").
"Por foto": fotos com pelo menos uma sintética não-compatível confirmada, n = 85.

| Verificador | Confirma nas 85 | IC95% | Contradiz nas 85 (falso alarme) | Falso "confirma", sintéticas não-compatíveis (n = 313) | Idem, por foto (n = 85) | Contradiz, sintéticas não-compatíveis |
| --- | --- | --- | --- | --- | --- | --- |
| v1 CTC, recorte (regra declarada) | 0/85 = 0,0% | 0–4,3% | 0,0% | 0/313 | 0/85 (0–4,3%) | 2,2% |
| v1 CTC, foto inteira (regra declarada) | 0/85 = 0,0% | 0–4,3% | 3,5% | 0/313 | 0/85 (0–4,3%) | 6,1% |
| v2 CTC, recorte (a posteriori) | 5/85 = 5,9% | 2,5–13,0% | 0,0% | 2/313 | 2/85 (0,6–8,2%) | 2,9% |
| v2 CTC, foto inteira (a posteriori) | 11/85 = 12,9% | 7,4–21,7% | 4,7% | 1/313 | 1/85 (0,2–6,4%) | 6,4% |
| Discreto, recorte (linha de base) | 9/85 = 10,6% | 5,7–18,9% | 52,9% | 4/313 | 4/85 (1,8–11,5%) | 73,8% |
| Discreto, foto inteira (linha de base) | 11/85 = 12,9% | 7,4–21,7% | 75,3% | 4/313 | 3/85 (1,2–9,9%) | 88,5% |

Linhas de base sem score: "confirma" se alguma linha lida é exatamente uma forma do display do
declarado; "contradiz" se há linha com 4+ dígitos e nenhuma compatível. Não têm limiar, então
não dependem de seleção. Com a regra v2, o discreto da foto inteira cai para 0/313 falso
"confirma" e mantém 11/85.

Leitura da tabela:

- **Nenhuma variante chega perto de 50%.** A única que passa de 10% com falso "confirma" perto
  de zero é a v2 na foto inteira, escolhida depois de ver o resultado.
- **O `contradiz` do CTC não carrega informação.** Ele dispara em 0% a 5% das leituras certas e em
  2% a 7% das erradas: quase a mesma taxa. O discreto dispara muito mais nas erradas (73% a 89%),
  mas também em 53% a 75% das certas, porque o OCR lê outro número na maior parte das fotos.
- **Recortar o display à mão não ajuda**, como no M9: o recorte fica igual ou abaixo da foto
  inteira em todas as linhas.

## Divergências sintéticas por tipo

Uma perturbação de cada tipo por foto das 85 (semente 2026, `random.Random("2026-<id>-<tipo>")`).
O tipo não se aplica quando não há dígito para mexer: "dígito a menos" em leitura de 1 dígito,
"transposição" sem vizinhos diferentes, "troca compatível" sem par de sete segmentos. Daí os n
diferentes. "Detecta" = não confirma (a leitura vai para olho humano). Os n por tipo contam
todas as sintéticas do tipo, inclusive as 17 compatíveis pelo display.

| Tipo | n | v1 recorte: falso "confirma" | v2 foto: falso "confirma" | v2 foto: contradiz |
| --- | --- | --- | --- | --- |
| Troca por dígito não-compatível | 85 | 0 | 1 | 5 |
| Troca por dígito compatível (1/7, 0/8, ...) | 84 | 0 | 0 | 7 |
| Dígito a mais | 85 | 0 | 0 | 8 |
| Dígito a menos | 81 | 0 | 0 | 4 |
| Transposição | 79 | 0 | 0 | 5 |

A detecção é alta (quase tudo fica fora do `confirma`) porque quase nada é confirmado, nem as
leituras certas. Ela não mede poder de discriminação aqui.

## Discrepâncias reais (n = 7) e ilegíveis (n = 58)

Limiar escolhido nas 85 inteiras (essas fotos não entram na seleção). Com n = 7, isto é só relato.

| Grupo | n | v1 recorte: confirma / contradiz | v1 foto: confirma / contradiz | Discreto foto (v1): confirma / contradiz |
| --- | --- | --- | --- | --- |
| Discrepâncias reais | 7 | 0 / 2 | 0 / 1 | 1 / 6 |
| Ilegíveis (declarado contra foto ilegível) | 58 | 0 / 0 | 0 / 0 | 1 / 37 |

- Nenhuma discrepância real foi confirmada pelo verificador CTC: as 7 iriam para olho humano. Mas
  as 85 certas também iriam, então isso não é mérito.
- A regra de formato "casa decimal colada" (o declarado é o display com um dígito a mais no fim)
  sinalizou as **2 de 2** discrepâncias de formato (#11 e #17) nas duas variantes, e nenhuma das 5
  substantivas. n = 2: só indica que a regra discreta funciona quando o OCR lê o display certo.
- O único "confirma" do discreto numa discrepância é uma foto de declarado com 1 dígito: um
  dígito igual solto em alguma linha da foto bastava. Foi esse tipo de caso que motivou a v2 (abaixo).
- Nas 58 ilegíveis, o CTC não confirmou nenhuma (0%, IC95% 0% a 6,2%), que é o comportamento
  certo. O discreto confirmou 1 (de novo um declarado curto casando com uma linha curta).

## Teto otimista: limiar escolhido nas próprias 85

Quanto o verificador confirmaria se o limiar fosse escolhido nas mesmas fotos em que é medido,
tolerando uma fração de falso "confirma" nas 313 sintéticas não-compatíveis. É um teto, não uma
estimativa.

| Variante | Falso "confirma" tolerado | Confirma nas 85 | IC95% |
| --- | --- | --- | --- |
| v1 recorte | 0% / 1% / 5% | 0,0% / 12,9% / 29,4% | até 39,8% |
| v1 foto | 0% / 1% / 5% | 0,0% / 0,0% / 25,9% | até 36,1% |
| v2 recorte | 0% / 1% / 5% | 0,0% / 14,1% / 28,2% | até 38,6% |
| v2 foto | 0% / 1% / 5% | 11,8% / 23,5% / 31,8% | até 42,3% |

Tolerar 5% de leituras erradas auto-validadas já seria inaceitável para auditoria, e mesmo assim
a cobertura não chega a 50%.

A v2 foto com 0% tolerado confirma 10/85, uma a menos que as 11/85 da validação cruzada. A
diferença vem da variação do limiar entre as seleções: com as 85 inteiras, o limiar fica logo
acima da sintética de maior score das 313 (−0,157). Nas dobras, cada metade só vê as próprias
sintéticas: a metade que não contém a sintética de −0,157 escolhe −0,175. Medido na outra
metade, esse limiar deixa passar uma foto certa de score −0,169 e a própria sintética de −0,157,
que é o falso "confirma" da validação cruzada. Isso mostra
o quanto o limiar depende de um ou dois casos com n desse tamanho.

## Como o verificador funciona

1. **Linhas.** O EasyOCR detecta as caixas de texto (CRAFT) e o reconhecedor (CRNN com CTC) dá,
   para cada caixa, a probabilidade de cada caractere em cada quadro, restrita a `0-9` e `.`. O
   código reproduz o `readtext` do EasyOCR 1.7 (mesma allowlist do M9, segunda passada com
   contraste) e só guarda a matriz em vez da string; a leitura gulosa saiu idêntica à do
   `readtext` em 20 de 20 recortes (`m9b_verificacao.py conferir-extracao`). No recorte, a
   imagem inteira do recorte entra também como uma linha. Caixas inclinadas (`free_list`) ficam
   de fora.
2. **Formas do display.** O declarado normalizado (sem zeros à esquerda) vira as strings que o
   display pode mostrar: zeros à esquerda até 6 posições e o código de registro `03` colado na
   frente. Display de duas linhas (Elster): cada linha é avaliada e vale a melhor.
3. **Score.** Para cada linha, `s = (log P(melhor forma) − log P(leitura gulosa)) / n_caracteres`,
   com `log P` pela verossimilhança CTC (soma sobre alinhamentos, decodificação restrita ao
   declarado). `s ≈ 0` quando o declarado é tão provável quanto o que o OCR leu; cai quando o OCR
   vê outro número. O score da imagem é o maior `s` entre as linhas.
4. **Regras de sete segmentos.** Pares compatíveis: os que diferem em 1 segmento (0/8, 1/7, 3/9,
   5/6, 5/9, 6/8, 8/9) mais 3/8 e 0/3, vistos ambíguos na conferência do M9. Uma linha é
   compatível com o declarado se tem o comprimento de uma forma do display e toda diferença é um
   desses pares.
5. **Decisão.** `confirma` se score ≥ limiar de confirma; `contradiz` se score ≤ limiar de
   contradiz, há linha com 4+ dígitos e nenhuma linha é compatível; senão `inconclusivo`.
   Limiares pelas regras declaradas no início.

Tempo, CPU Apple M5 com 1 thread, sem a carga do modelo, medido na primeira extração com a
máquina ociosa: recorte 0,08 s por foto (p95 0,17 s), foto inteira 0,67 s (p95 1,13 s). A
reextração depois da revisão (cache com chave nova) rodou com a máquina carregada (load average
perto de 31) e registrou 0,48 s e 4,2 s; os resultados de OCR são os mesmos, só o tempo muda.
Cada declarado adicional custa só o CTC, sem rodar a rede.

## Sintéticas compatíveis pelo display

A regra declarada contava como não-compatível todo caso de troca por dígito não-compatível, dígito
a mais, dígito a menos ou transposição. Mas 17 das 330 dão um número compatível, por sete
segmentos, com o que o display mostra: 9 transposições (por exemplo, trocar de lugar um 1 e um 7
vizinhos), 4 dígitos a mais (um 8 inserido onde o display tem um zero à esquerda) e 4 dígitos a
menos. Não dá para exigir que o verificador as barre, então saíram dos negativos: a seleção do
limiar e as taxas de falso "confirma" usam as 313 restantes. Nenhuma das 17 tinha sido
confirmada, os limiares escolhidos não mudaram e as taxas de confirma nas 85 também não. **O
veredito não muda.**

## Limitações e desvios do plano

- **A v2 é a posteriori.** A regra declarada (v1) aceitava que um declarado de 1 ou 2 dígitos
  casasse com uma linha curta solta na foto, e com a regra de zero falso "confirma" isso bastou para levar o limiar
  acima de todas as leituras certas. Depois de ver isso, a v2 passou a exigir que a forma do
  display tenha pelo menos 4 posições (a mesma regra `MIN_DIGITOS` do M9). A v2 foi escolhida
  olhando estas fotos, então os números dela são otimistas. O veredito não muda com ela.
- **Seleção e medida nas mesmas 85 fotos, em dobras.** Cada dobra de seleção tem 42 ou 43 fotos
  (e as sintéticas delas). Com tão poucos negativos, o limiar de "zero falso confirma" depende de
  um ou dois casos, e muda entre dobras (v2 recorte: 0 numa dobra, −0,08 na outra). É por isso que
  a v2 recorte confirma 5 fotos na validação cruzada e 0 com o limiar das 85 inteiras.
- **As sintéticas não são independentes:** 5 perturbações da mesma foto compartilham a imagem.
  O IC de Wilson sobre n = 313 trata como independentes e fica estreito demais; por isso as
  tabelas trazem também a contagem por foto (n = 85).
- **Uma perturbação por tipo e por foto.** Com outra semente os números mudam um pouco; a
  conclusão não depende disso, porque o gargalo é a cobertura nas leituras certas.
- **n = 7 discrepâncias reais**, 2 de formato e 5 substantivas: relato, não estimativa.
- **Eletromecânico com n = 9** (ciclômetro), nenhum confirmado. A compatibilidade de rolete em
  transição (dígito n com n+1) não foi implementada.
- **Sem treino.** Por escopo, o verificador usa o EasyOCR de prateleira. Um reconhecedor treinado
  nestes displays mudaria o score, mas o M9 já mostrou que 39% das fotos marcadas como legíveis
  têm dígito que nem a leitura ampliada resolve.
- **Gabarito conferido por IA**, não por pessoa (ver o aviso no início).

## Recomendação

1. Não usar o OCR, nem na forma de verificação, como auto-validação com estas imagens. O
   resultado reforça o pedido do M9: fotos na resolução original do aparelho.
2. A regra discreta de formato (casa decimal colada) e as formas do display (zeros à esquerda,
   código `03`) são baratas e ficam prontas para quando houver imagem melhor: o verificador roda
   o mesmo script, e o custo por declarado adicional é desprezível.
3. Com fotos maiores, repetir esta medida antes do M9 inteiro: verificar continua sendo a
   pergunta de negócio certa, e é a que deve chegar a 50% primeiro.

## Como reproduzir

```bash
cd ml
uv sync --group ocr --group dev
export M9_BASE="../Base cliente"                       # fotos (fora do git)
export M9_GABARITO="../Base cliente/_m9_ocr/ocr_gabarito.csv"
uv run --group ocr python scripts/m9b_verificacao.py conferir-extracao   # 20/20 iguais ao readtext
uv run --group ocr python scripts/m9b_verificacao.py extrair             # ~2 min, retoma se cair
uv run --group ocr python scripts/m9b_verificacao.py avaliar
```

`extrair` guarda as matrizes por foto em `ml/artifacts/m9b_linhas/` (fora do git), com a chave
`<id_amostra>_<hash do recorte e da versão do EasyOCR>`: mudou a caixa ou o EasyOCR, a foto é
extraída de novo. Foto com imagem inválida é pulada com aviso, e o `avaliar` avisa quantas ficaram
de fora. `avaliar`
grava os agregados versionados `reports/ocr_verificacao_metricas.csv` (todas as taxas, por
regra, variante, método, grupo e tipo), `reports/ocr_verificacao_limiares.csv` (limiares por
dobra) e `reports/ocr_verificacao_teto.csv`, e o resultado por foto
`reports/ocr_verificacao_por_foto.csv`, que tem leitura real e fica fora do git.
