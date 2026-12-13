# Mapa do repositório

O repositório contém o projeto inteiro (modelo, aplicação de inspeção, ferramentas de rotulagem e
documentação de negócio). Para a disciplina de Deep Learning, o que importa é `ml/`, `lab-02/` e
esta pasta.

## Leia

| Caminho | O que é |
| --- | --- |
| [`entrega-deep-learning/`](./) | Esta entrega: README com as respostas, ficha de arquitetura final, notebook executado (`entrega_final.ipynb` + `executar.sh`), rótulos v2.2 anônimos com esquema e kappa (`rotulos/`), uso de IA, decisões, reprodução, figuras e `empacotar.sh` (zip da entrega) |
| [`ml/src/mlinsp/rotulos_entrega.py`](../ml/src/mlinsp/rotulos_entrega.py) | Gera os CSVs anônimos de `entrega-deep-learning/rotulos/` a partir dos rótulos do `rotulador_v2` e calcula o `kappa.md` do piloto |
| [`ml/src/mlinsp/`](../ml/src/mlinsp/) | Pacote Python do modelo. `modelo.py` (MobileNetV3-Small multitarefa), `qualidade.py` e `train_quality.py` (treino do v1 em dois estágios), `qualidade_v2.py` e `treino_qualidade_v2.py` (v2), `degradacao.py` (defeitos sintéticos), `particao.py` (partição por lote), `calibracao.py`/`calibrate.py` (temperatura e limiar), `evaluate.py`/`avaliacao.py` (métricas e bootstrap), `curva_aprendizado.py`, `export_onnx.py`/`export_onnx_v2.py` (ONNX e contrato), `relatorio_qualidade_v2.py` (relatório do v2), `heuristicas.py` (linha de base clássica), `ocr*.py` e `verificacao.py` (OCR) |
| [`ml/tests/`](../ml/tests/) | Testes do pacote; rodam sem os dados do cliente |
| [`ml/reports/`](../ml/reports/) | Saídas das execuções (relatórios, JSON, CSV agregados, gráficos). Ver índice abaixo |
| [`ml/scripts/`](../ml/scripts/) | Scripts dos experimentos de OCR (M9, M9b, M9c, gabarito v2) |
| [`lab-02/`](../lab-02/) | Lab 2 da disciplina: ficha de arquitetura, notebook executado, esquema de rótulos, registro de uso de IA. Origem das escolhas de arquitetura (K1 a K4) |

### Índice de `ml/reports/`

| Caminho | Conteúdo |
| --- | --- |
| `qualidade_v2/` | **Modelo entregue** `qualidade@v2`: relatório, `resumo.json`, `metricas_teste.csv`, curva, contrato do ONNX |
| `20261016-213656/` | `qualidade@v1` (marco M7): treino, calibração, avaliação, paridade. O nome da pasta é o carimbo da rodada, usado pelo código (`ml/reports/<RODADA>/`) |
| `20261016-212320/` | Rodada do v1 descartada (paciência 3; ver `decisoes.md`, D8) |
| `curva_aprendizado/` | Curva de aprendizado do v1 e escolha do critério de parada |
| `heuristicas*` | Linha de base clássica (`heuristica@v1`, marco M5) |
| `kappa.md` | Concordância entre rotuladores no Lab 2 |
| `ocr_*` | Experimentos de OCR (M9, M9b, M9c, gabarito v2) |
| `operacao_m8.md`, `orfas.md` | Operação da aplicação e investigação de dados; fora do escopo de DL |

## Pode ignorar

| Caminho | O que é |
| --- | --- |
| `app/backend/` | API FastAPI, worker que roda o `.onnx`, banco Postgres, filas, auditoria e trilha. Interessa só `src/inspecao/inference/qualidade_onnx.py` (inferência do contrato ONNX) |
| `app/frontend/` | Interface web do analista (React + Vite) |
| `docker-compose.yml`, `.env.example`, alvos de banco/API/front no `Makefile` | Deploy da aplicação |
| `rotulador/`, `rotulador_v2/` | Apps locais de rotulagem (só biblioteca padrão do Python) usados para produzir os rótulos humanos do Lab 2 e do v2.2. Úteis para entender o protocolo de rotulagem (`rotulador_v2/LEIAME.md`), não o modelo |
| `CRIPS-DM/` | Documentação de negócio do projeto pelo CRISP-DM (problema, dados, arquitetura da solução) e exports para o cliente |

## O que não está no repositório

- `Base cliente/`: fotos e planilhas da Neoenergia (dado operacional do cliente).
- `ml/artifacts/`: pesos, logits, caches e os `.onnx` exportados.
- Gabaritos e resultados de OCR por foto (têm leituras reais) e os rótulos do esquema v2.2 por foto.
