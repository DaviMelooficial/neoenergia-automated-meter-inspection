# Ficha de arquitetura (versão final) — Korvian

> Triagem de fotos de leitura (Projeto 4). Modelo final: **`qualidade@v2`**, uma MobileNetV3-Small
> pré-treinada com cabeças de cena, legível, motivo e defeitos, treinada em dois estágios com os
> rótulos humanos do esquema v2.2. É a versão final da ficha do Lab 2
> ([`../lab-02/ARQUITETURA.md`](../lab-02/ARQUITETURA.md)), com as mesmas 14 seções e o que mudou no
> fim. Os números vêm de [`entrega_final.ipynb`](entrega_final.ipynb), executado do zero, e do
> relatório do modelo ([`../ml/reports/qualidade_v2/relatorio.md`](../ml/reports/qualidade_v2/relatorio.md));
> o notebook confere que os dois dão o mesmo número. Teste = lote 03/07, 292 fotos, métricas
> ponderadas pelo peso amostral, IC 95% por bootstrap de fotos e de sementes.

## 1. Decisão apoiada

| Pergunta | Resposta |
|---|---|
| Decisão | Por foto, **qual fila**: "sugere reprovar" (a foto não comprova a leitura), "atenção" (dúvida) ou "confirmar leitura". **O analista decide**; o modelo só ordena e agrupa ([`decisoes.md`](decisoes.md), D1) |
| Unidade de análise | Uma foto ligada a uma leitura. Não é o medidor nem o cliente |
| Quem age | O analista aprova ou reprova em lote, por fila; motivo e cena ajudam a montar o lote |
| Erro mais caro | **Mandar para "sugere reprovar" uma foto que comprova a leitura**: se o analista confiar na fila, gera uma revisita de campo desnecessária. Deixar uma foto ilegível em "confirmar leitura" custa só o tempo do analista que a abre |
| Métrica que traduz esse custo | Precisão da fila "sugere reprovar" ≥ 95% **na validação**; a ordenação é medida por AUROC |
| Onde roda | Lote pós-coleta, CPU, worker do sistema, com onnxruntime |

**O que mudou desde o Lab 2:** no Lab 2 a decisão era ACEITA / REJEITADA / DÚVIDA, com aceite e
rejeição automáticos acima de um limiar. O grupo decidiu que nenhuma foto é aprovada nem reprovada
sem um humano; a métrica deixou de ser cobertura automática com risco ≤ 2% e virou precisão da fila.

## 2. Sub-tarefas

| Sub-tarefa | Aprendida ou regra? | Tipo | Saída | Ativação | Perda | Rótulo |
|---|---|---|---|---|---|---|
| Tipo de cena | **Aprendida** (decide: `p(sem_display)`) | Exclusiva (3) | digital, eletromecânico, sem_display | softmax | CE com peso ∝ 1/freq | cena por foto (κ 0,81) |
| Leitura legível | **Aprendida** (decide) | Binária, só com display | p(legível) | sigmoide | BCE com `pos_weight` = neg/pos | S/N por foto (κ 0,88) |
| Motivo principal | **Aprendida** (informativa) | Exclusiva (4), só com display e ilegível | reflexo, foco, obstrução, distância | softmax | CE com peso ∝ 1/freq | um motivo por foto (κ do multirrótulo < 0,6) |
| Defeitos | **Aprendida** (informativa) | Multirrótulo (5) | 0 a 5 defeitos | sigmoide | BCE com `pos_weight` | **só sintético** (estágio 1) |
| Nota exige foto / foto órfã | **Regra** | — | — | — | — | pareamento por id (marco M2) |
| Fila | **Regra sobre a rota** | limiares | sugere reprovar / atenção / confirmar | — | — | limiares da validação |
| Leitura do display (OCR) | **Fora da solução** | — | — | — | — | gabarito humano cego: 33,8% de acerto (seção 14) |

A rota que decide combina as duas causas de reprovação num só score, sem cabeça nova:
`p_reprovar = p(sem_display) + (1 − p(sem_display))·(1 − p(legível))`
([`qualidade_v2.py`](../ml/src/mlinsp/qualidade_v2.py), D12). A comparação entre valor lido e valor
digitado continua sendo regra, e ficou fora porque o OCR não passou na régua.

## 3. Pipeline

```
foto ──► [regras: nota exige foto? órfã?] ──► [qualidade@v2: cena · legível · motivo · defeitos] ──► p_reprovar ──► [2 limiares] ──► fila ──► analista decide
            (determinístico)                    (MobileNetV3-Small, 1 passada, onnxruntime CPU)       (rota)       (validação)                   (em lote)
```

| Estágio | Medida no teste 03/07 | Fonte |
|---|--:|---|
| Pareamento foto ↔ leitura (regra) | 1,00 | determinístico (marco M2) |
| Ordenação da rota | AUROC **0,923** (0,890 a 0,951), média de 3 sementes | notebook, seção 6; relatório v2, seção 2 |
| Fila "sugere reprovar" (limiar `precisao95`) | precisão **93,3%** (87,7 a 97,8), recall **60,6%** (52,9 a 68,6), cobertura 31,5% | idem |
| Fila "confirmar leitura" com o mesmo limiar | precisão 72,2% (65,2 a 78,9), recall 95,8% (92,1 a 98,7) | relatório v2, seção 2 |
| Modelo exportado (semente 2) | AUROC 0,926; precisão 90,9%; recall 63,8%; filas 34,0% / 5,5% / 60,5% | `contrato_qualidade@v2.json`, chave `teste`; notebook, seção 6 |
| Decisão final | humana | — |

Escolhemos estágios e não ponta a ponta porque não há rótulo de decisão final, e porque o grupo
não quer decisão automática. Diferente do Lab 2, a cena agora entra na decisão: `p(sem_display)` é
metade da rota. Isso só foi possível porque o esquema v2.2 tornou a cena confiável (κ 0,81; no Lab
2, 0,744 com 4 classes) e porque a rota é uma soma de probabilidades, não um portão em cascata: um
erro de cena entre digital e eletromecânico não muda `p_reprovar`.

## 4. Contrato de entrada

| Modelo | Tamanho | Proporção | Normalização | Canais |
|---|---|---|---|---|
| `qualidade@v2` | **224×224 com letterbox** (lado maior a 224, `INTER_AREA`, centralizado, preenchimento RGB 124/116/104 = média ImageNet) | 3:4 preservada | ImageNet `[0,485; 0,456; 0,406]` / `[0,229; 0,224; 0,225]` | RGB |
| heurística@v1 (linha de base) | nativo 480×360 | — | — | cinza e HSV |

O contrato inteiro (entrada, saídas, fórmula, limiares, sha256 do `.onnx`) está em
[`contrato_qualidade@v2.json`](../ml/reports/qualidade_v2/contrato_qualidade@v2.json). A escolha de 224
veio do Lab 2 (K1): na entrada nativa nenhuma métrica de qualidade melhorou mais de 0,02, e a
latência em CPU cai 55% com 224 (19,4 → 8,7 ms) (D5).

## 5. Espinha dorsal

**MobileNetV3-Small, ImageNet:** **934.509 parâmetros** com as 4 cabeças do v2, todos treinados no
estágio 2 (o extrator com lr 20× menor que as cabeças). O `.onnx` tem 3,6 MB (3.749.520 bytes).

| Alternativa | Por que não |
|---|---|
| ResNet-18 (11,7 M parâmetros, medido no Lab 2) | 12,5× mais parâmetros para 613 fotos de treino e servidor em CPU |
| EfficientNet-B0, ConvNeXt-Tiny | Mais capacidade sem rótulos que a justifiquem; ConvNeXt pressupõe GPU. Não medidas |
| Rede própria treinada do zero | **Não medida** (seção 14) |
| Ensemble das 3 sementes | Latência e contrato mais complexos; não medido. Produção usa uma semente (D16) |

## 6. Cabeças

| Cabeça | Saídas | Ativação | Perda | Exclusivas? Prova nos rótulos |
|---|--:|---|---|---|
| Cena | 3 | softmax | CE com peso ∝ 1/freq | **Sim**: cada foto tem exatamente uma cena (`ler_rotulos_v2` recusa o contrário) |
| Legível | 1 | sigmoide | BCE + `pos_weight`, máscara: só fotos com display | Binária; em sem_display o "não" é regra do esquema, então essas fotos não treinam a cabeça |
| Motivo | 4 | softmax | CE com peso ∝ 1/freq, máscara: só ilegível com display | **Sim por definição do v2.2** (motivo principal único). No piloto em v2.0, com vários motivos, o κ ficou abaixo de 0,6 em todos |
| Defeitos | 5 | sigmoide | BCE + `pos_weight` | Não (multirrótulo); só alvo sintético, peso 0,5 no estágio 2 |

Perda do estágio 2: `CE(cena) + BCE(legível) + CE(motivo) + 0,5 · BCE(defeitos sintéticos)`, cada
termo ignorando o rótulo ausente; a perda recebe logits (`perda_v2` em
[`qualidade_v2.py`](../ml/src/mlinsp/qualidade_v2.py)). Por que multitarefa: no Lab 2 (K4) uma espinha
com três cabeças ganhou do par de modelos separados na legível (AUROC 0,909 contra 0,873), empatou
na cena dentro de 0,02 e custou metade dos parâmetros e da latência (D4).

## 7. Desbalanceamento

Treino (613 fotos): cena digital 363 · sem_display 163 · eletromecânico 87; legível (com display)
257 sim · 193 não; motivo distância 60 · foco 49 · reflexo 48 · obstrução 26 (e display apagado 6,
outro 1, fora da cabeça) ([`desenho.json`](../ml/reports/qualidade_v2/desenho.json); relatório v2,
seção 1).

- **Técnica:** peso ∝ 1/frequência na CE de cena e de motivo; `pos_weight` = negativos/positivos na
  legível (limitado a [0,05; 20]).
- **No sorteio**, não no treino: a amostra rotulada reforçou sem_display (25%) e eletromecânico
  (10% no principal). As métricas são **ponderadas** pelo peso amostral N/n de cada célula
  lote × categoria, para estimar o lote inteiro e não a amostra (D14).
- **Classes raras** (`display_apagado`, 11 fotos; `outro`, 1) ficaram fora da cabeça de motivo
  (D11): não há o que aprender com 6 e 1 exemplos.
- **Ponto fraco:** eletromecânico. Recall de cena 45,7% (26,5% a 65,0%) com 87 exemplos de treino
  e 36 no teste.

## 8. Capacidade × rótulos

| Item | Valor |
|---|---|
| Rótulos humanos | **1.200 fotos** (1.400 rotulagens): 613 treino · 295 validação · 292 teste ([`rotulos/`](rotulos/)) |
| Estratégia | **Ajuste fino completo em dois estágios**: estágio 1 sintético (5.000 exemplos de 2.500 fotos limpas, 6 épocas, AdamW lr 3e-4 com cosseno, só a cabeça de defeitos); estágio 2 humano (extrator lr 5e-5, cabeças 1e-3, weight decay 1e-4, lote 32) |
| Treináveis / totais | 934.509 / 934.509 |
| Parada | perda de validação (CE de cena + BCE de legível), paciência 5, mínimo 10, teto 30 épocas (D8, D9). Melhor época por semente: 12, 18 e 15 |

Curva de aprendizado (AUROC da rota no teste, 3 sorteios × 3 sementes por tamanho;
[`figuras/final_curva_aprendizado.png`](figuras/final_curva_aprendizado.png)):

| Fotos de treino | 153 | 306 | 460 | 613 |
|---|--:|--:|--:|--:|
| AUROC da rota (média ± desvio) | 0,874 ± 0,011 | 0,903 ± 0,010 | 0,920 ± 0,007 | 0,923 ± 0,008 |

- De 153 para 613 fotos: **+0,049** (+0,031 a +0,071), IC pareado do relatório v2 (seção 5).
- Último degrau, 460 → 613: +0,003 (−0,008 a +0,014): **ausência de evidência, não platô**.
- Dobrar o principal de 500 para 1.000 fotos subiu a rota de 0,909 para 0,923 (+0,014, IC +0,002 a
  +0,026), "no limite" pela régua de 5 seeds de bootstrap.
- No Lab 2 a estratégia era **extração de características** (5.770 parâmetros treináveis com 163
  fotos). Com 613 fotos e o estágio sintético, o ajuste fino completo passou a ser a escolha.

## 9. Confiança e recusa

- **Ninguém é recusado automaticamente.** O score `p_reprovar` e dois limiares montam as filas:

  | Fila | Regra | Limiar (semente 2, em produção) |
  |---|---|--:|
  | sugere reprovar | `p_reprovar ≥ limiar_rejeita` (ponto `precisao95`) | 0,8119 |
  | atenção | `limiar_atencao ≤ p_reprovar < limiar_rejeita` (ponto de Youden) | 0,7313 |
  | confirmar leitura | `p_reprovar < limiar_atencao` | — |

- **Calibração = escolha dos limiares só na validação** (lote 22/05), por semente, e congelados
  para o teste (D13). `precisao95` é o maior recall com precisão ponderada ≥ 95% na validação;
  `youden` é o máximo de TPR − FPR.
- **Sem escala de temperatura** (T = 1): os limiares são escolhidos sobre o próprio score, e uma
  temperatura em cada cabeça mudaria a ordenação de `p_reprovar`. O `p_reprovar` não é uma
  probabilidade calibrada: ECE ponderado 0,058 na validação e 0,064 no teste (notebook, seção 5).
  No Lab 2 a temperatura existia porque o limiar era de confiança sobre a probabilidade.
- **No teste, a meta de 95% da validação não se mantém:** a fila fica em 93,3% (87,7 a 97,8) na
  média das sementes e 90,9% na semente exportada. O IC inclui 95%, mas o ponto ficou abaixo.
- **Motivo** é mostrado só quando a foto tem display e é ilegível (fila sugere reprovar ou atenção);
  top-1 58,6% (47,7 a 69,0) e top-2 82,1% (74,0 a 89,5) em 80 fotos, contra acaso de 25% / 50% e
  21,9% da classe mais frequente.

## 10. Aumento de dados

| Transformação | Onde | Muda o rótulo? |
|---|---|---|
| Espelhamento horizontal (p = 0,5) | estágios 1 e 2 | Não para cena, legível e motivo |
| Brilho e contraste ±10% | estágios 1 e 2 | Não |
| Borrão gaussiano ou de movimento | estágio 1 | **Sim**: vira `fora_de_foco` |
| Reflexo sintético | estágio 1 | **Sim**: vira `reflexo` |
| Névoa ou opacidade | estágio 1 | **Sim**: vira `tampa_suja` |
| Recorte que tira o display | estágio 1 | **Sim**: vira `enquadramento` |
| Escurecer o display | estágio 1 | **Sim**: vira `display_apagado` |
| Recompressão JPEG | estágio 1, nas versões limpa e degradada | Não (aplicada às duas para não virar atalho) |

([`degradacao.py`](../ml/src/mlinsp/degradacao.py), [`qualidade.py`](../ml/src/mlinsp/qualidade.py))

- **Mudança desde o Lab 2: o espelhamento.** A ficha do Lab 2 proibia o flip porque inverte os
  dígitos. Ele entrou no treino do M7 e ficou no v2: a tarefa aqui é cena e legibilidade, que não
  dependem da orientação, e a leitura dos dígitos (OCR) não usa este modelo. O efeito do flip
  **não foi medido** à parte.
- **K2 do Lab 2 continua valendo:** o sintético só se sustentou para o borrão; reflexo e
  enquadramento sintéticos ficaram abaixo do acaso em fotos reais. Por isso a cabeça de defeitos é só
  informativa e nenhuma decisão depende dela.

## 11. Partição

| Conjunto | Lote | Fotos na base | Fotos rotuladas (v2.2) |
|---|---|--:|--:|
| Treino | 20/05 e 21/05 | 6.285 | 613 |
| Validação | 22/05 | 3.063 | 295 |
| Teste | 03/07 | 2.992 | 292 |

**Prova numérica (notebook, seção 2):** zero `id_externo` e zero medidor em comum entre os três
pares de conjuntos, na base inteira e no subconjunto rotulado. O medidor só é conhecido nas fotos
com linha na planilha: 866 fotos (427 / 242 / 197) não têm linha, ficam fora do pool do sorteio
(`Base cliente/_rotulador_v2/sorteio.md`) e entram na prova só pelo id; os `assert` passam e a remoção por
vazamento tirou 0 fotos ([`particao.py`](../ml/src/mlinsp/particao.py),
[`test_particao.py`](../ml/tests/test_particao.py)).

- Entre fotos, só 5 compartilham medidor com outra foto, todas dentro do mesmo lote. A repetição de
  medidor entre lotes aparece nas linhas da planilha sem foto (0 a 4 medidores por par de lotes).
- O que a partição por lote garante, e um sorteio de fotos não garantiria, é medir o modelo numa
  **extração nova**: o teste é seis semanas posterior, então a métrica já inclui a deriva entre
  extrações.
- O teste não é virgem: foi consultado nas rodadas do v1, da curva do v1, das 500 e das 1.000 fotos,
  e a curva das 500 no teste informou a decisão de rotular mais 500. Nenhuma escolha de limiar,
  parada ou semente usou o teste.

## 12. Sanidade

| Verificação | Resultado (notebook, seção 3) |
|---|---|
| Formas | (1, 3, 224, 224) → extrator (1, 576, 7, 7) → pool (1, 576, 1, 1) → cena (1, 3), legível (1, 1), motivo (1, 4), defeitos (1, 5) |
| Perda inicial (cabeças novas sorteadas com semente 0, 64 fotos do treino) | CE de cena 1,153 (ln 3 = 1,099); BCE de legível 0,710 (ln 2 = 0,693); CE de motivo 1,462 (ln 4 = 1,386) |
| Sobreajuste de 16 fotos **reais** | 3,170 → 0,0085 em 60 passos |
| Reprodutibilidade | treinadas do zero no notebook, as 3 sementes dão pesos do fim do estágio 1 e logits do modelo final idênticos aos do relatório (diferença máxima 0,0); os pesos finais do estágio 2 são comparados só na semente 2, contra os do `.onnx` exportado (0,0). A repetição da semente 0 no relatório também dá 0,0 |
| Linha de base | heurística@v1 e qualidade@v1 (Lab 2/M7) nas mesmas 292 fotos, abaixo |

| Modelo (teste 03/07) | AUROC rota | Precisão "sugere reprovar" | Recall "sugere reprovar" |
|---|--:|--:|--:|
| heurística@v1 (M5) | 0,645 (0,585 a 0,703) | 79,6% | 9,2% |
| qualidade@v1 (Lab 2/M7), mesma rota | 0,886 (0,846 a 0,923) | 93,2% | 43,8% |
| **qualidade@v2**, média de 3 sementes | **0,923 (0,890 a 0,951)** | **93,3%** | **60,6%** |
| v2 − v1 (pareado) | +0,037 (+0,014 a +0,060) | +0,001 (−0,066 a +0,067) | +0,167 (+0,097 a +0,238) |
| v2 − heurística (pareado) | +0,278 (+0,221 a +0,337) | +0,136 (−0,054 a +0,329) | +0,514 (+0,431 a +0,597) |

**Leitura:** com a mesma regra de limiar, o v2 manda 17 pontos a mais das fotos que deveriam ser
reprovadas para a fila certa, sem perder precisão. Contra a heurística, ganha em ordenação e em
recall com folga.

## 13. Implantação

| Item | Valor |
|---|---|
| Formato | ONNX (opset 17) + contrato JSON com pré-processamento, limiares, fórmula e sha256 ([`export_onnx_v2.py`](../ml/src/mlinsp/export_onnx_v2.py)) |
| Onde roda | worker do backend, onnxruntime em CPU ([`qualidade_onnx.py`](../app/backend/src/inspecao/inference/qualidade_onnx.py)) |
| Paridade torch × onnxruntime | 587 fotos (validação + teste): diferença máxima de logit 9,7e-5 nas cabeças do critério do contrato (cena, legível e motivo, e as probabilidades), 8,7e-6 no `p_reprovar`; tolerância 1e-4. Na cabeça de defeitos, fora do critério, 3,1e-4 |
| Latência do modelo (1 foto) | onnxruntime em CPU num Apple M5, threads no padrão, a mesma foto 200 vezes depois de 10 de aquecimento, sem decodificar o JPEG: p50 1,4 ms, p95 1,8 ms (notebook, seção 8). Não se compara com os 8,7 ms do Lab 2 (1 thread, com outra medição) nem com o servidor de produção |
| Tempo do lote | No worker, o `qualidade@v1` (mesma espinha e entrada) mediu 5,4 ms por foto com a decodificação; uma extração de ~3.000 fotos levaria uns 16 s (estimativa, não medida com o v2) |
| Licenças | MobileNetV3/torchvision: BSD-3; OpenCV: Apache-2.0; ONNX Runtime: MIT |
| Pesos | `.pt` e `.onnx` ficam fora do git (`ml/artifacts/`); o sha256 do `.onnx` está no contrato |

## 14. O que decidimos não fazer

| Não fizemos | Por quê |
|---|---|
| Aprovar ou reprovar sem humano | Decisão de produto do grupo (D1): reprovar foto legível gera revisita; o modelo só sugere filas |
| Ler os dígitos (OCR) na solução | Melhor pipeline contra o gabarito humano cego: 33,8% (28,6% a 39,5%) de acerto exato, abaixo da régua de 40% fixada antes da medida (D18) |
| Usar o motivo ou os defeitos na decisão | κ abaixo de 0,6 no piloto (motivos) e no Lab 2 (defeitos); o motivo é informativo |
| Temperatura sobre as cabeças | Mudaria a ordenação de `p_reprovar` sem melhorar a escolha do limiar, que já é feita sobre o score |
| Treinar com os rótulos do Lab 2 junto | `v2 + Lab 2` não se separa do v2: AUROC da rota +0,004 (−0,006 a +0,013) (relatório v2, seção 2) |
| Ensemble das 3 sementes em produção | Uma semente (menor perda de validação) simplifica contrato e latência; o ensemble não foi medido |
| Rede própria treinada do zero | **Não medida.** Era a comparação central proposta no Lab 2; o tempo foi para o esquema v2.2, as 1.200 fotos rotuladas e o OCR. Fica como próximo passo |
| Rotular defeitos à mão | O esquema v2.2 trocou os 5 defeitos pelo motivo principal único |
| YOLO para achar o display | Não há caixas desenhadas, e as versões comuns são AGPL-3.0 |

## O que mudou desde o Lab 2

| Item | Lab 2 (triagem V1 do `lab02.ipynb`) | Final (`qualidade@v2`) | Evidência |
|---|---|---|---|
| Decisão | ACEITA / REJEITADA / DÚVIDA, com decisão automática | filas sugeridas, analista decide | D1 |
| Rótulos | esquema v1, 329 fotos (163 de treino), 3 rotuladores | esquema v2.2, 1.200 fotos (613 de treino), piloto cego de 200 com adjudicação | [`rotulos/esquema.md`](rotulos/esquema.md) |
| Cena | 4 classes, κ 0,744, fora da decisão | 3 classes, κ 0,81, metade da rota | [`rotulos/kappa.md`](rotulos/kappa.md) |
| Cabeças | cena, 5 defeitos, legível | cena, legível, motivo, defeitos (sintéticos) | seção 6 |
| Treino | extração de características (5.770 treináveis); o `qualidade@v1` do M7, logo depois do Lab 2, já passou aos dois estágios | ajuste fino completo em dois estágios, com estágio sintético | seção 8 |
| Score | `p_ilegível` com temperatura | rota `p_reprovar`, sem temperatura | seções 2 e 9 |
| Flip horizontal | proibido na ficha | usado desde o M7 (não medido à parte) | seção 10 |
| Parada | macro-F1 de legível | perda de validação (curva do M7) | D9 |
| Avaliação | 83 fotos do teste, sem peso | 292 fotos, ponderadas, IC por bootstrap de fotos e sementes | seção 12 |
| Implantação | planejada | ONNX + contrato em produção; paridade < 1e-4 nas cabeças do critério do contrato, defeitos 3,1e-4 | seção 13 |
| Resultado | não venceu a heurística na faixa de alta confiança; não entrou em produção | AUROC da rota 0,923 contra 0,645 da heurística e 0,886 do v1 | seção 12 |
