# Protocolo: o pipeline do M9c contra o gabarito humano cego v2 (pré-registro)

Data: 2026-11-07. Escrito **antes** de qualquer execução de OCR nas fotos do gabarito v2. O selo da
execução (`Base cliente/_ocr_gabarito_v2/selo.json`, fora do git) guarda o sha256 deste arquivo, do
script, dos módulos de OCR, das finalistas e dos CSVs do gabarito, o commit base e o digest do VLM no
Ollama. O relatório (`ocr_gabarito_v2.md`) confere esses hashes. Qualquer mudança depois da primeira
medida vira desvio declarado no relatório.

## Pergunta

O M9c mediu 40/92 = 43,5% de acerto exato com a votação VLM + PP-OCRv4 + Tesseract. As 92 fotos não
eram virgens (usadas no M9 e no M9b, e decisões do M9c vieram de olhá-las) e o gabarito foi conferido
com ajuda de IA. O gabarito v2 é o primeiro 100% humano e cego: o rotulador nunca viu a leitura
declarada. Perguntas:

1. **O acerto do M9c se sustenta** em fotos novas com gabarito humano cego?
2. **O que o produto mostraria.** O OCR só gera um badge na fila "confirmar leitura" (confere /
   dígitos diferentes / não leu), comparando a leitura do OCR com a declarada pelo leiturista. Quando o
   badge diz "confere", com que frequência o humano leu diferente do declarado (falso conforto)? Quando
   diz "dígitos diferentes", com que frequência a divergência é real?
3. **Quanto o leiturista declara diferente do que o humano lê** nas fotos legíveis (o número de valor
   do produto).

## Pipeline: congelado

As cinco finalistas de `ml/reports/ocr_m9c_finalistas.json`, como estão no commit base
`0162401` (branch `exp/m9c-ocr`), só com **localização automática** (produção não tem recorte manual):

| Finalista | O que é |
| --- | --- |
| F4 votação (**principal**) | maioria entre VLM `qwen2.5vl:3b` (foto inteira 2×), PP-OCRv4 só-rec na caixa do CRAFT e Tesseract `eng` psm 6; empate e voto entre duas vão para o VLM |
| F3 VLM | `qwen2.5vl:3b`, foto inteira 2×, prompt fixo, temperatura 0, semente 0 |
| F2 PP-OCRv4 | só-rec sobre a caixa do CRAFT (EasyOCR), sem pré-processamento |
| F5 PP-OCRv4 | idem, com 2×, blur e deskew |
| F1 Tesseract | `eng` psm 6 sobre a caixa do PP-OCRv4, com o pré-processamento da finalista |

Nenhum parâmetro de localização, pré-processamento, motor, prompt, regra de 4 a 7 dígitos ou votação
muda depois de ver qualquer resultado. O código roda pelas funções do `m9c_ocr.py`
(`localizar_todas`, `executar`, `rodar_pipeline`) e de `ocr_motores` sem alteração.

Duas coisas novas, só de medida, que não mudam a decisão do pipeline:

- **Leitura bruta da votação.** `ocr_motores.votar` devolve a leitura normalizada (sem zeros à
  esquerda). Para medir o acerto com zeros, o script pega o texto bruto (parte inteira, só dígitos)
  do primeiro pipeline, na ordem de prioridade, cuja leitura normalizada é a vencedora. A normalização
  desse texto é idêntica à saída de `votar` (teste automatizado).
- **Aquecimento.** Uma chamada ao VLM numa imagem sintética antes de cronometrar, para a carga do
  modelo no Ollama não cair no tempo da primeira foto.

Tudo em série (1 processo, 1 thread de CPU por motor, `OMP_THREAD_LIMIT=1`); o VLM roda no Metal.
Uma execução interrompida (queda, sono da máquina) retoma do cache por (pipeline, foto), só se os
hashes do selo forem os mesmos; o selo conta as retomadas. Execução concluída não roda de novo sem
`--forcar`.

## Conjunto

- **Piloto adjudicado:** `_rotulador_v2/piloto/saida_adjudicada/piloto_consolidado.csv` (200 fotos).
- **Principal:** `_rotulador_v2/principal/rotulos_v2/davi_melo/principal.csv` (500 fotos, esquema v2.2,
  um rotulador).
- **Entra no OCR:** toda foto com display (`cena` digital ou eletromecanico), legível ou não. As
  contagens antes de rodar: 504 com display (piloto 145, principal 359), das quais 287 legíveis com
  leitura (piloto 86, principal 201) e 217 ilegíveis com display. Sem display (196) não roda.
- **Rótulo:** a leitura humana (só a parte inteira da leitura de consumo, zeros à esquerda mantidos,
  sem código de função).
- **Leitura declarada:** `Posicao do medidor lida` nos `BaseExtracao_*.csv` dos lotes, casada pelo
  nome da foto (mesma leitura do M9/M9c, `m9_ocr._ler_csvs`). Declarada vazia, `NA` ou sem dígito fica
  fora das métricas que usam a declarada (contagem reportada).
- **Exclusão:** foto que esteja no dev do M9c, no gabarito do M9, no cache de localização do M9c ou em
  qualquer CSV de `_m9_ocr/` e `_m9c_ocr/` sai do conjunto e é reportada. Conferido antes de rodar:
  interseção zero.

## Métricas (todas com IC de Wilson 95%)

**1. Acerto exato nas legíveis** (n = 287), para cada finalista:

- `exato`: parte inteira sem zeros à esquerda, a métrica do M9/M9c (`ocr.comparar`);
- `exato_zeros`: dígitos da parte inteira do OCR idênticos à leitura humana, zeros incluídos;
- também `ultimos4` e "sem leitura".

Cortes: total; por cena (digital × eletromecânico); por lote; por conjunto (piloto × principal).
Corte exploratório: `quadro` (o rotulador marcou se o quadro do detector mostrado no app estava certo,
errado ou ausente; o detector do app não é a caixa do CRAFT usada pela F2, então o corte é só
indicativo).

**Régua (a do M9, no `exato` da F4 nas legíveis):** ≥ 40% vale investir; 20% a 40% zona cinzenta;
< 20% inviável **com o que foi testado**.

**2. Abstenção.** Nas legíveis, a taxa de "não leu" (nenhuma leitura de 4 a 7 dígitos). Nas
ilegíveis com display (n = 217), a taxa em que o OCR devolve número mesmo assim (risco de badge sem
base), também por motivo de ilegibilidade.

**3. Badge** (o que o produto mostraria), com a F4. Para cada foto, OCR × declarada:

- `confere`: leitura do OCR normalizada igual à declarada normalizada;
- `digitos_diferentes`: o OCR leu e difere;
- `nao_leu`: o OCR não devolveu leitura.

A declarada é guardada como número (sem zeros à esquerda), então o badge compara sem zeros. Nas
legíveis, cruzado com humano × declarada (igual / diferente, sem zeros): tabela 3 × 2. Derivadas:

- **falso conforto** = P(humano ≠ declarada | badge confere);
- **valor preditivo do alerta** = P(humano ≠ declarada | badge dígitos diferentes);
- **sensibilidade do alerta** = P(badge dígitos diferentes | humano ≠ declarada);
- P(badge confere | humano = declarada).

Nas ilegíveis com display: a distribuição do badge (todo `confere` ou `digitos_diferentes` ali é
badge sem base humana). Mesma tabela também para F3 e F2, como secundária.

**4. Humano × declarada nas legíveis.** Taxa de divergência e tipo, sem zeros à esquerda: igual;
só o último dígito; um dígito que não é o último; dois ou mais dígitos (mesmo comprimento); tamanho
diferente. Cortes por cena e por conjunto. Só contagens e taxas.

**5. Tempo por foto por motor:** p50 e p95 de cada localizador (detector PP-OCRv4 e CRAFT na foto
inteira) e de cada finalista (incluindo a localização que usa). Carga da máquina (load average)
registrada no início e no fim.

**6. Repetição do 40/92.** As mesmas finalistas, com localização automática, de novo nas 92 fotos do
teste do M9c, numa pasta nova (cache de localização novo). Reporta lado a lado o acerto de agora e o
do M9c contra `leitura_conferida`, e quantas fotos tiveram exatamente a mesma saída.

**Secundário, sem IC:** estimativa ponderada para o pool (peso = N da célula lote × categoria
prevista no pool / n rotulado de piloto + principal na célula, a mesma célula do `peso_unido` do
rotulador) do acerto exato da F4 e da divergência humano × declarada. A amostra reforça sem display e,
no principal, eletromecânico; o número principal é o da amostra, sem peso.

## Dados reais fora do git

Leitura humana, declarada e do OCR, resultados por foto, caches e o selo ficam em
`Base cliente/_ocr_gabarito_v2/`. Versionados só agregados (contagens e taxas). Os testes usam valores
sintéticos de 7 dígitos conferidos contra as leituras reais. Antes de entregar, varredura do diff
contra todas as leituras (humana, declarada e do OCR).
