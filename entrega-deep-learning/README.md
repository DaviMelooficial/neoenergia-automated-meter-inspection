# Triagem de fotos de medidor com uma CNN multitarefa (entrega final)

Grupo Korvian (Davi Melo, Elizabete Barbosa, Ivan) · Projeto 4 · Deep Learning · Korvian × Neoenergia PE

Entrega final do laboratório de Deep Learning: o modelo `qualidade@v2`, na estrutura do Lab 2
([`../lab-02/`](../lab-02/), mantido como histórico). Cada número abaixo está ligado ao arquivo que
o produziu.

## Entregáveis

| Pedido | Onde | Situação |
| --- | --- | --- |
| Ficha de arquitetura, versão final | [`ARQUITETURA.md`](ARQUITETURA.md) | As 14 seções do Lab 2, com o modelo final e números medidos, e a seção "O que mudou desde o Lab 2" |
| Código executado do zero, com saídas | [`entrega_final.ipynb`](entrega_final.ipynb) + [`executar.sh`](executar.sh) (`make entrega`); código em [`../ml/src/mlinsp/`](../ml/src/mlinsp/) | Executado do zero em 9,2 min num Apple M5 (MPS): rótulos e kappa, partição, sanidade, treino das 3 sementes (estágios 1 e 2), limiares, teste com IC, curva, paridade ONNX |
| Rótulos: esquema e ≥ 300 fotos rotuladas | [`rotulos/esquema.md`](rotulos/esquema.md), [`rotulos/*.csv`](rotulos/) | **1.200 fotos distintas**, 1.400 rotulagens humanas |
| 50 fotos com dupla rotulagem às cegas e kappa de Cohen | [`rotulos/piloto_por_rotulador.csv`](rotulos/piloto_por_rotulador.csv), [`rotulos/kappa.md`](rotulos/kappa.md) | **200 fotos** com dupla rotulagem cega; κ por campo com IC por bootstrap (seção C3) |
| README com respostas, tabelas e leitura dos resultados | este arquivo | Seções 0 a I |
| Uso de IA | [`USO-DE-IA.md`](USO-DE-IA.md) | Declaração do grupo para o projeto inteiro |

Apoio: [`decisoes.md`](decisoes.md) (decisões D1 a D19, com alternativas descartadas),
[`reproduzir.md`](reproduzir.md) (ambiente e comandos), [`mapa_do_repositorio.md`](mapa_do_repositorio.md)
(o que cada pasta contém) e [`figuras/`](figuras/).

## Como reproduzir

As fotos do cliente não estão no repositório e não podem ser publicadas. Com a pasta
`Base cliente/` na raiz:

```bash
cd ml && uv sync && cd ..
make entrega          # executa entrega_final.ipynb do zero (~9 min num Apple M5) e confere as saídas
make entrega-zip      # zip da entrega em dist/, só com arquivos versionados e sem dado do cliente
```

Sem a base do cliente, rodam o kappa (`make entrega-kappa`, que regera [`rotulos/kappa.md`](rotulos/kappa.md)
a partir do CSV versionado) e os testes (`cd ml && uv run pytest -q`). O notebook lê os rótulos com
o nome real da foto de `rotulos/*_real.csv`, fora do git, gerados por `make entrega-rotulos`; sem
eles, para com uma mensagem. Detalhes em [`reproduzir.md`](reproduzir.md).

**O que o notebook prova.** O conjunto sintético do estágio 1, gerado de novo, é idêntico ao do
treino do relatório. Treinadas do zero (estágio sintético e estágio humano), as 3 sementes dão pesos
do fim do estágio 1 e logits do modelo final idênticos aos do relatório (diferença máxima 0,0); os
pesos finais da semente 2 são idênticos aos do `.onnx` exportado. A partir dos logits, os
limiares, os pontos e os IC de AUROC, precisão e recall são os mesmos de
[`resumo.json`](../ml/reports/qualidade_v2/resumo.json) (o notebook faz `assert`), e a semente de
produção reproduz as métricas do contrato do `.onnx`. Não refaz a curva de aprendizado (27 treinos;
lê as métricas por execução de [`curva.csv`](../ml/reports/qualidade_v2/curva.csv)) nem os modelos
de comparação (v1 e heurística, lidos dos artefatos gravados).

---

## 0. Problema e custo do erro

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

---

## C. Rótulos e partição

**C1. Esquema.** [`rotulos/esquema.md`](rotulos/esquema.md): cena com 3 classes (digital,
eletromecânico, sem_display), "legível?" só quando há display, e **um** motivo principal quando
ilegível (reflexo, foco, obstrução, distância, display apagado, outro). Os exemplos-limite são casos
reais de discordância do piloto, descritos em palavras, com a decisão da reunião de calibração.

- **Rótulos humanos.** Os rótulos de qualidade (cena, legível, motivo) e o gabarito v2 do OCR são
  100% humanos; nenhum foi gerado ou pré-preenchido por modelo. O gabarito do OCR do M9/M9c foi
  conferido por um agente de IA e por isso foi substituído pelo gabarito humano cego (seção H).
  Um passo automático: em 10 fotos do piloto, ilegíveis com motivo vazio porque a opção distância
  ainda não existia na reunião, o `consolidar.py` (escrito com IA) pôs `distancia`
  (`origem_motivo = adjudicado_distancia`); o Davi confirmou a regra em 06/11. O registro do uso de
  IA está em [`USO-DE-IA.md`](USO-DE-IA.md).
- **Quadro do detector na tela de rotulagem.** O `rotulador_v2` mostra o quadro de um detector
  automático do display e pede "quadro certo / errado". Ele não pré-preenche nenhum rótulo, mas pode
  ancorar a resposta de legibilidade; esse efeito não foi medido.
- **Fotos:** JPEG 360×480 (retrato) do coletor. Na versão atual do repositório, nenhum arquivo
  contém foto, leitura real ou nome de arquivo de foto do cliente (nos CSVs o nome virou
  `foto_<hash>`); o histórico do git ainda guarda versões antigas de alguns arquivos com os nomes.

**C2. Quantas fotos.** **1.200 fotos distintas**, sorteadas de um pool de 10.757 (fotos já usadas no
Lab 2 e no OCR ficaram fora), estratificadas por lote e com reforço de sem_display e eletromecânico:

| Conjunto | Fotos | Quem rotulou | Arquivo |
| --- | --: | --- | --- |
| Piloto | 200 | Davi e Ivan, às cegas; 91 desacordos decididos na reunião de calibração | [`piloto_por_rotulador.csv`](rotulos/piloto_por_rotulador.csv) (400 linhas), [`piloto_adjudicado.csv`](rotulos/piloto_adjudicado.csv) |
| Principal | 1.000 | Davi, no esquema v2.2 | [`principal.csv`](rotulos/principal.csv) |

| Classe (cena / legível) | Treino 20/05 + 21/05 | Validação 22/05 | Teste 03/07 |
| --- | --: | --: | --: |
| digital / ilegível | 152 | 70 | 67 |
| digital / legível | 211 | 105 | 108 |
| eletromecânico / ilegível | 41 | 25 | 15 |
| eletromecânico / legível | 46 | 17 | 21 |
| sem_display | 163 | 78 | 81 |
| **total** | **613** | **295** | **292** |

([`qualidade_v2/relatorio.md`](../ml/reports/qualidade_v2/relatorio.md), seção 1; notebook, seção 2.)
**Amostragem com peso:** cada foto pesa N/n da célula lote × categoria, e as métricas são
ponderadas para estimar a base, não a amostra (D14). O rotulador também pede a leitura do display,
usada só no gabarito do OCR (seção H), nunca no modelo de qualidade; ela não está nos CSVs da entrega.

**C3. Dupla rotulagem às cegas.** As 200 fotos do piloto foram rotuladas pelos dois na mesma ordem,
sem conversa até o fim ([`rotulos/kappa.md`](rotulos/kappa.md), gerado pelo código a partir do CSV
versionado; 2.000 reamostras):

| Campo | n | κ de Cohen | IC 95% | ≥ 0,6? |
| --- | --: | --: | --- | :--: |
| Cena | 200 | **0,81** | 0,74 a 0,88 | sim |
| Legível | 132 | **0,88** | 0,79 a 0,96 | sim |
| Quadro do detector | 99 | 0,66 | 0,51 a 0,80 | sim |
| Motivo: reflexo | 41 | 0,52 | 0,24 a 0,76 | não |
| Motivo: obstrução | 41 | 0,46 | 0,00 a 0,84 | não |
| Motivo: display apagado | 41 | 0,31 | 0,00 a 0,79 | não |
| Motivo: enquadramento | 41 | 0,30 | 0,09 a 0,53 | não |
| Motivo: outro | 41 | 0,00 | 0,00 a 0,00 | não |
| Motivo: foco | 41 | −0,11 | −0,38 a 0,18 | não |

**Leitura:**
- Cena e legível, os dois rótulos que decidem a fila, são confiáveis. A cena subiu de 0,744 no Lab 2
  (4 classes, [`kappa.md`](../ml/reports/kappa.md)) para 0,81 com 3 classes. Quase todo desacordo de
  cena foi a fronteira "com display" × "sem display" (21 de 22 fotos), que virou a regra 1 da
  calibração.
- Os motivos foram marcados no piloto como multirrótulo (esquema v2.0) e ficaram todos abaixo de 0,6.
  **Consequência de desenho:** o esquema passou a **um motivo principal** com opção de distância; a
  cabeça de motivo é **informativa** (fora da rota e do critério de parada) e é avaliada por acerto
  top-1 e top-2. O κ do motivo único não foi medido: o principal tem um rotulador.
- No Lab 2, os defeitos tiveram κ de 0,148 a 0,410: por isso **defeito nunca foi alvo
  supervisionado com rótulo humano** (D6).

**C4. Partição por lote, com prova numérica.** Treino 20/05 + 21/05, validação 22/05, teste 03/07
([`particao.py`](../ml/src/mlinsp/particao.py)). Depois de atribuir o conjunto pelo lote, sai da
validação toda foto cujo id ou número de medidor já está no treino, e sai do teste o que já está em
treino ou validação. Na base inteira (6.285 / 3.063 / 2.992 fotos) e no subconjunto rotulado, o
notebook (seção 2) mostra zero `id_externo` e zero medidor em comum entre os três pares de
conjuntos, com `assert`. O medidor só é conhecido nas fotos com linha na planilha: 866 fotos
(427 / 242 / 197) não têm linha, ficam fora do pool do sorteio e entram na prova só pelo id; o teste [`test_particao.py`](../ml/tests/test_particao.py) acusa vazamento
numa partição aleatória sintética.

- A remoção tirou 0 fotos: entre fotos, só 5 compartilham medidor com outra, todas no mesmo lote. O
  medidor repetido entre lotes aparece nas linhas da planilha sem foto (0 a 4 por par de lotes).
- O que a partição por lote garante, e um sorteio de fotos não garantiria, é medir o modelo numa
  extração nova: o lote de 03/07 é seis semanas posterior aos outros e mede também a deriva
  temporal.

---

## B. O modelo em código

**B1. Arquitetura.** MobileNetV3-Small pré-treinada no ImageNet como extrator (576 canais após o pool)
e cabeças lineares com dropout 0,2 ([`modelo.py`](../ml/src/mlinsp/modelo.py)). Entrada 224×224 com
letterbox (lado maior a 224, preenchimento com a média), normalização ImageNet. **934.509
parâmetros**, todos treinados no estágio 2. A tabela de formas está no notebook, seção 3.

| Cabeça | v1 (`qualidade@v1`) | v2 (`qualidade@v2`) | Perda |
| --- | --- | --- | --- |
| cena | 4 classes | 3 classes | entropia cruzada com peso de classe (desbalanceamento) |
| legível | binária, todas as fotos | binária, só com display | BCE com logits (`pos_weight`) |
| motivo | não existe | 4 classes, só ilegível com display | entropia cruzada |
| defeitos | 5 saídas, só sintético | igual ao v1, informativa | BCE com logits |

Rota de produto do v2: `p_reprovar = p(sem_display) + (1 − p(sem_display))·(1 − p(legível))`
([`qualidade_v2.py`](../ml/src/mlinsp/qualidade_v2.py)). As perdas recebem logits.

**Por que leve e por que multitarefa.** No Lab 2 (K4), uma espinha com três cabeças contra dois
modelos separados: AUROC de legível 0,909 ± 0,003 contra 0,873 ± 0,012, cena dentro da tolerância de
0,02, metade dos parâmetros (932.778 contra 1.859.786) e metade da latência em CPU (19,9 ms contra
39,5 ms) ([`../lab-02/README.md`](../lab-02/README.md), K4). Na entrada nativa 480×360, nenhuma
métrica de qualidade (legível, defeitos) melhorou mais de 0,02; a cena ganhou +0,058, mas não decide
nada, e a latência em CPU cai 55% com 224 (19,4 → 8,7 ms) (K1). Por isso 224 com letterbox. O
servidor de produção roda em CPU.

**B2. Treino.** Dois estágios ([`train_quality.py`](../ml/src/mlinsp/train_quality.py),
[`qualidade.py`](../ml/src/mlinsp/qualidade.py),
[`treino_qualidade_v2.py`](../ml/src/mlinsp/treino_qualidade_v2.py)); a configuração gravada está em
[`qualidade_v2/desenho.json`](../ml/reports/qualidade_v2/desenho.json).

1. **Estágio 1, sintético (rótulo fraco).** 2.500 fotos do treino com score da heurística ≤ 0,05 viram
   uma versão limpa e uma degradada com 1 ou 2 defeitos fabricados (borrão gaussiano ou de movimento,
   reflexo, tampa suja, enquadramento, display apagado:
   [`degradacao.py`](../ml/src/mlinsp/degradacao.py)). 5.000 exemplos, só a cabeça de defeitos tem
   alvo. 6 épocas, AdamW, lr 3e-4 com cosseno.
2. **Estágio 2, rótulos humanos.** Extrator com lr 5e-5 e cabeças com lr 1e-3, weight decay 1e-4,
   lote 32, lotes sintéticos intercalados com peso 0,5 na perda.
   Augmentation: flip horizontal (p = 0,5) e jitter de brilho e contraste de ±10%. O flip espelha
   os dígitos, o que seria errado para ler o número, mas a tarefa aqui é legibilidade, cena e
   defeito, que não dependem da orientação.
   Parada antecipada com paciência 5, mínimo de 10 e teto de 30 épocas. No v1 o critério foi a
   macro-F1 de legível; no v2, a perda de validação (CE de cena + BCE de legível), escolhida pela
   curva de aprendizado (seção G).
3. **Sementes e reprodutibilidade.** 3 sementes (0, 1, 2) mais uma repetição da semente 0. A
   repetição dá diferença máxima de logits 0,0 em MPS (Apple)
   ([`qualidade_v2/relatorio.md`](../ml/reports/qualidade_v2/relatorio.md), seção 1). No notebook,
   as 3 sementes treinadas do zero, inclusive o estágio 1, também dão 0,0 contra os logits do
   relatório (e contra os pesos do fim do estágio 1; os pesos finais, só na semente 2, contra os
   exportados). Melhor época: 12, 18 e 15. Curvas de treino:
   [`figuras/final_curvas_treino.png`](figuras/final_curvas_treino.png).

---

## D. Sanidade e linha de base

| Verificação (notebook, seção 3) | Esperado | Medido |
| --- | --: | --: |
| CE inicial de cena (cabeças novas, semente 0) | ln 3 = 1,099 | 1,153 |
| BCE inicial de legível | ln 2 = 0,693 | 0,710 |
| CE inicial de motivo | ln 4 = 1,386 | 1,462 |
| Sobreajuste de 16 fotos reais | ~0 | 3,170 → 0,0085 em 60 passos |

**Linhas de base** nas mesmas 292 fotos do teste: a heurística clássica `heuristica@v1` (marco M5,
Laplaciano, bordas e cor) e o modelo do Lab 2 levado ao M7, `qualidade@v1`, avaliado com a mesma
fórmula de rota (seção F).

---

## E. Confiança e recusa: limiares escolhidos só na validação

Os limiares saem **só da validação** (22/05) e ficam congelados para o teste.

- **v1:** escala de temperatura por NLL e limiar de rejeição = maior cobertura com zero foto legível
  rejeitada na validação, arredondado para cima em 3 casas (o ruído MPS × CPU × onnxruntime é ~1e-5).
  Limiar 0,976 ([`20261016-213656/relatorio.md`](../ml/reports/20261016-213656/relatorio.md), seção 4).
  Gráfico: [`figuras/v1_cobertura_risco_teste.png`](figuras/v1_cobertura_risco_teste.png).
- **v2:** dois pontos de operação. `precisao95` = maior recall da fila de reprovar com precisão
  ponderada ≥ 95% (vira o limiar "sugere reprovar"); `youden` = máximo de TPR − FPR (vira o limite
  da fila "atenção"). Na semente de produção: 0,8119 e 0,7313
  ([`contrato_qualidade@v2.json`](../ml/reports/qualidade_v2/contrato_qualidade@v2.json)); o
  notebook (seção 5) reencontra os limiares das 3 sementes.
- **Sem temperatura no v2:** os limiares são escolhidos sobre o próprio `p_reprovar`, e uma
  temperatura em cada cabeça mudaria a ordenação. O score não é uma probabilidade calibrada: ECE
  ponderado 0,058 na validação e 0,064 no teste
  ([`figuras/final_confiabilidade.png`](figuras/final_confiabilidade.png)); isso não muda nenhuma
  fila. Precisão por cobertura no teste:
  [`figuras/final_precisao_cobertura.png`](figuras/final_precisao_cobertura.png).

---

## F. Resultados no teste

**Fonte única.** Todos os números abaixo saem dos arquivos citados, gerados pelo código do
repositório; o notebook (seção 6) recalcula os do v2, do v1 e da heurística e confere com
`resumo.json`. Teste = lote 03/07, nunca usado em treino, parada ou escolha de limiar. Ele foi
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

---

## G. Curva de aprendizado

- **v1 (M7, 20 a 163 rótulos):** AUROC no teste de 0,710 para 0,857 entre 20 e 120 rótulos; o degrau
  120 → 163 é inconclusivo e depende do critério de parada. Na validação, parar pela perda supera
  parar pela macro-F1 por 2,0 erros-padrão pareados, na fronteira da regra de 2 EP, e empata com
  parar pela AUROC; por isso o v2 para pela perda. Na curva do v1 a perda comparada era só a BCE de
  legível; o v2 usa CE de cena + BCE de legível, extensão que não foi testada à parte ([`curva_aprendizado/relatorio.md`](../ml/reports/curva_aprendizado/relatorio.md);
  figura [`figuras/v1_curva_aprendizado.png`](figuras/v1_curva_aprendizado.png)). A projeção para
  500 ou mais rótulos é extrapolação e está marcada como tal.
- **v2 (153 a 613 fotos):** AUROC da rota +0,049 (+0,031 a +0,071) de 153 para 613; o último degrau
  460 → 613 dá +0,003 (−0,008 a +0,014), ausência de evidência e não platô
  ([`qualidade_v2/relatorio.md`](../ml/reports/qualidade_v2/relatorio.md), seção 5; figuras
  [`figuras/v2_curva_aprendizado.png`](figuras/v2_curva_aprendizado.png) e
  [`figuras/final_curva_aprendizado.png`](figuras/final_curva_aprendizado.png), esta gerada pelo
  notebook). Dobrar o principal de 500
  para 1.000 fotos subiu a AUROC da rota de 0,909 para 0,923 (pareado: +0,014, +0,002 a +0,026),
  classificado como "no limite": o IC exclui zero em alguma seed de bootstrap, mas não por 0,01 ou
  mais em todas as 5.

| Fotos de treino (v2) | 153 | 306 | 460 | 613 |
| --- | --: | --: | --: | --: |
| AUROC da rota, média ± desvio (9 execuções; 3 em 613) | 0,874 ± 0,011 | 0,903 ± 0,010 | 0,920 ± 0,007 | 0,923 ± 0,008 |

(Notebook, seção 7, a partir de [`curva.csv`](../ml/reports/qualidade_v2/curva.csv) e do treino de
613 refeito no notebook.)

---

## H. OCR: o que foi testado e por que não está em produção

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

---

## I. Deploy e paridade PyTorch × ONNX

O modelo é exportado para ONNX ([`export_onnx_v2.py`](../ml/src/mlinsp/export_onnx_v2.py)) com um
contrato JSON (entrada, pré-processamento, limiares, sha256 do `.onnx`, paridade e métricas). O
backend ([`qualidade_onnx.py`](../app/backend/src/inspecao/inference/qualidade_onnx.py)) roda o
`.onnx` com onnxruntime em CPU.

- **v2:** 587 fotos, tolerância 1e-4. Diferença máxima de logit 9,7e-5 nas cabeças do critério do
  contrato (cena, legível e motivo, e as probabilidades) e 8,7e-6 no `p_reprovar`; na cabeça de
  defeitos, fora do critério, 3,1e-4, acima de 1e-4 ([`contrato_qualidade@v2.json`](../ml/reports/qualidade_v2/contrato_qualidade@v2.json), chave
  `paridade`). Uma das 295 fotos da validação, a que define o limiar, troca de fila por essa
  diferença; nenhuma do teste ([relatório v2](../ml/reports/qualidade_v2/relatorio.md), seção 6).
  O notebook (seção 8) confere o sha256 do `.onnx`, mostra que os pesos da semente 2 treinada do
  zero são idênticos aos exportados e mede de novo a paridade e a latência do modelo (onnxruntime em CPU num Apple M5, threads no padrão, a mesma foto 200 vezes depois de 10 de aquecimento, sem decodificar o JPEG: p50 1,4 ms, p95 1,8 ms). Esse número não se compara com os
  8,7 ms do Lab 2 (1 thread, outra medição) nem com o servidor de produção.
- **v1:** torch × onnxruntime em 100 fotos abaixo de 1e-5 nas probabilidades; backend × torch nas
  11.419 fotos, máximo 6,0e-6 e 0 decisões diferentes; latência no worker 5,4 ms por foto
  ([`20261016-213656/relatorio.md`](../ml/reports/20261016-213656/relatorio.md), resumo).
- Os arquivos `.onnx` (3,6 MB cada) não estão no git; o hash está no contrato.

---

## Limitações e próximos passos

- Teste de **um lote só** (03/07, 292 fotos); métricas ponderadas dependem de poucas fotos nas
  células pequenas.
- O principal v2 tem **um rotulador por foto**: o ruído desse rótulo não está medido. O κ do piloto
  foi medido no esquema v2.0, antes da calibração; o do motivo único (v2.2) não foi medido.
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
  medir κ, reconhecedor de dígitos treinado para o OCR, e a comparação com uma rede própria treinada
  do zero, que ficou sem medir.
