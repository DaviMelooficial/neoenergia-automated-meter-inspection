# Concordância entre rotuladores: piloto do esquema v2

Gerado por `ml/src/mlinsp/rotulos_entrega.py` (`make entrega-kappa`) a partir de [`piloto_por_rotulador.csv`](piloto_por_rotulador.csv), que está no git: a conta roda sem a base do cliente. Mesmo cálculo do `rotulador_v2/consolidar.py`: kappa de Cohen, IC 95% por bootstrap percentil de fotos (2000 reamostras, semente 2026).

- **Rotuladores:** davi_melo e ivan, às cegas: as mesmas 200 fotos, na mesma ordem, sem conversar até os dois terminarem (`rotulador_v2/LEIAME.md`, "Regras").
- **Esquema na hora da rotulagem cega:** v2.0, com vários motivos por foto (uma coluna `motivo_*` por motivo). O motivo principal único e a opção distância/enquadramento vieram depois, na reunião de calibração (esquema v2.2; ver [`esquema.md`](esquema.md)).
- **O que é comparado:** cena em todas as fotos; legível só quando os dois marcaram uma cena com display (em sem_display o "não" é regra do app); cada motivo só quando os dois marcaram ilegível com display; quadro só quando os dois viram o quadro do detector.
- **Régua:** kappa < 0,6 recebe alerta (a mesma do Lab 2).

## Kappa por campo

| campo | n | kappa | IC 95% | concordância | alerta |
| --- | --- | --- | --- | --- | --- |
| cena | 200 | 0,81 | 0,74 a 0,88 | 89,0% |  |
| legível | 132 | 0,88 | 0,79 a 0,96 | 94,7% |  |
| motivo: reflexo | 41 | 0,52 | 0,24 a 0,76 | 75,6% | kappa < 0,6 |
| motivo: foco | 41 | -0,11 | -0,38 a 0,18 | 51,2% | kappa < 0,6 |
| motivo: obstrucao | 41 | 0,46 | 0,00 a 0,84 | 90,2% | kappa < 0,6 |
| motivo: enquadramento | 41 | 0,30 | 0,09 a 0,53 | 61,0% | kappa < 0,6 |
| motivo: display_apagado | 41 | 0,31 | 0,00 a 0,79 | 90,2% | kappa < 0,6 |
| motivo: outro | 41 | 0,00 | 0,00 a 0,00 | 97,6% | kappa < 0,6 |
| quadro do detector | 99 | 0,66 | 0,51 a 0,80 | 82,8% |  |

Reamostras com kappa indefinido (uma categoria só) são descartadas; o IC usa as válidas: motivo_obstrucao 1998, motivo_display_apagado 1989, motivo_outro 1277.

## Com e sem o quadro do detector na tela

O app mostra o quadro de um detector automático do display quando ele acha um. O quadro não pré-preenche nenhum rótulo. Se ele ancorasse a resposta, os dois rotuladores concordariam mais nas fotos com quadro; essa comparação não separa ancoragem de dificuldade (foto em que o detector acha o display tende a ser mais fácil).

| campo, fotos | n | kappa | IC 95% | concordância |
| --- | --- | --- | --- | --- |
| cena, com quadro | 109 | 0,86 | 0,74 a 0,96 | 94,5% |
| cena, sem quadro | 91 | 0,70 | 0,56 a 0,83 | 82,4% |
| legível, com quadro | 99 | 0,82 | 0,64 a 0,95 | 94,9% |
| legível, sem quadro | 33 | 0,77 | 0,37 a 1,00 | 93,9% |

## Matrizes de confusão (linhas: davi_melo; colunas: ivan)

**cena** (n = 200)

| davi_melo \ ivan | digital | eletromecanico | sem_display |
|---|---|---|---|
| digital | 105 | 0 | 13 |
| eletromecanico | 1 | 26 | 7 |
| sem_display | 1 | 0 | 47 |

**legível** (n = 132)

| davi_melo \ ivan | 0 | 1 |
|---|---|---|
| 0 | 41 | 3 |
| 1 | 4 | 84 |

**motivo_reflexo** (n = 41)

| davi_melo \ ivan | 0 | 1 |
|---|---|---|
| 0 | 15 | 3 |
| 1 | 7 | 16 |

**motivo_foco** (n = 41)

| davi_melo \ ivan | 0 | 1 |
|---|---|---|
| 0 | 18 | 8 |
| 1 | 12 | 3 |

**motivo_obstrucao** (n = 41)

| davi_melo \ ivan | 0 | 1 |
|---|---|---|
| 0 | 35 | 0 |
| 1 | 4 | 2 |

**motivo_enquadramento** (n = 41)

| davi_melo \ ivan | 0 | 1 |
|---|---|---|
| 0 | 12 | 15 |
| 1 | 1 | 13 |

**motivo_display_apagado** (n = 41)

| davi_melo \ ivan | 0 | 1 |
|---|---|---|
| 0 | 36 | 4 |
| 1 | 0 | 1 |

**motivo_outro** (n = 41)

| davi_melo \ ivan | 0 | 1 |
|---|---|---|
| 0 | 40 | 0 |
| 1 | 1 | 0 |

**quadro do detector** (n = 99)

| davi_melo \ ivan | certo | errado |
|---|---|---|
| certo | 37 | 2 |
| errado | 15 | 45 |

## Lab 2 (esquema v1)

No Lab 2, 3 rotuladores (Davi, Elizabete e Ivan), 500 rótulos em 329 fotos, 117 fotos com dupla rotulagem às cegas, entre elas 50 fotos de controle vistas por todos. Kappa médio ponderado pelos pares: cena 0,744, legível 0,817; os defeitos ficaram entre 0,148 e 0,410. Fonte: [`ml/reports/kappa.md`](../../ml/reports/kappa.md) e [`lab-02/rotulos/esquema.md`](../../lab-02/rotulos/esquema.md).
