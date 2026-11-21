# qualidade@v2: modelo de qualidade com o esquema de rótulo v2.2

> **Conclusão (teste 03/07, 292 fotos, pesos do pool; IC 95% por bootstrap de fotos, diferenças pareadas).** **Rota "sugere reprovar":** AUROC 0,923 (0,891 a 0,951) no qualidade@v2, 0,886 (0,844 a 0,923) no qualidade@v1 com a mesma fórmula de rota (comparação principal), 0,881 (0,839 a 0,919) no v1 com o score de política (p_ilegível) e 0,645 (0,582 a 0,703) na heurística@v1. v2 − v1: +0,037 (+0,016 a +0,059), a favor de qualidade@v2; v2 − v1 (política): +0,041 (+0,019 a +0,066), a favor de qualidade@v2; v2 + Lab 2 − v1: +0,040 (+0,021 a +0,061), a favor de v2 + Lab 2; v2 − heurística: +0,278 (+0,222 a +0,337), a favor de qualidade@v2. Na regra "precisão ≥ 95,0% na validação", a fila de reprovar fica no teste com precisão 93,3% (88,2% a 97,6%) e recall 60,6% (53,4% a 67,6%) no v2, contra 93,2% (86,5% a 98,4%) e 43,8% (37,0% a 51,2%) no v1 (recall v2 − v1: +0,167 (+0,105 a +0,234), a favor de qualidade@v2). Legível (com display): v2 − v1 +0,044 (+0,015 a +0,074), a favor de qualidade@v2.

> **Onde o esquema v2 se separa do v1.** v2 melhor (IC de v2 − v1 exclui zero): AUROC da rota +0,037 (+0,016 a +0,059); AUROC de legível +0,044 (+0,015 a +0,074); recall da fila de reprovar (precisao95) +0,167 (+0,105 a +0,234); recall de eletromecânico +0,249 (+0,101 a +0,392); recall de sem_display +0,192 (+0,095 a +0,286); motivo top-1 +0,340 (+0,209 a +0,467); motivo top-2 +0,306 (+0,181 a +0,430). v2 pior: recall de digital -0,062 (-0,101 a -0,025). Sem diferença detectável (IC inclui zero): recall da fila de reprovar (youden) +0,020 (-0,025 a +0,067); acurácia de cena +0,023 (-0,018 a +0,062). Referência de motivo: acaso top-1 25% / top-2 50%; classe mais frequente do treino (distancia) acertaria 21,9% no teste (top-1, ponderado). O v2 dá top-1 58,6% (49,5% a 67,4%) e top-2 82,1% (75,3% a 88,2%) (80 fotos). Diferenças em frações (0,100 = 10 pp).

> **500 → 1.000 fotos do principal** (treino de 338 para 613 fotos; modelos das duas rodadas nas mesmas 292 fotos de teste, diferença pareada). AUROC da rota 0,909 (0,875 a 0,939) → 0,923 (0,891 a 0,951). Ganho detectável (IC pareado exclui zero): AUROC da rota +0,014 (+0,004 a +0,024); AUROC de legível +0,020 (+0,006 a +0,035); recall da fila de reprovar (precisao95) +0,043 (+0,009 a +0,081); recall da fila de reprovar (youden) +0,057 (+0,024 a +0,092); recall de digital +0,078 (+0,048 a +0,109); motivo top-1 +0,072 (+0,012 a +0,142). Piora detectável: precisão da fila de reprovar (youden) -0,022 (-0,046 a -0,001). Sem diferença detectável (IC inclui zero): precisão da fila de reprovar (precisao95) -0,003 (-0,024 a +0,015); recall de eletromecânico +0,075 (-0,010 a +0,159); recall de sem_display +0,033 (-0,001 a +0,070); motivo top-2 +0,016 (-0,043 a +0,077). Contra o v1 (rota composta), AUROC da rota: com 500 +0,023 (-0,001 a +0,048), IC inclui zero; com 1.000 +0,037 (+0,016 a +0,059), a favor de qualidade@v2.

> **O que a curva diz sobre rotulagem dirigida.** **Rota e legível:** AUROC da rota +0,049 de 153 para 613 fotos (IC +0,031 a +0,071) e +0,003 no último degrau, 460 → 613 (IC -0,008 a +0,014); AUROC de legível +0,059 de 153 para 613 fotos (IC +0,034 a +0,087) e +0,003 no último degrau, 460 → 613 (IC -0,015 a +0,020). No último degrau a rota não sobe de forma detectável (IC inclui zero ou é negativo): mais fotos do mesmo sorteio não têm ganho de rota demonstrado na faixa medida. **Eletromecânico:** 87 fotos no treino, 36 no teste; recall de cena no v2 45,7% (32,2% a 58,9%). Na curva (de 21 para 87 eletromecânicos no treino, em média) o recall variou +0,213 de 153 para 613 fotos (IC +0,012 a +0,423); o recall subiu com o tamanho do treino (que trouxe junto mais eletromecânicos) dentro da faixa medida. No sorteio, a categoria "eletromecanico" (previsão do v1) rendeu 34,2% de eletromecânicos (38 de 111), contra 13,8% na "comum"; o pool tem 1063 fotos nessa categoria, 111 já rotuladas. Dirigir a rotulagem por ela traz mais eletromecânicos por foto; se isso sobe o recall não está medido aqui. **display_apagado:** 11 foto(s) em todos os rótulos (6 no treino), fora da cabeça de motivo; a curva não mede nada sobre esta classe. A categoria de maior rendimento (eletromecanico) deu 2,7% (3 de 111, ~1 a cada 37 fotos rotuladas; taxa de poucas ocorrências, incerta): nenhuma categoria do sorteio passa disso; juntar exemplos dela pede outro critério de busca, que estes dados não testam. **outro:** 1 foto(s) em todos os rótulos (1 no treino), fora da cabeça de motivo; a curva não mede nada sobre esta classe. A categoria de maior rendimento (sem_display) deu 0,3% (1 de 300, ~1 a cada 300 fotos rotuladas; taxa de poucas ocorrências, incerta): nenhuma categoria do sorteio passa disso; juntar exemplos dela pede outro critério de busca, que estes dados não testam. 

Gerado por `ml/src/mlinsp/relatorio_qualidade_v2.py` a partir de `execucoes.csv`, `desenho.json` (desenho `b9aecaf9856b`) e dos logits em `ml/artifacts/qualidade_v2/` (fora do git: um clone limpo não reproduz esta página sem retreinar). Reproduzir: `make qualidade-v2-consolidar`, `make qualidade-v2-treinar` e `make qualidade-v2-relatorio`. Números por modelo em `metricas_teste.csv` e `resumo.json`; por execução da curva em `curva.csv`. O relatório da rodada das 500 (07/11) está no histórico do git (commit 4d84215).

## 1. Desenho

- **Pipeline do M7 mudando o mínimo.** MobileNetV3-Small, entrada 224 letterbox, estágio 1 sintético idêntico (o checkpoint do fim do estágio 1 da curva de aprendizado do M7 é reaproveitado por semente), estágio 2 com os rótulos v2.2, a mesma Config (lr, paciência 5, mínimo 10 e teto de 30 épocas, lotes sintéticos intercalados), sementes 0, 1 e 2.
- **Cabeças.** `cena` com 3 classes (digital, eletromecânico, sem_display); `legivel` binária treinada e avaliada só com display (em sem_display o "não" é regra); `motivo` com 4 classes (reflexo, foco, obstrução, distância) só em foto com display e ilegível. A cabeça de defeitos sintéticos continua informativa.
- **Classes raras fora da cabeça de motivo:** `display_apagado` (11 fotos, 6 no treino) e `outro` (1 fotos, 1 no treino). Com 6 e 1 exemplos de treino não há o que aprender; fundi-las numa classe "outro" de 7 exemplos só poria ruído na perda. Essas fotos treinam cena e legível; na avaliação de motivo ficam fora (e o modelo, nelas, sempre erra o motivo). As 5 fotos ilegíveis com display e motivo vazio (no piloto, adjudicação sem motivo único: `ambiguo_v20`) também ficam sem alvo de motivo.
- **Critério de parada `perda`:** CE de cena + BCE de legível (com display) na validação, sem pesos e sem motivo. Na curva de aprendizado do M7 a parada por perda empatou com a por AUROC e superou a macro-F1 (`ml/reports/curva_aprendizado/`). A cena entra porque a rota depende dela (sem_display); motivo fica fora por ser sinal informativo e ter poucas fotos por classe na validação.
- **Rota:** `p_reprovar = p(sem_display) + (1 − p(sem_display))·(1 − p(legível))`. Rótulo da rota: sem_display ou legível = 0.
- **Limiares** escolhidos na validação (22/05), por modelo e por semente, com a mesma regra para todos: `precisao95` = maior recall da fila de reprovar com precisão ponderada ≥ 95,0%; `youden` = máximo de TPR − FPR ponderados. O modelo só sugere fila; o analista decide.
- **Pesos amostrais:** o sorteio reforçou sem_display e eletromecânico (previstos pelo v1). Cada foto pesa N/n da célula lote × categoria do pool; todas as métricas do relatório são ponderadas (estimam o pool). As sem peso ficam em `resumo.json`.
- **Reprodutibilidade:** a semente 0 treinada de novo do zero dá diferença máxima de logits 0.0e+00. O qualidade@v1 recalculado aqui bate com o `p_ilegivel_base.csv` do M7 até 7.3e-08.

### Partição por lote (igual ao M7 v1) e contagens

Treino 20/05 + 21/05; validação 22/05; teste 03/07, com a remoção de vazamento por medidor/id do `particao.py` (fotos rotuladas removidas: 0). Conjuntos rotulados: piloto 200 fotos (ordem 1–200, 2 rotulador(es) por foto, 91 adjudicadas); principal 1000 fotos (ordem 1–1000, 1 rotulador(es) por foto, 0 adjudicadas).

| Classe (cena / legível) | Treino | Validação | Teste |
| --- | --- | --- | --- |
| digital/ilegivel | 152 | 70 | 67 |
| digital/legivel | 211 | 105 | 108 |
| eletromecanico/ilegivel | 41 | 25 | 15 |
| eletromecanico/legivel | 46 | 17 | 21 |
| sem_display | 163 | 78 | 81 |
| **total** | 613 | 295 | 292 |

| Motivo (ilegível com display) | Treino | Validação | Teste |
| --- | --- | --- | --- |
| (sem motivo) | 423 | 202 | 210 |
| display_apagado | 6 | 3 | 2 |
| distancia | 60 | 29 | 18 |
| foco | 49 | 22 | 16 |
| obstrucao | 26 | 17 | 15 |
| outro | 1 | 0 | 0 |
| reflexo | 48 | 22 | 31 |

Variante v2 + Lab 2: + 163 fotos do treino do Lab 2 (cena: digital 72, sem alvo 59, eletromecanico 17, sem_display 15; legível: 1 90, 0 68, sem alvo 5).

## 2. Rota de produto no teste (03/07)

Prevalência ponderada de "deveria reprovar" no teste: 48,4%. v2, v2 com 500 e v2 + Lab 2: média das 3 sementes (limiar de cada semente escolhido na validação).

| Modelo | AUROC rota | AUROC legível | Precisão reprovar | Recall reprovar | Precisão confirmar | Recall confirmar | Cobertura reprovar |
| --- | --- | --- | --- | --- | --- | --- | --- |
| qualidade@v2 (precisao95) | 0,923 (0,891 a 0,951) | 0,882 (0,834 a 0,924) | 93,3% (88,2% a 97,6%) | 60,6% (53,4% a 67,6%) | 72,2% (65,6% a 78,8%) | 95,8% (92,7% a 98,5%) | 31,5% (27,3% a 35,9%) |
| qualidade@v2 com 500 (precisao95) | 0,909 (0,875 a 0,939) | 0,862 (0,811 a 0,907) | 93,6% (88,3% a 98,1%) | 56,3% (49,5% a 63,1%) | 70,2% (63,5% a 76,5%) | 96,4% (93,2% a 98,9%) | 29,1% (25,3% a 33,1%) |
| v2 + Lab 2 (precisao95) | 0,926 (0,896 a 0,953) | 0,887 (0,841 a 0,928) | 92,8% (87,9% a 96,9%) | 63,7% (56,9% a 70,4%) | 73,8% (67,5% a 80,1%) | 95,3% (92,0% a 98,0%) | 33,2% (29,0% a 37,7%) |
| qualidade@v1 (rota composta) (precisao95) | 0,886 (0,844 a 0,923) | 0,838 (0,782 a 0,890) | 93,2% (86,5% a 98,4%) | 43,8% (37,0% a 51,2%) | 64,8% (58,2% a 71,4%) | 97,0% (93,7% a 99,4%) | 22,8% (19,2% a 26,9%) |
| qualidade@v1 (score de política) (precisao95) | 0,881 (0,839 a 0,919) | 0,838 (0,782 a 0,890) | 95,4% (88,3% a 100,0%) | 34,6% (27,6% a 41,8%) | 61,6% (55,3% a 68,0%) | 98,4% (96,0% a 100,0%) | 17,5% (13,9% a 21,4%) |
| heurística@v1 (precisao95) | 0,645 (0,582 a 0,703) | 0,690 (0,619 a 0,760) | 79,6% (59,0% a 100,0%) | 9,2% (5,3% a 13,6%) | 53,5% (47,5% a 59,7%) | 97,8% (94,8% a 100,0%) | 5,6% (3,4% a 8,1%) |
| qualidade@v2 (youden) | 0,923 (0,891 a 0,951) | 0,882 (0,834 a 0,924) | 81,2% (75,2% a 86,7%) | 82,7% (77,1% a 88,1%) | 83,8% (77,7% a 89,2%) | 80,9% (74,8% a 86,2%) | 49,9% (44,9% a 55,1%) |
| qualidade@v2 com 500 (youden) | 0,909 (0,875 a 0,939) | 0,862 (0,811 a 0,907) | 83,4% (77,4% a 89,0%) | 77,1% (70,5% a 83,5%) | 80,0% (73,4% a 86,1%) | 85,6% (80,2% a 90,2%) | 44,8% (40,0% a 49,8%) |
| v2 + Lab 2 (youden) | 0,926 (0,896 a 0,953) | 0,887 (0,841 a 0,928) | 85,7% (80,2% a 90,5%) | 78,4% (72,4% a 84,6%) | 81,5% (75,4% a 87,4%) | 87,3% (82,4% a 91,5%) | 44,5% (39,9% a 49,5%) |
| qualidade@v1 (rota composta) (youden) | 0,886 (0,844 a 0,923) | 0,838 (0,782 a 0,890) | 79,1% (71,9% a 85,6%) | 80,7% (73,8% a 87,1%) | 81,5% (74,8% a 87,8%) | 80,0% (72,6% a 86,4%) | 49,4% (43,8% a 55,2%) |
| qualidade@v1 (score de política) (youden) | 0,881 (0,839 a 0,919) | 0,838 (0,782 a 0,890) | 79,8% (72,7% a 86,7%) | 77,3% (70,7% a 84,6%) | 79,3% (72,6% a 86,2%) | 81,6% (74,4% a 87,7%) | 46,9% (41,4% a 52,8%) |
| heurística@v1 (youden) | 0,645 (0,582 a 0,703) | 0,690 (0,619 a 0,760) | 63,7% (53,1% a 74,2%) | 42,1% (34,0% a 50,6%) | 58,8% (52,2% a 65,4%) | 77,5% (70,2% a 84,5%) | 32,0% (26,4% a 37,5%) |

**Diferenças pareadas (mesmas fotos):**

| Diferença | AUROC rota | AUROC legível | Recall reprovar (precisao95) | Precisão reprovar (precisao95) |
| --- | --- | --- | --- | --- |
| qualidade@v2 − qualidade@v1 (rota composta) | +0,037 (+0,016 a +0,059) | +0,044 (+0,015 a +0,074) | +0,167 (+0,105 a +0,234) | +0,001 (-0,059 a +0,065) |
| qualidade@v2 − qualidade@v1 (score de política) | +0,041 (+0,019 a +0,066) | +0,044 (+0,015 a +0,074) | +0,260 (+0,190 a +0,332) | -0,021 (-0,089 a +0,050) |
| qualidade@v2 − heurística@v1 | +0,278 (+0,222 a +0,337) | +0,193 (+0,125 a +0,261) | +0,514 (+0,435 a +0,589) | +0,136 (-0,054 a +0,326) |
| qualidade@v2 − qualidade@v2 com 500 | +0,014 (+0,004 a +0,024) | +0,020 (+0,006 a +0,035) | +0,043 (+0,009 a +0,081) | -0,003 (-0,024 a +0,015) |
| qualidade@v2 com 500 − qualidade@v1 (rota composta) | +0,023 (-0,001 a +0,048) | +0,024 (-0,011 a +0,060) | +0,124 (+0,056 a +0,194) | +0,003 (-0,063 a +0,077) |
| v2 + Lab 2 − qualidade@v2 | +0,004 (-0,002 a +0,010) | +0,004 (-0,004 a +0,014) | +0,031 (+0,001 a +0,061) | -0,005 (-0,023 a +0,011) |
| v2 + Lab 2 − qualidade@v1 (rota composta) | +0,040 (+0,021 a +0,061) | +0,048 (+0,024 a +0,075) | +0,199 (+0,137 a +0,262) | -0,004 (-0,065 a +0,063) |
| v2 + Lab 2 − qualidade@v1 (score de política) | +0,045 (+0,025 a +0,067) | +0,048 (+0,024 a +0,075) | +0,291 (+0,224 a +0,361) | -0,026 (-0,091 a +0,044) |

**Entre sementes (v2, teste inteiro):** AUROC rota 0,914, 0,929, 0,926; AUROC legível 0,867, 0,889, 0,892; recall reprovar (precisao95) 58,2%, 59,7%, 63,8%.

**Sem peso amostral (a amostra, não o pool):** AUROC rota v2 0,941, v1 composta 0,912, v1 política 0,904, heurística 0,624; precisão/recall reprovar v2 (precisao95) 95,3% / 70,3%.

**Limiares da validação** (p_reprovar ≥ limiar → sugere reprovar): qualidade@v2: precisao95 0,914/0,912/0,812, youden 0,521/0,397/0,731; qualidade@v2 com 500: precisao95 0,822/0,846/0,786, youden 0,514/0,583/0,488; v2 + Lab 2: precisao95 0,886/0,794/0,809, youden 0,500/0,682/0,742; qualidade@v1 (rota composta): precisao95 0,901, youden 0,509; qualidade@v1 (score de política): precisao95 0,908, youden 0,509; heurística@v1: precisao95 0,401, youden 0,112.

**Matriz da rota** (v2, semente 2: a de menor perda na validação; limiar precisao95; contagem na amostra, sem peso):

| rótulo \ fila | sugere reprovar | confirmar leitura |
| --- | --- | --- |
| deveria reprovar | 119 | 44 |
| deveria confirmar | 8 | 121 |

![precisão x cobertura](precisao_cobertura.png)

**Precisão da fila de reprovar por cobertura** (fração do pool enviada à fila, por ordem de score):

| Cobertura | qualidade@v2 | qualidade@v2 com 500 | v2 + Lab 2 | qualidade@v1 (rota composta) | qualidade@v1 (score de política) | heurística@v1 |
| --- | --- | --- | --- | --- | --- | --- |
| 10,0% | 100,0% | 100,0% | 100,0% | 100,0% | 100,0% | 72,7% |
| 20,0% | 97,4% | 97,7% | 98,1% | 98,0% | 92,4% | 70,5% |
| 30,0% | 94,2% | 93,3% | 93,7% | 87,1% | 87,0% | 64,5% |
| 40,0% | 90,1% | 86,5% | 89,4% | 83,4% | 81,4% | 62,5% |
| 50,0% | 80,4% | 79,6% | 81,5% | 79,4% | 77,8% | 60,5% |
| 60,0% | 74,0% | 73,0% | 74,6% | 72,8% | 72,7% | 56,9% |

## 3. Cena e motivo

| Modelo | Acurácia cena | Recall digital | Recall eletromecânico | Precisão eletromecânico | Recall sem_display | Motivo top-1 | Motivo top-2 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| qualidade@v2 | 81,2% (77,3% a 84,9%) | 86,9% (83,2% a 90,6%) | 45,7% (32,2% a 58,9%) | 45,0% (30,2% a 59,0%) | 84,2% (75,7% a 93,3%) | 58,6% (49,5% a 67,4%) | 82,1% (75,3% a 88,2%) |
| qualidade@v2 com 500 | 74,2% (69,8% a 78,3%) | 79,1% (74,2% a 83,8%) | 38,2% (24,8% a 52,1%) | 27,8% (16,2% a 39,8%) | 80,9% (72,0% a 90,5%) | 51,4% (41,3% a 60,9%) | 80,5% (72,3% a 87,8%) |
| v2 + Lab 2 | 80,2% (76,1% a 84,1%) | 87,9% (84,2% a 91,5%) | 38,0% (25,1% a 52,7%) | 43,3% (27,6% a 57,9%) | 80,2% (70,6% a 90,2%) | 59,6% (49,7% a 68,3%) | 78,9% (70,9% a 86,0%) |
| qualidade@v1 | 78,9% (74,0% a 83,3%) | 93,1% (90,5% a 95,8%) | 20,8% (10,0% a 32,7%) | 30,8% (14,8% a 48,1%) | 65,0% (55,0% a 77,4%) | 24,6% (15,3% a 34,1%) | 51,4% (40,3% a 62,5%) |
| qualidade@v2 − qualidade@v1 (diferença, em fração) | +0,023 (-0,018 a +0,062) | -0,062 (-0,101 a -0,025) | +0,249 (+0,101 a +0,392) | +0,142 (-0,025 a +0,307) | +0,192 (+0,095 a +0,286) | +0,340 (+0,209 a +0,467) | +0,306 (+0,181 a +0,430) |

v1: cena mapeada (ocorrência + não medidor → sem_display); motivo = argmax dos defeitos sintéticos mapeados (reflexo → reflexo, fora_de_foco → foco, tampa_suja → obstrução, enquadramento → distância). Acaso no motivo: top-1 25%, top-2 50%. classe mais frequente do treino (distancia) acertaria 21,9% no teste (top-1, ponderado). Na linha de diferença, os valores são frações (0,100 = 10 pp).

**Matriz de cena** (v2, semente 2; contagem, sem peso):

| rótulo \ previsto | digital | eletromecânico | sem_display |
| --- | --- | --- | --- |
| digital | 160 | 7 | 8 |
| eletromecanico | 17 | 11 | 8 |
| sem_display | 4 | 5 | 72 |

**Matriz de cena do qualidade@v1** (mapeada):

| rótulo \ previsto | digital | eletromecânico | sem_display |
| --- | --- | --- | --- |
| digital | 159 | 11 | 5 |
| eletromecanico | 21 | 8 | 7 |
| sem_display | 10 | 7 | 64 |

## 4. 500 → 1.000 fotos do principal (pareado no teste atual)

O modelo das 500 é a rodada de 07/11 (desenho `b3a7e90242ba`): treino de 338 fotos e parada na validação daquela rodada (184 fotos). Os pesos não tinham sido gravados, só os logits; ele foi treinado de novo com o mesmo protocolo (sementes 0, 1, 2, mesmo estágio 1, mesma ordem de fotos) e os logits nas fotos de validação e teste daquela rodada batem com os gravados até 0.0e+00. Os dois modelos são avaliados nas MESMAS 292 fotos do teste atual (as 178 do teste antigo estão entre elas), com limiares escolhidos pela mesma regra na MESMA validação (a atual): a diferença 1.000 − 500 é pareada por foto e não mistura o efeito do limiar escolhido com mais ou menos fotos de validação.

| Métrica | v2 com 500 | v2 com 1.000 | 1.000 − 500 (pareada) | qualidade@v1 (rota composta) |
| --- | --- | --- | --- | --- |
| AUROC da rota | 0,909 (0,875 a 0,939) | 0,923 (0,891 a 0,951) | +0,014 (+0,004 a +0,024), a favor de qualidade@v2 | 0,886 (0,844 a 0,923) |
| AUROC de legível | 0,862 (0,811 a 0,907) | 0,882 (0,834 a 0,924) | +0,020 (+0,006 a +0,035), a favor de qualidade@v2 | 0,838 (0,782 a 0,890) |
| recall da fila de reprovar (precisao95) | 56,3% (49,5% a 63,1%) | 60,6% (53,4% a 67,6%) | +0,043 (+0,009 a +0,081), a favor de qualidade@v2 | 43,8% (37,0% a 51,2%) |
| precisão da fila de reprovar (precisao95) | 93,6% (88,3% a 98,1%) | 93,3% (88,2% a 97,6%) | -0,003 (-0,024 a +0,015), IC inclui zero | 93,2% (86,5% a 98,4%) |
| recall da fila de reprovar (youden) | 77,1% (70,5% a 83,5%) | 82,7% (77,1% a 88,1%) | +0,057 (+0,024 a +0,092), a favor de qualidade@v2 | 80,7% (73,8% a 87,1%) |
| precisão da fila de reprovar (youden) | 83,4% (77,4% a 89,0%) | 81,2% (75,2% a 86,7%) | -0,022 (-0,046 a -0,001), a favor de qualidade@v2 com 500 | 79,1% (71,9% a 85,6%) |
| recall de digital | 79,1% (74,2% a 83,8%) | 86,9% (83,2% a 90,6%) | +0,078 (+0,048 a +0,109), a favor de qualidade@v2 | 93,1% (90,5% a 95,8%) |
| recall de eletromecânico | 38,2% (24,8% a 52,1%) | 45,7% (32,2% a 58,9%) | +0,075 (-0,010 a +0,159), IC inclui zero | 20,8% (10,0% a 32,7%) |
| recall de sem_display | 80,9% (72,0% a 90,5%) | 84,2% (75,7% a 93,3%) | +0,033 (-0,001 a +0,070), IC inclui zero | 65,0% (55,0% a 77,4%) |
| motivo top-1 | 51,4% (41,3% a 60,9%) | 58,6% (49,5% a 67,4%) | +0,072 (+0,012 a +0,142), a favor de qualidade@v2 | 24,6% (15,3% a 34,1%) |
| motivo top-2 | 80,5% (72,3% a 87,8%) | 82,1% (75,3% a 88,2%) | +0,016 (-0,043 a +0,077), IC inclui zero | 51,4% (40,3% a 62,5%) |

Diferenças em fração (0,100 = 10 pp). A leitura (onde o ganho é ou não detectável) está na conclusão, no topo.

## 5. Curva de aprendizado (dados v2)

Subamostras aninhadas do treino v2, estratificadas por cena × legível: 3 sorteio(s) × 3 semente(s) nas frações 25%/50%/75%; 100% (613 fotos) = as execuções principais (sementes 0, 1, 2). Validação e teste fixos. Métricas ponderadas no teste.

| Fotos no treino | Execuções | Eletromecânicos no treino (média) | AUROC rota | AUROC legível | Recall eletromecânico |
| --- | --- | --- | --- | --- | --- |
| 153 | 9 | 21 | 0,873 ± 0,011 | 0,824 ± 0,010 | 0,244 ± 0,119 |
| 306 | 9 | 44 | 0,903 ± 0,010 | 0,857 ± 0,014 | 0,317 ± 0,115 |
| 460 | 9 | 66 | 0,920 ± 0,007 | 0,879 ± 0,012 | 0,385 ± 0,085 |
| 613 | 3 | 87 | 0,923 ± 0,008 | 0,882 ± 0,013 | 0,457 ± 0,140 |

![curva](curva_aprendizado.png)

**Variação medida** (média das execuções de cada tamanho; IC 95% por bootstrap das fotos do teste e das execuções de cada tamanho, que trata como fixos o pool de treino e o estágio 1; nada é extrapolado além do maior tamanho):

| Métrica | Do menor ao maior | IC 95% | Último degrau | IC 95% |
| --- | --- | --- | --- | --- |
| AUROC da rota | 153 → 613: +0,049 | +0,031 a +0,071 | 460 → 613: +0,003 | -0,008 a +0,014 |
| AUROC de legível | 153 → 613: +0,059 | +0,034 a +0,087 | 460 → 613: +0,003 | -0,015 a +0,020 |
| recall de eletromecânico (cena) | 153 → 613: +0,213 | +0,012 a +0,423 | 460 → 613: +0,072 | -0,103 a +0,252 |

### Rotulagem dirigida: eletromecânico, display_apagado e outro

A leitura está na conclusão, no topo. Rendimento medido por categoria do sorteio (a categoria é o que o qualidade@v1 previu para a foto; piloto + principal, sem peso):

| Categoria do sorteio | Fotos no pool | Rotuladas | Eletromecânico | display_apagado | outro |
| --- | --- | --- | --- | --- | --- |
| comum | 8387 | 789 | 109 (13,8%) | 7 (0,9%) | 0 (0,0%) |
| eletromecanico | 1063 | 111 | 38 (34,2%) | 3 (2,7%) | 0 (0,0%) |
| sem_display | 1307 | 300 | 18 (6,0%) | 1 (0,3%) | 1 (0,3%) |

## 6. Limitações

- **Teste de um lote só (03/07), 292 fotos**; métricas ponderadas dependem do peso de poucas fotos nas células pequenas (eletromecânico e sem_display pesam menos que o comum, porque foram reforçados).
- **Principal com um rotulador só** (sem κ); o piloto foi adjudicado. Ruído de rótulo do principal não está medido.
- **IC com limiares fixos:** o bootstrap reamostra só o teste; os limiares escolhidos na validação ficam fixos, então o IC de precisão e recall das filas é um pouco estreito.
- **A meta de precisão (95,0%) vale na validação;** no teste a fila de reprovar do v2 fica em 93,3%.
- **Mapeamento do Lab 2:** foto digital/eletromecânica ilegível do Lab 2 entra com legível = 0 e cena sem alvo; na v2.2 parte delas seria sem_display (sem alvo de legível). O ganho da variante v2 + Lab 2 é evidência de que mais rótulo ajuda, não de que o rótulo do Lab 2 seja equivalente ao v2.2.
- **Pesos:** o peso usado é recalculado sobre as fotos rotuladas de cada conjunto (N do pool / n rotuladas na célula lote × categoria); a coluna `peso_unido` dos consolidados (piloto + principal de 1.000) não é usada.
- **500 → 1.000:** a diferença pareada reamostra fotos do teste com as sementes fixas (média das 3 em cada lado); não reamostra o pool de treino nem o estágio 1. O modelo das 500 parou na validação dele (184 fotos), o das 1.000 na atual; os limiares dos dois saem da validação atual. O treino das 1.000 contém o das 500, então a comparação mede "mais fotos do mesmo sorteio", não outro desenho.
- **v1 com dois scores de rota:** a comparação principal aplica ao v1 a mesma fórmula da v2 (p(sem_display) do v1 = ocorrência + não medidor); o score que a política do v1 usa em produção (p_ilegível) aparece como linha secundária.
- **A comparação com o qualidade@v1 favorece o v2 no rótulo:** o v1 aprendeu o esquema do Lab 2 (cena de 4 classes, legível em todas as fotos) e é avaliado aqui contra a definição v2.2. O mapeamento de cena é exato no sentido v1 → v2, mas a v2.2 chama de sem_display fotos de medidor longe/escuro que o Lab 2 chamaria de digital ilegível.
- **Curva:** mede "mais fotos dos mesmos lotes de treino", com o estágio 1 fixo; o IC da variação não reamostra o pool nem o estágio 1. Nada é extrapolado além do maior tamanho; o rendimento por categoria do sorteio é contagem sem peso, e o efeito de rótulos dirigidos sobre as métricas não está medido.
- **Fora do escopo:** ONNX, backend e calibração de temperatura da v2 (os limiares são cortes em score, não probabilidades calibradas).

## 7. Tempos

- Estágio 2 por execução (MPS; o tempo depende da carga da máquina): mediana 84 s, total 54 min em 37 execuções. Estágio 1: reaproveitado da curva do M7.
