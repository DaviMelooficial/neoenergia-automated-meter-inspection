# Triagem de fotos de medidor com uma CNN multitarefa

Grupo Korvian (Davi Melo, Elizabete Barbosa, Ivan) · Projeto 4 · Deep Learning · Korvian × Neoenergia PE

Este documento é a porta de entrada para a correção da disciplina de Deep Learning. O código fica em
[`../ml/`](../ml/); aqui está a narrativa, com cada número ligado ao arquivo que o produziu. Os
documentos de apoio são [`decisoes.md`](decisoes.md) (decisões de modelagem e alternativas
descartadas), [`reproduzir.md`](reproduzir.md) (ambiente e comandos) e
[`mapa_do_repositorio.md`](mapa_do_repositorio.md) (o que cada pasta contém e o que pode ser
ignorado). As figuras estão em [`figuras/`](figuras/).

## 1. Problema e custo do erro

O leiturista registra no coletor a leitura do medidor e uma foto do display. A distribuidora usa a
foto para conferir a leitura antes de faturar. Hoje um analista abre foto por foto. A base que
recebemos tem 4 lotes (20/05, 21/05, 22/05 e 03/07 de 2026), 12.340 fotos e 11.419 leituras com foto
([`heuristicas_resumo.json`](../ml/reports/heuristicas_resumo.json)).

A tarefa de visão é **triar a foto**: ela permite conferir a leitura (há display e ele é legível) ou
deve voltar para o campo (sem display, ou display ilegível por reflexo, foco, obstrução ou
distância)? O modelo não decide nada: ele **ordena as fotos em filas** ("sugere reprovar",
"atenção", "confirmar leitura") e o analista aprova ou reprova em lote. Essa foi uma decisão de
produto explícita (ver [`decisoes.md`](decisoes.md), item D1).

Os dois erros têm custos diferentes. Mandar para "sugere reprovar" uma foto que dava para ler leva o
analista a revisar à toa ou, se ele confiar na fila, gera uma revisita de campo desnecessária. Deixar
uma foto ilegível em "confirmar leitura" só custa o tempo do analista que a abre. Por isso a métrica
operacional é a **precisão da fila de reprovar** a um nível alto (≥ 95% na validação), e a métrica de
ordenação é a **AUROC**.

## 2. Dados e rotulagem

- **Fotos:** JPEG 360×480 (retrato) do coletor. Não estão no repositório e não podem ser
  publicadas. Na versão atual do repositório, nenhum arquivo contém foto, leitura real ou nome de
  arquivo de foto do cliente (nos CSVs o nome virou `foto_<hash>`); o histórico do git ainda guarda
  versões antigas de alguns arquivos com os nomes.
- **Rótulos humanos.** Os rótulos de qualidade (cena, legível, motivo) e o gabarito v2 do OCR são
  100% humanos; nenhum foi gerado ou pré-preenchido por modelo. O gabarito do OCR do M9/M9c foi
  conferido por um agente de IA e por isso foi substituído pelo gabarito humano cego (seção 9). O
  registro do uso de IA no Lab 2 está em [`../lab-02/USO-DE-IA.md`](../lab-02/USO-DE-IA.md).
- **Quadro do detector na tela de rotulagem.** O `rotulador_v2` mostra o quadro de um detector
  automático do display e pede "quadro certo / errado". Ele não pré-preenche nenhum rótulo, mas pode
  ancorar a resposta de legibilidade; esse efeito não foi medido.
- **Esquema do Lab 2 (v1):** 4 cenas (digital, eletromecânico, ocorrência, não medidor), 5 defeitos e
  "legível?". 500 rótulos em 329 fotos, três rotuladores, 117 fotos com dupla rotulagem às cegas.
  κ médio: cena 0,744 e legível 0,817; os defeitos ficaram entre 0,148 e 0,410
  ([`kappa.md`](../ml/reports/kappa.md)). Por isso **defeito nunca foi alvo supervisionado com rótulo
  humano** (D6).
- **Esquema v2.2** (rotulador em [`../rotulador_v2/`](../rotulador_v2/LEIAME.md)): cena com 3 classes
  (digital, eletromecânico, sem_display), "legível?" só quando há display, e **um** motivo principal
  quando ilegível (reflexo, foco, obstrução, distância, display apagado, outro). Piloto de 200 fotos
  com dois rotuladores e adjudicação; principal de 1.000 fotos com um rotulador
  ([`qualidade_v2/relatorio.md`](../ml/reports/qualidade_v2/relatorio.md), seção 1). O rotulador
  também pede a leitura do display, usada só no gabarito do OCR (seção 8), nunca no modelo de
  qualidade.
- **Amostragem estratificada com peso.** O sorteio do v2 reforçou fotos que o v1 previa como
  sem_display ou eletromecânico. Cada foto pesa N/n da célula lote × categoria, e as métricas da v2
  são ponderadas para estimar a base, não a amostra.

## 3. Partição por lote

Treino 20/05 + 21/05, validação 22/05, teste 03/07
([`particao.py`](../ml/src/mlinsp/particao.py)). A unidade de vazamento é maior que a foto: o mesmo
medidor reaparece em extrações diferentes. Depois de atribuir o conjunto pelo lote, sai da validação
toda foto cujo id ou número de medidor já está no treino, e sai do teste o que já está em treino ou
validação. A prova numérica de ausência de interseção é testada em
[`test_particao.py`](../ml/tests/test_particao.py). Um sorteio aleatório de fotos colocaria o mesmo
medidor (mesmo display, mesma moldura, mesma luz) dos dois lados e inflaria a métrica. O lote de
03/07 é seis semanas posterior aos outros e mede também a deriva temporal.

Contagens rotuladas no v2: 613 / 295 / 292 (treino / validação / teste)
([`qualidade_v2/desenho.json`](../ml/reports/qualidade_v2/desenho.json)).

## 4. Arquitetura

MobileNetV3-Small pré-treinada no ImageNet como extrator (576 canais após o pool) e cabeças lineares
com dropout 0,2 ([`modelo.py`](../ml/src/mlinsp/modelo.py)). Entrada 224×224 com letterbox (lado maior
a 224, preenchimento com a média), normalização ImageNet.

| Cabeça | v1 (`qualidade@v1`) | v2 (`qualidade@v2`) | Perda |
| --- | --- | --- | --- |
| cena | 4 classes | 3 classes | entropia cruzada com peso de classe (desbalanceamento) |
| legível | binária, todas as fotos | binária, só com display | BCE com logits (`pos_weight`) |
| motivo | não existe | 4 classes, só ilegível com display | entropia cruzada |
| defeitos | 5 saídas, só sintético | igual ao v1, informativa | BCE com logits |

Rota de produto do v2: `p_reprovar = p(sem_display) + (1 − p(sem_display))·(1 − p(legível))`
([`qualidade_v2.py`](../ml/src/mlinsp/qualidade_v2.py)).

**Por que leve e por que multitarefa.** No Lab 2 (K4), uma espinha com três cabeças contra dois
modelos separados: AUROC de legível 0,909 ± 0,003 contra 0,873 ± 0,012, cena dentro da tolerância de
0,02, metade dos parâmetros (932.778 contra 1.859.786) e metade da latência em CPU (19,9 ms contra
39,5 ms) ([`../lab-02/README.md`](../lab-02/README.md), K4). Na entrada nativa 480×360, nenhuma
métrica de qualidade (legível, defeitos) melhorou mais de 0,02; a cena ganhou +0,058, mas não decide
nada, e a latência em CPU cai 55% com 224 (19,4 → 8,7 ms) (K1). Por isso 224 com letterbox. O
servidor de produção roda em CPU.

## 5. Treino

Dois estágios ([`train_quality.py`](../ml/src/mlinsp/train_quality.py),
[`qualidade.py`](../ml/src/mlinsp/qualidade.py),
[`treino_qualidade_v2.py`](../ml/src/mlinsp/treino_qualidade_v2.py)); a configuração gravada está em
[`qualidade_v2/desenho.json`](../ml/reports/qualidade_v2/desenho.json).

1. **Estágio 1, sintético (rótulo fraco).** 2.500 fotos do treino com score da heurística ≤ 0,05 viram
   uma versão limpa e uma degradada com 1 ou 2 defeitos fabricados (borrão gaussiano ou de movimento,
   reflexo, tampa suja, enquadramento, display apagado:
   [`degradacao.py`](../ml/src/mlinsp/degradacao.py)). 5.000 exemplos, só a cabeça de defeitos tem
   alvo. 6 épocas, AdamW, lr 3e-4 com cosseno.
2. **Estágio 2, rótulos humanos.** Extrator com lr 5e-5 e cabeças com lr 1e-3, weight decay 1e-4,
   lote 32, lotes sintéticos do estágio 1 intercalados com peso 0,5 na perda.
   Augmentation: flip horizontal (p = 0,5) e jitter de brilho e contraste de ±10%. O flip espelha
   os dígitos, o que seria errado para ler o número, mas a tarefa aqui é legibilidade, cena e
   defeito, que não dependem da orientação.
   Parada antecipada com paciência 5, mínimo de 10 e teto de 30 épocas. No v1 o critério foi a
   macro-F1 de legível; no v2, a perda de validação (CE de cena + BCE de legível), escolhida pela
   curva de aprendizado (seção 8).
3. **Sementes e reprodutibilidade.** 3 sementes (0, 1, 2) mais uma repetição da semente 0. A
   repetição dá diferença máxima de logits 0,0 em MPS (Apple)
   ([`qualidade_v2/relatorio.md`](../ml/reports/qualidade_v2/relatorio.md), seção 1). O estágio 1 é
   treinado uma vez por semente e reaproveitado.

Curvas do v1: [`figuras/v1_curvas_treino.png`](figuras/v1_curvas_treino.png).

## 6. Calibração de limiares: cobertura × risco

Os limiares saem **só da validação** (22/05) e ficam congelados para o teste.

- **v1:** escala de temperatura por NLL e limiar de rejeição = maior cobertura com zero foto legível
  rejeitada na validação, arredondado para cima em 3 casas (o ruído MPS × CPU × onnxruntime é ~1e-5).
  Limiar 0,976 ([`20261016-213656/relatorio.md`](../ml/reports/20261016-213656/relatorio.md), seção 4).
  Gráfico: [`figuras/v1_cobertura_risco_teste.png`](figuras/v1_cobertura_risco_teste.png).
- **v2:** dois pontos de operação. `precisao95` = maior recall da fila de reprovar com precisão
  ponderada ≥ 95% (vira o limiar "sugere reprovar"); `youden` = máximo de TPR − FPR (vira o limite
  da fila "atenção"). Precisão por cobertura no teste:
  [`figuras/v2_precisao_cobertura.png`](figuras/v2_precisao_cobertura.png).

## 7. Resultados

**Fonte única.** Todos os números abaixo saem dos arquivos citados, gerados pelo código do
repositório. Teste = lote 03/07, nunca usado em treino, parada ou escolha de limiar. Ele foi
consultado em várias rodadas (v1, curva do v1, rodada das 500 e rodada das 1.000), e a curva no
teste da rodada das 500 informou a decisão de rotular mais 500 fotos: não é um conjunto virgem. IC
95% por bootstrap (5.000 reamostras): de fotos do teste e de sementes para o v2; só de fotos para o
v1 e a heurística, que têm uma execução cada. Diferenças pareadas nas mesmas fotos.

| Modelo (versão, data) | Teste | AUROC rota | Precisão fila reprovar | Recall fila reprovar | Motivo top-1 / top-2 | Fonte |
| --- | --- | --- | --- | --- | --- | --- |
| heurística@v1 (M5, 16/10/2026) | 292 fotos, ponderado | 0,645 (0,585 a 0,703) | 79,6% | 9,2% | n/d | [relatório v2](../ml/reports/qualidade_v2/relatorio.md), seção 2 |
| qualidade@v1 (M7, 16/10/2026), mesma rota | 292 fotos, ponderado | 0,886 (0,846 a 0,923) | 93,2% (86,5 a 98,4) | 43,8% (37,2 a 51,2) | 24,6% / 51,4% (mapeado) | [relatório v2](../ml/reports/qualidade_v2/relatorio.md), seções 2 e 3 |
| **qualidade@v2** (21/11/2026, rodada das 1.000, desenho `b9aecaf9856b`), média de 3 sementes | 292 fotos, ponderado | **0,923 (0,890 a 0,951)** | **93,3% (87,7 a 97,8)** | **60,6% (52,9 a 68,6)** | 58,6% / 82,1% (80 fotos) | [relatório v2](../ml/reports/qualidade_v2/relatorio.md), seções 2 e 3; [`resumo.json`](../ml/reports/qualidade_v2/resumo.json) |
| qualidade@v2 exportado (semente 2, 27/11/2026) | 292 fotos, ponderado | 0,926 | 90,9% | 63,8% | 62,6% / 79,2% | [`contrato_qualidade@v2.json`](../ml/reports/qualidade_v2/contrato_qualidade@v2.json), chave `teste` |

Pontos de leitura:

- **v2 − v1 (mesma rota):** AUROC +0,037 (+0,014 a +0,060); recall da fila de reprovar com a mesma
  regra de limiar +0,167 (+0,097 a +0,238), precisão igual (+0,001, −0,066 a +0,067). v2 −
  heurística: AUROC +0,278 (+0,221 a +0,337).
- **Motivo:** acaso 25% / 50%; a classe mais frequente do treino acertaria 21,9% no top-1. O v1 não
  tem cabeça de motivo (o valor mapeado vem dos defeitos sintéticos).
- **A meta de 95% vale na validação**; no teste a fila fica em 93,3% (média) e 90,9% (semente
  exportada).
- **A linha do modelo exportado é uma semente só** (a de menor perda de validação) e não tem IC no
  contrato. As filas desse modelo no teste: 34,0% "sugere reprovar", 5,5% "atenção", 60,5%
  "confirmar leitura" (mesma chave do contrato).
- **v1 no protocolo original** (83 fotos do teste com legível sem empate, esquema do Lab 2): AUROC
  0,872 contra 0,670 da heurística, ΔAUROC +0,20 (+0,09 a +0,32)
  ([`20261016-213656/relatorio.md`](../ml/reports/20261016-213656/relatorio.md), resumo;
  [`avaliacao.json`](../ml/reports/20261016-213656/avaliacao.json)).
- **Cena** é o ponto fraco: recall de eletromecânico 45,7% (26,5% a 65,0%), com 87 exemplos no
  treino.

## 8. Curva de aprendizado

- **v1 (M7, 20 a 163 rótulos):** AUROC no teste de 0,710 para 0,857 entre 20 e 120 rótulos; o degrau
  120 → 163 é inconclusivo e depende do critério de parada. Na validação, parar pela perda supera
  parar pela macro-F1 por 2,0 erros-padrão pareados, na fronteira da regra de 2 EP, e empata com
  parar pela AUROC; por isso o v2 para pela perda. Na curva do v1 a perda comparada era só a BCE de
  legível; o v2 usa CE de cena + BCE de legível, extensão que não foi testada à parte ([`curva_aprendizado/relatorio.md`](../ml/reports/curva_aprendizado/relatorio.md);
  figura [`figuras/v1_curva_aprendizado.png`](figuras/v1_curva_aprendizado.png)). A projeção para
  500 ou mais rótulos é extrapolação e está marcada como tal.
- **v2 (153 a 613 fotos):** AUROC da rota +0,049 (+0,031 a +0,071) de 153 para 613; o último degrau
  460 → 613 dá +0,003 (−0,008 a +0,014), ausência de evidência e não platô
  ([`qualidade_v2/relatorio.md`](../ml/reports/qualidade_v2/relatorio.md), seção 5; figura
  [`figuras/v2_curva_aprendizado.png`](figuras/v2_curva_aprendizado.png)). Dobrar o principal de 500
  para 1.000 fotos subiu a AUROC da rota de 0,909 para 0,923 (pareado: +0,014, +0,002 a +0,026),
  classificado como "no limite": o IC exclui zero em alguma seed de bootstrap, mas não por 0,01 ou
  mais em todas as 5.

## 9. OCR: o que foi testado e por que não está em produção

O segundo problema seria ler o display e comparar com a leitura declarada. Quatro rodadas, todas com
protocolo escrito antes da medida:

| Marco | O que testou | Resultado | Fonte |
| --- | --- | --- | --- |
| M9 | Tesseract (receita do pipeline e 15 variações) e EasyOCR, recorte manual e foto inteira, 92 fotos lidas com segurança | 12,0% de acerto exato (6,8% a 20,2%) | [`ocr_viabilidade.md`](../ml/reports/ocr_viabilidade.md) |
| M9b | Verificar a leitura declarada (CTC restrito do EasyOCR) em vez de ler às cegas | inviável com esse leitor | [`ocr_verificacao.md`](../ml/reports/ocr_verificacao.md) |
| M9c | Varredura de localização, pré-processamento e motores; finalistas escolhidas no desenvolvimento | votação VLM `qwen2.5vl:3b` + PP-OCRv4 + Tesseract: 40/92 = 43,5% (33,8% a 53,7%); as 92 fotos de teste já tinham sido usadas no M9 e no M9b | [`ocr_m9c.md`](../ml/reports/ocr_m9c.md) |
| Gabarito v2 | O pipeline do M9c congelado contra o gabarito humano cego do rotulador v2 | 97/287 = 33,8% (28,6% a 39,5%) nas legíveis | [`ocr_gabarito_v2.md`](../ml/reports/ocr_gabarito_v2.md) |

Pela régua definida no M9 (≥ 40% de acerto exato para "vale investir"), o resultado com gabarito
humano fica na zona cinzenta e o IC inteiro está abaixo de 40%; por isso o OCR não entrou na solução.
O gabarito do M9 e do M9c foi conferido por um agente de IA, não por um integrante, e por isso o teste
com gabarito humano cego (última linha) é o que vale. A próxima alavanca registrada é um reconhecedor
de dígitos treinado nesses displays, com a leitura declarada como rótulo fraco
([`ocr_m9c.md`](../ml/reports/ocr_m9c.md), "Próxima alavanca"); não foi feito.

## 10. Deploy e paridade PyTorch × ONNX

O modelo é exportado para ONNX ([`export_onnx_v2.py`](../ml/src/mlinsp/export_onnx_v2.py)) com um
contrato JSON (entrada, pré-processamento, limiares, sha256 do `.onnx`, paridade e métricas). O
backend ([`qualidade_onnx.py`](../app/backend/src/inspecao/inference/qualidade_onnx.py)) roda o
`.onnx` com onnxruntime em CPU.

- **v2:** 587 fotos, tolerância 1e-4. Diferença máxima de logit 9,7e-5 nas cabeças da decisão
  (cena, legível, motivo) e 8,7e-6 no `p_reprovar`; na cabeça de defeitos, que é só informativa,
  3,1e-4, acima de 1e-4 ([`contrato_qualidade@v2.json`](../ml/reports/qualidade_v2/contrato_qualidade@v2.json), chave
  `paridade`). Uma das 295 fotos da validação, a que define o limiar, troca de fila por essa
  diferença; nenhuma do teste ([relatório v2](../ml/reports/qualidade_v2/relatorio.md), seção 6).
- **v1:** torch × onnxruntime em 100 fotos abaixo de 1e-5 nas probabilidades; backend × torch nas
  11.419 fotos, máximo 6,0e-6 e 0 decisões diferentes; latência no worker 5,4 ms por foto
  ([`20261016-213656/relatorio.md`](../ml/reports/20261016-213656/relatorio.md), resumo).
- Os arquivos `.onnx` (3,6 MB cada) não estão no git; o hash está no contrato.

## 11. Limitações e próximos passos

- Teste de **um lote só** (03/07, 292 fotos); métricas ponderadas dependem de poucas fotos nas
  células pequenas.
- O principal v2 tem **um rotulador por foto**: o ruído desse rótulo não está medido.
- Os ICs de precisão e recall tratam o limiar como fixo (ele vem da validação), então são um pouco
  estreitos.
- A comparação com o v1 favorece o v2 no rótulo: o v1 aprendeu o esquema do Lab 2 e é avaliado contra
  o v2.2.
- Classes raras (`display_apagado`, 11 fotos; `outro`, 1) ficaram fora da cabeça de motivo; nada foi
  medido sobre elas.
- Eletromecânico continua fraco; a rotulagem dirigida pela previsão do v1 rende 34,2% de
  eletromecânicos por foto rotulada contra 13,8% no sorteio comum, mas o efeito no recall não foi
  medido.
- Os pesos treinados não estão no repositório; um clone sem a base do cliente não reproduz os
  relatórios (ver [`reproduzir.md`](reproduzir.md)).
- Próximos: rotulagem dirigida para eletromecânico, segundo rotulador numa amostra do principal para
  medir κ, reconhecedor de dígitos treinado para o OCR.
