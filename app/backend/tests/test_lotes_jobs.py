"""Tela Lotes: GET /lotes enriquecido (processamento, pendentes por fila, decididas, % e
prazo D+1), GET /lotes/{id}, GET /jobs e recalcular sugestoes."""

from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import select

from inspecao.config import get_settings
from inspecao.enums import DecisaoHumana, StatusJob, StatusLeitura, StatusLote, TipoJob
from inspecao.jobs import fila
from inspecao.lotes import INTERROMPIDA, status_efetivo
from inspecao.models import Job, Leitura, Lote, Usuario
from inspecao.monitoramento.operacao import prazo_do_lote
from inspecao.routers.fila_humana import _aplicar_decisao
from tests import lote_sintetico as ls
from tests.usuarios_fixture import login


@pytest.fixture
def lote(db_session, tmp_path, monkeypatch):
    staging = ls.criar_staging(tmp_path / "staging")
    monkeypatch.setattr(get_settings(), "ingest_staging_dir", staging)
    _, lote, _ = ls.ingerir_sintetico(db_session, staging, tmp_path / "storage")
    return lote


def test_lista_enriquecida(client, contas, db_session, lote):
    # uma leitura sem foto decidida (aprovada) pelo auditor
    leitura = db_session.scalar(
        select(Leitura).where(
            Leitura.lote_id == lote.id, Leitura.status_atual == StatusLeitura.FILA_HUMANA.value
        )
    )
    _aplicar_decisao(
        db_session,
        leitura,
        db_session.get(Usuario, contas["auditor"].id),
        DecisaoHumana.APROVADA,
        None,
        None,
        False,
    )
    db_session.flush()

    r = client.get("/lotes", headers=login(client, contas["supervisor"]))
    assert r.status_code == 200
    [item] = [x for x in r.json() if x["nome"] == ls.LOTE]
    total = len(ls.LINHAS)
    assert item["total_leituras"] == total
    # ingerido, mas com leituras ainda na triagem: para a tela, processando
    assert item["status_processamento"] == "processando"
    assert item["decididas"] == 1
    assert item["pendentes"] == len(ls.LINHAS_SEM_FOTO) - 1
    assert item["pendentes_por_fila"] == {"sem_foto": len(ls.LINHAS_SEM_FOTO) - 1}
    assert item["em_processamento"] == len(ls.LINHAS_COM_FOTO)  # triagem ainda na fila
    assert item["pct_concluido"] == pytest.approx(1 / total)
    assert item["contagens"]["leituras"] == total
    # lote sintetico 010199 = 01/01/2099: pendente e longe do prazo
    assert item["prazo"]["status"] == "ok"
    # supervisor nao ve o status da decisao individual
    assert "aprovada_humano" not in item["por_status"]


def test_prazo_do_lote_mesma_regra_do_painel():
    lote = Lote(nome="x", data_extracao=date(2026, 12, 1), csv_nome="x", checksum_csv="x")
    vence = datetime(2026, 12, 3, 3, 0, tzinfo=UTC)  # 00:00 de D+2 em Recife
    assert prazo_do_lote(lote, 0, vence)["status"] == "sem_pendencia"
    assert prazo_do_lote(lote, 5, vence - timedelta(hours=12))["status"] == "ok"
    assert prazo_do_lote(lote, 5, vence - timedelta(hours=2))["status"] == "atencao"
    assert prazo_do_lote(lote, 5, vence)["status"] == "atrasado"
    assert prazo_do_lote(lote, 5, vence)["prazo_em"] == vence
    sem_data = Lote(nome="y", data_extracao=None, csv_nome="x", checksum_csv="x")
    assert prazo_do_lote(sem_data, 5, vence) == {"status": "sem_data", "prazo_em": None}


def test_status_efetivo_de_importacao_interrompida():
    lote = Lote(nome="x", csv_nome="x", checksum_csv="x", status_processamento="processando")
    job = Job(tipo=TipoJob.INGERIR_LOTE.value, payload={}, status=StatusJob.ERRO.value)
    assert status_efetivo(lote, job) == (StatusLote.FALHOU.value, INTERROMPIDA)
    job.status = StatusJob.PROCESSANDO.value
    assert status_efetivo(lote, job) == ("processando", None)


def test_detalhe_e_jobs(client, contas, db_session, lote):
    cab = login(client, contas["supervisor"])
    job = fila.enfileirar(db_session, TipoJob.INGERIR_LOTE, {"lote": ls.LOTE}, max_tentativas=1)
    fila.enfileirar(db_session, TipoJob.RECALCULAR_DECISAO, {"lote_id": lote.id})
    fila.enfileirar(db_session, TipoJob.INGERIR_LOTE, {"lote": "PSP_EXTRATLEITIMPL_020299_0000"})
    db_session.flush()

    det = client.get(f"/lotes/{lote.id}", headers=cab).json()
    assert det["arquivos_no_servidor"] is True
    assert det["pode_reprocessar"] is True
    assert det["perdas_reprocessamento"] == {
        "revisoes": 0,
        "auditorias": 0,
        "rotulos": 0,
        "quarentena_resolvida": 0,
    }
    tipos = {(q["tipo"], q["severidade"]) for q in det["quarentena"]}
    assert ("nota_exige_sem_foto", "bloqueante") in tipos
    assert all(q["resolvidos"] == 0 for q in det["quarentena"])
    assert det["ultimo_job"]["id"] == job.id
    assert det["ultimo_job"]["progresso"] == {
        "total": len(ls.LINHAS),
        "triagem_pendente": len(ls.LINHAS_COM_FOTO),
        "triagem_concluida": len(ls.LINHAS_SEM_FOTO),
    }

    lista = client.get("/jobs", params={"lote": ls.LOTE}, headers=cab).json()
    assert [j["tipo"] for j in lista] == ["recalcular_decisao", "ingerir_lote"]
    assert all(j["lote"] == ls.LOTE for j in lista)
    so_ingestao = client.get(
        "/jobs", params={"tipo": "ingerir_lote", "status": "pendente"}, headers=cab
    ).json()
    assert {j["tipo"] for j in so_ingestao} == {"ingerir_lote"}
    assert len(so_ingestao) == 2

    um = client.get(f"/jobs/{job.id}", headers=cab).json()
    assert um["status"] == "pendente" and um["erro_resumido"] is None
    assert client.get("/jobs/999999999", headers=cab).status_code == 404
    assert client.get("/jobs", headers=login(client, contas["auditor"])).status_code == 403
    assert (
        client.get(f"/lotes/{lote.id}", headers=login(client, contas["auditor"])).status_code == 403
    )


def test_erro_do_job_sem_traceback(client, contas, db_session, lote):
    job = fila.enfileirar(db_session, TipoJob.RECALCULAR_DECISAO, {"lote_id": lote.id})
    job.status = StatusJob.ERRO.value
    job.tentativas = 3
    job.erro = 'Traceback (most recent call last):\n  File "x.py"\nKeyError: segredo'
    db_session.flush()
    r = client.get(f"/jobs/{job.id}", headers=login(client, contas["supervisor"])).json()
    assert "Traceback" not in r["erro_resumido"] and "segredo" not in r["erro_resumido"]
    assert r["erro_resumido"].startswith("falhou depois de 3")


def test_ingest_batch_recusa_sem_arquivos_e_em_andamento(
    client, contas, db_session, lote, tmp_path, monkeypatch
):
    cab = login(client, contas["admin"])
    fila.enfileirar(db_session, TipoJob.INGERIR_LOTE, {"lote": ls.LOTE}, max_tentativas=1)
    db_session.flush()
    r = client.post("/ingest/batch", json={"lote": ls.LOTE, "reprocessar": True}, headers=cab)
    assert r.status_code == 409
    assert "em andamento" in r.json()["detail"]

    monkeypatch.setattr(get_settings(), "ingest_staging_dir", tmp_path / "vazio")
    r = client.post("/ingest/batch", json={"lote": ls.LOTE, "reprocessar": True}, headers=cab)
    assert r.status_code == 409
    assert "nao estao no servidor" in r.json()["detail"]


def test_recalcular_sugestoes_so_admin(client, contas, db_session, lote):
    r = client.post(f"/lotes/{lote.id}/recalcular", headers=login(client, contas["supervisor"]))
    assert r.status_code == 403
    r = client.post(f"/lotes/{lote.id}/recalcular", headers=login(client, contas["admin"]))
    assert r.status_code == 202
    job = db_session.get(Job, r.json()["id"])
    assert (job.tipo, job.payload) == (TipoJob.RECALCULAR_DECISAO.value, {"lote_id": lote.id})
    assert (
        client.post("/lotes/999999/recalcular", headers=login(client, contas["admin"])).status_code
        == 404
    )


def test_lote_sem_triagem_pendente_e_concluido(client, contas, db_session, lote):
    from sqlalchemy import update

    db_session.execute(
        update(Leitura)
        .where(Leitura.lote_id == lote.id, Leitura.status_atual == StatusLeitura.RECEBIDA.value)
        .values(status_atual=StatusLeitura.FILA_HUMANA.value)
    )
    db_session.flush()
    det = client.get(f"/lotes/{lote.id}", headers=login(client, contas["supervisor"])).json()
    assert det["status_processamento"] == "concluido"
    assert det["em_processamento"] == 0


def test_payload_de_job_por_leitura_so_para_admin(client, contas, db_session, lote):
    fila.enfileirar(db_session, TipoJob.TRIAGEM_QUALIDADE, {"leitura_id": 123})
    fila.enfileirar(db_session, TipoJob.RECALCULAR_DECISAO, {"lote_id": lote.id})
    db_session.flush()
    sup = client.get(
        "/jobs", params={"limite": 200}, headers=login(client, contas["supervisor"])
    ).json()
    triagens = [j for j in sup if j["tipo"] == "triagem_qualidade"]
    assert triagens and all(j["payload"] == {} for j in triagens)
    assert next(j for j in sup if j["tipo"] == "recalcular_decisao")["payload"] == {
        "lote_id": lote.id
    }
    adm = client.get("/jobs", params={"limite": 200}, headers=login(client, contas["admin"])).json()
    assert {"leitura_id": 123} in [j["payload"] for j in adm]
