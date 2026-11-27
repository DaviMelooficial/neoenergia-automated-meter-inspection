# Varredura de OCR antes do veredito (marco M9c)

Data: 2026-10-28. Protocolo pré-registrado em `ml/reports/ocr_m9c_protocolo.md` (commit `daeeafe`,
antes de qualquer medida). Código: `ml/src/mlinsp/ocr_pre.py` (pré-processamentos),
`ml/src/mlinsp/ocr_motores.py` (motores e localização) e `ml/scripts/m9c_ocr.py` (dev, teste,
relatório). Agregados versionados: `ocr_m9c_busca.csv`, `ocr_m9c_dev.csv`, `ocr_m9c_teste.csv`,
`ocr_m9c_erros.csv`, `ocr_m9c_erros_tipo.csv` e `ocr_m9c_finalistas.json`. A lista do dev, os
resultados por foto e os caches ficam fora do git, em `Base cliente/_m9c_ocr/`.

**Os números do teste só devem ser citados fora deste relatório depois de uma revisão humana por
amostragem do gabarito.** O gabarito das 92 fotos (`leitura_conferida`) foi conferido pelo agente de
IA no M9, não por um integrante do grupo (ver `ocr_viabilidade.md`, seção Gabarito).

## Pergunta

O M9 e o M9b chamaram o OCR de "inviável na resolução atual" com 12% de acerto exato. Só tinham
testado uma receita fixa de Tesseract (0% até com recorte manual) e o EasyOCR sem pré-processamento.
A pergunta do M9c: **com um espaço razoável de localização, pré-processamento e motores, quanto se lê
do display a 360×480?**

## Veredito: o "inviável" do M9 caiu; o melhor pipeline fica no limiar de "vale investir"

A melhor finalista, uma **votação entre o VLM `qwen2.5vl:3b` (foto inteira 2×), o PP-OCRv4 sobre
a caixa do detector CRAFT e o Tesseract** (na prática, VLM com fallback para o PP-OCRv4; ver
Desenvolvimento), acerta **40 das 92 leituras: 43,5% (IC95% 33,8% a
53,7%)**, com localização automática, sem recorte manual. O mesmo conjunto de 92 fotos deu 12,0%
(IC95% 6,8% a 20,2%) no melhor pipeline do M9. Os intervalos não se tocam.

Pela régua do M9, a estimativa pontual está na faixa "vale investir" (≥ 40%), mas o limite inferior
do IC (33,8%) está na zona cinzenta. Leitura honesta: **OCR nestas fotos não é inviável; está na
fronteira entre zona cinzenta e "vale investir", e a próxima alavanca (reconhecedor treinado, abaixo)
tem motivo para ser testada.** O VLM sozinho faz 35,9% (IC95% 26,8% a 46,1%), zona cinzenta.

Três ressalvas mudam o peso do número:

1. **O teste é o subconjunto favorável.** As 92 são as fotos que os rotuladores do Lab 2 marcaram como
   legíveis, que a heurística de nitidez V0 manteve e cujos dígitos a conferência leu com segurança.
   Contando as 150 sorteadas no M9 (as 58 ilegíveis como erro), a votação fica em 40/150 = 26,7%
   (IC95% 20,2% a 34,3%). Em produção entra também foto ilegível; o número de produção é menor e
   depende da triagem de qualidade (M5/M7) que vem antes.
2. **O gabarito foi conferido por IA** e precisa da revisão humana já pedida no M9.
3. **O VLM erra com convicção.** Ele responde algo em 80% das fotos (74 de 92) e erra 41 dessas 74.
   Para auditoria, a saída serve como segunda leitura a comparar com o declarado, não como verdade.

### O que foi testado

| Eixo | Testado | Onde |
| --- | --- | --- |
| Localização | caixa do detector PP-OCRv4 (RapidOCR), caixa do detector CRAFT (EasyOCR), heurística de contorno, recorte manual do gabarito (só no teste) | dev e teste |
| Pré-processamento | canal (cinza, maior contraste), escala 0,5× a 4× (AREA/CUBIC/LANCZOS), CLAHE 0/2/4, denoise (gauss, bilateral, NL-means), unsharp, deskew, correção de itálico, binarização (Otsu, adaptativa gaussiana e média, Sauvola, Niblack), inversão automática, morfologia (fechamento vertical, horizontal, ambos, dilatação) | busca aleatória de 60 configurações por motor + passo guloso |
| Tesseract 5.5.3 | psm 6/7/8/13, whitelist de dígitos, modelos `eng`, `ssd`, `ssd_int`, `7seg` (tessdata_ssd) e `letsgodigital` (legado, oem 0) | 329 pipelines no busca |
| `ssocr` 2.25.1 | 5 conjuntos de opções (`-T`, `-t 40/55`, `-C`, `-c digits`, `remove_isolated`) sobre pré-processamento binarizado | 93 pipelines no busca |
| PP-OCRv4 mobile (RapidOCR/ONNX) | foto inteira (det+rec), recorte só-rec, det+rec no recorte com margem | 97 pipelines no busca |
| EasyOCR 1.7 | foto inteira, recorte com e sem pré-processamento | 55 pipelines no busca |
| VLM `qwen2.5vl:3b` (Ollama) | prompt fixo; foto inteira 1× e 2×, recorte justo 3×, recorte com contexto 2× | 4 variantes no busca |
| Votação | maioria de 3 entre os 2 melhores de cada família no dev (todas as combinações) | dev |

### O que não foi testado, e por quê

- **`qwen3-vl:4b`.** A tag instalada é a variante "thinking". O Ollama 0.32.7 ignora `think: false`
  para ela, e o modelo passou de 1.500 tokens de raciocínio sem dar resposta, levando minutos por
  foto. Uma tag instruct (ou um VLM maior, como o `qwen2.5vl:7b`) não estava instalada e não foi
  baixada.
- **PaddleOCR nativo.** O PP-OCRv4 entrou pelo RapidOCR, que roda os mesmos pesos det e rec
  exportados para ONNX, sem o classificador de ângulo. Os modelos server, o PP-OCRv5 e o ajuste fino
  do Paddle ficaram de fora.
- **TrOCR e PARSeq** (opcionais no pedido): sem tempo na máquina compartilhada.
- **Treino de qualquer modelo**, inclusive o LSTM do Tesseract nestes displays. Plano abaixo.
- **Prompt do VLM:** um único prompt fixo, por decisão de protocolo. Variar o prompt é outro eixo.

## Protocolo

**Teste (uma vez).** As 92 fotos do gabarito do M9 com `leitura_conferida` (83 digitais, 9
eletromecânicas; 85 conferem com o CSV e 7 divergem). Rótulo: o que o display mostra. As
finalistas foram commitadas em `ocr_m9c_finalistas.json` (commit `c9e410c`) antes do teste. O
script recusa rodar o teste sem esse arquivo e recusa rodar de novo sem `--forcar`. Esse mecanismo
não garante execução única: `teste --forcar` regrava o selo e não mede de novo, então o selo sozinho
não prova quantas vezes o teste rodou. A execução única é comprovada pelo log e pelo selo (fora do git): o
log do teste começa com 0 fotos no cache de localização (92 pendentes), e o selo marca
2026-10-28 13:29:56 com `forcado: false`.

**Desenvolvimento (seleção).** O rótulo é fraco: `posicao_lida`, o valor declarado pelo leiturista.
Comparar com o declarado é circular para avaliar, mas serve para escolher configuração. O pool tem
10.109 fotos fora das 150 do gabarito, com um medidor, leitura numérica e diferente de `0`. Cena e
legibilidade vêm da maioria do Lab 2 onde há rótulo humano (151 fotos do pool) e do modelo
`qualidade@v1` nas demais (legível = p ≥ 0,8). Sorteio com semente 2027: 240 digitais e 80
eletromecânicas, cota por lote proporcional ao pool, sha256 da lista
`fea2dd05…bce7c3408`.

| | 030726 | 200526 | 210526 | 220526 | Total |
| --- | --- | --- | --- | --- | --- |
| Digital, busca | 30 | 31 | 30 | 29 | 120 |
| Digital, resto | 32 | 28 | 30 | 30 | 120 |
| Eletromecânico, busca | 7 | 9 | 11 | 13 | 40 |
| Eletromecânico, resto | 10 | 11 | 11 | 8 | 40 |

Etapas: busca aleatória no subconjunto **busca** (160 fotos), passo guloso (um eixo por vez) a
partir das melhores, variantes de motor (psm, modelo, opções do ssocr), e as 5 melhores de cada
família com cada localizador no **dev inteiro** (320). As finalistas saem do dev inteiro.

**Métricas.** As do M9 (`ocr.comparar`: parte inteira, sem zeros à esquerda): acerto exato, acerto
dos últimos 4 dígitos e "sem leitura", com IC de Wilson 95%. CER = soma das distâncias de edição
dividida pela soma dos comprimentos do rótulo, com IC por bootstrap de fotos (2.000 reamostras),
porque os caracteres de uma mesma foto não são independentes. Latência por foto em 1 thread de CPU;
o VLM roda no Metal via Ollama.

**Régua (a do M9).** ≥ 40% de acerto exato: vale investir. 20% a 40%: zona cinzenta. < 20%: inviável
com o que foi testado.

## Desenvolvimento

Dev inteiro (n = 320, rótulo fraco), melhor pipeline de cada família:

| Família | Melhor pipeline | Exato | IC95% | Últimos 4 | CER | Sem leitura |
| --- | --- | --- | --- | --- | --- | --- |
| VLM | `qwen2.5vl:3b`, foto inteira 2× | 29,1% | 24,4% a 34,3% | 36,2% | 0,46 | 22,2% |
| PP-OCRv4 | caixa do CRAFT, só-rec, sem pré-processamento | 22,5% | 18,3% a 27,4% | 30,3% | 0,64 | 40,3% |
| PP-OCRv4 | foto inteira (det+rec) | 17,2% | 13,4% a 21,7% | 23,8% | 0,72 | 9,7% |
| EasyOCR | foto inteira (o pipeline do M9) | 9,7% | 6,9% a 13,4% | 13,8% | 0,73 | 12,2% |
| Tesseract | caixa do PP-OCRv4, `eng` psm 6, contraste, 0,5×, CLAHE, bilateral, deskew | 1,9% | 0,9% a 4,0% | 4,4% | 0,93 | 82,5% |
| ssocr | caixa do PP-OCRv4, 1,5×, CLAHE, bilateral, Sauvola, `-T -c digits remove_isolated` | 0,3% | 0,1% a 1,8% | 0,3% | 0,99 | 98,1% |
| Votação | VLM + PP-OCRv4 (CRAFT) + Tesseract | 31,6% | | | | |

A votação (F4) segue `ocr_motores.votar`: maioria entre as leituras **não vazias**, empate para a
que vem primeiro na ordem VLM, PP-OCRv4, Tesseract. Com uma leitura vazia, o voto é entre duas, e
duas leituras diferentes empatam a favor do VLM. Na prática a F4 é **"VLM, com fallback para o
PP-OCRv4 quando o VLM não responde"**: o Tesseract (82% sem leitura) quase nunca vota. No teste, a
saída da F4 difere dessa regra simples em 2 das 92 fotos (uma em que o Tesseract concorda com o
PP-OCRv4 contra o VLM e uma em que só ele leu algo; contagem feita fora do `m9c_ocr.py`, sobre
`teste_por_foto.csv`). O efeito líquido do Tesseract é zero: na primeira ele troca um acerto do VLM
por erro, na segunda dá o acerto, e a regra simples também faria 40/92.

Separado por cena, o VLM fez 32,1% nas digitais (n = 240) e 20,0% nas eletromecânicas (n = 80); o
PP-OCRv4 com caixa do CRAFT, 25,0% e 15,0%.

O que o dev ensinou:

1. **A localização pesa mais que o pré-processamento.** O mesmo PP-OCRv4 só-rec vai de 2,8%
   (caixa da heurística de contorno) a 16,6% (caixa do próprio detector PP-OCRv4) e a 22,5% (caixa do
   CRAFT). A caixa do CRAFT é a do texto que o EasyOCR leu com 4 a 7 dígitos, a mais alta, e por
   isso tende a cair na linha da leitura.
2. **No PP-OCRv4 só-rec, o pré-processamento empata com a identidade; binarização e morfologia
   derrubam os dois neurais.** Acertos no subconjunto busca (n = 160), identidade × melhor
   pré-processamento: 27 × 28 na caixa do CRAFT (a melhor variante amplia 2×, aplica blur e deskew),
   23 × 21 na caixa do PP-OCRv4 e 3 × 4 na caixa do contorno. É empate prático, não ganho. O EasyOCR
   não tem identidade medida sobre a caixa do CRAFT (só variantes com pré-processamento, melhor 15);
   na caixa do PP-OCRv4 o pré-processamento subiu de 5 para 8. Na mesma caixa (a do PP-OCRv4), binarização
   ou morfologia levam o EasyOCR de 8 para no máximo 2 e o PP-OCRv4 só-rec de 21 para no máximo 13;
   na caixa do CRAFT nenhum pipeline binarizado foi medido. A
   exceção é o PP-OCRv4 com det+rec dentro do recorte, o modo mais fraco: lá a melhor variante
   (Niblack com fechamento) faz 16 contra 8 da identidade, ainda bem abaixo do só-rec. Contagens
   tiradas dos resultados por foto do busca, fora do git; `ocr_m9c_busca.csv` traz só o topo.
3. **Tesseract e ssocr não leem estes displays**, com qualquer pré-processamento, psm ou modelo. O
   melhor por modelo no busca: `eng` 1,9%, `ssd` 1,9%, `7seg` 1,2%, `ssd_int` 1,2%, `letsgodigital`
   0%. A receita do M9 (`ocr.preparar_tesseract`) deu 0% nos três modelos testados com ela. O
   problema não era só configuração: os dígitos têm de 15 a 20 px de largura, a fonte de sete
   segmentos varia entre fabricantes e há reflexo. O Tesseract devolve sequências de 1 a 3 dígitos ou
   nada (82% sem leitura válida).
4. **O VLM precisa de contexto.** O recorte justo (3×) derruba o `qwen2.5vl:3b` para 4,4% no busca;
   o recorte com 60% de margem fica em 10,6%; a foto inteira, em 27,5% (1×) e 28,1% (2×).

## Teste (n = 92, uma execução)

| Finalista | Localização | Exato | IC95% | Últimos 4 | CER | Sem leitura | Latência p50 / p95 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| F4 votação (VLM + PP-OCRv4 + Tesseract) | automática | **40/92 = 43,5%** | **33,8% a 53,7%** | 55,4% | 0,29 | 4,3% | 6,8 / 7,8 s |
| F4 votação | recorte manual | 33/92 = 35,9% | 26,8% a 46,1% | 48,9% | 0,35 | 10,9% | 5,7 / 6,5 s |
| F3 VLM `qwen2.5vl:3b`, foto 2× | foto inteira | 33/92 = 35,9% | 26,8% a 46,1% | 45,7% | 0,40 | 19,6% | 5,6 / 6,4 s |
| F5 PP-OCRv4 (CRAFT, 2×, blur, deskew) | automática | 26/92 = 28,3% | 20,1% a 38,2% | 34,8% | 0,56 | 30,4% | 0,48 / 0,72 s |
| F2 PP-OCRv4 só-rec, caixa do CRAFT | automática | 25/92 = 27,2% | 19,1% a 37,0% | 35,9% | 0,57 | 31,5% | 0,46 / 0,70 s |
| F2 PP-OCRv4 só-rec | recorte manual | 12/92 = 13,0% | 7,6% a 21,4% | 25,0% | 0,65 | 51,1% | 0,01 / 0,02 s |
| F5 PP-OCRv4 (2×, blur, deskew) | recorte manual | 12/92 = 13,0% | 7,6% a 21,4% | 27,2% | 0,61 | 46,7% | 0,02 / 0,03 s |
| F1 Tesseract `eng` psm 6 | automática | 3/92 = 3,3% | 1,1% a 9,2% | 3,3% | 0,93 | 82,6% | 0,69 / 1,06 s |
| F1 Tesseract `eng` psm 6 | recorte manual | 1/92 = 1,1% | 0,2% a 5,9% | 1,1% | 0,98 | 96,7% | 0,05 / 0,08 s |

Por cena:

| Finalista (localização automática) | Digital (n = 83) | IC95% | Eletromecânico (n = 9) | IC95% |
| --- | --- | --- | --- | --- |
| F4 votação | 34 = 41,0% | 31,0% a 51,7% | 6 = 66,7% | 35,4% a 87,9% |
| F3 VLM | 26 = 31,3% | 22,4% a 41,9% | 7 = 77,8% | 45,3% a 93,7% |
| F2 PP-OCRv4 (CRAFT) | 25 = 30,1% | 21,3% a 40,7% | 0 = 0% | 0% a 29,9% |
| F1 Tesseract | 3 = 3,6% | 1,2% a 10,1% | 0 = 0% | 0% a 29,9% |

A latência inclui a localização. Os p50 são de uma execução em série, em 1 thread de CPU, numa máquina
com outro treino rodando (load average entre 40 e 85 durante o M9c); servem para ordem de grandeza. O
VLM leva cerca de 5,6 s por foto no Metal com a máquina carregada (1,5 s medido com ela ociosa, numa
foto do pool). Os 0,46 s do PP-OCRv4 são quase todos do detector CRAFT na foto inteira.

Seleção versus teste: as finalistas fizeram no teste mais do que no dev (votação 31,6% → 43,5%;
VLM 29,1% → 35,9%; PP-OCRv4 22,5% → 27,2%). É o esperado. O teste é mais legível que o dev
(conferência humana contra modelo de qualidade), e o rótulo fraco do dev tem ~7,6% de divergência
com o display. A ordem entre as famílias se manteve.

## Análise de erros

**Recorte manual não é teto.** O protocolo tratava o recorte manual como teto da localização, e ele
saiu pior que a caixa automática em todos os reconhecedores (PP-OCRv4: 13,0% contra 27,2%). A caixa
do gabarito foi marcada numa grade de 40 px com 10% de margem. Ela inclui o código `03` do LCD, a
unidade e às vezes a segunda linha do Elster. Com isso o reconhecedor devolve 8 ou mais dígitos, e a
regra de 4 a 7 dígitos descarta a leitura (51% sem leitura no recorte manual, contra 32% na caixa do
CRAFT). A caixa do detector cerca só a linha de dígitos. O teto de localização continua sem medida.

Tipo de resultado por foto (n = 92, localização automática):

| Finalista | Exato | 1 dígito trocado | 2+ trocados | Dígito a mais no fim | Outro comprimento | Sem leitura |
| --- | --- | --- | --- | --- | --- | --- |
| F4 votação | 40 | 11 | 8 | 1 | 28 | 4 |
| F3 VLM | 33 | 11 | 5 | 1 | 24 | 18 |
| F2 PP-OCRv4 (CRAFT) | 25 | 2 | 5 | 0 | 31 | 29 |
| F1 Tesseract | 3 | 1 | 4 | 0 | 8 | 76 |

- **Comprimento errado é o erro dominante** (28 de 52 erros da votação): dígito perdido ou a mais,
  zero à esquerda lido como 8, código `03` grudado, leitura da linha errada. Nos displays de duas
  linhas, o VLM às vezes lê a linha de baixo.
- **Trocas de um dígito** (11 na votação) seguem os pares de sete segmentos: 0→8 (4 vezes no VLM),
  6→5 (3), 8→6 (2), 4→9 (2), 1→2, 1→9 (`ocr_m9c_erros.csv`). São os mesmos pares que a conferência
  do M9 achou ambíguos a olho.
- **Leituras curtas falham.** Com 1 ou 2 dígitos significativos (8 fotos, display com muitos zeros à
  esquerda), a votação e o VLM acertam 0/8, e o PP-OCRv4, 1/8. Com 4 a 6 dígitos, a votação acerta de 45% a 63%.
- **Defeito marcado no Lab 2 não separa acerto de erro** com este n. Defeito pela maioria dos
  rotuladores do Lab 2, com a regra do Lab 2 (empate vira NA e a foto sai da comparação): na
  votação, reflexo 11/26 = 42,3% contra sem reflexo 28/61 = 45,9%; 5 fotos empatadas ficam fora.
  Contando os empates como "sem reflexo", fica 29/66 = 43,9%. Foco, tampa e enquadramento têm 3 a 5
  fotos marcadas cada. Contagem feita fora do `m9c_ocr.py`, com `mlinsp.dados.ler_rotulos` sobre
  `rotulador/saida/rotulos_consolidados.csv` e `teste_por_foto.csv`.
- **Eletromecânico:** o VLM acerta 7 das 9 (ciclômetro); os OCR de texto, nenhuma. Com n = 9, é
  indicativo.
- **Complementaridade:** VLM e PP-OCRv4 acertam juntos ou separados 49/92 = 53,3% (IC95% 43,1% a
  63,1%). Esse é o teto de um árbitro perfeito entre os dois; a votação chega a 40. Os dois
  concordam em só 13 fotos, das quais 9 estão certas.

## Comparação com M9 e M9b (mesmas 92 fotos)

| | Melhor resultado | IC95% |
| --- | --- | --- |
| M9: EasyOCR, recorte manual | 11/92 = 12,0% | 6,8% a 20,2% |
| M9: EasyOCR, foto inteira | 10/92 = 10,9% | 6,0% a 18,9% |
| M9: Tesseract (centro e recorte) | 0/92 = 0% | 0% a 4,0% |
| M9b: verificação, confirma o declarado (regra a posteriori) | 11/85 = 12,9% | 7,4% a 21,7% |
| M9c: PP-OCRv4 sobre a caixa do CRAFT | 25/92 = 27,2% | 19,1% a 37,0% |
| M9c: VLM `qwen2.5vl:3b` | 33/92 = 35,9% | 26,8% a 46,1% |
| M9c: votação | 40/92 = 43,5% | 33,8% a 53,7% |

O M9 testou dois motores com um pré-processamento fixo e concluiu que o limite era físico. O M9c
mostra que uma parte grande do limite era de motor e de localização. Trocar o reconhecedor do
EasyOCR pelo PP-OCRv4 sobre a mesma caixa do CRAFT dobra o acerto, e o VLM com a foto inteira
triplica. A conclusão física do M9 continua valendo para uma parte das fotos: as trocas 0/8, 6/5 e
1/7 que sobram são as que a conferência humana também achou ambíguas.

O M9b (verificar o declarado) ficou em 12,9% porque usava as probabilidades do EasyOCR. Com estes
motores, a verificação merece ser refeita: o VLM ou o PP-OCRv4 concordarem com o declarado é uma
evidência mais forte que a do EasyOCR.

## Próxima alavanca (fora do escopo): reconhecedor treinado

Treinar um reconhecedor de dígitos nestes displays, com rótulo fraco `posicao_lida`, é provavelmente
a maior alavanca restante. O M9c deixa pronto o que ele precisa: um localizador (caixa do CRAFT) que
põe a linha de dígitos no recorte, e a evidência de que um reconhecedor genérico já tira 27% desses
recortes.

**Conjunto.** O pool do dev tem cerca de 3.300 fotos digitais e 150 eletromecânicas legíveis pelo
modelo (p ≥ 0,8), fora das 150 do gabarito. Com a caixa do CRAFT, isso dá de 2.500 a 3.000 recortes
utilizáveis. Usando também fotos com p entre 0,5 e 0,8 e aumento de dados (desfoque, reflexo
sintético, escala 0,5× a 1×, jitter de caixa), chega-se a 5 mil a 10 mil exemplos. Para um
reconhecedor de 10 classes com CTC (CRNN pequeno, PARSeq-tiny ou ajuste fino do rec do PP-OCRv4),
é suficiente. A literatura de leitura de medidores (UFPR-AMR, Copel-AMR) relata acerto acima de 90%
com alguns milhares de exemplos, mas em fotos de resolução maior.

**Ruído do rótulo.** Há ~7,6% de divergência entre o declarado e o display (M9, IC95% 3,7% a 14,9%),
mais o erro de caixa. O CTC tolera ruído uniforme dessa ordem. O risco é o ruído não ser uniforme: o
leiturista lê o medidor no local, não a foto, então o declarado está "certo" mesmo quando a foto não
mostra o dígito. Treinar nessas fotos ensina o modelo a alucinar. Mitigações:

1. filtrar pelo modelo de qualidade (p_legível alto);
2. formatar o rótulo como o display mostra (zeros à esquerda até 5 ou 6 posições);
3. descartar ou dar peso baixo aos recortes em que nenhum motor de prateleira (VLM, PP-OCRv4)
   concorda com o declarado em pelo menos metade dos dígitos. Isso também enviesa o treino para as
   fotos fáceis, então o efeito deve ser medido com e sem o filtro;
4. uma rodada de limpeza: treinar, listar os exemplos de maior perda e conferir ~200 à mão.

**Avaliação sem circularidade.**

1. As 150 fotos do gabarito (e as de mesmo medidor, pelo id no nome do arquivo) ficam fora do
   treino. As 92 medem o resultado contra `leitura_conferida`, nunca contra `posicao_lida`.
2. Validação com um lote inteiro fora do treino, para medir generalização entre lotes.
3. Antes de qualquer número sair do grupo, uma conferência humana nova de ~150 fotos de um lote fora
   do treino, cega para o declarado. Ela substitui o gabarito conferido por IA.

**Esforço e expectativa.** De 4 a 6 dias-pessoa: 1 para montar os recortes com rótulo formatado e o
filtro; 1 a 2 para treinar e ajustar (CPU/MPS bastam: recortes de 32×128); 1 para a avaliação e a
limpeza; 1 de folga. Risco técnico médio. O teto é o que os pixels contêm. No M9, 39% das fotos
legíveis tinham algum dígito ambíguo na conferência ampliada, então um acerto exato acima de 60% a
70% nas fotos tipo teste seria surpresa. O ganho mais provável está nos erros de comprimento e na
escolha da linha, onde os motores genéricos mais erram, e nas leituras curtas.

## Limitações e desvios do protocolo

- **n = 92 no teste**, 9 eletromecânicas. O IC da votação tem 20 pontos de largura e não separa
  "vale investir" da zona cinzenta. As finalistas não se separam entre si com significância, exceto
  o Tesseract.
- **Gabarito conferido por IA** (M9). As 7 fotos com divergência entre o display e o declarado entram
  com o valor do display.
- **O conjunto de teste não é virgem.** As 92 fotos já foram usadas como teste no M9 e no M9b, e
  decisões de desenho deste marco vieram de observá-las (a regra de 4 a 7 dígitos, a caixa manual
  como localização de referência). O 43,5% é a melhor estimativa disponível, não uma medida limpa.
  **O próximo número citável exige, obrigatoriamente, uma conferência humana nova, cega para o
  declarado, de ~150 fotos de outro lote**, que nenhum marco tenha usado.
- **A votação não é, na prática, uma maioria entre 3 pipelines.** O protocolo descrevia "maioria
  entre as leituras normalizadas de 3 pipelines", com empate para o melhor pipeline individual no
  dev, e não dizia o que fazer com leitura vazia. A implementação ignora as vazias; somado ao empate
  para o VLM, a F4 funciona como VLM com fallback para o PP-OCRv4, e o Tesseract mudou a saída em 2
  das 92 fotos do teste.
- **Recorte manual não funcionou como teto** (ver Análise de erros). O protocolo o declarou como teto,
  e o relatório o reporta, mas não o lê como teto.
- **Passo guloso reduzido.** O protocolo previa partir das 5 melhores de cada família. Com a máquina
  compartilhada (load average de 40 a 85, por outro treino), isso dava cerca de 600 pipelines × 160
  fotos. A busca partiu das 3 melhores do Tesseract, das 2 do PP-OCRv4 e de 1 do EasyOCR e do ssocr.
- **Variantes de VLM acrescentadas no dev.** O protocolo listava foto inteira e recorte automático.
  Foto 2× e recorte com contexto entraram depois do resultado do recorte justo, ainda no dev, antes
  das finalistas.
- **`qwen3-vl:4b` não testado** (ver acima). O protocolo o listava.
- **F5 quase duplicou F2.** A regra pré-registrada (melhor `ssocr` se passar de 5% no dev; senão, o
  melhor pipeline restante) escolheu uma variante de pré-processamento do PP-OCRv4. O resultado de F5
  é informativo só como estabilidade de F2.
- **Latência do dev não é reportada.** Ela foi medida com 6 a 7 processos em paralelo numa máquina
  carregada e não é comparável à do teste, medida em série.
- **O CER mede a distância na parte inteira normalizada**, como o M9. Zeros à esquerda e a casa
  decimal não contam.

## Como reproduzir

```bash
brew install tesseract ssocr
ollama pull qwen2.5vl:3b
# modelos de sete segmentos do Tesseract em <dados>/tessdata (fora do git):
#   ssd, ssd_int, 7seg: github.com/Shreeshrii/tessdata_ssd
#   letsgodigital:      github.com/arturaugusto/display_ocr (letsgodigital/)
#   eng, osd:           copiados de /opt/homebrew/share/tessdata
cd ml
export M9_BASE="../Base cliente"   # fotos; <dados> padrão: "$M9_BASE/_m9c_ocr"
uv run --group ocr python scripts/m9c_ocr.py dev sortear
uv run --group ocr python scripts/m9c_ocr.py dev aleatoria
uv run --group ocr python scripts/m9c_ocr.py dev gulosa
uv run --group ocr python scripts/m9c_ocr.py dev motores
uv run --group ocr python scripts/m9c_ocr.py dev vlm
uv run --group ocr python scripts/m9c_ocr.py dev completo
uv run --group ocr python scripts/m9c_ocr.py dev vlm_completo
uv run --group ocr python scripts/m9c_ocr.py dev finalistas   # commitar o json antes do teste
uv run --group ocr python scripts/m9c_ocr.py --procs 1 teste
uv run --group ocr python scripts/m9c_ocr.py relatorio
```

Todas as etapas retomam de onde pararam: cada (pipeline, foto) vira uma linha num `.jsonl` em
`<dados>/resultados/`, e a localização de cada foto vira um `.json` em `<dados>/cache/loc/`.
