# Curva de aprendizado do modelo de qualidade (M7)

> **Conclusão:** de 20 para 120 rótulos, a curva sobe forte (AUROC no teste de 0,710 para 0,857). O degrau de 120 para 163 é **inconclusivo e depende da parada**: -0,013 ± 0,015 com o critério do M7 (macro-F1) e +0,005 ± 0,005 com `auroc`; +0,005 ± 0,006 com `perda`. Por isso, o degrau final não serve de evidência de que o rótulo deixou de render. Na validação, `perda` supera o macro-F1 por 2,0 EP pareados, na fronteira da regra de 2 EP; `auroc` fica a 1,6 EP do macro-F1. Entre `perda` e `auroc` há empate (|Δ| < 2 EP): estes dados não escolhem entre eles. Com `perda` em todos os tamanhos (sementes 0, 1, 2), o AUROC vai de 0,657 (20) a 0,868 (163). Contra uma meta de 1.500–2.000, o argumento é outro: o ganho projetado de 1.000 para 2.000 é ≤ +0,020 em todas as variantes, e ≤ +0,015 sem depender do ponto de 163. De 163 para 500, a projeção vai de +0,009 a +0,045 nas formas de potência (principal +0,027, IC 95% de +0,001 a +0,058); o log-linear dá +0,075. Esses números são **extrapolação**.

Gerado por `ml/src/mlinsp/curva_aprendizado.py`. Desenho `0f3908b9ecf7`, versão 1. Os números saem de `execucoes.csv` (uma linha por execução), `resumo.json`, `desenho.json` e `heuristica.json` desta pasta. "Heurística" é sempre a `heuristica@v1` do M5.

**Reprodução.** O `--so-relatorio` lê os logits e as fotos do teste em `ml/artifacts/curva/`, que fica fora do git. **Um clone limpo não reproduz esta página sem retreinar.** Os comandos de treino são `make m7-curva`, `make m7-curva-passos`, `make m7-curva-parada CRITERIO=…` e `make m7-curva-criterio CRITERIO=perda`.

## 1. Desenho

- **Pipeline do M7 sem mudança** (Config gravada em `desenho.json`):
  - estágio 1 sintético: 2500 fontes e 6 épocas;
  - estágio 2: paciência 5, mínimo de 10 e teto de 30 épocas;
  - treino (20/05 e 21/05, 163 rotuladas), validação (22/05, 82 rotuladas) e teste (03/07, 83 com legível sem empate).
- **Só muda o treino humano do estágio 2.** A subamostra é estratificada por legível e aninhada dentro de cada sorteio. Todos os tamanhos saem do mesmo pool, então os tamanhos grandes se sobrepõem muito entre sorteios.
- **Variantes:**
  - `epocas`, o protocolo do M7: uma passada pelo treino por época;
  - `passos`: toda época tem os passos do treino completo (6 lotes de 32).
- **Critérios de parada** (coluna `criterio`):
  - `f1`: macro-F1 de legível a 0,5 na validação, o do M7;
  - `auroc`: AUROC de legível na validação;
  - `perda`: BCE de legível na validação.
  Paciência, mínimo e teto são os mesmos nos três.
- **Estágio 1** treinado uma vez por semente e reaproveitado por todos os tamanhos, variantes e critérios.

| Variante | Critério | n | Execuções | Sorteios | Sementes |
| --- | --- | --- | --- | --- | --- |
| epocas | auroc | 120 | 7 | 1 | 0,1,2,3,4,5,6 |
| epocas | auroc | 163 | 7 | 1 | 0,1,2,3,4,5,6 |
| epocas | f1 | 20 | 18 | 6 | 0,1,2 |
| epocas | f1 | 40 | 18 | 6 | 0,1,2 |
| epocas | f1 | 80 | 18 | 6 | 0,1,2 |
| epocas | f1 | 120 | 19 | 5 | 0,1,2,3,4,5,6 |
| epocas | f1 | 163 | 7 | 1 | 0,1,2,3,4,5,6 |
| epocas | perda | 20 | 9 | 3 | 0,1,2 |
| epocas | perda | 40 | 9 | 3 | 0,1,2 |
| epocas | perda | 80 | 9 | 3 | 0,1,2 |
| epocas | perda | 120 | 13 | 3 | 0,1,2,3,4,5,6 |
| epocas | perda | 163 | 7 | 1 | 0,1,2,3,4,5,6 |
| passos | f1 | 20 | 9 | 3 | 0,1,2 |
| passos | f1 | 40 | 9 | 3 | 0,1,2 |
| passos | f1 | 80 | 9 | 3 | 0,1,2 |
| passos | f1 | 120 | 9 | 3 | 0,1,2 |

**Desenho desequilibrado:**
- n = 120 rodou com 5 sorteios, contra 6 nos demais;
- as sementes 3, 4, 5, 6 rodaram só em n = 120, 163; o bloco balanceado usa as sementes 0, 1, 2.


## 2. Reprodução do M7 (n = 163)

Diferença máxima de logits contra `ml/artifacts/m7/20261016-213656/logits_s*.npz`: 0,0.

| Semente | AUROC teste | macro-F1 a 0,5 |
| --- | --- | --- |
| 0 | 0,872 | 0,766 |
| 1 | 0,875 | 0,789 |
| 2 | 0,851 | 0,801 |
| média ± desvio | **0,866 ± 0,013** | **0,785 ± 0,018** |

O `avaliacao.json` do M7 dá AUROC 0,866 ± 0,013 e macro-F1 0,785 ± 0,018 (média ± desvio).

Com as 7 sementes, o AUROC em 163 é 0,844 ± 0,037. Nas sementes 0, 1, 2, ele é 0,866 ± 0,013; nas demais, 0,828.

## 3. Curva com épocas fixas e o critério do M7

Teste (03/07, 83 fotos). Média ± desvio das execuções (sorteio × semente).

| Rótulos | Execuções | AUROC teste | PR-AUC teste | macro-F1 (limiar da validação) | macro-F1 a 0,5 | AUROC validação |
| --- | --- | --- | --- | --- | --- | --- |
| 20 | 18 | 0,710 ± 0,084 | 0,655 ± 0,086 | 0,666 ± 0,067 | 0,603 ± 0,060 | 0,658 ± 0,074 |
| 40 | 18 | 0,783 ± 0,043 | 0,719 ± 0,051 | 0,717 ± 0,051 | 0,672 ± 0,035 | 0,738 ± 0,051 |
| 80 | 18 | 0,828 ± 0,035 | 0,794 ± 0,050 | 0,738 ± 0,034 | 0,721 ± 0,044 | 0,808 ± 0,046 |
| 120 | 19 | 0,857 ± 0,026 | 0,847 ± 0,029 | 0,761 ± 0,032 | 0,764 ± 0,035 | 0,864 ± 0,029 |
| 163 | 7 | 0,844 ± 0,037 | 0,826 ± 0,043 | 0,753 ± 0,047 | 0,753 ± 0,035 | 0,857 ± 0,057 |
| heurística@v1 | | 0,670 | 0,624 | 0,651 | | |

![curva](curva_aprendizado.png)

## 4. Épocas fixas × passos fixos (bloco balanceado)

As duas colunas usam os mesmos sorteios e sementes da variante de passos. O ponto de 163 (treino completo) é comum às duas e usa só essas sementes.

| Rótulos | AUROC, épocas fixas | AUROC, passos fixos | Δ (passos − épocas) | macro-F1, épocas | macro-F1, passos |
| --- | --- | --- | --- | --- | --- |
| 20 | 0,663 ± 0,092 | 0,687 ± 0,094 | +0,023 | 0,627 | 0,618 |
| 40 | 0,787 ± 0,049 | 0,806 ± 0,060 | +0,019 | 0,712 | 0,713 |
| 80 | 0,822 ± 0,038 | 0,844 ± 0,033 | +0,022 | 0,741 | 0,744 |
| 120 | 0,850 ± 0,029 | 0,861 ± 0,028 | +0,011 | 0,761 | 0,759 |
| 163 | 0,866 ± 0,013 | 0,866 ± 0,013 | +0,000 | 0,753 | 0,753 |

- **Subida de 20 para 120:** +0,186 com épocas fixas e +0,174 com passos fixos. A diferença é +0,012, com EP pareado por sorteio × semente de 0,016 (9 unidades; o EP não pareado seria 0,046). É indistinguível de zero: com os passos igualados, a subida continua sendo de rótulo.
- **Último degrau (120 → 163):** +0,016 com épocas fixas e +0,005 com passos fixos.

## 5. Critério de parada: o degrau 120 → 163

- **Com o critério do M7, em n = 163:** a correlação entre a época escolhida e o AUROC de teste é 0,76, e entre o AUROC de validação e o de teste é 0,95.
- **As duas correlações são puxadas pela semente 4**, a que escolheu a época mais cedo. Sem ela, ficam em 0,50 e 0,44, em 6 pontos. A validação separa a execução que parou cedo, mas pouco ordena as demais.
- **A semente 4** rodou 10 épocas e escolheu o checkpoint da época 3, com AUROC de teste 0,766.

Sorteio 0, mesmas sementes nos três critérios, épocas fixas. "Época" aparece como escolhida/rodadas.

| Critério | AUROC 120 | AUROC 163 | AUROC validação 163 | Época em 163 por semente | Degrau 120→163 por semente | Degrau médio ± EP |
| --- | --- | --- | --- | --- | --- | --- |
| auroc | 0,857 ± 0,020 | 0,862 ± 0,014 | 0,890 | 16/21, 20/25, 29/30, 30/30, 30/30, 11/16, 18/23 | +0,000, +0,006, +0,011, +0,021, +0,014, -0,002, -0,017 | +0,005 ± 0,005 |
| f1 | 0,857 ± 0,021 | 0,844 ± 0,037 | 0,857 | 19/24, 19/24, 21/26, 26/30, 3/10, 12/17, 8/13 | +0,004, +0,004, +0,028, +0,017, -0,088, -0,012, -0,043 | -0,013 ± 0,015 |
| perda | 0,860 ± 0,017 | 0,866 ± 0,019 | 0,892 | 28/30, 20/25, 29/30, 30/30, 17/22, 25/30, 28/30 | +0,011, +0,006, +0,011, +0,021, -0,024, +0,018, -0,004 | +0,005 ± 0,006 |

**Comparação pareada por semente entre critérios** (A − B). Há empate quando |Δ| < 2 EP.

| n | A − B | Sementes | Δ AUROC validação ± EP | Leitura | Δ AUROC teste ± EP |
| --- | --- | --- | --- | --- | --- |
| 163 | auroc − f1 | 7 | +0,0331 ± 0,0207 | empate | +0,017 ± 0,012 |
| 120 | auroc − f1 | 7 | +0,0096 ± 0,0042 | A melhor | -0,000 ± 0,004 |
| 163 | auroc − perda | 7 | -0,0014 ± 0,0047 | empate | -0,004 ± 0,006 |
| 120 | auroc − perda | 7 | +0,0015 ± 0,0021 | empate | -0,003 ± 0,003 |
| 163 | f1 − perda | 7 | -0,0344 ± 0,0171 | B melhor | -0,021 ± 0,009 |
| 120 | f1 − perda | 7 | -0,0081 ± 0,0039 | B melhor | -0,003 ± 0,002 |

- **`auroc` − `f1` no teste, em n = 163:** +0,017 ± 0,012 (EP pareado). Nas sementes em que o f1 escolheu checkpoint cedo (época < 15 de 30): s4 +0,087 (época 3), s5 -0,002 (época 12), s6 +0,025 (época 8); nas demais, média de +0,003. Nas sementes 0, 1, 2, é +0,000; sem a semente 4, +0,006 ± 0,004. Isso mostra a **instabilidade do f1**, não o tamanho do ganho do critério.

- **`perda` − `f1` no teste, em n = 163:** +0,021 ± 0,009 (EP pareado). Nas sementes em que o f1 escolheu checkpoint cedo (época < 15 de 30): s4 +0,066 (época 3), s5 +0,029 (época 12), s6 +0,038 (época 8); nas demais, média de +0,004. Nas sementes 0, 1, 2, é +0,002; sem a semente 4, +0,014 ± 0,007. Isso mostra a **instabilidade do f1**, não o tamanho do ganho do critério.
- **Validação:** `perda` supera o macro-F1 por 2,0 EP pareados, na fronteira da regra de 2 EP; `auroc` fica a 1,6 EP do macro-F1. Entre `perda` e `auroc` há empate (|Δ| < 2 EP): estes dados não escolhem entre eles. Nada aqui dá a um deles autoridade sobre o outro, nem à projeção feita com um deles.

**Curva com `perda` contra `f1`, no mesmo bloco** (sementes 0, 1, 2; sorteios 0, 1, 2 nos tamanhos menores que 163):

| Rótulos | AUROC, f1 | AUROC, perda | Δ |
| --- | --- | --- | --- |
| 20 | 0,663 ± 0,092 | 0,657 ± 0,123 | -0,007 |
| 40 | 0,787 ± 0,049 | 0,797 ± 0,058 | +0,009 |
| 80 | 0,822 ± 0,038 | 0,844 ± 0,030 | +0,022 |
| 120 | 0,850 ± 0,029 | 0,859 ± 0,022 | +0,010 |
| 163 | 0,866 ± 0,013 | 0,868 ± 0,018 | +0,002 |

## 6. Ganho marginal e ruído do degrau (critério do M7)

| Degrau | ΔAUROC (média) | Por dobra | EP pareado do teste | EP das execuções |
| --- | --- | --- | --- | --- |
| 20 → 40 | +0,073 | +0,073 | 0,015 | 0,022 |
| 40 → 80 | +0,044 | +0,044 | 0,012 | 0,013 |
| 80 → 120 | +0,029 | +0,050 | 0,014 | 0,010 |
| 120 → 163 | -0,013 | -0,030 | 0,011 | 0,015 |

- **EP pareado do teste** (0,011 a 0,015): as mesmas fotos são reamostradas para os dois tamanhos.
- **EP das execuções** (0,010 a 0,022): é o ruído de semente e de parada. Ele é maior que o do teste em 3 de 4 degraus.
- **O degrau 120 → 163** depende do critério de parada (seção 5). Não leia o degrau como um platô medido.

**Variância de sorteio × semente** (bloco balanceado). O componente de sorteio é √(var das médias por sorteio − var de semente / k), cortado em 0.

| Rótulos | Sorteios | Desvio de semente | Desvio entre médias | Componente de sorteio |
| --- | --- | --- | --- | --- |
| 20 | 6 | 0,059 | 0,073 | 0,064 |
| 40 | 6 | 0,046 | 0,021 | 0,000 |
| 80 | 6 | 0,032 | 0,023 | 0,014 |
| 120 | 5 | 0,031 | 0,012 | 0,000 |

**Ressalva:** os sorteios dos tamanhos grandes dividem a maior parte do pool, então o componente de sorteio é subestimado por construção.

## 7. Extrapolação (NÃO medida)

- **Estimador:** a − b·n^(−c) ajustado nas **médias por tamanho**, com pesos 1/EP², c numa grade de 0,05 a 3, a ≤ 1 e b ≥ 0.
- **IC por bootstrap** (2000 reamostragens): o mesmo estimador, reamostrando juntas as fotos do teste (pareado) e as execuções dentro de cada tamanho.
- **O peso dos tamanhos com muitas execuções está superestimado.** As execuções de um tamanho não são independentes: os sorteios dividem fotos do pool e as sementes dividem o checkpoint do estágio 1. O 1/EP² trata essas execuções como independentes.

| Forma | Parâmetros | AUROC 500 | AUROC 2.000 | Ganho 163→500 | Ganho 1.000→2.000 |
| --- | --- | --- | --- | --- | --- |
| **a − b·n^(−c), todas as execuções** | a = 0,913, c = 0,67 | 0,889 | 0,904 | +0,027 | +0,006 |
| IC 95% (bootstrap) | | 0,800 a 0,960 | 0,806 a 0,982 | +0,001 a +0,058 | +0,000 a +0,020 |
| sem o menor tamanho | a = 0,890, c = 0,93 | 0,880 | 0,887 | +0,019 | +0,003 |
| perfil em c (Δχ² ≤ 3,84) | c de 0,29 a 1,40; a de 0,862 a 1,000 | | 0,862 a 0,946 | +0,007 a +0,044 | +0,000 a +0,015 |
| a + b·ln n, truncado em 1 | b = 0,067 por ln | 0,948 | 1,000 | +0,075 | +0,006 |
| maior tamanho só nas sementes do bloco balanceado | a = 0,953, c = 0,49 | 0,904 | 0,928 | +0,036 | +0,010 |
| sem o maior tamanho medido | a = 1,000, c = 0,39 | 0,917 | 0,951 | +0,045 | +0,015 |
| curva de passos fixos (bloco balanceado) | a = 0,878, c = 1,31 | 0,875 | 0,878 | +0,009 | +0,001 |
| curva com `perda` (bloco: sementes 0, 1, 2) | a = 0,879, c = 1,35 | 0,876 | 0,879 | +0,010 | +0,001 |

- **O nível absoluto não é firme:** ele muda com a forma e com o ponto de 163. Não cite "o AUROC em 2.000" ou "a assíntota" como número.
- **O que é robusto:** de 1.000 para 2.000, todas as variantes dão ≤ +0,020.
- **Limites do IC:**
  - não reamostra o pool de treino nem os checkpoints do estágio 1, então é otimista;
  - o log-linear foi truncado em 1;
  - a incerteza da forma funcional fica nas linhas de variantes.

## 8. Teto de leitura humana

- **Subconjunto e referência:** fotos do teste com 2 ou mais rotuladores (26 fotos, 62 pares de rotulador contra a maioria dos demais). Em 12 fotos há só 2 rotuladores, e lá "a maioria dos demais" é o outro rotulador.
- **Humano:** acurácia balanceada de 0,934 (IC 95% por bootstrap de fotos: 0,83 a 1,00), com TPR 0,923 e FPR 0,056 (positivo = ilegível).
- **Modelo nos mesmos pares e contra a mesma referência** (163 rótulos, média de 3 sementes do bloco balanceado): acurácia balanceada de 0,809 no limiar da validação e de 0,871 no melhor limiar do próprio subconjunto (oráculo).
- **AUROC do modelo nas 25 fotos com legível:** 0,900. Esse número usa outra referência: o rótulo do teste, que é a maioria de **todos** os rotuladores, não a referência par a par.
- **Leitura:** é uma régua de leitura humana num subconjunto pequeno, não um limite do AUROC.

## 9. Limitações

- **Teste de 83 fotos de um lote só (03/07).** Na comparação entre tamanhos ele pesa pouco, porque é pareado. Pesa no nível absoluto e na generalização para outros lotes, que não foi medida.
- **Ruído de rótulo:** a métrica é medida contra a maioria dos rotuladores. A concordância entre eles está em `ml/reports/kappa.md`, e a régua humana na seção 8.
- **Treino de um só período (20/05 e 21/05).** A curva mede "mais fotos dos mesmos lotes".
- **Estágio 1 fixo:** a curva mede o valor do rótulo humano dado o pré-treino sintético.
- **Teto de 30 épocas:** ele interage com n, e o sentido do efeito não foi identificado. Em n = 120, as execuções que bateram no teto têm AUROC de 0,875 (n = 11), contra 0,833 (n = 8) das que pararam antes.

## 10. O que fazer com isso (meta de rotulagem)

1. **Não fixar meta de 1.500–2.000 de treino.** O motivo não é o degrau 120→163, que é inconclusivo. O ganho projetado de 1.000 para 2.000 é ≤ +0,020 em todas as variantes, e ≤ +0,015 sem depender do ponto de 163.
2. **O ganho até ~500 de treino é pequeno e incerto:** de +0,009 a +0,045 nas formas de potência (principal +0,027, IC de +0,001 a +0,058); o log-linear dá +0,075. É extrapolação.
3. **Trocar o critério de parada antes de rotular mais.** Em n = 163, `perda` − `f1` dá +0,021 ± 0,009 no teste (pareado por semente). O ganho vem das execuções em que o f1 escolheu checkpoint cedo, então o que ele mostra é a instabilidade do f1. Em n = 120, a validação repete a vantagem: `auroc` − `f1` +0,0096 ± 0,0042 (2,3 EP); `perda` − `f1` +0,0081 ± 0,0039 (2,1 EP). Adotar o critério novo exige uma rodada nova do M7 (`qualidade@v2`), e a decisão é do Davi.
4. **Entre `perda` e `auroc`, os dados não escolhem.** Qualquer um dos dois resolve a parada precoce. A projeção feita com um deles não tem mais autoridade que a feita com o outro.
5. **Poder da próxima medição.** O EP pareado do teste no degrau 120→163 é de ~0,011, então 2 EP ≈ 0,021. Com 150–200 rótulos novos, o treino iria a 313–363. O ganho projetado de 163 para lá é de +0,018 a +0,021 (principal); +0,008 a +0,009 (`perda`). **Com o teste atual, a medição só detecta ganhos ≥ ~0,02**, e só se o ruído de semente também ficar abaixo disso. A regra "subir a meta só se o degrau passar de 2 EP" tende a responder não por falta de poder, não por falta de ganho. O EP do teste cai com 1/√n: para que 2 EP fique em ~0,010, o teste precisaria de ~4–5× as fotos de hoje ((0,021/0,010)² ≈ 4,5×).
6. **Confusão de lote.** Rótulos de lotes novos no treino, medidos contra um teste de lote único (03/07), misturam o efeito de n com o efeito do lote. Para separar os dois, compare três braços com as mesmas sementes:
   - (a) os 163 atuais;
   - (b) os 163 atuais mais os 150–200 novos (313–363 fotos, das quais 48–55% novas);
   - (c) 163 no total, com a **mesma fração** de novas que (b): ~78–90 novas e o resto dos atuais.
   A identidade (b) − (a) = [(b) − (c)] + [(c) − (a)] vale com qualquer fração. Ler a primeira parcela como "efeito de n" e a segunda como "efeito de lote" exige que (b) e (c) tenham a mesma fração. Para isso, a subamostra de (c) precisa ser estratificada por **lote × legível**. Hoje o código estratifica só por legível, e um `--tamanhos` sorteado do pool só atinge a fração em média. O estrato por lote precisa existir antes dessa medição.
7. **Proposta (é proposta, não medida):**
   - fixar o critério de parada (um dos que empatam);
   - rotular 150–200 de treino de lotes novos e, se a decisão depender do degrau, um teste maior;
   - remedir com `--tamanhos 163 <total>` (313–363, conforme o que for rotulado) e os três braços acima, com ~10 sementes;
   - se o teste não crescer, decidir a meta pelo custo, porque um degrau abaixo de 2 EP não será visto.
