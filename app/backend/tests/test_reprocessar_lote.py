"""Reprocessar um lote nao pode apagar decisao humana (P0): o DELETE do lote leva, pelo
CASCADE, leituras, historico, revisoes, auditorias e rotulos. Recusado na API (409 com as
contagens), no worker, na CLI de ingestao e no `make ingest-todos REPROCESSAR=1`. Sem
decisoes continua permitido, e o storage do lote antigo e limpo depois do commit."""

import pytest
from sqlalchemy import delete, func, select

from inspecao.config import get_settings
from inspecao.enums import (
    DecisaoHumana,
    MotivoReprovacao,
    StatusJob,
    StatusLeitura,
    StatusLote,
    TipoJob,
)
from inspecao.inference.detector import DetectorNulo
from inspecao.inference.politica import POLITICA_V0
from inspecao.ingest import batch
from inspecao.ingest.batch import BatchFolderSource, LoteComDecisoes, ingerir
from inspecao.jobs import fila
from inspecao.jobs.handlers import Contexto
from inspecao.jobs.worker import processar_um
from inspecao.models import Foto, Job, Leitura, Lote, RevisaoHumana, Usuario
from inspecao.routers.fila_humana import _aplicar_decisao
from inspecao.storage.local import LocalFileStorage
from tests import lote_sintetico as ls
from tests.usuarios_fixture import login


@pytest.fixture
def staging(tmp_path, monkeypatch):
    pasta = ls.criar_staging(tmp_path / "staging")
    monkeypatch.setattr(get_settings(), "ingest_staging_dir", pasta)
    return pasta


def decidir_uma(db_session, conta) -> Leitura:
    leitura = db_session.scalar(
        select(Leitura)
        .join(Lote)
        .where(Lote.nome == ls.LOTE, Leitura.status_atual == StatusLeitura.FILA_HUMANA.value)
        .order_by(Leitura.id)
        .limit(1)
    )
    usuario = db_session.get(Usuario, conta.id)
    _aplicar_decisao(
        db_session, leitura, usuario, DecisaoHumana.REPROVADA, MotivoReprovacao.OUTRO, "x", False
    )
    db_session.flush()
    return leitura


def contexto(storage) -> Contexto:
    return Contexto(
        settings=get_settings(), detector=DetectorNulo(), storage=storage, politica=POLITICA_V0
    )


def test_ingerir_recusa_reprocessar_lote_com_decisao(db_session, contas, staging, tmp_path):
    _, lote, storage = ls.ingerir_sintetico(db_session, staging, tmp_path / "storage")
    decidir_uma(db_session, contas["auditor"])
    leituras_antes = db_session.scalar(
        select(func.count()).select_from(Leitura).where(Leitura.lote_id == lote.id)
    )

    with pytest.raises(LoteComDecisoes) as erro:
        ingerir(db_session, BatchFolderSource(staging), ls.LOTE, storage, reprocessar=True)
    assert erro.value.perdas["revisoes"] == 1
    assert "Reprocessamento recusado" in str(erro.value)
    # nada apagado
    assert db_session.scalar(select(func.count()).select_from(RevisaoHumana)) == 1
    assert (
        db_session.scalar(
            select(func.count()).select_from(Leitura).where(Leitura.lote_id == lote.id)
        )
        == leituras_antes
    )


def test_api_recusa_com_409_e_as_contagens(client, contas, db_session, staging, tmp_path):
    _, lote, _ = ls.ingerir_sintetico(db_session, staging, tmp_path / "storage")
    decidir_uma(db_session, contas["auditor"])
    cab = login(client, contas["admin"])

    r = client.post("/ingest/batch", json={"lote": ls.LOTE, "reprocessar": True}, headers=cab)
    assert r.status_code == 409
    detalhe = r.json()["detail"]
    assert detalhe["codigo"] == "lote_com_decisoes"
    assert detalhe["revisoes"] == 1
    assert {"auditorias", "rotulos", "mensagem"} <= set(detalhe)
    assert (
        db_session.scalar(
            select(func.count()).select_from(Job).where(Job.tipo == TipoJob.INGERIR_LOTE.value)
        )
        == 0
    )

    # O detalhe do lote mostra o que se perderia e que nao pode reprocessar.
    det = client.get(f"/lotes/{lote.id}", headers=cab).json()
    assert det["pode_reprocessar"] is False
    assert det["perdas_reprocessamento"]["revisoes"] == 1


def test_worker_confere_de_novo_e_o_lote_fica_como_estava(db_session, contas, staging, tmp_path):
    """A decisao chegou depois do 409 nao disparar (job ja na fila): o worker recusa e o
    lote concluido segue com os dados e sem status de falha."""
    _, lote, storage = ls.ingerir_sintetico(db_session, staging, tmp_path / "storage")
    db_session.execute(delete(Job))  # as triagens da ingestao ficam fora deste teste
    job = fila.enfileirar(
        db_session, "ingerir_lote", {"lote": ls.LOTE, "reprocessar": True}, max_tentativas=1
    )
    decidir_uma(db_session, contas["auditor"])
    db_session.commit()

    [reivindicado] = fila.reivindicar(db_session, "teste", lote=1)
    assert not processar_um(contexto(storage), db_session, reivindicado)
    db_session.expire_all()
    assert db_session.get(Job, job.id).status == StatusJob.ERRO.value
    lote = db_session.get(Lote, lote.id)
    assert lote.status_processamento == StatusLote.CONCLUIDO.value
    assert db_session.scalar(select(func.count()).select_from(RevisaoHumana)) == 1

    from inspecao.routers.jobs import job_detalhe

    resumo = job_detalhe(db_session, db_session.get(Job, job.id)).erro_resumido
    assert resumo.startswith(f"o lote {ls.LOTE} tem trabalho humano")


def test_sem_decisoes_reprocessa_e_limpa_o_storage_antigo(db_session, staging, tmp_path):
    _, lote, storage = ls.ingerir_sintetico(db_session, staging, tmp_path / "storage")
    orfa = ls.foto(999, 2)
    assert storage.existe(f"{ls.LOTE}/{orfa}")
    # o lote novo chega sem a foto orfa: o arquivo antigo vira lixo no storage
    (staging / ls.LOTE / orfa).unlink()

    db_session.execute(delete(Job))  # as triagens da ingestao ficam fora deste teste
    job = fila.enfileirar(
        db_session, "ingerir_lote", {"lote": ls.LOTE, "reprocessar": True}, max_tentativas=1
    )
    db_session.commit()
    [reivindicado] = fila.reivindicar(db_session, "teste", lote=1)
    assert processar_um(contexto(storage), db_session, reivindicado)

    db_session.expire_all()
    assert db_session.get(Job, job.id).status == StatusJob.CONCLUIDO.value
    novo = db_session.scalar(select(Lote).where(Lote.nome == ls.LOTE))
    assert novo.id != lote.id
    assert novo.status_processamento == StatusLote.CONCLUIDO.value
    assert not storage.existe(f"{ls.LOTE}/{orfa}")
    # as fotos regravadas continuam la
    for nome in db_session.scalars(select(Foto.caminho_storage).where(Foto.lote_id == novo.id)):
        assert storage.existe(nome)


def test_cli_recusa_e_segue_com_os_outros_lotes(db_session, contas, staging, tmp_path, monkeypatch):
    """`make ingest-todos REPROCESSAR=1`: o lote com decisao e recusado (codigo 2), sem
    apagar nada, e a CLI nao aborta no meio."""
    _, lote, _ = ls.ingerir_sintetico(db_session, staging, tmp_path / "storage")
    decidir_uma(db_session, contas["auditor"])
    db_session.commit()

    class SessaoDoTeste:
        def __enter__(self):
            return db_session

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(batch, "SessionLocal", SessaoDoTeste)
    monkeypatch.setattr(
        batch, "LocalFileStorage", lambda: LocalFileStorage(raiz=tmp_path / "storage")
    )
    assert batch.main(["--todos", "--reprocessar"]) == 2
    db_session.expire_all()
    assert db_session.get(Lote, lote.id) is not None
    assert db_session.scalar(select(func.count()).select_from(RevisaoHumana)) == 1
