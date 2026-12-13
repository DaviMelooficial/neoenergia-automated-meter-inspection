# Como reproduzir

## O que roda sem os dados do cliente

As fotos e as planilhas da Neoenergia **não são públicas** e não estão no repositório. Sem elas:

- **Roda:** a suíte de testes do pacote de ML (`ml/tests/`, 273 testes, ~40 s numa máquina Apple M5).
  Os testes usam imagens e tabelas sintéticas geradas no próprio teste: partição e prova de
  vazamento, degradação sintética com semente, perdas mascaradas, métricas e bootstrap, curva de
  aprendizado, rota e pesos do v2, exportação ONNX com paridade (a mesma arquitetura, sem
  pesos do ImageNet e sem treino), pré-processamento e scripts do OCR.
  Roda também `make entrega-kappa`, que refaz `entrega-deep-learning/rotulos/kappa.md` a partir do
  CSV versionado do piloto.
- **Não roda:** treino, calibração, avaliação, curva, exportação e OCR. Todos leem as fotos de
  `Base cliente/`. Os pesos treinados e os logits ficam em `ml/artifacts/` (fora do git), então os
  relatórios em `ml/reports/` também não se regeneram num clone limpo. Não há um caminho de
  "smoke test" de treino com dados sintéticos fora da suíte de testes.

Os relatórios versionados (`ml/reports/**/*.md`, `.json`, `.csv`) são a saída das execuções e
registram commit, desenho (`desenho.json`, com hash de configuração e dos rótulos) e semente.

## Ambiente

| Item | Versão usada |
| --- | --- |
| Python | 3.12 (`requires-python = "==3.12.*"` em `ml/pyproject.toml`) |
| Gerenciador | [uv](https://docs.astral.sh/uv/) 0.12; dependências travadas em `ml/uv.lock` |
| PyTorch / torchvision | torch 2.13.0 (lock) |
| onnxruntime | 1.29.0 (lock), CPU |
| Device | `mps` quando disponível (Apple Silicon), senão `cpu` (`mlinsp.modelo.escolher_device`) |
| Grupo opcional `ocr` | easyocr, pytesseract, rapidocr-onnxruntime; o M9c usa também Ollama com `qwen2.5vl:3b` e o binário do Tesseract |

```bash
uv python install 3.12
cd ml && uv sync              # dependências de treino e testes
cd ml && uv run pytest -q     # 273 testes, sem dados do cliente
```

`make setup` instala também o backend e o frontend, que não são necessários para a parte de DL.

A determinação foi medida em MPS: a semente 0 treinada duas vezes dá diferença máxima de logits 0,0.
Em CPU os logits diferem do treino em MPS em até ~1,5e-4 (`contrato_qualidade@v2.json`,
`paridade.max_dif_logits_cpu_vs_treino`).

## Formato esperado dos dados

`Base cliente/` na raiz do repositório (ignorada pelo git), uma pasta por lote:

```text
Base cliente/
  PSP_EXTRATLEITIMPL_<AAMMDD>_<HHMM>/
    <planilha do lote>.csv          # separador ";", UTF-8
    PSP_EXTRATLEITIMPL_<AAMMDD>_<HHMM>_<id de 20 dígitos>_<seq de 3 dígitos>.jpg
  _rotulador_v2/                    # rótulos do esquema v2.2 (piloto e principal)
```

- Colunas da planilha lidas pelo ML (`ml/src/mlinsp/dados.py`): `Foto do medidor` (nome do arquivo),
  `Numero do medidor` (um ou mais, separados por `/`, usado para a remoção de vazamento) e
  `Nota de Leitura Atual`.
- O lote de cada foto é a data `AAMMDD` do nome da pasta; `particao.py` mapeia
  `200526`/`210526` → treino, `220526` → validação, `030726` → teste.
- Rótulos do Lab 2: uma linha por foto × rotulador, com as colunas `nome_arquivo, lote, rotulador,
  cena, reflexo, fora_de_foco, tampa_suja, enquadramento, display_apagado, legivel, pulada,
  segundos_na_foto, gravado_em` (esquema em `lab-02/rotulos/esquema.md`). Existem em duas cópias
  (ver "Nomes reais × id anônimo", abaixo).
- Scores da heurística: `ml/artifacts/heuristicas_exportacao.csv`, exportado do banco da aplicação
  por `make relatorio-heuristicas` (consulta em `ml/reports/heuristicas_exportacao.sql`). O estágio 1
  usa esse score para escolher as fotos "limpas" que viram fonte da degradação sintética. Esse passo
  exige o banco Postgres da aplicação com os lotes ingeridos e triados pela heurística (alvos
  `db-up`, `migrate`, `seed-staging`, `ingest-todos` e `triagem-todos` do `Makefile`).

## Nomes reais × id anônimo

O nome do arquivo de foto identifica a leitura do cliente e não vai para o git. Nos arquivos
versionados ele é trocado por `foto_<12 primeiros hex do sha256 do nome>`
(`mlinsp.dados.id_foto`); o lote vira a data `AAMMDD`.

| Arquivo | No git | Fora do git (junto com `Base cliente/`) |
| --- | --- | --- |
| Rótulos do Lab 2 | `lab-02/rotulos/rotulos.csv`, com `foto_<hash>` | `lab-02/rotulos/rotulos_real.csv`, com o nome real (ignorado pelo `.gitignore`) |
| Rótulos v2.2 (entrega final) | `entrega-deep-learning/rotulos/piloto_por_rotulador.csv`, `piloto_adjudicado.csv`, `principal.csv`, com `foto_<hash>` e sem a leitura digitada | `entrega-deep-learning/rotulos/piloto_adjudicado_real.csv` e `principal_real.csv`, com o nome real (`make entrega-rotulos`; ignorados pelo `.gitignore`) |
| Amostras de inspeção e resumo da heurística | `ml/reports/heuristicas_amostra_200.csv`, `ml/reports/20261016-213656/inspecao_355.csv`, `ml/reports/heuristicas_resumo.json`, com `foto_<hash>` | `ml/reports/heuristicas_inspecao.html` (página que carrega as fotos pelo nome real) |

- **Quem lê os rótulos do Lab 2** (`train_quality`, `evaluate`, `treino_qualidade_v2`,
  `curva_aprendizado`, `relatorio_heuristicas`, `scripts/m9_ocr.py`, `scripts/m9c_ocr.py`) recebe
  `../lab-02/rotulos/rotulos.csv` e troca pela cópia `rotulos_real.csv` ao lado quando ela existe
  (`mlinsp.dados.rotulos_lab2`). Sem ela, param com mensagem: o versionado não casa com as fotos,
  e seguir com ele juntaria 0 rótulos sem aviso. `lab-02/executar.sh` (`make lab02`) também para
  sem a cópia real; `rotulador_v2/preparar.py` avisa no stderr que esses rótulos ficaram fora da
  exclusão (e para se nenhuma fonte do Lab 2 sobrar).
- **Os importadores do backend** (`make rotulos-importar*`) acham a foto no banco pelo nome real
  ou pelo `foto_<hash>`, então funcionam com as duas cópias.
- **Os geradores** (`make relatorio-heuristicas`, `make m7-amostra-inspecao`) já gravam
  `foto_<hash>` nos arquivos versionados; rodar de novo não põe nome real na árvore.
- **Hashes de rótulo nos relatórios.** Os `desenho.json` guardam o sha256 do arquivo de rótulos
  usado no treino. Ele é o da cópia com nomes reais: em
  `ml/reports/curva_aprendizado/desenho.json`, `rotulos` = sha256 de `rotulos_real.csv`, e o
  `curva_aprendizado --so-relatorio` confere esse hash. Em `ml/reports/qualidade_v2/desenho.json`,
  `rotulos_lab2` também foi calculado sobre os nomes reais. O `rotulos.csv` versionado tem outro
  sha256. Os relatórios não foram regravados.

## Ordem dos comandos (com a base do cliente)

Todos os alvos estão no `Makefile` da raiz (`make help` lista). Tempos medidos num Apple M5 (MPS).

| Etapa | Comando | Saída |
| --- | --- | --- |
| Lab 2 (notebook) | `make lab02` | `lab-02/lab02.ipynb` executado do zero, `lab-02/resultados/` |
| Heurística (linha de base M5) | `make relatorio-heuristicas` | `ml/artifacts/heuristicas_exportacao.csv`, `ml/reports/heuristicas*` |
| v1: treinar | `make m7-treinar` | `ml/reports/<RODADA>/treino.json` (3 sementes + repetição, ~12 min) |
| v1: calibrar | `make m7-calibrar RODADA=<RODADA>` | `calibracao.json` |
| v1: avaliar | `make m7-avaliar RODADA=<RODADA>` | `avaliacao.json`, `cobertura_risco_teste.png` |
| v1: exportar | `make m7-exportar RODADA=<RODADA>` | `ml/artifacts/qualidade@v1.onnx` + contrato, paridade < 1e-4 |
| v1: paridade no backend | `make m7-paridade RODADA=<RODADA>` | `paridade_backend.json` |
| Curva do v1 | `make m7-curva`, `make m7-curva-passos`, `make m7-curva-parada CRITERIO=perda`, `make m7-curva-criterio CRITERIO=perda` | `ml/reports/curva_aprendizado/` |
| v2: consolidar rótulos | `make qualidade-v2-consolidar` | rótulos do principal consolidados em `Base cliente/_rotulador_v2/` |
| v2: treinar | `make qualidade-v2-treinar` | principal, variante + Lab 2, curva e referência das 500 (~54 min no estágio 2) |
| v2: relatório | `make qualidade-v2-relatorio` | `ml/reports/qualidade_v2/` |
| v2: modelo de produção | `make qualidade-v2-modelo` | retreina a semente de menor perda de validação e confere os logits gravados |
| v2: exportar + paridade | `make qualidade-v2-exportar` | `ml/artifacts/qualidade@v2.onnx` + `contrato_qualidade@v2.json` |
| Entrega final: rótulos | `make entrega-rotulos` | CSVs anônimos e cópias reais em `entrega-deep-learning/rotulos/` |
| Entrega final: notebook | `make entrega` | `entrega-deep-learning/entrega_final.ipynb` executado do zero, `figuras/final_*.png` (~9 min) |
| Entrega final: zip | `make entrega-zip` | `dist/korvian_entrega_dl_<commit>.zip`, só arquivos versionados |
| OCR M9 | `cd ml && uv run --group ocr python scripts/m9_ocr.py rodar` | `ml/reports/ocr_metricas.csv` |
| OCR M9b | `cd ml && uv run --group ocr python scripts/m9b_verificacao.py avaliar` | `ml/reports/ocr_verificacao_*.csv` |
| OCR M9c | `cd ml && uv run --group ocr python scripts/m9c_ocr.py ...` (subcomandos no topo do script) | `ml/reports/ocr_m9c_*` |
| OCR gabarito v2 | `cd ml && uv run --group ocr python scripts/ocr_gabarito_v2.py conjunto|rodar|relatorio` | `ml/reports/ocr_gabarito_v2*` |

`<RODADA>` é o carimbo de data e hora criado pelo `m7-treinar` (o `qualidade@v1` entregue é a rodada
`20261016-213656`). Os passos de OCR leem gabaritos com leituras reais, que ficam fora do git.

## Por que os números não se regeneram num clone

- Fotos, leituras e números de medidor são dados operacionais do cliente.
- Os pesos (`.pt`) e os modelos exportados (`.onnx`, 3,6 MB cada) ficam em `ml/artifacts/`, ignorado
  pelo git. O sha256 do `.onnx` entregue está no contrato
  (`ml/reports/qualidade_v2/contrato_qualidade@v2.json`, chave `onnx_sha256`).
- Os arquivos versionados que listam fotos usam `foto_<hash>` (seção "Nomes reais × id
  anônimo"); casar rótulo e foto exige a cópia real, que acompanha a base do cliente.
