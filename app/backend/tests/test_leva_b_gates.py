"""Leva B, correcoes dos gates: o rotulo substituido nao trava a decisao nova da mesma pessoa
(desfazer, reabrir, divergencia), filtros que nao revelam a decisao oculta, trilha protegida
contra TRUNCATE, retencao so de lote sem nada em aberto e com os arquivos depois do commit, e
os ajustes de periodo, prazo e visibilidade. Contas @campo.example gravam rotulo (reais para o
M8); dados ficticios."""

from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError

from inspecao import auditoria, configuracao, retencao
from inspecao.enums import StatusLeitura as S
from inspecao.models import (
    AuditoriaAmostral,
    EventoAdmin,
    HistoricoStatus,
    LeituraMedidor,
    LogAcesso,
    Quarentena,
    RevisaoHumana,
    Rotulo,
)
from inspecao.monitoramento import operacao
from inspecao.storage.local import LocalFileStorage
from tests import m8_fixture as fx
from tests.usuarios_fixture import login


@pytest.fixture
def reais(db_session):
    return fx.contas_reais(db_session)


@pytest.fixture
def lote_g(db_session):
    return fx.lote(db_session, "0526_0301", date(2026, 5, 1))


@pytest.fixture
def nunca(monkeypatch):
    monkeypatch.setattr(auditoria, "sorteada", lambda *_: False)


@pytest.fixture
def sempre(monkeypatch):
    monkeypatch.setattr(auditoria, "sorteada", lambda *_: True)


def _leitura(db, lote, medidor, fila="atencao"):
    lei, foto = fx.leitura(db, lote, S.FILA_HUMANA, fx.scores(0.4))
    lei.fila_sugerida = fila
    db.add(LeituraMedidor(leitura_id=lei.id, numero=medidor, ordem=0))
    db.commit()
    return lei, foto


def _decidir(client, conta, lei, decisao="aprovada", motivo=None):
    corpo = {"decisao": decisao} | ({"motivo": motivo} if motivo else {})
    return client.post(f"/fila-humana/{lei.id}/decisao", json=corpo, headers=login(client, conta))


def _rotulos(db, foto_id):
    return db.scalars(select(Rotulo).where(Rotulo.foto_id == foto_id).order_by(Rotulo.id)).all()


# ------------------------------------------------------------------ bloqueante 1


def test_desfazer_e_decidir_de_novo_com_o_mesmo_analista(client, db_session, reais, lote_g, nunca):
    lei, foto = _leitura(db_session, lote_g, "MED-1001")
    assert _decidir(client, reais["auditor"], lei, "aprovada").status_code == 201
    cab = login(client, reais["auditor"])
    r = client.post(f"/leituras/{lei.id}/reabrir", json={"motivo": "desfazer"}, headers=cab)
    assert r.status_code == 200, r.text
    # a mesma pessoa decide de novo: antes, o indice unico derrubava em 409
    r = client.post("/fila-humana/proxima", headers=cab)
    assert r.json()["id"] == lei.id
    nova = _decidir(client, reais["auditor"], lei, "reprovada", "glare")
    assert nova.status_code == 201, nova.text
    rotulos = _rotulos(db_session, foto.id)
    assert [(r.substituido_em is None, r.legivel) for r in rotulos] == [
        (False, True),
        (True, False),
    ]
    # o /proxima nao devolve mais a leitura decidida
    assert client.post("/fila-humana/proxima", headers=cab).status_code == 404


def test_reabrir_e_decidir_de_novo_pelo_analista_original(client, db_session, reais, lote_g, nunca):
    lei, foto = _leitura(db_session, lote_g, "MED-1002")
    assert _decidir(client, reais["auditor"], lei, "aprovada").status_code == 201
    r = client.post(
        f"/leituras/{lei.id}/reabrir",
        json={"motivo": "conferir"},
        headers=login(client, reais["supervisor"]),
    )
    assert r.status_code == 200
    assert _decidir(client, reais["auditor"], lei, "reprovada", "glare").status_code == 201
    ativos = [r for r in _rotulos(db_session, foto.id) if r.substituido_em is None]
    assert len(ativos) == 1 and ativos[0].legivel is False


def test_reabrir_pela_divergencia_e_decidir_pelo_auditor(client, db_session, reais, lote_g, sempre):
    lei, foto = _leitura(db_session, lote_g, "MED-1003")
    assert _decidir(client, reais["auditor"], lei, "aprovada").status_code == 201
    cab2 = login(client, reais["auditor2"])
    item = client.post("/auditoria/proxima", headers=cab2).json()
    r = client.post(
        f"/auditoria/{item['auditoria']}/decisao",
        json={"decisao": "reprovada", "motivo": "glare"},
        headers=cab2,
    )
    assert r.status_code == 201
    r = client.post(
        f"/divergencias/{item['auditoria']}/reabrir",
        json={"motivo": "revisor viu reflexo"},
        headers=login(client, reais["supervisor"]),
    )
    assert r.status_code == 200, r.text
    # quem conferiu na auditoria (e ja tem rotulo dessa foto) decide a leitura reaberta
    nova = _decidir(client, reais["auditor2"], lei, "reprovada", "glare")
    assert nova.status_code == 201, nova.text
    do_auditor = [r for r in _rotulos(db_session, foto.id) if r.usuario_id == reais["auditor2"].id]
    assert len(do_auditor) == 2
    assert [r.substituido_em is None for r in do_auditor] == [False, True]


def test_indice_unico_continua_valendo_para_o_rotulo_ativo(db_session, reais, lote_g):
    from sqlalchemy.exc import IntegrityError

    lei, foto = fx.leitura(db_session, lote_g, S.APROVADA_HUMANO)
    for _ in range(2):
        db_session.add(
            Rotulo(foto_id=foto.id, usuario_id=reais["auditor"].id, rodada="producao",
                   revisao_id=None, auditoria_id=None)
        )  # fmt: skip
    with pytest.raises(IntegrityError), db_session.begin_nested():
        db_session.flush()


# ------------------------------------------------------------------ bloqueante 2


def test_filtro_de_fila_sugerida_nao_revela_a_oculta(client, db_session, reais, lote_g, sempre):
    lei, _ = _leitura(db_session, lote_g, "MED-1004", fila="sugere_reprovar")
    assert _decidir(client, reais["auditor"], lei, "reprovada", "glare").status_code == 201
    cab = login(client, reais["supervisor"])
    r = client.get("/leituras", params={"fila_sugerida": "sugere_reprovar"}, headers=cab).json()
    assert lei.id not in [i["id"] for i in r["itens"]]
    admin = client.get(
        "/leituras",
        params={"fila_sugerida": "sugere_reprovar"},
        headers=login(client, reais["admin"]),
    ).json()
    assert lei.id in [i["id"] for i in admin["itens"]]


# ------------------------------------------------------------------ bloqueante 3


def test_eventos_admin_recusa_truncate(db_session):
    with pytest.raises(DBAPIError) as erro, db_session.begin_nested():
        db_session.execute(text("TRUNCATE eventos_admin"))
    assert "append-only" in str(erro.value)


# ------------------------------------------------------------------ bloqueante 4


def _lote_antigo(db, sufixo):
    lt = fx.lote(db, sufixo, date(2026, 1, 1))
    lt.ingerido_em = datetime.now(UTC) - timedelta(days=200)
    return lt


def test_retencao_so_lote_sem_nada_em_aberto(db_session, reais):
    agora = datetime.now(UTC)
    limpo = _lote_antigo(db_session, "0126_0311")
    fx.leitura(db_session, limpo, S.APROVADA_HUMANO)
    com_auditoria = _lote_antigo(db_session, "0126_0312")
    lei_a, _ = fx.leitura(db_session, com_auditoria, S.APROVADA_HUMANO)
    rev_a = fx.decisao(db_session, lei_a, reais["auditor"].id, "aprovada")
    db_session.add(
        AuditoriaAmostral(
            leitura_id=lei_a.id, origem="fila", revisao_id=rev_a.id,
            revisor_original_id=reais["auditor"].id,
        )
    )  # fmt: skip
    com_divergencia = _lote_antigo(db_session, "0126_0313")
    lei_d, _ = fx.leitura(db_session, com_divergencia, S.APROVADA_HUMANO)
    rev_d = fx.decisao(db_session, lei_d, reais["auditor"].id, "aprovada")
    db_session.add(
        AuditoriaAmostral(
            leitura_id=lei_d.id, origem="fila", revisao_id=rev_d.id,
            revisor_original_id=reais["auditor"].id, revisor_id=reais["auditor2"].id,
            decisao="reprovada", motivo="glare", decidida_em=agora,
        )
    )  # fmt: skip
    com_quarentena = _lote_antigo(db_session, "0126_0314")
    fx.leitura(db_session, com_quarentena, S.APROVADA_HUMANO)
    db_session.add(
        Quarentena(lote_id=com_quarentena.id, tipo="foto_orfa", severidade="informativo")
    )
    db_session.flush()

    elegiveis = set(db_session.scalars(retencao._lotes_elegiveis(90, agora)))
    assert limpo.id in elegiveis
    assert not {com_auditoria.id, com_divergencia.id, com_quarentena.id} & elegiveis


def test_retencao_remove_arquivos_so_depois_do_commit(db_session, reais, tmp_path):
    agora = datetime.now(UTC)
    lote = _lote_antigo(db_session, "0126_0315")
    _, foto = fx.leitura(db_session, lote, S.APROVADA_HUMANO)
    db_session.flush()
    storage = LocalFileStorage(tmp_path)
    storage.salvar(foto.caminho_storage, b"jpg")

    r = retencao.aplicar(db_session, True, 90, agora, storage)
    # o evento ja esta gravado e o arquivo ainda existe: so sai depois do commit
    assert db_session.scalar(select(EventoAdmin).where(EventoAdmin.acao == "retencao_aplicada"))
    assert storage.existe(foto.caminho_storage)
    assert foto.caminho_storage in r.chaves
    db_session.commit()
    assert retencao.remover_arquivos(r.chaves, storage) == 1
    assert not storage.existe(foto.caminho_storage)


# ------------------------------------------------------------------ atencoes


def test_manter_depois_de_reabrir_e_recusado(client, db_session, reais, lote_g, sempre):
    lei, _ = _leitura(db_session, lote_g, "MED-1005")
    _decidir(client, reais["auditor"], lei, "aprovada")
    cab2 = login(client, reais["auditor2"])
    item = client.post("/auditoria/proxima", headers=cab2).json()
    client.post(
        f"/auditoria/{item['auditoria']}/decisao",
        json={"decisao": "reprovada", "motivo": "glare"},
        headers=cab2,
    )
    cab = login(client, reais["supervisor"])
    r = client.post(f"/leituras/{lei.id}/reabrir", json={"motivo": "conferir"}, headers=cab)
    assert r.status_code == 200
    r = client.post(f"/divergencias/{item['auditoria']}/manter", json={}, headers=cab)
    assert r.status_code == 409  # a decisao do analista ja nao e a vigente


def test_sortear_decididas_ignora_revisao_substituida(db_session, reais, lote_g, sempre):
    lei, _ = fx.leitura(db_session, lote_g, S.FILA_HUMANA)
    rev = fx.decisao(db_session, lei, reais["auditor"].id, "aprovada")
    db_session.add(
        HistoricoStatus(
            leitura_id=lei.id,
            status="fila_humana",
            ator=f"usuario:{reais['supervisor'].id}",
            detalhe={"reabertura": True, "motivo": "x", "revisao_id": rev.id},
        )
    )
    db_session.flush()
    auditoria.sortear_decididas(db_session)
    assert (
        db_session.scalar(select(AuditoriaAmostral).where(AuditoriaAmostral.revisao_id == rev.id))
        is None
    )


def test_dedup_do_descarte_considera_o_horario(client, db_session, contas):
    agora = datetime.now(UTC)
    nome = "PSP_EXTRATLEITIMPL_990526_0399"
    # descarte antigo so em log_acesso, e um novo do mesmo lote e pessoa nas duas tabelas
    db_session.add(
        LogAcesso(
            usuario_id=contas["admin"].id,
            evento="lote_descartado",
            identificador=f"lote:{nome}",
            criado_em=agora - timedelta(days=3),
        )
    )
    db_session.add(
        LogAcesso(
            usuario_id=contas["admin"].id, evento="lote_descartado", identificador=f"lote:{nome}"
        )
    )
    db_session.add(
        EventoAdmin(
            usuario_id=contas["admin"].id, acao="lote_descartado", alvo_tipo="lote", alvo_id=nome
        )
    )
    db_session.commit()
    r = client.get(
        "/registro-atividades",
        params={"acao": "lote_descartado"},
        headers=login(client, contas["admin"]),
    ).json()
    assert r["total"] == 2  # o antigo (log_acesso) e o novo uma vez so
    assert sorted(i["fonte"] for i in r["itens"]) == ["acesso", "atividade"]


def test_sem_foto_e_pendente_na_consulta(client, db_session, reais, lote_g):
    lei, _ = fx.leitura(db_session, lote_g, S.SEM_FOTO, com_foto=False)
    db_session.add(LeituraMedidor(leitura_id=lei.id, numero="MED-1006", ordem=0))
    db_session.commit()
    cab = login(client, reais["supervisor"])
    item = client.get("/leituras", params={"medidor": "MED-1006"}, headers=cab).json()["itens"][0]
    assert item["situacao"] == "pendente"
    pend = client.get(
        "/leituras", params={"medidor": "MED-1006", "situacao": "pendente"}, headers=cab
    ).json()
    assert pend["total"] == 1


def test_periodo_pela_decisao_inclui_decisao_automatica_antiga(client, db_session, reais, lote_g):
    lei, _ = fx.leitura(db_session, lote_g, S.AUTO_APROVADA)
    db_session.add(LeituraMedidor(leitura_id=lei.id, numero="MED-1007", ordem=0))
    db_session.commit()
    hoje = datetime.now(UTC).date()
    r = client.get(
        "/leituras",
        params={
            "medidor": "MED-1007",
            "periodo_por": "decisao",
            "de": (hoje - timedelta(days=1)).isoformat(),
            "ate": (hoje + timedelta(days=1)).isoformat(),
        },
        headers=login(client, reais["admin"]),
    ).json()
    assert r["total"] == 1 and r["itens"][0]["decidido_em"] is not None


def test_quem_decidiu_ve_a_propria_decisao_na_consulta(client, db_session, reais, lote_g, sempre):
    from inspecao.enums import Papel
    from inspecao.models import Usuario

    sup = db_session.get(Usuario, reais["supervisor"].id)
    lei, _ = _leitura(db_session, lote_g, "MED-1008")
    # o supervisor decide pela fila (a auditoria fica pendente)
    assert _decidir(client, reais["supervisor"], lei, "aprovada").status_code == 201
    assert Papel(sup.papel) is Papel.SUPERVISOR
    cab = login(client, reais["supervisor"])
    item = client.get("/leituras", params={"medidor": "MED-1008"}, headers=cab).json()["itens"][0]
    assert item["decisao_oculta"] is False and item["situacao"] == "aprovada"
    tempo = client.get(f"/leituras/{lei.id}/linha-do-tempo", headers=cab).json()
    assert tempo["decisao_oculta"] is False


def test_prazo_com_ancora_importacao_conta_idade_da_chegada(db_session, reais):
    lote = fx.lote(db_session, "0526_0302", date(2026, 5, 1))
    lote.importado_em = datetime(2026, 5, 10, 12, 0, tzinfo=UTC)
    fx.leitura(db_session, lote, S.FILA_HUMANA)
    regra = configuracao.RegraPrazo(ancora="importacao", horas=24, atencao_horas=2)
    configuracao.gravar_prazo(db_session, regra, reais["admin"].id)
    p = operacao.prazo(db_session, datetime(2026, 5, 10, 18, 0, tzinfo=UTC))
    assert p["lote"] == lote.nome
    assert p["extraido_em"] == lote.importado_em  # o "desde" e a chegada, nao a extracao
    assert p["idade_horas"] == pytest.approx(6.0)
    assert p["prazo_em"] == datetime(2026, 5, 11, 12, 0, tzinfo=UTC)


def test_no_periodo_fim_exclusivo(db_session, reais, lote_g):
    lei, _ = fx.leitura(db_session, lote_g, S.APROVADA_HUMANO)
    rev = fx.decisao(db_session, lei, reais["auditor"].id, "aprovada")
    meia_noite = datetime(2026, 3, 11, 3, 0, tzinfo=UTC)  # 00:00 de 11/03 em Recife
    rev.criado_em = meia_noite
    db_session.flush()
    agora = datetime(2026, 4, 1, tzinfo=UTC)
    j = operacao.janela("personalizado", agora, date(2026, 3, 1), date(2026, 3, 10))
    assert operacao.decididas(db_session, j)["total"] == 0
    j2 = operacao.janela("personalizado", agora, date(2026, 3, 11), date(2026, 3, 11))
    assert operacao.decididas(db_session, j2)["total"] == 1


def test_nomes_sem_papel_para_supervisor(client, contas):
    sup = client.get("/usuarios/nomes", headers=login(client, contas["supervisor"])).json()
    assert sup and all(u["papel"] is None and u["ativo"] is None for u in sup)
    adm = client.get("/usuarios/nomes", headers=login(client, contas["admin"])).json()
    assert all(u["papel"] is not None for u in adm)


def test_rotulo_substituido_fica_fora_do_veredito(db_session, reais, lote_g):
    from inspecao.monitoramento import sinais

    lei, foto = fx.leitura(db_session, lote_g, S.APROVADA_HUMANO)
    fx.decisao(db_session, lei, reais["auditor"].id, "aprovada")
    db_session.execute(
        text("UPDATE rotulos SET substituido_em = now() WHERE foto_id = :f"), {"f": foto.id}
    )
    assert foto.id not in sinais.veredito_producao(db_session)
    assert db_session.scalar(select(func.count()).select_from(RevisaoHumana)) >= 1
