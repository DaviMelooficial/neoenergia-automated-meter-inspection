# Inspeção automatizada de fotos de medidor (Korvian × Neoenergia PE)

Triagem das fotos que o leiturista tira do medidor: uma CNN multitarefa (MobileNetV3-Small,
PyTorch → ONNX) classifica cada foto (cena, legibilidade do display, motivo da ilegibilidade) e a
ordena em filas para o analista. O modelo só sugere; quem aprova ou reprova é o analista.

> **Correção da disciplina de Deep Learning: comece por
> [`entrega-deep-learning/README.md`](entrega-deep-learning/README.md).**
> Lá estão a tabela de entregáveis, as respostas com os resultados e a fonte de cada número, a
> ficha de arquitetura final ([`ARQUITETURA.md`](entrega-deep-learning/ARQUITETURA.md)), o notebook
> executado do zero ([`entrega_final.ipynb`](entrega-deep-learning/entrega_final.ipynb)), os rótulos
> com esquema e kappa ([`rotulos/`](entrega-deep-learning/rotulos/)), o uso de IA
> ([`USO-DE-IA.md`](entrega-deep-learning/USO-DE-IA.md)), as decisões
> ([`decisoes.md`](entrega-deep-learning/decisoes.md)) e como reproduzir
> ([`reproduzir.md`](entrega-deep-learning/reproduzir.md)).

## Estrutura

| Pasta | Conteúdo |
| --- | --- |
| `entrega-deep-learning/` | Porta de entrada da entrega final de DL (`make entrega`, `make entrega-zip`) |
| `ml/` | Pacote `mlinsp` (modelo, treino, avaliação, exportação ONNX, OCR), testes e relatórios |
| `lab-02/` | Lab 2 da disciplina: ficha de arquitetura e notebook executado |
| `rotulador/`, `rotulador_v2/` | Apps locais de rotulagem humana |
| `app/` | Aplicação de inspeção (API FastAPI, worker ONNX, frontend React) |
| `CRIPS-DM/` | Documentação de negócio (CRISP-DM) |

Mapa completo em [`entrega-deep-learning/mapa_do_repositorio.md`](entrega-deep-learning/mapa_do_repositorio.md).

## Testes

```bash
cd ml && uv sync && uv run pytest -q          # pacote de ML; roda sem os dados do cliente
cd app/backend && uv run pytest -q            # backend; exige o Postgres do docker-compose
```

As fotos e planilhas do cliente não estão no repositório. Treino e avaliação exigem a base do
cliente; os testes do `ml/` usam dados sintéticos.
