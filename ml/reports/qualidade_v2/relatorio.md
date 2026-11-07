# qualidade@v2: modelo de qualidade com o esquema de rótulo v2.2

> **Conclusão (teste 03/07, 178 fotos, pesos do pool; IC 95% por bootstrap de fotos, diferenças pareadas).** **Rota "sugere reprovar":** AUROC 0,908 (0,862 a 0,946) no qualidade@v2, 0,908 (0,859 a 0,950) no qualidade@v1 com a mesma fórmula de rota (comparação principal), 0,899 (0,848 a 0,945) no v1 com o score de política (p_ilegível) e 0,623 (0,543 a 0,694) na heurística@v1. v2 − v1: +0,000 (-0,024 a +0,025), IC inclui zero; v2 − v1 (política): +0,009 (-0,016 a +0,036), IC inclui zero; v2 + Lab 2 − v1: +0,015 (-0,003 a +0,036), IC inclui zero; v2 − heurística: +0,285 (+0,218 a +0,363), a favor de qualidade@v2. Na regra "precisão ≥ 95,0% na validação", a fila de reprovar fica no teste com precisão 90,7% (83,3% a 96,8%) e recall 57,2% (48,7% a 66,0%) no v2, contra 87,3% (78,2% a 95,3%) e 63,5% (53,7% a 73,9%) no v1 (recall v2 − v1: -0,063 (-0,159 a +0,027), IC inclui zero). Legível (com display): v2 − v1 -0,004 (-0,036 a +0,028), IC inclui zero.

> **Onde o esquema v2 se separa do v1.** v2 melhor (IC de v2 − v1 exclui zero): recall de sem_display +0,166 (+0,046 a +0,279); motivo top-2 +0,330 (+0,184 a +0,478). v2 pior: recall da fila de reprovar (youden) -0,115 (-0,188 a -0,037); recall de digital -0,164 (-0,233 a -0,097). Sem diferença detectável (IC inclui zero): AUROC da rota +0,000 (-0,024 a +0,025); AUROC de legível -0,004 (-0,036 a +0,028); recall da fila de reprovar (precisao95) -0,063 (-0,159 a +0,027); acurácia de cena -0,061 (-0,124 a +0,001) (no limite: a classificação depende do bootstrap); recall de eletromecânico +0,153 (-0,006 a +0,313) (no limite: a classificação depende do bootstrap); motivo top-1 +0,169 (-0,015 a +0,337). Referência de motivo: acaso top-1 25% / top-2 50%; classe mais frequente do treino: empate foco = reflexo (30 cada); chutar a melhor delas (reflexo) acertaria 35,8% no teste (top-1, ponderado); escolher a de maior acerto é conservador, porque torna a referência mais exigente. O v2 dá top-1 44,0% (32,6% a 55,9%) e top-2 81,1% (71,4% a 90,2%) (52 fotos). Diferenças em frações (0,100 = 10 pp).

> **As 500 fotos seguintes (ordem 501–1000)** levam o treino de 338 para 613 fotos (275 novas; as outras 111 e 114 vão para validação e teste). Projeção da curva (extrapolação de 0,86 dobra, não medida): AUROC da rota +0,009 (IC +0,001 a +0,019) na forma a − b·n^(−c) e +0,019 (IC +0,009 a +0,031) na log-linear; AUROC de legível +0,016 (IC +0,001 a +0,025) e +0,023 (IC +0,009 a +0,039). Os quatro ICs excluem zero, mas não reamostram o pool nem o estágio 1 (otimistas). Último degrau medido (254 → 338): rota +0,007 (IC -0,006 a +0,021). Medida direta de "mais rótulo": somar os 163 rótulos do Lab 2 (mapeados) ao treino v2 deu, na AUROC da rota, +0,015 (+0,002 a +0,030), a favor de v2 + Lab 2; no recall da fila de reprovar, +0,102 (+0,056 a +0,150), a favor de v2 + Lab 2; é evidência de que mais rótulo humano ajuda (não do Lab 2 em si). Contra o v1, v2 + Lab 2 fica em +0,015 (-0,003 a +0,036), IC inclui zero — nem com esses rótulos a rota se separa do v1. **Leitura:** o ganho de rota projetado para as 500 vai de +0,009 a +0,019. Antes e depois no mesmo teste é uma comparação pareada: a meia-largura do IC pareado de um degrau de treino (v2 + Lab 2 − v2) é 0,014 hoje e ~0,011 com 292 fotos de teste. Um ganho igual à meia-largura tem ~50% de chance de ser detectado e um de 1,43× a meia-largura (~0,015), ~80%: no topo da faixa (+0,019) o ganho provavelmente seria detectável; no piso (+0,009), dificilmente. Contra o v1 o IC pareado é mais largo (0,024 hoje, ~0,019 com 292) e a diferença hoje é +0,000: mesmo no topo da faixa (+0,020), demonstrar com as 500 que a rota supera o v1 fica no limite (~50% de chance): não dá para contar com isso. O que as 500 compram com certeza é teste maior e mais exemplos de motivo e de eletromecânico. Entre motivo top-1, motivo top-2 e recall de eletromecânico, o v2 se separa do v1 em: motivo top-2 (+0,330 (+0,184 a +0,478), v2 melhor). Não se separa em: recall de eletromecânico (+0,153 (-0,006 a +0,313)); motivo top-1 (+0,169 (-0,015 a +0,337)). (Todas as métricas, nos dois sentidos, estão em "Onde o esquema v2 se separa do v1".) Classes que as 500 não resolvem: eletromecânico (recall de cena 37,0%; o treino passa de 52 para ~91) e os motivos display_apagado, outro (< 10 exemplos de treino mesmo depois): pedem sorteio dirigido, não mais fotos aleatórias.

Gerado por `ml/src/mlinsp/relatorio_qualidade_v2.py` a partir de `execucoes.csv`, `desenho.json` (desenho `b3a7e90242ba`) e dos logits em `ml/artifacts/qualidade_v2/` (fora do git: um clone limpo não reproduz esta página sem retreinar). Reproduzir: `make qualidade-v2-consolidar`, `make qualidade-v2-treinar` e `make qualidade-v2-relatorio`. Números por modelo em `metricas_teste.csv` e `resumo.json`; por execução da curva em `curva.csv`.

## 1. Desenho

- **Pipeline do M7 mudando o mínimo.** MobileNetV3-Small, entrada 224 letterbox, estágio 1 sintético idêntico (o checkpoint do fim do estágio 1 da curva de aprendizado do M7 é reaproveitado por semente), estágio 2 com os rótulos v2.2, a mesma Config (lr, paciência 5, mínimo 10 e teto de 30 épocas, lotes sintéticos intercalados), sementes 0, 1 e 2.
- **Cabeças.** `cena` com 3 classes (digital, eletromecânico, sem_display); `legivel` binária treinada e avaliada só com display (em sem_display o "não" é regra); `motivo` com 4 classes (reflexo, foco, obstrução, distância) só em foto com display e ilegível. A cabeça de defeitos sintéticos continua informativa.
- **Classes raras fora da cabeça de motivo:** `display_apagado` (9 fotos, 4 no treino) e `outro` (1 fotos, 1 no treino). Com 4 e 1 exemplos de treino não há o que aprender; fundi-las numa classe "outro" de 5 exemplos só poria ruído na perda. Essas fotos treinam cena e legível; na avaliação de motivo ficam fora (e o modelo, nelas, sempre erra o motivo). As 5 fotos ilegíveis com display e motivo vazio (no piloto, adjudicação sem motivo único: `ambiguo_v20`) também ficam sem alvo de motivo.
- **Critério de parada `perda`:** CE de cena + BCE de legível (com display) na validação, sem pesos e sem motivo. Na curva de aprendizado do M7 a parada por perda empatou com a por AUROC e superou a macro-F1 (`ml/reports/curva_aprendizado/`). A cena entra porque a rota depende dela (sem_display); motivo fica fora por ser sinal informativo e ter poucas fotos por classe na validação.
- **Rota:** `p_reprovar = p(sem_display) + (1 − p(sem_display))·(1 − p(legível))`. Rótulo da rota: sem_display ou legível = 0.
- **Limiares** escolhidos na validação (22/05), por modelo e por semente, com a mesma regra para todos: `precisao95` = maior recall da fila de reprovar com precisão ponderada ≥ 95,0%; `youden` = máximo de TPR − FPR ponderados. O modelo só sugere fila; o analista decide.
- **Pesos amostrais:** o sorteio reforçou sem_display e eletromecânico (previstos pelo v1). Cada foto pesa N/n da célula lote × categoria do pool; todas as métricas do relatório são ponderadas (estimam o pool). As sem peso ficam em `resumo.json`.
- **Reprodutibilidade:** a semente 0 treinada de novo do zero dá diferença máxima de logits 0.0e+00. O qualidade@v1 recalculado aqui bate com o `p_ilegivel_base.csv` do M7 até 7.1e-08.

### Partição por lote (igual ao M7 v1) e contagens

Treino 20/05 + 21/05; validação 22/05; teste 03/07, com a remoção de vazamento por medidor/id do `particao.py` (fotos rotuladas removidas: 0). Conjuntos rotulados: piloto 200 fotos (ordem 1–200, 2 rotulador(es) por foto, 91 adjudicadas); principal 500 fotos (ordem 1–500, 1 rotulador(es) por foto, 0 adjudicadas).

| Classe (cena / legível) | Treino | Validação | Teste |
| --- | --- | --- | --- |
| digital/ilegivel | 78 | 46 | 42 |
| digital/legivel | 114 | 62 | 60 |
| eletromecanico/ilegivel | 26 | 13 | 12 |
| eletromecanico/legivel | 26 | 10 | 15 |
| sem_display | 94 | 53 | 49 |
| **total** | 338 | 184 | 178 |

| Motivo (ilegível com display) | Treino | Validação | Teste |
| --- | --- | --- | --- |
| (sem motivo) | 237 | 127 | 124 |
| display_apagado | 4 | 3 | 2 |
| distancia | 21 | 16 | 14 |
| foco | 30 | 15 | 12 |
| obstrucao | 15 | 8 | 9 |
| outro | 1 | 0 | 0 |
| reflexo | 30 | 15 | 17 |

Variante v2 + Lab 2: + 163 fotos do treino do Lab 2 (cena: digital 72, sem alvo 59, eletromecanico 17, sem_display 15; legível: 1 90, 0 68, sem alvo 5).

## 2. Rota de produto no teste (03/07)

Prevalência ponderada de "deveria reprovar" no teste: 49,2%. v2 e v2 + Lab 2: média das 3 sementes (limiar de cada semente escolhido na validação).

| Modelo | AUROC rota | AUROC legível | Precisão reprovar | Recall reprovar | Precisão confirmar | Recall confirmar | Cobertura reprovar |
| --- | --- | --- | --- | --- | --- | --- | --- |
| qualidade@v2 (precisao95) | 0,908 (0,862 a 0,946) | 0,865 (0,798 a 0,919) | 90,7% (83,3% a 96,8%) | 57,2% (48,7% a 66,0%) | 69,5% (61,0% a 77,6%) | 94,3% (89,5% a 98,2%) | 31,0% (26,2% a 36,7%) |
| v2 + Lab 2 (precisao95) | 0,923 (0,879 a 0,960) | 0,887 (0,824 a 0,939) | 90,1% (82,6% a 96,4%) | 67,4% (58,6% a 75,7%) | 74,9% (66,7% a 82,4%) | 92,9% (87,3% a 97,6%) | 36,7% (31,0% a 42,9%) |
| qualidade@v1 (rota composta) (precisao95) | 0,908 (0,859 a 0,950) | 0,869 (0,802 a 0,928) | 87,3% (78,2% a 95,3%) | 63,5% (53,7% a 73,9%) | 72,1% (63,5% a 80,7%) | 91,0% (84,2% a 96,9%) | 35,8% (29,3% a 42,7%) |
| qualidade@v1 (score de política) (precisao95) | 0,899 (0,848 a 0,945) | 0,869 (0,802 a 0,928) | 86,4% (76,9% a 94,9%) | 58,8% (49,3% a 69,0%) | 69,6% (60,9% a 78,2%) | 91,0% (84,2% a 96,9%) | 33,5% (27,0% a 40,2%) |
| heurística@v1 (precisao95) | 0,623 (0,543 a 0,694) | 0,656 (0,558 a 0,743) | 100,0% (100,0% a 100,0%) | 2,8% (0,6% a 5,4%) | 51,5% (44,4% a 59,0%) | 100,0% (100,0% a 100,0%) | 1,4% (0,3% a 2,7%) |
| qualidade@v2 (youden) | 0,908 (0,862 a 0,946) | 0,865 (0,798 a 0,919) | 86,2% (78,6% a 92,7%) | 71,1% (62,8% a 79,4%) | 76,5% (68,1% a 84,1%) | 88,6% (82,4% a 94,0%) | 40,8% (34,8% a 47,0%) |
| v2 + Lab 2 (youden) | 0,923 (0,879 a 0,960) | 0,887 (0,824 a 0,939) | 84,9% (77,1% a 91,7%) | 79,8% (72,2% a 87,0%) | 82,1% (74,2% a 89,0%) | 85,8% (78,5% a 92,1%) | 46,4% (40,0% a 52,9%) |
| qualidade@v1 (rota composta) (youden) | 0,908 (0,859 a 0,950) | 0,869 (0,802 a 0,928) | 81,5% (72,9% a 89,7%) | 82,6% (73,9% a 90,2%) | 83,0% (74,1% a 90,7%) | 81,8% (72,5% a 89,9%) | 49,8% (42,5% a 57,3%) |
| qualidade@v1 (score de política) (youden) | 0,899 (0,848 a 0,945) | 0,869 (0,802 a 0,928) | 83,3% (74,7% a 91,3%) | 79,8% (70,5% a 88,0%) | 81,2% (72,1% a 88,9%) | 84,5% (76,2% a 92,2%) | 47,1% (40,1% a 54,5%) |
| heurística@v1 (youden) | 0,623 (0,543 a 0,694) | 0,656 (0,558 a 0,743) | 63,0% (51,0% a 75,0%) | 47,8% (37,0% a 57,8%) | 59,1% (49,7% a 67,5%) | 72,9% (63,4% a 81,7%) | 37,3% (30,0% a 44,6%) |

**Diferenças pareadas (mesmas fotos):**

| Diferença | AUROC rota | AUROC legível | Recall reprovar (precisao95) | Precisão reprovar (precisao95) |
| --- | --- | --- | --- | --- |
| qualidade@v2 − qualidade@v1 (rota composta) | +0,000 (-0,024 a +0,025) | -0,004 (-0,036 a +0,028) | -0,063 (-0,159 a +0,027) | +0,034 (-0,027 a +0,103) |
| qualidade@v2 − qualidade@v1 (score de política) | +0,009 (-0,016 a +0,036) | -0,004 (-0,036 a +0,028) | -0,016 (-0,118 a +0,077) | +0,043 (-0,022 a +0,113) |
| qualidade@v2 − heurística@v1 | +0,285 (+0,218 a +0,363) | +0,209 (+0,129 a +0,299) | +0,544 (+0,459 a +0,635) | -0,093 (-0,167 a -0,032) |
| v2 + Lab 2 − qualidade@v2 | +0,015 (+0,002 a +0,030) | +0,021 (+0,004 a +0,041) | +0,102 (+0,056 a +0,150) | -0,006 (-0,048 a +0,027) |
| v2 + Lab 2 − qualidade@v1 (rota composta) | +0,015 (-0,003 a +0,036) | +0,018 (-0,007 a +0,043) | +0,038 (-0,039 a +0,112) | +0,028 (-0,021 a +0,083) |
| v2 + Lab 2 − qualidade@v1 (score de política) | +0,024 (+0,003 a +0,047) | +0,018 (-0,007 a +0,043) | +0,086 (+0,005 a +0,162) | +0,037 (-0,014 a +0,096) |

**Entre sementes (v2, teste inteiro):** AUROC rota 0,912, 0,907, 0,907; AUROC legível 0,869, 0,855, 0,871; recall reprovar (precisao95) 56,3%, 55,1%, 60,2%.

**Sem peso amostral (a amostra, não o pool):** AUROC rota v2 0,931, v1 composta 0,931, v1 política 0,919, heurística 0,610; precisão/recall reprovar v2 (precisao95) 93,9% / 69,3%.

**Limiares da validação** (p_reprovar ≥ limiar → sugere reprovar): qualidade@v2: precisao95 0,805/0,816/0,612, youden 0,450/0,565/0,612; v2 + Lab 2: precisao95 0,812/0,722/0,834, youden 0,307/0,578/0,661; qualidade@v1 (rota composta): precisao95 0,741, youden 0,509; qualidade@v1 (score de política): precisao95 0,745, youden 0,493; heurística@v1: precisao95 0,634, youden 0,051.

**Matriz da rota** (v2, semente 0: a de menor perda na validação; limiar precisao95; contagem na amostra, sem peso):

| rótulo \ fila | sugere reprovar | confirmar leitura |
| --- | --- | --- |
| deveria reprovar | 71 | 32 |
| deveria confirmar | 4 | 71 |

![precisão x cobertura](precisao_cobertura.png)

**Precisão da fila de reprovar por cobertura** (fração do pool enviada à fila, por ordem de score):

| Cobertura | qualidade@v2 | v2 + Lab 2 | qualidade@v1 (rota composta) | qualidade@v1 (score de política) | heurística@v1 |
| --- | --- | --- | --- | --- | --- |
| 10,0% | 100,0% | 100,0% | 100,0% | 100,0% | 67,4% |
| 20,0% | 96,2% | 97,7% | 96,6% | 93,9% | 67,9% |
| 30,0% | 90,4% | 91,4% | 87,3% | 87,3% | 62,5% |
| 40,0% | 88,0% | 89,9% | 85,6% | 83,9% | 62,4% |
| 50,0% | 80,8% | 82,6% | 80,4% | 81,7% | 60,1% |
| 60,0% | 74,7% | 77,0% | 75,9% | 74,7% | 55,4% |

## 3. Cena e motivo

| Modelo | Acurácia cena | Recall digital | Recall eletromecânico | Precisão eletromecânico | Recall sem_display | Motivo top-1 | Motivo top-2 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| qualidade@v2 | 72,1% (65,8% a 78,2%) | 77,4% (71,0% a 84,3%) | 37,0% (21,9% a 53,6%) | 31,7% (18,0% a 46,9%) | 82,9% (71,6% a 93,5%) | 44,0% (32,6% a 55,9%) | 81,1% (71,4% a 90,2%) |
| v2 + Lab 2 | 75,5% (69,9% a 81,0%) | 81,8% (75,6% a 87,6%) | 40,3% (26,4% a 56,1%) | 43,3% (26,8% a 60,4%) | 82,1% (70,6% a 93,3%) | 44,8% (33,9% a 57,3%) | 84,4% (75,4% a 92,3%) |
| qualidade@v1 | 78,2% (71,9% a 84,4%) | 93,7% (89,9% a 97,2%) | 21,8% (9,5% a 37,0%) | 37,5% (12,5% a 62,5%) | 66,3% (53,4% a 81,7%) | 27,1% (15,6% a 40,2%) | 48,0% (33,9% a 61,9%) |
| qualidade@v2 − qualidade@v1 (diferença, em fração) | -0,061 (-0,124 a +0,001) | -0,164 (-0,233 a -0,097) | +0,153 (-0,006 a +0,313) | -0,058 (-0,285 a +0,149) | +0,166 (+0,046 a +0,279) | +0,169 (-0,015 a +0,337) | +0,330 (+0,184 a +0,478) |

v1: cena mapeada (ocorrência + não medidor → sem_display); motivo = argmax dos defeitos sintéticos mapeados (reflexo → reflexo, fora_de_foco → foco, tampa_suja → obstrução, enquadramento → distância). Acaso no motivo: top-1 25%, top-2 50%. classe mais frequente do treino: empate foco = reflexo (30 cada); chutar a melhor delas (reflexo) acertaria 35,8% no teste (top-1, ponderado); escolher a de maior acerto é conservador, porque torna a referência mais exigente. Na linha de diferença, os valores são frações (0,100 = 10 pp).

**Matriz de cena** (v2, semente 0; contagem, sem peso):

| rótulo \ previsto | digital | eletromecânico | sem_display |
| --- | --- | --- | --- |
| digital | 81 | 13 | 8 |
| eletromecanico | 8 | 11 | 8 |
| sem_display | 2 | 2 | 45 |

**Matriz de cena do qualidade@v1** (mapeada):

| rótulo \ previsto | digital | eletromecânico | sem_display |
| --- | --- | --- | --- |
| digital | 93 | 5 | 4 |
| eletromecanico | 14 | 6 | 7 |
| sem_display | 4 | 5 | 40 |

## 4. Curva de aprendizado (dados v2)

Subamostras aninhadas do treino v2, estratificadas por cena × legível: 3 sorteio(s) × 3 semente(s) nas frações 25%/50%/75%; 100% (338 fotos) = as execuções principais (sementes 0, 1, 2). Validação e teste fixos. Métricas ponderadas no teste.

| Fotos no treino | Execuções | AUROC rota | AUROC legível |
| --- | --- | --- | --- |
| 84 | 9 | 0,857 ± 0,027 | 0,806 ± 0,032 |
| 169 | 9 | 0,891 ± 0,015 | 0,842 ± 0,019 |
| 254 | 9 | 0,902 ± 0,010 | 0,852 ± 0,015 |
| 338 | 3 | 0,908 ± 0,003 | 0,865 ± 0,008 |

![curva](curva_aprendizado.png)

**Projeção para 613 fotos de treino** (extrapolação de 0,86 dobra além do último ponto; ajuste a − b·n^(−c) nas médias com pesos 1/EP², c em grade; IC por bootstrap das fotos do teste e das execuções de cada tamanho, que trata como fixos o pool de treino e o estágio 1, por isso é otimista):

| Métrica | Nível em 338 (ajuste) | Ganho a − b·n^(−c) | IC 95% | c (perfil 95%) | Ganho log-linear | IC 95% |
| --- | --- | --- | --- | --- | --- | --- |
| AUROC rota | 0,908 | +0,009 | +0,001 a +0,019 | 0,89 (0,22 a 2,66) | +0,019 | +0,009 a +0,031 |
| AUROC legível | 0,864 | +0,016 | +0,001 a +0,025 | 0,40 (0,17 a 2,48) | +0,023 | +0,009 a +0,039 |

**O teste também cresce:** com +114 fotos o teste vai de 178 para 292; a meia-largura do IC da AUROC da rota cairia de ~0,042 para ~0,033 (escala 1/√n).

### Classes que continuam com pouco exemplo

Exemplos de treino hoje e o esperado depois das 500 (taxa de cada classe por categoria de sorteio no principal 1–500, aplicada à categoria das 275 fotos novas de treino):

| Classe / motivo | Treino hoje | + esperado | Treino depois |
| --- | --- | --- | --- |
| digital/ilegivel | 78 | 69 | 147 |
| digital/legivel | 114 | 100 | 214 |
| eletromecanico/ilegivel | 26 | 20 | 46 |
| eletromecanico/legivel | 26 | 19 | 45 |
| sem_display | 94 | 67 | 161 |
| motivo display_apagado | 4 | 2 | 6 |
| motivo distancia | 21 | 21 | 42 |
| motivo foco | 30 | 28 | 58 |
| motivo obstrucao | 15 | 14 | 29 |
| motivo outro | 1 | 0 | 1 |
| motivo reflexo | 30 | 23 | 53 |

## 5. Limitações

- **Teste de um lote só (03/07), 178 fotos**; métricas ponderadas dependem do peso de poucas fotos nas células pequenas (eletromecânico e sem_display pesam menos que o comum, porque foram reforçados).
- **Principal com um rotulador só** (sem κ); o piloto foi adjudicado. Ruído de rótulo do principal não está medido.
- **IC com limiares fixos:** o bootstrap reamostra só o teste; os limiares escolhidos na validação ficam fixos, então o IC de precisão e recall das filas é um pouco estreito.
- **A meta de precisão (95,0%) vale na validação;** no teste a fila de reprovar do v2 fica em 90,7%.
- **Mapeamento do Lab 2:** foto digital/eletromecânica ilegível do Lab 2 entra com legível = 0 e cena sem alvo; na v2.2 parte delas seria sem_display (sem alvo de legível). O ganho da variante v2 + Lab 2 é evidência de que mais rótulo ajuda, não de que o rótulo do Lab 2 seja equivalente ao v2.2.
- **Pesos:** o peso usado é recalculado sobre as fotos rotuladas de cada conjunto (N do pool / n rotuladas na célula lote × categoria); a coluna `peso_unido` dos consolidados (piloto + principal de 1.000) não é usada.
- **Projeção:** as duas formas (a − b·n^(−c) e log-linear) dão números diferentes e estão lado a lado; nenhuma é medida. A log-linear não satura e tende a superestimar.
- **v1 com dois scores de rota:** a comparação principal aplica ao v1 a mesma fórmula da v2 (p(sem_display) do v1 = ocorrência + não medidor); o score que a política do v1 usa em produção (p_ilegível) aparece como linha secundária.
- **A comparação com o qualidade@v1 favorece o v2 no rótulo:** o v1 aprendeu o esquema do Lab 2 (cena de 4 classes, legível em todas as fotos) e é avaliado aqui contra a definição v2.2. O mapeamento de cena é exato no sentido v1 → v2, mas a v2.2 chama de sem_display fotos de medidor longe/escuro que o Lab 2 chamaria de digital ilegível.
- **Curva:** mede "mais fotos dos mesmos lotes de treino", com o estágio 1 fixo; o IC da projeção não reamostra o pool nem o estágio 1. A projeção é extrapolação.
- **Fora do escopo:** ONNX, backend e calibração de temperatura da v2 (os limiares são cortes em score, não probabilidades calibradas).

## 6. Tempos

- Estágio 2 por execução (MPS; o tempo depende da carga da máquina): mediana 106 s, total 67 min em 34 execuções. Estágio 1: reaproveitado da curva do M7.
