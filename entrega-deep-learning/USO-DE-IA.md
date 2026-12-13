# Uso de IA generativa no projeto

Declaração **única do grupo Korvian** (Davi Melo, Elizabete Barbosa e Ivan) para o projeto inteiro,
do Lab 2 a esta entrega final. Ela estende a declaração do Lab 2
([`../lab-02/USO-DE-IA.md`](../lab-02/USO-DE-IA.md)), que continua valendo para aquela entrega.

**Ferramenta:** Claude Code (modelo Claude Opus 5.5), usado pelo grupo no terminal, com acesso ao
repositório e à base local do cliente. Foi usado para escrever código, notebooks, relatórios,
os apps de rotulagem e documentos, e para revisar o próprio trabalho com **agentes separados**
(instâncias do mesmo modelo, em modo só leitura, com o papel de "gate" de código e de dados), que
emitem PASS ou FAIL antes de uma entrega ser considerada pronta. O grupo definiu o problema, tomou
as decisões de produto e de desenho, rotulou as fotos e decidiu o que aceitar.

## O que a IA fez e o que o grupo decidiu

| Etapa | O que pedimos à IA | O que aceitamos | O que descartamos ou mudamos, e por quê |
|---|---|---|---|
| Lab 2 | Ver [`../lab-02/USO-DE-IA.md`](../lab-02/USO-DE-IA.md) | | |
| Linha de base e aplicação (M2 a M8) | Ingestão, heurísticas, banco, filas, auditoria, API e interface | O código, depois de passar nos gates | Várias versões reprovadas pelos gates (abaixo). A decisão de **não aprovar nem reprovar nada sem humano** foi do grupo (28/10) e obrigou a refazer filas, backend e métricas |
| Apps de rotulagem (`rotulador/`, `rotulador_v2/`) | App local só com biblioteca padrão, dupla rotulagem cega, kappa, página de calibração, consolidação com adjudicação | Os apps e o `consolidar.py` | **Pré-rótulo de modelo recusado** (ancora o rotulador e infla o kappa). O `rotulador_v2` mostra o **quadro de um detector automático** do display e pede "quadro certo / errado": ele não preenche nenhum rótulo, mas pode ancorar a resposta de legibilidade. Esse efeito **não foi medido**; a comparação com e sem quadro em [`rotulos/kappa.md`](rotulos/kappa.md) mistura ancoragem com dificuldade da foto |
| Esquema de rótulos v2 | Proposta de esquema a partir dos desacordos do Lab 2 | Cena com 3 classes, legível só com display, motivo | As **regras finais (v2.2) saíram da reunião de calibração** entre Davi e Ivan, foto a foto, sobre os 91 desacordos do piloto. O reforço do sorteio (sem display e eletromecânico) foi aprovado pelo Davi |
| Rótulos | **Nenhuma escolha de rótulo.** A IA não rotulou nem sugeriu rótulo de qualidade (cena, legível, motivo) nem leitura do gabarito v2 | O `consolidar.py`, escrito com IA, aplica uma regra a rótulos humanos (abaixo) | Os rótulos de qualidade e o gabarito v2 do OCR são 100% humanos (D19). O gabarito do OCR do M9/M9c **não** é: foi conferido por um agente de IA e por isso foi substituído (linha do OCR) |
| Modelo (`ml/`) | Treino em dois estágios, rota, limiares, bootstrap, curva de aprendizado, exportação ONNX, relatórios | O código e os relatórios que passaram nos gates de código e de dados | Critério de parada trocado para a perda depois da curva de aprendizado; régua de "diferença detectável" endurecida depois da primeira leitura (D15) |
| OCR (M9, M9b, M9c) | Varredura de motores, pré-processamento e localização; o M9c testou também um modelo de visão e linguagem local (`qwen2.5vl:3b` via Ollama) **como leitor sob teste** | Os protocolos escritos antes da medida e os resultados | O **gabarito do M9 e do M9c foi conferido por um agente de IA**, não por um integrante. Por isso o grupo o substituiu por um **gabarito humano cego** (leitura digitada no `rotulador_v2`), e o número que vale é o desse gabarito: 33,8%. O OCR ficou fora da solução |
| Esta entrega | Notebook final, ficha de arquitetura, README, esquema e kappa dos rótulos, empacotamento | O texto, depois de conferir cada número contra o arquivo que o produziu; o notebook confere sozinho que reproduz o relatório | Números que não tinham fonte medida foram cortados ou marcados como "não medido" |

## Rótulos humanos

- **Lab 2:** 500 rótulos em 329 fotos, por Davi, Elizabete e Ivan.
- **Esquema v2.2:** piloto de 200 fotos rotulado às cegas por Davi e Ivan, desacordos decididos em
  reunião pelos dois; principal de 1.000 fotos rotulado por Davi.
- **Gabarito do OCR v2:** a leitura digitada pelos mesmos rotuladores no `rotulador_v2`.
- Nenhum rótulo de qualidade (cena, legível, motivo) nem leitura do gabarito v2 foi gerado,
  pré-preenchido ou alterado por modelo.
- **Uma regra de código mexeu no motivo de 10 fotos do piloto.** Na reunião de calibração a opção
  distância/enquadramento ainda não existia, e as fotos ilegíveis em que o problema era esse
  ficaram com o motivo vazio. O `rotulador_v2/consolidar.py`, escrito com IA, transforma "ilegível
  com display e motivo vazio" em `distancia`; essas linhas têm `origem_motivo =
  adjudicado_distancia` em [`rotulos/piloto_adjudicado.csv`](rotulos/piloto_adjudicado.csv). A regra
  foi confirmada pelo Davi em 06/11 (o registro do dia fala em 7 imputações; o relatório da
  adjudicação conta 10). Ver [`rotulos/esquema.md`](rotulos/esquema.md), seção 4.
- **Gabarito do OCR do M9 e do M9c:** conferido por um agente de IA, não por um integrante;
  substituído pelo gabarito humano cego v2, que é o que vale. Os CSVs de [`rotulos/`](rotulos/) só tiram a coluna de
  leitura e trocam o nome da foto por um id anônimo.

## O que a IA errou e o grupo pegou

Os erros abaixo foram apontados pelos gates (revisão por agente separado) ou pelo grupo, e
corrigidos antes de virar resultado. A lista vem do registro do projeto.

- **Dado do cliente em arquivo versionado.** Leituras reais de medidor do gabarito do OCR em testes
  e num módulo (gate de dados do M9b, 28/10), e nomes de foto do cliente em arquivos versionados
  desde outubro (rótulos do Lab 2, relatórios da heurística, amostra de inspeção). Foram trocados
  por valores fictícios e por `foto_<hash>`; o histórico do git ainda guarda versões antigas desses
  arquivos.
- **Gabarito conferido por IA tratado como verdade.** O 43,5% de acerto do OCR no M9c dependia de um
  gabarito conferido por agente; com o gabarito humano cego (e um conjunto novo de fotos), o mesmo
  pipeline fez 33,8%.
- **Comparação injusta com o modelo anterior.** A primeira versão do relatório do v2 pontuou o v1
  com uma rota mais fraca que a do v2; o v1 passou a ser avaliado com a mesma fórmula.
- **Intervalos que não sustentavam a frase.** Diferenças comparadas com o IC marginal em vez do
  pareado; IC pareado que reamostrava só fotos, com as sementes fixas; ganho "detectável" de recall
  de digital que não se repetia em outras seeds de bootstrap; uma frase das limitações que afirmava
  ganho do `v2 + Lab 2` que o IC não sustentava. Todas reprovadas pelo gate de dados e refeitas
  (rodadas de 07/11 e 21/11).
- **Bug no app de rotulagem:** um atalho de cena gravava a leitura incompleta (gate de código do
  `rotulador_v2`, 28/10).
- **Selo de reprodutibilidade sobrescrito sem medir de novo** no script do OCR (`--forcar`).
- **Métrica de concordância que se confirma sozinha:** a concordância máquina × analista misturava
  decisões unitárias com decisões em lote tomadas a partir da própria sugestão (backend da solução
  v2).
- **Instrução errada da própria IA:** o relógio do lote reiniciava na primeira seleção e descartava
  o tempo de olhar as miniaturas, o que dobraria as horas economizadas no painel.
- **Texto desta entrega:** na primeira revisão da pasta `entrega-deep-learning/` (05/12), o gate de
  dados reprovou o texto com 5 bloqueantes; as correções (K1, data do v2, escopo dos rótulos humanos,
  régua, paridade, uso do conjunto de teste) estão no commit `fe79583`.
- **Afirmações sem medida** (Lab 2): parâmetros por modelo separado e "treinar do zero sobreajusta",
  escritos sem terem sido medidos.

## Declaração

Os rótulos de qualidade (cena, legível, motivo) e o gabarito v2 do OCR são 100% humanos; o único
passo automático sobre eles é a regra de distância do `consolidar.py`, declarada acima. O gabarito
do OCR do M9/M9c foi conferido por IA e foi substituído. Nenhum número desta entrega foi estimado pela IA: todos saem da
execução do código do repositório, e o notebook [`entrega_final.ipynb`](entrega_final.ipynb) mostra
que o treino refeito do zero chega aos mesmos números do relatório. As decisões de produto, de
esquema de rótulos e do que entra na solução foram do grupo.
