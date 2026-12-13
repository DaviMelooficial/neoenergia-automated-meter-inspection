# Esquema de rótulos v2.2 (modelo final `qualidade@v2`)

Este é o esquema com que foram rotuladas as fotos que treinam e avaliam o modelo final. O esquema do
Lab 2 (v1) continua em [`../../lab-02/rotulos/esquema.md`](../../lab-02/rotulos/esquema.md); a
seção 7 diz o que mudou. O app de rotulagem e as instruções dadas aos rotuladores estão em
[`../../rotulador_v2/LEIAME.md`](../../rotulador_v2/LEIAME.md).

**Todos os rótulos são humanos.** Nenhum foi gerado, sugerido ou pré-preenchido por modelo. Os
arquivos desta pasta só tiram colunas (a leitura digitada) e trocam o nome da foto pelo id anônimo
(seção 8); nenhum valor de rótulo é alterado.

## 1. Para que serve o rótulo

O modelo ordena cada foto numa fila ("sugere reprovar", "atenção", "confirmar leitura") e o analista
decide. Uma foto deve ser reprovada quando **não comprova a leitura**: não há medidor identificável,
ou os dígitos não podem ser lidos com certeza. O analista também precisa de um **motivo** para
devolver a foto ao campo. Por isso o rótulo tem três perguntas: cena, legível e motivo.

## 2. Classes e definições

| Campo | Valores | Quando se aplica | Entra no modelo como |
| --- | --- | --- | --- |
| **cena** | `digital`, `eletromecanico`, `sem_display` | toda foto | cabeça `cena` (softmax, 3 classes) |
| **legível** | `1` (sim), `0` (não) | só com display; em `sem_display` é `0` por regra do app | cabeça `legivel` (sigmoide), treinada só com display |
| **motivo principal** | `reflexo`, `foco`, `obstrucao`, `distancia`, `display_apagado`, `outro` | só com display e legível = 0 | cabeça `motivo` (softmax, 4 classes: as duas últimas ficam fora, seção 6) |
| **quadro** | `certo`, `errado`, `sem_quadro` | só com display | não entra no modelo (avalia o detector do OCR) |
| leitura digitada | dígitos | só legível = 1 | não entra no modelo; serviu de gabarito do OCR e **não está nesta pasta** |

Definições (as que o rotulador via na tela, tecla `?`):

- **Digital:** medidor eletrônico; a leitura aparece num display LCD/LED de sete segmentos.
- **Eletromecânico:** roletes numerados (ciclométrico) ou relógios de ponteiro; costuma ter disco metálico.
- **Sem display:** **não dá para identificar o tipo do medidor**: medidor longe ou coberto demais,
  foto escura ou borrada a ponto de não se saber o tipo, fachada, portão, poste, caixa fechada,
  algo que não é medidor, foto toda preta.
- **Legível = sim:** todos os dígitos da parte inteira são lidos **sem chutar nenhum**. Um dígito em
  dúvida torna a foto ilegível.
- **Motivo principal** (um só; com mais de um problema, o que mais impede a leitura):
  reflexo (brilho sobre o vidro cobrindo dígitos), foco (tremida ou desfocada), obstrução (vidro ou
  tampa suja, embaçada, riscada, ou objeto na frente), distância/enquadramento (medidor longe demais
  ou display cortado pela borda, mas o tipo é identificável), display apagado, outro (falta de
  iluminação, foto torta, resolução baixa).

## 3. Regras decididas na reunião de calibração

A reunião (davi_melo e ivan) revisou foto a foto as 91 fotos em que o piloto cego discordou e
fixou cinco regras, que valem para todo o principal:

1. **Cena:** a pergunta é "dá para identificar o tipo do medidor?", não "aparece um display?". Se dá
   para dizer o tipo mas não ler, é digital ou eletromecânico, com legível = não e o motivo.
2. **Motivo:** um só, o principal; distância/enquadramento ganhou opção própria.
3. **Legível:** medidor longe ou reflexo leve **não** tornam a foto ilegível se todos os dígitos são
   lidos com certeza; qualquer coisa que deixe **um** dígito em dúvida torna ilegível.
4. **Leitura:** display com dois números → só o da leitura de consumo.
5. **Quadro:** "certo" só se o quadro cobre 100% dos dígitos da leitura.

## 4. Exemplos-limite reais (descritos em palavras)

São as fotos do piloto em que os dois rotuladores discordaram, com a decisão da reunião. As fotos são
do cliente e não podem ser mostradas. Contagem das 91 fotos em desacordo
(`Base cliente/_rotulador_v2/piloto/decisoes_calibracao.csv`); uma foto pode ter mais de um tipo de
desacordo.

| Desacordo | Fotos | Decisão |
| --- | --: | --- |
| Um rotulador viu um medidor, o outro marcou sem display (medidor longe, escuro ou coberto) | 21 | 8 viraram sem_display: medidor tão longe que não dá para dizer o tipo. 13 ficaram com display (digital ou eletromecânico) porque o tipo é identificável; 11 delas ilegíveis: distância em 7 (imputada pela regra abaixo, confirmada pelo Davi em 06/11), obstrução em 3, foco em 1 |
| Digital × eletromecânico | 1 | eletromecânico |
| Legível × ilegível | 7 | 5 legíveis (todos os dígitos lidos com certeza, mesmo com o medidor distante ou um reflexo leve); 2 ilegíveis por reflexo |
| Motivos diferentes (no v2.0 cada um marcava vários) | 31 | um motivo principal: reflexo em 16 (reflexo junto com foco ou enquadramento fica reflexo, o que mais impede a leitura), display apagado em 4 (segmentos fracos ou parcialmente apagados), obstrução em 4 (vidro ou tampa com aparência de sujeira), foco em 3, outro em 1 (falta de iluminação), distância em 3 (decidido na reunião em texto, "enquadramento é o principal apontamento"; a regra abaixo só gravou o valor) |
| Quadro do detector certo × errado | 17 | errado quando o quadro não cobre 100% dos dígitos ou marca outra coisa |
| Leitura digitada diferente | 20 | decidida olhando os dígitos; com dois números no display vale só o de consumo |

**Distância imputada.** Na reunião do piloto a opção distância/enquadramento ainda não existia
(entrou na v2.1), e as fotos ilegíveis em que o problema era esse ficaram com o motivo vazio. O
`rotulador_v2/consolidar.py` (escrito com IA, ver [`../USO-DE-IA.md`](../USO-DE-IA.md)) transforma
"ilegível com display e motivo vazio" em `distancia`; essas linhas têm
`origem_motivo = adjudicado_distancia` em [`piloto_adjudicado.csv`](piloto_adjudicado.csv): 10 fotos
(relatório da adjudicação, `Base cliente/_rotulador_v2/piloto/saida_adjudicada/adjudicacao.md`).
O Davi confirmou em 06/11 que essas imputações são distância (o registro daquele dia fala em 7; o
relatório da adjudicação conta 10). As outras 3 distâncias do piloto vieram por consenso.

Outras 10 fotos foram levadas à reunião por causa da leitura declarada no sistema, não por desacordo,
e não tiveram decisão registrada. A maior fonte de discordância de cena foi a fronteira "medidor
visível mas ilegível" × "sem display": é exatamente a regra 1.

## 5. Processo e números

| Etapa | O quê | Quem |
| --- | --- | --- |
| Sorteio | 1.200 fotos de 10.757 do pool, semente 20261028, estratificado por lote e por categoria prevista pelo modelo do Lab 2 (reforço de sem display e eletromecânico); peso amostral N/n por célula. Fotos já vistas (Lab 2, gabarito do OCR) ficaram fora | script `rotulador_v2/preparar.py` |
| Piloto | 200 fotos, **dupla rotulagem às cegas**: as mesmas fotos, na mesma ordem, sem conversar até os dois terminarem (app v2.0, vários motivos por foto) | Davi e Ivan |
| Concordância | kappa de Cohen por campo, com IC por bootstrap | [`kappa.md`](kappa.md) |
| Calibração | reunião sobre as 91 fotos em desacordo; regras da seção 3; esquema v2.2 | Davi e Ivan |
| Adjudicação | 91 fotos com a decisão da reunião, 109 por consenso | `rotulador_v2/consolidar.py --adjudicacao` |
| Principal | 1.000 fotos no esquema v2.2, um rotulador, 0 puladas (07/11 e 21/11/2026) | Davi |

- **1.200 fotos distintas** (piloto e principal não se sobrepõem), **1.400 rotulagens humanas**,
  **200 fotos com dupla rotulagem cega** (o enunciado pede 50).
- **Kappa do piloto** ([`kappa.md`](kappa.md), 2.000 reamostras): cena **0,81** (0,74 a 0,88),
  legível **0,88** (0,79 a 0,96), quadro 0,66 (0,51 a 0,80). Os seis motivos, marcados como
  multirrótulo no piloto, ficaram todos **abaixo de 0,6**: reflexo 0,52, obstrução 0,46,
  display apagado 0,31, enquadramento 0,30, outro 0,00 e foco −0,11.
- Distribuição final (1.200 fotos): digital 713 (424 legíveis), eletromecânico 165 (84 legíveis),
  sem_display 322. Motivo das 370 ilegíveis com display: distância 107, reflexo 101, foco 87,
  obstrução 58, display apagado 11, outro 1, sem motivo único 5. A tabela por conjunto sai da
  seção 1 do notebook [`../entrega_final.ipynb`](../entrega_final.ipynb).

## 6. O que o kappa mudou no desenho

| Achado | Consequência no modelo |
| --- | --- |
| Cena e legível com κ ≥ 0,8 | São os dois rótulos que decidem a fila: a rota `p_reprovar` usa só `p(sem_display)` e `p(legível)` |
| Motivos multirrótulo com κ < 0,6 (foco negativo) | Na calibração o motivo virou **um principal** com opção de distância; no modelo, a cabeça de motivo é **informativa**: não entra na rota, nem no critério de parada (só CE de cena + BCE de legível), e é avaliada por acerto **top-1 e top-2**, não como decisão |
| O kappa do motivo único (v2.2) não foi medido | O principal tem um rotulador só; a métrica de motivo no teste mede o modelo contra um rótulo cujo ruído não conhecemos |
| `display_apagado` (11 fotos, 6 no treino) e `outro` (1) | Fora da cabeça de motivo: treinam cena e legível, sem alvo de motivo |
| 5 fotos do piloto em consenso (os dois marcaram o mesmo) com mais de um motivo, ou nenhum, no v2.0: sem um principal a escolher (`origem_motivo = ambiguo_v20`; não foram à reunião) | Ficam sem alvo de motivo |
| Defeitos do Lab 2 com κ entre 0,15 e 0,41 | Nunca foram alvo humano; a cabeça de defeitos aprende só com degradação sintética (estágio 1) |

## 7. O que mudou desde o esquema v1 (Lab 2)

| Item | v1 (Lab 2) | v2.2 (final) | Por quê |
| --- | --- | --- | --- |
| Cena | 4 classes: digital, eletromecânico, ocorrência, não medidor | 3 classes: digital, eletromecânico, sem_display | nas duas o tipo do medidor não é identificável e a ação é a mesma (reprovar) |
| Legível | toda foto | só com display | em sem_display o "não" é regra, não julgamento |
| Defeitos / motivo | 5 defeitos multirrótulo | 1 motivo principal entre 6 | κ dos defeitos de 0,15 a 0,41; o analista precisa de um motivo para devolver a foto |
| Regra de "legível" | sem regra explícita para dígito em dúvida | um dígito em dúvida = ilegível; longe ou reflexo leve não tornam ilegível se tudo é lido | fixada na calibração (regra 3) |
| Dupla rotulagem | 50 fotos de controle, 3 rotuladores | 200 fotos, 2 rotuladores, mesma ordem | um bloco único de 200 pares, todos comparáveis em cena |
| Leitura digitada | não havia | só nas legíveis, para o gabarito do OCR | gabarito humano cego do OCR |

## 8. Arquivos desta pasta

| Arquivo | No git? | Conteúdo |
| --- | --- | --- |
| `piloto_por_rotulador.csv` | sim | 400 linhas, uma por foto × rotulador: `id_foto, lote, rotulador, esquema, cena, legivel, motivo_*` (6 colunas 0/1 do esquema v2.0), `quadro, caixa_detector` (1 = o detector achou um quadro), `pulada, segundos_na_foto` |
| `piloto_adjudicado.csv` | sim | 200 linhas, rótulo final do piloto: `origem` (consenso ou adjudicado), `cena, legivel, motivo, origem_motivo, quadro, estrato, peso` |
| `principal.csv` | sim | 1.000 linhas, mesmas colunas, `rotulador` = davi_melo |
| `kappa.md` | sim | gerado por `make entrega-kappa` a partir de `piloto_por_rotulador.csv` (roda sem a base do cliente) |
| `piloto_adjudicado_real.csv`, `principal_real.csv` | **não** (`.gitignore`) | as mesmas linhas, na mesma ordem, com `nome_arquivo` real no lugar do `id_foto`: é o que o treino lê para achar a foto em `Base cliente/` |

- `id_foto = foto_` + os 12 primeiros hex do sha256 do nome do arquivo (`mlinsp.dados.id_foto`);
  `lote` é a data `AAMMDD` da extração.
- A coluna `peso` é o peso amostral do sorteio por conjunto (piloto e principal separados). As
  métricas do modelo usam o peso recalculado por conjunto de avaliação (validação, teste) a partir
  do sorteio (`qualidade_v2.pesos_amostrais`).
- Gerar de novo (exige `Base cliente/_rotulador_v2/`): `make entrega-rotulos`.
