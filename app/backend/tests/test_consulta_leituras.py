"""Leva B: consulta de leituras, visibilidade da decisao, linha do tempo, reabertura pelo
supervisor, desfazer do analista e divergencias da auditoria amostral.

Tudo ficticio: lotes 99*, medidores inventados (MED-*), contas @campo.example (reais para o
sorteio da auditoria e o rotulo de producao) e @teste.com.br.
"""

from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from inspecao import auditoria, consulta, estados
from inspecao.enums import StatusLeitura as S
from inspecao.models import (
    AuditoriaAmostral,
    EventoAdmin,
    HistoricoStatus,
    LeituraMedidor,
    RevisaoHumana,
    Rotulo,
    TratamentoDivergencia,
)
from inspecao.monitoramento import sinais
from tests import m8_fixture as fx
from tests.usuarios_fixture import login


@pytest.fixture
def reais(db_session):
    return fx.contas_reais(db_session)


@pytest.fixture
def lote_b(db_session):
    return fx.lote(db_session, "0326_0101", date(2026, 3, 1))


@pytest.fixture
def nunca(monkeypatch):
    monkeypatch.setattr(auditoria, "sorteada", lambda *_: False)


@pytest.fixture
def sempre(monkeypatch):
    monkeypatch.setattr(auditoria, "sorteada", lambda *_: True)


def _leitura(db, lote, medidor: str, fila: str = "confirmar_leitura"):
    lei, foto = fx.leitura(db, lote, S.FILA_HUMANA, fx.scores(0.1))
    lei.fila_sugerida = fila
    db.add(LeituraMedidor(leitura_id=lei.id, numero=medidor, ordem=0))
    db.commit()
    return lei, foto


def _decidir(client, conta, lei, decisao="aprovada", motivo=None):
    corpo = {"decisao": decisao} | ({"motivo": motivo} if motivo else {})
    r = client.post(f"/fila-humana/{lei.id}/decisao", json=corpo, headers=login(client, conta))
    assert r.status_code == 201, r.text
    return r.json()


def _listar(client, conta, **params):
    r = client.get("/leituras", params=params, headers=login(client, conta))
    assert r.status_code == 200, r.text
    return r.json()


# ------------------------------------------------------------------ consulta


def test_consulta_por_medidor_e_filtros(client, db_session, reais, lote_b, nunca):
    a, _ = _leitura(db_session, lote_b, "MED-0001")
    b, _ = _leitura(db_session, lote_b, "MED-0002", fila="sugere_reprovar")
    _decidir(client, reais["auditor"], a)

    r = _listar(client, reais["supervisor"], medidor="MED-0001")
    assert r["total"] == 1
    item = r["itens"][0]
    assert item["id"] == a.id and item["medidores"] == ["MED-0001"]
    assert item["situacao"] == "aprovada" and item["decisao_oculta"] is False
    assert item["decidido_por_nome"] == "auditora@campo.example".split("@")[0]

    assert [
        i["id"] for i in _listar(client, reais["supervisor"], situacao="pendente")["itens"]
    ] == [b.id]
    filtrado = _listar(client, reais["supervisor"], fila_sugerida="sugere_reprovar")
    assert [i["id"] for i in filtrado["itens"]] == [b.id]
    por_analista = _listar(client, reais["supervisor"], decidido_por=reais["auditor"].id)
    assert [i["id"] for i in por_analista["itens"]] == [a.id]
    hoje = datetime.now(UTC).date()
    por_decisao = _listar(
        client, reais["supervisor"], periodo_por="decisao", de=hoje - timedelta(days=1), ate=hoje
    )
    assert [i["id"] for i in por_decisao["itens"]] == [a.id]
    assert _listar(client, reais["supervisor"], lote=lote_b.nome, por_pagina=1)["total"] == 2


def test_consulta_ordenacao(client, db_session, reais, lote_b):
    a, _ = _leitura(db_session, lote_b, "MED-0011")
    b, _ = _leitura(db_session, lote_b, "MED-0012")
    asc = _listar(client, reais["supervisor"], lote=lote_b.nome, ordenar="lote", direcao="asc")
    desc = _listar(client, reais["supervisor"], lote=lote_b.nome, ordenar="lote", direcao="desc")
    assert [i["id"] for i in asc["itens"]] == [a.id, b.id]
    assert [i["id"] for i in desc["itens"]] == [b.id, a.id]


def test_consulta_so_supervisor_e_acima(client, contas):
    r = client.get("/leituras", headers=login(client, contas["auditor"]))
    assert r.status_code == 403
    assert client.get("/leituras").status_code == 401


def test_auditoria_pendente_oculta_decisao_para_supervisor_mas_nao_admin(
    client, db_session, reais, lote_b, sempre
):
    lei, _ = _leitura(db_session, lote_b, "MED-0021")
    _decidir(client, reais["auditor"], lei, "reprovada", "glare")
    assert db_session.scalar(
        select(AuditoriaAmostral).where(AuditoriaAmostral.leitura_id == lei.id)
    )

    item = _listar(client, reais["supervisor"], medidor="MED-0021")["itens"][0]
    assert item["situacao"] == "decidida" and item["decisao_oculta"] is True
    assert item["decidido_por_nome"] is None and item["motivo_analista"] is None
    # o filtro pela decisao nao pode dizer a decisao oculta
    assert _listar(client, reais["supervisor"], situacao="reprovada")["total"] == 0
    assert _listar(client, reais["supervisor"], decidido_por=reais["auditor"].id)["total"] == 0

    detalhe = client.get(f"/leituras/{lei.id}", headers=login(client, reais["supervisor"])).json()
    assert detalhe["status_atual"] == "decidida" and detalhe["revisoes"] == []
    tempo = client.get(
        f"/leituras/{lei.id}/linha-do-tempo", headers=login(client, reais["supervisor"])
    ).json()
    assert tempo["decisao_oculta"] is True
    assert {e["tipo"] for e in tempo["eventos"]} <= {"status"}

    admin = _listar(client, reais["admin"], medidor="MED-0021")["itens"][0]
    assert admin["situacao"] == "reprovada" and admin["motivo_analista"] == "reflexo"
    assert _listar(client, reais["admin"], situacao="reprovada")["total"] == 1


def test_supervisor_ve_decisao_sem_auditoria_pendente_e_analista_nao(
    client, db_session, reais, lote_b, nunca
):
    lei, _ = _leitura(db_session, lote_b, "MED-0031")
    _decidir(client, reais["auditor"], lei, "reprovada", "fora_de_foco")
    sup = client.get(f"/leituras/{lei.id}", headers=login(client, reais["supervisor"])).json()
    assert sup["status_atual"] == "reprovada_humano" and len(sup["revisoes"]) == 1
    outro = client.get(f"/leituras/{lei.id}", headers=login(client, reais["auditor2"])).json()
    assert outro["status_atual"] == "decidida" and outro["revisoes"] == []
    autor = client.get(f"/leituras/{lei.id}", headers=login(client, reais["auditor"])).json()
    assert autor["status_atual"] == "reprovada_humano"


def test_exportar_consulta_csv(client, db_session, reais, lote_b, nunca):
    lei, _ = _leitura(db_session, lote_b, "=MED-0041")
    _decidir(client, reais["auditor"], lei, "reprovada", "glare")
    r = client.get(
        "/leituras/exportar",
        params={"lote": lote_b.nome},
        headers=login(client, reais["supervisor"]),
    )
    assert r.status_code == 200, r.text
    assert r.content.startswith("﻿".encode())
    linhas = r.content.decode("utf-8-sig").strip().splitlines()
    assert linhas[0].startswith("Leitura;Lote;Linha do CSV;Medidor(es)")
    assert len(linhas) == 2
    assert ";'=MED-0041;" in linhas[1]  # protecao de formula
    assert "Reprovada" in linhas[1] and "Reflexo" in linhas[1]
    evento = db_session.scalar(select(EventoAdmin).where(EventoAdmin.acao == "exportacao"))
    assert evento.alvo_tipo == "consulta" and evento.usuario_id == reais["supervisor"].id
    assert evento.detalhe["linhas"] == 1
    assert evento.detalhe["filtros"] == ["lote"]  # so os nomes, sem valores


# ------------------------------------------------------------------ reabrir


def test_supervisor_reabre_decisao(client, db_session, reais, lote_b, nunca):
    lei, foto = _leitura(db_session, lote_b, "MED-0051", fila="atencao")
    rev = _decidir(client, reais["auditor"], lei, "reprovada", "glare")
    rotulo = db_session.scalar(select(Rotulo).where(Rotulo.revisao_id == rev["id"]))
    assert rotulo is not None and foto.id in sinais.veredito_producao(db_session)

    cab = login(client, reais["supervisor"])
    r = client.post(
        f"/leituras/{lei.id}/reabrir", json={"motivo": "reflexo fora dos digitos"}, headers=cab
    )
    assert r.status_code == 200, r.text
    assert r.json()["status_atual"] == "fila_humana" and r.json()["fila_sugerida"] == "atencao"

    db_session.refresh(lei)
    assert lei.status_atual == S.FILA_HUMANA and lei.fila_sugerida == "atencao"
    # revisao original intacta, historico append-only com quem e por que
    assert db_session.get(RevisaoHumana, rev["id"]).decisao == "reprovada"
    ultima = db_session.scalars(
        select(HistoricoStatus)
        .where(HistoricoStatus.leitura_id == lei.id)
        .order_by(HistoricoStatus.id.desc())
    ).first()
    assert ultima.status == "fila_humana" and ultima.ator == f"usuario:{reais['supervisor'].id}"
    assert ultima.detalhe["motivo"] == "reflexo fora dos digitos"
    assert ultima.detalhe["revisao_id"] == rev["id"]
    # o rotulo da decisao antiga sai do active learning
    db_session.refresh(rotulo)
    assert rotulo.substituido_em is not None
    assert foto.id not in sinais.veredito_producao(db_session)
    evento = db_session.scalar(select(EventoAdmin).where(EventoAdmin.acao == "decisao_reaberta"))
    assert evento.alvo_id == str(lei.id) and evento.detalhe["decisao_anterior"] == "reprovada"

    # o analista decide de novo; o rotulo novo entra; a exportacao traz a decisao nova
    nova = _decidir(client, reais["auditor2"], lei, "aprovada")
    assert db_session.scalar(select(Rotulo).where(Rotulo.revisao_id == nova["id"])).legivel
    assert sinais.veredito_producao(db_session)[foto.id] is True
    csv = client.get(
        "/exportacoes/decisoes", params={"lote": lote_b.nome}, headers=cab
    ).content.decode("utf-8-sig")
    linha = next(x for x in csv.splitlines() if "MED-0051" in x)
    assert ";aprovada;" in linha and "auditor2" in linha

    tempo = client.get(f"/leituras/{lei.id}/linha-do-tempo", headers=cab).json()
    tipos = [e["tipo"] for e in tempo["eventos"]]
    assert tipos.count("decisao") == 2 and "reaberta" in tipos
    reaberta = next(e for e in tempo["eventos"] if e["tipo"] == "reaberta")
    assert reaberta["usuario_nome"] == "supervisora" and reaberta["motivo_texto"]
    item = _listar(client, reais["supervisor"], medidor="MED-0051")["itens"][0]
    assert item["reaberturas"] == 1 and item["decidido_por_nome"] == "auditor2"


def test_reabrir_recusas(client, db_session, reais, lote_b, sempre):
    cab = login(client, reais["supervisor"])
    pendente, _ = _leitura(db_session, lote_b, "MED-0061")
    r = client.post(f"/leituras/{pendente.id}/reabrir", json={"motivo": "teste"}, headers=cab)
    assert r.status_code == 409 and r.json()["detail"] == consulta.NAO_DECIDIDA
    r = client.post(f"/leituras/{pendente.id}/reabrir", json={"motivo": ""}, headers=cab)
    assert r.status_code == 422
    assert (
        client.post(
            "/leituras/999999999/reabrir", json={"motivo": "x" * 5}, headers=cab
        ).status_code
        == 404
    )

    # auditoria pendente: recusa
    lei, _ = _leitura(db_session, lote_b, "MED-0062")
    _decidir(client, reais["auditor"], lei)
    r = client.post(f"/leituras/{lei.id}/reabrir", json={"motivo": "teste"}, headers=cab)
    assert r.status_code == 409 and r.json()["detail"] == consulta.AUDITORIA_PENDENTE_NA_LEITURA
    db_session.refresh(lei)
    assert lei.status_atual == S.APROVADA_HUMANO


def test_reabrir_recusa_leitura_reservada(client, db_session, reais, lote_b, nunca):
    lei, _ = _leitura(db_session, lote_b, "MED-0071")
    _decidir(client, reais["auditor"], lei)
    lei.reservado_por = reais["auditor2"].id
    lei.reservado_ate = datetime.now(UTC) + timedelta(minutes=5)
    db_session.commit()
    r = client.post(
        f"/leituras/{lei.id}/reabrir",
        json={"motivo": "teste"},
        headers=login(client, reais["supervisor"]),
    )
    assert r.status_code == 409 and r.json()["detail"] == consulta.RESERVADA


def test_reabertura_fora_das_transicoes_da_maquina():
    assert S.FILA_HUMANA not in estados.TRANSICOES[S.APROVADA_HUMANO]
    assert set(estados.REABERTURA_HUMANA) == {S.APROVADA_HUMANO, S.REPROVADA_HUMANO}


def test_reabrir_decisao_humana_exige_humano_e_motivo(db_session, reais, lote_b):
    lei, _ = fx.leitura(db_session, lote_b, S.APROVADA_HUMANO)
    with pytest.raises(estados.TransicaoInvalida):
        estados.reabrir_decisao_humana(db_session, lei, "sistema", {"motivo": "x"})
    with pytest.raises(estados.TransicaoInvalida):
        estados.reabrir_decisao_humana(db_session, lei, "usuario:1", {})
    pendente, _ = fx.leitura(db_session, lote_b, S.FILA_HUMANA)
    with pytest.raises(estados.TransicaoInvalida):
        estados.reabrir_decisao_humana(db_session, pendente, "usuario:1", {"motivo": "x"})


# ------------------------------------------------------------------ desfazer


def test_analista_desfaz_a_propria_decisao_na_janela(client, db_session, reais, lote_b, sempre):
    lei, _ = _leitura(db_session, lote_b, "MED-0081")
    rev = _decidir(client, reais["auditor"], lei, "reprovada", "glare")
    aud = db_session.scalar(select(AuditoriaAmostral).where(AuditoriaAmostral.leitura_id == lei.id))
    assert aud is not None  # o sorteio criou a auditoria da decisao

    r = client.post(
        f"/leituras/{lei.id}/reabrir",
        json={"motivo": "desfeita pelo analista"},
        headers=login(client, reais["auditor"]),
    )
    assert r.status_code == 200, r.text
    db_session.refresh(lei)
    db_session.refresh(aud)
    assert lei.status_atual == S.FILA_HUMANA
    assert aud.invalidada_em is not None  # a decisao conferida deixou de existir
    assert db_session.scalar(select(Rotulo).where(Rotulo.revisao_id == rev["id"])).substituido_em
    assert db_session.scalar(select(EventoAdmin).where(EventoAdmin.acao == "decisao_desfeita"))


def test_desfazer_recusado_fora_da_janela_ou_decisao_alheia(
    client, db_session, reais, lote_b, nunca
):
    lei, _ = _leitura(db_session, lote_b, "MED-0091")
    rev = _decidir(client, reais["auditor"], lei)
    outro = client.post(
        f"/leituras/{lei.id}/reabrir",
        json={"motivo": "desfazer"},
        headers=login(client, reais["auditor2"]),
    )
    assert outro.status_code == 409 and outro.json()["detail"] == consulta.NAO_DESFEITA

    db_session.execute(
        text("UPDATE revisoes_humanas SET criado_em = now() - interval '1 minute' WHERE id = :i"),
        {"i": rev["id"]},
    )
    db_session.commit()
    tarde = client.post(
        f"/leituras/{lei.id}/reabrir",
        json={"motivo": "desfazer"},
        headers=login(client, reais["auditor"]),
    )
    assert tarde.status_code == 409 and tarde.json()["detail"] == consulta.NAO_DESFEITA
    db_session.refresh(lei)
    assert lei.status_atual == S.APROVADA_HUMANO


def test_desfazer_nao_vale_para_decisao_em_lote(client, db_session, reais, lote_b, nunca):
    lei, _ = _leitura(db_session, lote_b, "MED-0092")
    cab = login(client, reais["auditor"])
    r = client.post(
        "/fila-humana/decisao-lote", json={"ids": [lei.id], "decisao": "aprovada"}, headers=cab
    )
    assert r.json()["aceitas"] == 1
    r = client.post(f"/leituras/{lei.id}/reabrir", json={"motivo": "desfazer"}, headers=cab)
    assert r.status_code == 409


# ------------------------------------------------------------------ divergencias


@pytest.fixture
def divergente(client, db_session, reais, lote_b, sempre):
    """Analista aprovou; o segundo revisor reprovou (glare)."""
    lei, _ = _leitura(db_session, lote_b, "MED-0101")
    _decidir(client, reais["auditor"], lei)
    item = client.post("/auditoria/proxima", headers=login(client, reais["auditor2"])).json()
    r = client.post(
        f"/auditoria/{item['auditoria']}/decisao",
        json={"decisao": "reprovada", "motivo": "glare"},
        headers=login(client, reais["auditor2"]),
    )
    assert r.status_code == 201, r.text
    return lei, item["auditoria"]


def test_divergencias_lista_e_manter(client, db_session, reais, divergente):
    lei, codigo = divergente
    cab = login(client, reais["supervisor"])
    r = client.get("/divergencias", headers=cab).json()
    assert r["total"] == 1
    d = r["itens"][0]
    assert d["leitura_id"] == lei.id and d["situacao"] == "pendente"
    assert d["decisao_analista"] == "aprovada" and d["decisao_revisor"] == "reprovada"
    assert d["motivo_revisor"] == "reflexo" and d["analista_nome"] == "auditora"

    r = client.post(
        f"/divergencias/{codigo}/manter", json={"motivo": "display legivel"}, headers=cab
    )
    assert r.status_code == 204, r.text
    assert client.get("/divergencias", headers=cab).json()["total"] == 0
    tratadas = client.get("/divergencias", params={"situacao": "mantida"}, headers=cab).json()
    assert tratadas["itens"][0]["tratada_por_nome"] == "supervisora"
    assert db_session.scalar(select(EventoAdmin).where(EventoAdmin.acao == "divergencia_mantida"))
    # de novo: ja tratada
    r = client.post(f"/divergencias/{codigo}/manter", json={}, headers=cab)
    assert r.status_code == 409
    db_session.refresh(lei)
    assert lei.status_atual == S.APROVADA_HUMANO  # nada mudou na leitura


def test_divergencia_reabrir(client, db_session, reais, divergente):
    lei, codigo = divergente
    cab = login(client, reais["supervisor"])
    r = client.post(
        f"/divergencias/{codigo}/reabrir", json={"motivo": "revisor viu reflexo"}, headers=cab
    )
    assert r.status_code == 200, r.text
    db_session.refresh(lei)
    assert lei.status_atual == S.FILA_HUMANA
    trat = db_session.scalar(select(TratamentoDivergencia))
    assert trat.acao == "reaberta" and trat.usuario_id == reais["supervisor"].id
    reabertas = client.get("/divergencias", params={"situacao": "reaberta"}, headers=cab).json()
    assert reabertas["total"] == 1
    tempo = client.get(f"/leituras/{lei.id}/linha-do-tempo", headers=cab).json()
    tipos = {e["tipo"] for e in tempo["eventos"]}
    assert {"decisao", "auditoria_sorteada", "auditoria_decidida", "reaberta"} <= tipos
    assert "divergencia_reaberta" in tipos
    decidida = next(e for e in tempo["eventos"] if e["tipo"] == "auditoria_decidida")
    assert decidida["concordou"] is False and decidida["usuario_nome"] == "auditor2"


def test_divergencias_so_supervisor(client, contas):
    assert client.get("/divergencias", headers=login(client, contas["auditor"])).status_code == 403


def test_auditoria_concordante_nao_e_divergencia(client, db_session, reais, lote_b, sempre):
    lei, _ = _leitura(db_session, lote_b, "MED-0111")
    _decidir(client, reais["auditor"], lei)
    item = client.post("/auditoria/proxima", headers=login(client, reais["auditor2"])).json()
    client.post(
        f"/auditoria/{item['auditoria']}/decisao",
        json={"decisao": "aprovada"},
        headers=login(client, reais["auditor2"]),
    )
    r = client.get(
        "/divergencias", params={"situacao": "todas"}, headers=login(client, reais["supervisor"])
    )
    assert r.json()["total"] == 0


# ------------------------------------------------------------------ trilha append-only


def test_eventos_admin_e_append_only(db_session, reais):
    evento = EventoAdmin(usuario_id=reais["admin"].id, acao="exportacao")
    db_session.add(evento)
    db_session.flush()
    with pytest.raises(DBAPIError), db_session.begin_nested():
        db_session.execute(
            text("UPDATE eventos_admin SET acao = 'x' WHERE id = :i"), {"i": evento.id}
        )
    with pytest.raises(DBAPIError), db_session.begin_nested():
        db_session.execute(text("DELETE FROM eventos_admin WHERE id = :i"), {"i": evento.id})


def test_revisao_reaberta_sai_das_medidas_de_decisao(client, db_session, reais, lote_b, nunca):
    """A revisao reaberta continua gravada (trabalho feito), mas a decisao vigente e a nova: sai
    da concordancia com a sugestao, do acerto da fila e dos motivos do painel."""
    from inspecao.monitoramento import operacao, sugestao

    lei, _ = _leitura(db_session, lote_b, "MED-0121", fila="sugere_reprovar")
    lei.politica_sugestao = "politica@v1"
    db_session.commit()
    antiga = _decidir(client, reais["auditor"], lei, "aprovada")
    cab = login(client, reais["supervisor"])
    r = client.post(f"/leituras/{lei.id}/reabrir", json={"motivo": "conferir"}, headers=cab)
    assert r.status_code == 200
    nova = _decidir(client, reais["auditor2"], lei, "reprovada", "glare")

    vigentes = set(
        db_session.scalars(
            select(RevisaoHumana.id).where(
                RevisaoHumana.leitura_id == lei.id,
                ~estados.revisao_substituida(RevisaoHumana.id, RevisaoHumana.leitura_id),
            )
        )
    )
    assert vigentes == {nova["id"]}
    fila = sugestao.concordancia_por_fila(db_session, "politica@v1")
    assert fila["decididas"] == 1  # so a decisao vigente
    janela = operacao.janela("hoje", datetime.now(UTC))
    assert operacao.acerto_da_fila(db_session, janela)["total"] == 1
    assert operacao.decididas(db_session, janela)["total"] == 2  # o trabalho conta duas vezes
    assert antiga["id"] != nova["id"]


def test_detalhe_acha_a_nota_pelo_codigo_normalizado(client, db_session, reais, lote_b):
    from inspecao.models import NotaOcorrencia

    db_session.merge(NotaOcorrencia(codigo="T991", descricao="nota de teste", exige_foto=False))
    lei, _ = _leitura(db_session, lote_b, "MED-0131")
    lei.nota_codigo = " t 991"
    db_session.commit()
    r = client.get(f"/leituras/{lei.id}", headers=login(client, reais["supervisor"]))
    assert r.json()["nota"]["codigo"] == "T991"
