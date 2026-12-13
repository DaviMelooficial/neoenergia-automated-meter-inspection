.DEFAULT_GOAL := help
.PHONY: help setup env db-up db-down migrate revision seed-staging ingest ingest-todos triagem-todos recalcular-todos relatorio-heuristicas fila-resumo auditoria-sortear tipos-front \
        rotulos-importar rotulos-importar-inspecao rotulos-importar-inspecao-m7 rotulos-kappa rotulos-exportar \
        api-dev worker-dev front-dev test lint up down logs reset health lab02 seed-admin \
        m7-treinar m7-calibrar m7-avaliar m7-exportar m7-paridade m7-amostra-inspecao m7-curva \
        m7-curva-passos m7-curva-parada m7-curva-criterio \
        qualidade-v2-consolidar qualidade-v2-treinar qualidade-v2-relatorio \
        qualidade-v2-modelo qualidade-v2-exportar \
        entrega entrega-rotulos entrega-kappa entrega-zip

help:  ## lista os alvos disponiveis
	@grep -E '^[a-zA-Z0-9_-]+:.*?## .*$$' $(MAKEFILE_LIST) \
	 | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-16s\033[0m %s\n", $$1, $$2}'

# ---------------------------------------------------------------------------
# Setup
# ---------------------------------------------------------------------------

env:  ## cria .env a partir do exemplo, se ainda nao existir
	@test -f .env || (cp .env.example .env && echo "criado .env a partir de .env.example")

setup: env  ## instala toda a toolchain e as dependencias
	uv python install 3.12
	cd app/backend && uv sync
	cd ml && uv sync
	cd app/frontend && npm install

# ---------------------------------------------------------------------------
# Banco
# ---------------------------------------------------------------------------

db-up:  ## sobe apenas o postgres
	docker compose up -d postgres
	@printf "aguardando o postgres"
	@until docker compose exec -T postgres pg_isready -q 2>/dev/null; do printf "."; sleep 1; done
	@echo " pronto"

db-down:  ## para o postgres
	docker compose stop postgres

migrate:  ## aplica as migracoes
	cd app/backend && uv run alembic upgrade head

revision:  ## cria migracao (uso: make revision M="descricao")
	@test -n "$(M)" || (echo 'uso: make revision M="descricao"'; exit 1)
	cd app/backend && uv run alembic revision --autogenerate -m "$(M)"

# ---------------------------------------------------------------------------
# Dados
# ---------------------------------------------------------------------------

seed-staging:  ## copia um lote de "Base cliente" para data/staging (uso: make seed-staging LOTE=...)
	@test -n "$(LOTE)" || (echo 'uso: make seed-staging LOTE=PSP_EXTRATLEITIMPL_200526_0352'; exit 1)
	@mkdir -p data/staging
	cp -R "Base cliente/$(LOTE)" data/staging/
	@echo "lote $(LOTE) pronto em data/staging"

ingest:  ## ingere um lote de data/staging (uso: make ingest LOTE=...)
	@test -n "$(LOTE)" || (echo 'uso: make ingest LOTE=PSP_EXTRATLEITIMPL_200526_0352'; exit 1)
	cd app/backend && uv run python -m inspecao.ingest.batch --lote $(LOTE)

ingest-todos:  ## ingere todos os lotes de data/staging (REPROCESSAR=1 substitui; lote com decisao humana e recusado)
	cd app/backend && uv run python -m inspecao.ingest.batch --todos $(if $(REPROCESSAR),--reprocessar,)

seed-admin:  ## recupera o acesso sem admin ativo: cria/reativa o admin com senha temporaria (EMAIL= opcional; padrao ADMIN_EMAIL)
	cd app/backend && uv run python -m inspecao.auth.cli seed-admin $(if $(EMAIL),--email "$(EMAIL)",)

# ---------------------------------------------------------------------------
# Desenvolvimento (processos no host, com hot reload)
# ---------------------------------------------------------------------------

api-dev:  ## sobe a api no host com reload
	cd app/backend && uv run uvicorn inspecao.main:app --reload --port 8000

worker-dev:  ## sobe o worker no host
	cd app/backend && uv run python -m inspecao.jobs.worker

triagem-todos:  ## enfileira triagem: "recebida" e as sem resultado do detector atual (volta a detector ja usado: recalcular-todos)
	cd app/backend && uv run python -m inspecao.jobs.cli reprocessar --todos

recalcular-todos:  ## reaplica a politica aos resultados gravados, sem reabrir imagem (POLITICA=; padrao: a politica do worker que pegar o job)
	cd app/backend && uv run python -m inspecao.jobs.cli recalcular --todos $(if $(POLITICA),--politica $(POLITICA),)

relatorio-heuristicas:  ## exporta os scores do banco e gera ml/reports/heuristicas_* (LIMIAR=limiar_rejeita da v1)
	@test -n "$(LIMIAR)" || (echo 'uso: make relatorio-heuristicas LIMIAR=0.85'; exit 1)
	@mkdir -p ml/artifacts
	docker compose exec -T postgres psql -U $${POSTGRES_USER:-inspecao} -d $${POSTGRES_DB:-inspecao} \
	  -v ON_ERROR_STOP=1 -q < ml/reports/heuristicas_exportacao.sql > ml/artifacts/heuristicas_exportacao.csv
	cd ml && uv run python -m mlinsp.relatorio_heuristicas --exportacao artifacts/heuristicas_exportacao.csv \
	  --base "../Base cliente" --limiar $(LIMIAR)

rotulos-importar:  ## importa os 500 rotulos do Lab 2 na rodada lab02 (+ rotulador/controle.dat, fora do git); idempotente
	cd app/backend && uv run python -m inspecao.rotulagem.cli importar-lab02

rotulos-importar-inspecao:  ## importa a inspecao das 200 fotos do M5 (rodada inspecao_m5, calibracao fora da medida); idempotente
	cd app/backend && uv run python -m inspecao.rotulagem.cli importar-inspecao-m5

rotulos-importar-inspecao-m7:  ## importa a inspecao das 355 que so a politica@v2 rejeita (rodada inspecao_m7, calibracao); idempotente
	cd app/backend && uv run python -m inspecao.rotulagem.cli importar-inspecao-m7

rotulos-kappa:  ## kappa por classe e por par, grava ml/reports/kappa.md (RODADAS="a b"; padrao lab02)
	cd app/backend && uv run python -m inspecao.rotulagem.cli kappa $(foreach r,$(RODADAS),--rodada $(r))

rotulos-exportar:  ## grava ml/artifacts/rotulos.csv consolidado por maioria (RODADAS="..." opcional)
	cd app/backend && uv run python -m inspecao.rotulagem.cli exportar $(foreach r,$(RODADAS),--rodada $(r))

fila-resumo:  ## contagem de jobs por tipo e status
	cd app/backend && uv run python -m inspecao.jobs.cli resumo

auditoria-sortear:  ## sorteia para segundo revisor (5-10%) decisoes da fila sem sorteio, auto-aprovadas e auto-rejeitadas; idempotente
	cd app/backend && uv run python -m inspecao.jobs.cli auditoria-sortear

front-dev:  ## sobe o vite dev server
	cd app/frontend && npm run dev

tipos-front:  ## regenera openapi.json e os tipos TypeScript do frontend a partir da API
	cd app/backend && uv run python -c "import json; from inspecao.main import app; json.dump(app.openapi(), open('../frontend/openapi.json','w'), indent=1, ensure_ascii=False)"
	cd app/frontend && npm run tipos

# ---------------------------------------------------------------------------
# Qualidade
# ---------------------------------------------------------------------------

test:  ## roda os testes de backend e frontend
	cd app/backend && uv run pytest -q
	cd app/frontend && npm run test -- --run

lint:  ## roda os linters
	cd app/backend && uv run ruff check src tests
	cd ml && uv run ruff check src tests
	cd app/frontend && npm run lint

# ---------------------------------------------------------------------------
# Lab 2 (Deep Learning)
# ---------------------------------------------------------------------------

lab02:  ## consolida os rotulos e executa lab-02/lab02.ipynb do zero (saidas no .ipynb)
	bash lab-02/executar.sh

# ---------------------------------------------------------------------------
# M7 (modelo de qualidade). Exige ml/artifacts/heuristicas_exportacao.csv
# (make relatorio-heuristicas). RODADA = pasta criada em ml/reports/ pelo m7-treinar.
# ---------------------------------------------------------------------------

M7_ENTRADAS = --base "../Base cliente" --exportacao artifacts/heuristicas_exportacao.csv

m7-treinar:  ## treina o modelo de qualidade (2 estagios, 3 sementes + repeticao); cria a RODADA
	cd ml && uv run python -m mlinsp.train_quality $(M7_ENTRADAS)

m7-calibrar:  ## temperatura e limiar de rejeicao na validacao (uso: make m7-calibrar RODADA=...)
	@test -n "$(RODADA)" || (echo 'uso: make m7-calibrar RODADA=AAAAMMDD-HHMMSS'; exit 1)
	cd ml && uv run python -m mlinsp.calibrate --rodada $(RODADA)

m7-avaliar:  ## metricas no teste contra a heuristica e criterio de entrada (RODADA=...)
	@test -n "$(RODADA)" || (echo 'uso: make m7-avaliar RODADA=AAAAMMDD-HHMMSS'; exit 1)
	cd ml && uv run python -m mlinsp.evaluate --rodada $(RODADA) $(M7_ENTRADAS)

m7-exportar:  ## gera ml/artifacts/<versao>.onnx + .json com paridade < 1e-4 (RODADA=..., VERSAO=qualidade@v1)
	@test -n "$(RODADA)" || (echo 'uso: make m7-exportar RODADA=AAAAMMDD-HHMMSS'; exit 1)
	cd ml && uv run python -m mlinsp.export_onnx --rodada $(RODADA) --base "../Base cliente" \
	  $(if $(VERSAO),--versao $(VERSAO),)

m7-paridade:  ## DetectorOnnx do backend contra o torch na base inteira, sem banco (RODADA=..., VERSAO=)
	@test -n "$(RODADA)" || (echo 'uso: make m7-paridade RODADA=AAAAMMDD-HHMMSS'; exit 1)
	cd app/backend && MODELO_QUALIDADE_PATH=./ml/artifacts/$(or $(VERSAO),qualidade@v1).onnx \
	  uv run python -m inspecao.inference.paridade_onnx \
	  --referencia ../../ml/artifacts/m7/$(RODADA)/p_ilegivel_base.csv \
	  --base "../../Base cliente" --saida ../../ml/reports/$(RODADA)/paridade_backend.json

m7-curva:  ## curva de aprendizado: AUROC no teste x rotulos humanos (SORTEIOS=, padrao 6); continua de onde parou
	cd ml && uv run python -m mlinsp.curva_aprendizado $(M7_ENTRADAS) $(if $(SORTEIOS),--sorteios $(SORTEIOS),)

m7-curva-passos:  ## curva com passos fixos por epoca (6), 3 sorteios x sementes 0-2 em 20/40/80/120
	cd ml && uv run python -m mlinsp.curva_aprendizado $(M7_ENTRADAS) --variante passos \
	  --tamanhos 20 40 80 120 --sorteios 3 --sementes 0 1 2

m7-curva-parada:  ## criterio de parada (CRITERIO=auroc|perda) em 120 (sorteio 0) e 163, sementes 0-6
	@test -n "$(CRITERIO)" || (echo 'uso: make m7-curva-parada CRITERIO=auroc|perda'; exit 1)
	cd ml && uv run python -m mlinsp.curva_aprendizado $(M7_ENTRADAS) --criterio $(CRITERIO) \
	  --tamanhos 120 163 --sorteios 1 --sementes 0 1 2 3 4 5 6

m7-curva-criterio:  ## curva completa com um criterio de parada (CRITERIO=perda): 20..163, sorteios 0-2, sementes 0-2
	@test -n "$(CRITERIO)" || (echo 'uso: make m7-curva-criterio CRITERIO=auroc|perda'; exit 1)
	cd ml && uv run python -m mlinsp.curva_aprendizado $(M7_ENTRADAS) --criterio $(CRITERIO) \
	  --tamanhos 20 40 80 120 163 --sorteios 3 --sementes 0 1 2

m7-amostra-inspecao:  ## grava ml/reports/<RODADA>/inspecao_355.csv: fotos que so o modelo rejeita (RODADA=...)
	@test -n "$(RODADA)" || (echo 'uso: make m7-amostra-inspecao RODADA=AAAAMMDD-HHMMSS'; exit 1)
	cd ml && uv run python -m mlinsp.amostra_inspecao_m7 --rodada $(RODADA)

# ---------------------------------------------------------------------------
# qualidade@v2: o M7 com os rotulos do esquema v2.2 (rotulador_v2). Exige os rotulos em
# "Base cliente/_rotulador_v2/" (fora do git) e ml/artifacts/heuristicas_exportacao.csv.
# QV2_BASE e QV2_ART mudam a pasta da base e dos artefatos (ex.: rodando de um worktree).
# ---------------------------------------------------------------------------

QV2_BASE ?= $(CURDIR)/Base cliente
QV2_ART ?= artifacts
QV2_ENTRADAS = --base "$(QV2_BASE)" --exportacao $(QV2_ART)/heuristicas_exportacao.csv --artefatos $(QV2_ART)

qualidade-v2-consolidar:  ## consolida os rotulos do principal (um rotulador) em _rotulador_v2/principal/saida/
	python3 -I rotulador_v2/consolidar.py --rotulos "$(QV2_BASE)/_rotulador_v2/principal/rotulos_v2" \
	  --amostra "$(QV2_BASE)/_rotulador_v2/amostra.csv" --saida "$(QV2_BASE)/_rotulador_v2/principal/saida"

qualidade-v2-treinar:  ## treino v2 (3 sementes + repeticao), variante + Lab 2, curva e referencia das 500 retreinada (ETAPAS=principal lab2 curva referencia); continua de onde parou
	cd ml && uv run python -m mlinsp.treino_qualidade_v2 $(QV2_ENTRADAS) $(if $(ETAPAS),--etapas $(ETAPAS),)

qualidade-v2-relatorio:  ## metricas de produto no teste, comparacao com v1/heuristica e curva -> ml/reports/qualidade_v2/
	cd ml && uv run python -m mlinsp.relatorio_qualidade_v2 $(QV2_ENTRADAS)

qualidade-v2-modelo:  ## retreina a semente de producao (menor perda de validacao), confere os logits gravados e salva o state_dict
	cd ml && uv run python -m mlinsp.treino_qualidade_v2 $(QV2_ENTRADAS) --modelo-producao

qualidade-v2-exportar:  ## qualidade@v2.onnx + contrato json (modo rigoroso) com paridade torch x onnx; copia em ml/reports/qualidade_v2/
	cd ml && uv run python -m mlinsp.export_onnx_v2 --base "$(QV2_BASE)" --artefatos $(QV2_ART)

# ---------------------------------------------------------------------------
# Entrega final de Deep Learning (entrega-deep-learning/). entrega-rotulos e entrega exigem a
# base do cliente; entrega-kappa roda so com os CSVs versionados.
# ---------------------------------------------------------------------------

entrega-rotulos:  ## rotulos v2.2 com id anonimo (git) e copias com nome real (fora do git) em entrega-deep-learning/rotulos/
	cd ml && uv run python -m mlinsp.rotulos_entrega gerar --rotulador-v2 "$(QV2_BASE)/_rotulador_v2" \
	  --destino ../entrega-deep-learning/rotulos

entrega-kappa:  ## kappa do piloto v2 (entrega-deep-learning/rotulos/kappa.md) a partir do CSV versionado
	cd ml && uv run python -m mlinsp.rotulos_entrega kappa --destino ../entrega-deep-learning/rotulos

entrega:  ## executa entrega-deep-learning/entrega_final.ipynb do zero (~9 min num Apple M5; saidas no .ipynb)
	ENTREGA_BASE="$(QV2_BASE)" bash entrega-deep-learning/executar.sh

entrega-zip:  ## zip da entrega (pasta da entrega + codigo de ml/ e rotulador_v2/, sem dado do cliente) fora do repo
	bash entrega-deep-learning/empacotar.sh

# ---------------------------------------------------------------------------
# Stack completa
# ---------------------------------------------------------------------------

up: env  ## sobe a stack completa em container
	docker compose up -d --build

down:  ## derruba a stack
	docker compose down

logs:  ## acompanha os logs
	docker compose logs -f

health:  ## consulta o /health da api
	@curl -fsS http://localhost:8000/api/health | python3 -m json.tool

reset:  ## APAGA banco, storage e staging. Recomeca do zero
	docker compose down -v
	rm -rf data/storage data/staging
	mkdir -p data/storage data/staging
	@echo "estado local zerado"
