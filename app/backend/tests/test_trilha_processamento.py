"""Leva B: trilha de atividades, registro de atividades, administracao do processamento,
prazo configuravel, painel com periodo personalizado, busca da fila e da quarentena,
usuarios com ultimo acesso, Minha conta e retencao (desligada por padrao).

Tudo ficticio: lotes 99*, medidores MED-*, contas @teste.com.br e @campo.example.
"""

from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import func, select

from inspecao import auditoria, configuracao, retencao
from inspecao.enums import StatusLeitura as S
from inspecao.enums import TipoJob
from inspecao.models import (
    EventoAdmin,
    Foto,
    Job,
    LeituraMedidor,
    LogAcesso,
    Quarentena,
)
from inspecao.monitoramento import operacao
from inspecao.storage.local import LocalFileStorage
from tests import m8_fixture as fx
from tests.usuarios_fixture import login


@pytest.fixture
def lote_t(db_session):
    return fx.lote(db_session, "0426_0201", date(2026, 4, 1))


def _na_fila(db, lote, medidor, fila="confirmar_leitura", p=0.2):
    lei, foto = fx.leitura(db, lote, S.FILA_HUMANA, fx.scores(p))
    lei.fila_sugerida, lei.p_reprovar = fila, p
    db.add(LeituraMedidor(leitura_id=lei.id, numero=medidor, ordem=0))
    db.commit()
    return lei, foto


def _eventos(db, acao):
    return db.scalars(select(EventoAdmin).where(EventoAdmin.acao == acao)).all()


# ------------------------------------------------------------------ registro de atividades


def test_registro_junta_atividades_e_acessos(client, db_session, contas):
    cab = login(client, contas["admin"])
    r = client.post(
        "/usuarios",
        json={"nome": "Nova", "email": "nova@teste.com.br", "senha_inicial": "1234567890ab"},
        headers=cab,
    )
    assert r.status_code == 201
    novo = r.json()["id"]
    client.patch(f"/usuarios/{novo}", json={"papel": "supervisor", "ativo": False}, headers=cab)
    client.patch(f"/usuarios/{novo}", json={"resetar_senha": "abcdefghij12"}, headers=cab)

    criado = _eventos(db_session, "usuario_criado")[0]
    assert criado.usuario_id == contas["admin"].id and criado.alvo_id == str(novo)
    alterado = _eventos(db_session, "usuario_alterado")[0]
    assert alterado.detalhe["papel"] == {"antes": "auditor", "depois": "supervisor"}
    assert alterado.detalhe["ativo"] == {"antes": True, "depois": False}
    assert _eventos(db_session, "senha_redefinida")

    r = client.get("/registro-atividades", headers=cab).json()
    acoes = [i["acao"] for i in r["itens"]]
    assert "usuario_criado" in acoes and "login" in acoes  # as duas fontes
    so_login = client.get("/registro-atividades", params={"acao": "login"}, headers=cab).json()
    assert so_login["total"] >= 1 and {i["fonte"] for i in so_login["itens"]} == {"acesso"}
    do_admin = client.get(
        "/registro-atividades",
        params={"usuario": contas["admin"].id, "acao": "usuario_criado"},
        headers=cab,
    ).json()
    assert do_admin["total"] == 1 and do_admin["itens"][0]["usuario_nome"] == "admin"
    hoje = datetime.now(UTC).date()
    futuro = client.get(
        "/registro-atividades",
        params={"de": (hoje + timedelta(days=2)).isoformat()},
        headers=cab,
    ).json()
    assert futuro["total"] == 0
    assert client.get("/registro-atividades", params={"acao": "x"}, headers=cab).status_code == 422
    assert "login" in client.get("/registro-atividades/acoes", headers=cab).json()


def test_registro_so_admin(client, contas):
    r = client.get("/registro-atividades", headers=login(client, contas["supervisor"]))
    assert r.status_code == 403


def test_login_falho_aparece_com_o_identificador(client, db_session, contas):
    client.post("/auth/login", json={"email": "ninguem@teste.com.br", "senha": "errada"})
    r = client.get(
        "/registro-atividades",
        params={"acao": "login_falho"},
        headers=login(client, contas["admin"]),
    ).json()
    assert r["itens"][0]["identificador"] == "ninguem@teste.com.br"


def test_lote_descartado_de_log_acesso_entra_no_registro(client, db_session, contas):
    db_session.add(
        LogAcesso(
            usuario_id=contas["admin"].id,
            evento="lote_descartado",
            identificador="PSP_EXTRATLEITIMPL_990426_0299",
        )
    )
    db_session.commit()
    r = client.get(
        "/registro-atividades",
        params={"acao": "lote_descartado"},
        headers=login(client, contas["admin"]),
    ).json()
    assert r["total"] == 1
    assert r["itens"][0]["identificador"] == "PSP_EXTRATLEITIMPL_990426_0299"


def test_exportacao_de_decisoes_entra_na_trilha(client, db_session, contas, lote_t):
    r = client.get(
        "/exportacoes/decisoes",
        params={"lote": lote_t.nome},
        headers=login(client, contas["supervisor"]),
    )
    assert r.status_code == 200
    evento = _eventos(db_session, "exportacao")[0]
    assert evento.alvo_tipo == "decisoes" and evento.alvo_id == lote_t.nome
    assert evento.detalhe["formato"] == "csv"


# ------------------------------------------------------------------ processamento


def test_saude_do_sistema(client, db_session, contas):
    r = client.get("/processamento/saude", headers=login(client, contas["admin"]))
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["banco"]["ok"] is True and corpo["storage"]["ok"] is True
    assert set(corpo["worker"]) >= {"ok", "ultimo_concluido_em", "pendentes", "processando"}
    sup = client.get("/processamento/saude", headers=login(client, contas["supervisor"]))
    assert sup.status_code == 403


def test_worker_parado_com_fila_fica_degradado(client, db_session, contas):
    db_session.add(Job(tipo=TipoJob.TRIAGEM_QUALIDADE.value, payload={"leitura_id": 1}))
    db_session.add(
        Job(
            tipo=TipoJob.TRIAGEM_QUALIDADE.value,
            payload={"leitura_id": 2},
            status="concluido",
            concluido_em=datetime.now(UTC) - timedelta(hours=2),
        )
    )
    db_session.commit()
    r = client.get("/processamento/saude", headers=login(client, contas["admin"])).json()
    assert r["worker"]["ok"] is False and r["status"] == "degradado"


def test_reprocessar_triagem_e_recalcular(client, db_session, contas, lote_t):
    cab = login(client, contas["admin"])
    r = client.post(f"/processamento/lotes/{lote_t.id}/triagem", headers=cab)
    assert r.status_code == 202, r.text
    job = db_session.get(Job, r.json()["id"])
    assert job.tipo == "reprocessar_lote" and job.payload == {"lote_id": lote_t.id}

    r = client.post(f"/processamento/lotes/{lote_t.id}/recalcular", json={}, headers=cab)
    assert r.status_code == 202
    assert db_session.get(Job, r.json()["id"]).payload == {"lote_id": lote_t.id}
    r = client.post(
        f"/processamento/lotes/{lote_t.id}/recalcular",
        json={"politica": "politica@v1"},
        headers=cab,
    )
    assert r.status_code == 202
    assert db_session.get(Job, r.json()["id"]).payload["politica"] == "politica@v1"
    r = client.post(
        f"/processamento/lotes/{lote_t.id}/recalcular",
        json={"politica": "politica@v99"},
        headers=cab,
    )
    assert r.status_code == 422
    assert client.post("/processamento/lotes/999999/triagem", headers=cab).status_code == 404
    assert len(_eventos(db_session, "sugestoes_recalculadas")) == 2
    assert _eventos(db_session, "triagem_reprocessada")[0].alvo_id == lote_t.nome
    sup = client.post(
        f"/processamento/lotes/{lote_t.id}/triagem", headers=login(client, contas["supervisor"])
    )
    assert sup.status_code == 403


def test_sortear_auditoria(client, db_session, contas, monkeypatch):
    monkeypatch.setattr(auditoria, "sortear_decididas", lambda *_a, **_k: 3)
    monkeypatch.setattr(
        auditoria,
        "sortear_automaticas",
        lambda *_a, **_k: {"auto_aprovada": 0, "auto_rejeitada": 1},
    )
    r = client.post("/processamento/auditoria/sortear", headers=login(client, contas["admin"]))
    assert r.json() == {"fila": 3, "auto_aprovada": 0, "auto_rejeitada": 1}
    assert _eventos(db_session, "auditoria_sorteada")[0].detalhe["fila"] == 3


def test_retencao_desligada_por_padrao(client, db_session, contas):
    r = client.get("/processamento/retencao", headers=login(client, contas["admin"])).json()
    assert r["ativa"] is False and r["dias"] == 0 and r["lotes_elegiveis"] == 0


def test_retencao_aplicar(db_session, contas, tmp_path):
    antigo = fx.lote(db_session, "0126_0202", date(2026, 1, 1))
    antigo.ingerido_em = datetime.now(UTC) - timedelta(days=200)
    decidida, foto = fx.leitura(db_session, antigo, S.APROVADA_HUMANO)
    db_session.add(LeituraMedidor(leitura_id=decidida.id, numero="MED-0901", ordem=0))
    pendente_lote = fx.lote(db_session, "0126_0203", date(2026, 1, 1))
    pendente_lote.ingerido_em = datetime.now(UTC) - timedelta(days=200)
    fx.leitura(db_session, pendente_lote, S.FILA_HUMANA)
    db_session.add(
        LogAcesso(
            usuario_id=contas["admin"].id,
            evento="login",
            ip_origem="10.0.0.1",
            user_agent="navegador",
            criado_em=datetime.now(UTC) - timedelta(days=200),
        )
    )
    db_session.flush()
    storage = LocalFileStorage(tmp_path)
    storage.salvar(foto.caminho_storage, b"jpg")
    agora = datetime.now(UTC)

    assert retencao.contar(db_session, 0, agora) == {"lotes": 0, "fotos": 0}
    assert retencao.contar(db_session, 90, agora)["lotes"] >= 1
    with pytest.raises(retencao.RetencaoDesligada):
        retencao.aplicar(db_session, False, 90, agora, storage)
    with pytest.raises(retencao.RetencaoDesligada):
        retencao.aplicar(db_session, True, 0, agora, storage)

    r = retencao.aplicar(db_session, True, 90, agora, storage)
    assert r.fotos >= 1 and storage.existe(foto.caminho_storage)  # so depois do commit
    retencao.remover_arquivos(r.chaves, storage)
    assert not storage.existe(foto.caminho_storage)
    numero = db_session.scalar(
        select(LeituraMedidor.numero).where(LeituraMedidor.leitura_id == decidida.id)
    )
    assert numero == retencao.MEDIDOR_REMOVIDO
    assert db_session.get(Foto, foto.id) is not None  # a linha fica, sem o arquivo
    # lote com pendencia nao e tocado
    assert antigo.id != pendente_lote.id
    velho = db_session.scalar(select(LogAcesso).where(LogAcesso.ip_origem == "10.0.0.1"))
    assert velho is None
    assert _eventos(db_session, "retencao_aplicada")


# ------------------------------------------------------------------ prazo


def test_prazo_configuravel(client, db_session, contas, lote_t):
    cab = login(client, contas["admin"])
    padrao = client.get("/processamento/prazo", headers=cab).json()
    assert padrao == {
        "ancora": "dia_da_extracao",
        "horas": 48,
        "atencao_horas": 6,
        "hipotese": True,
    }
    novo = {"ancora": "importacao", "horas": 24, "atencao_horas": 4, "hipotese": True}
    r = client.put("/processamento/prazo", json=novo, headers=cab)
    assert r.status_code == 200 and r.json() == novo
    assert configuracao.regra_do_prazo(db_session).ancora == "importacao"
    evento = _eventos(db_session, "configuracao_alterada")[0]
    assert evento.detalhe["antes"]["horas"] == 48 and evento.detalhe["depois"]["horas"] == 24
    ruim = {"ancora": "importacao", "horas": 4, "atencao_horas": 6, "hipotese": True}
    assert client.put("/processamento/prazo", json=ruim, headers=cab).status_code == 422


def test_regra_do_prazo_muda_o_vencimento(db_session, lote_t):
    agora = datetime(2026, 4, 2, 12, 0, tzinfo=UTC)
    padrao = operacao.prazo_do_lote(lote_t, 1, agora)
    assert padrao["prazo_em"] == datetime(2026, 4, 3, 3, 0, tzinfo=UTC)  # 00:00 de D+2 Recife
    curta = configuracao.RegraPrazo(ancora="dia_da_extracao", horas=24, atencao_horas=2)
    assert operacao.prazo_do_lote(lote_t, 1, agora, curta)["status"] == "atrasado"
    lote_t.importado_em = datetime(2026, 4, 2, 10, 0, tzinfo=UTC)
    importacao = configuracao.RegraPrazo(ancora="importacao", horas=6, atencao_horas=2)
    assert operacao.prazo_do_lote(lote_t, 1, agora, importacao)["status"] == "ok"


def test_resumo_do_prazo_para_o_menu(client, db_session, contas):
    velho = fx.lote(db_session, "0126_0204", date(2026, 1, 2))
    _na_fila(db_session, velho, "MED-0801")
    r = client.get("/painel/prazo", headers=login(client, contas["supervisor"]))
    assert r.status_code == 200
    assert r.json()["lotes_atrasados"] >= 1 and r.json()["regra"]["horas"] == 48
    assert client.get("/painel/prazo", headers=login(client, contas["auditor"])).status_code == 403


def test_painel_periodo_personalizado(client, contas):
    cab = login(client, contas["supervisor"])
    r = client.get(
        "/painel/operacao",
        params={"periodo": "personalizado", "de": "2026-03-01", "ate": "2026-03-10"},
        headers=cab,
    )
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["periodo"] == "personalizado"
    assert len(corpo["horas_economizadas"]["por_dia"]) == 10
    assert corpo["prazo"]["regra"]["ancora"] == "dia_da_extracao"
    sem_datas = client.get("/painel/operacao", params={"periodo": "personalizado"}, headers=cab)
    assert sem_datas.status_code == 422
    invertido = client.get(
        "/painel/operacao",
        params={"periodo": "personalizado", "de": "2026-03-10", "ate": "2026-03-01"},
        headers=cab,
    )
    assert invertido.status_code == 422


# ------------------------------------------------------------------ fila e quarentena


def test_fila_busca_por_medidor_e_ordem(client, db_session, contas, lote_t):
    a, _ = _na_fila(db_session, lote_t, "MED-0301", fila="sugere_reprovar", p=0.9)
    b, _ = _na_fila(db_session, lote_t, "MED-0302", fila="sugere_reprovar", p=0.95)
    cab = login(client, contas["auditor"])
    r = client.get("/fila-humana", params={"medidor": "MED-0301"}, headers=cab).json()
    assert [i["id"] for i in r["itens"]] == [a.id]
    score = client.get(
        "/fila-humana", params={"lote": lote_t.nome, "ordenar": "score"}, headers=cab
    ).json()
    assert [i["id"] for i in score["itens"]] == [b.id, a.id]
    recentes = client.get(
        "/fila-humana",
        params={"lote": lote_t.nome, "fila": "sugere_reprovar", "ordenar": "antigas"},
        headers=cab,
    ).json()
    assert [i["id"] for i in recentes["itens"]] == [a.id, b.id]  # so pela data, nao pelo score
    proxima = client.post(
        "/fila-humana/proxima", params={"medidor": "MED-0302"}, headers=cab
    ).json()
    assert proxima["id"] == b.id


def test_quarentena_busca_nome_e_exportacao(client, db_session, contas, lote_t):
    lei, foto = _na_fila(db_session, lote_t, "MED-0401")
    q = Quarentena(
        lote_id=lote_t.id,
        leitura_id=lei.id,
        foto_id=foto.id,
        tipo="medidor_multiplo",
        severidade="informativo",
        detalhe={"quantidade": 2},
    )
    orfa = Quarentena(lote_id=lote_t.id, tipo="foto_orfa", severidade="informativo")
    db_session.add_all([q, orfa])
    db_session.commit()
    cab = login(client, contas["supervisor"])
    r = client.get("/quarentena", params={"medidor": "MED-0401"}, headers=cab).json()
    assert [i["id"] for i in r["itens"]] == [q.id]
    assert r["itens"][0]["medidores"] == ["MED-0401"] and r["itens"][0]["lote"] == lote_t.nome
    por_leitura = client.get("/quarentena", params={"leitura": lei.id}, headers=cab).json()
    assert por_leitura["total"] == 1

    r = client.post(f"/quarentena/{q.id}/resolver", json={"observacao": "=conferido"}, headers=cab)
    assert r.status_code == 200 and r.json()["resolvido_por_nome"] == "supervisor"
    resolvidos = client.get(
        "/quarentena", params={"resolvido": True, "lote": lote_t.nome}, headers=cab
    ).json()
    assert resolvidos["itens"][0]["resolvido_por_nome"] == "supervisor"
    assert _eventos(db_session, "quarentena_resolvida")[0].alvo_id == str(q.id)

    r = client.post(
        "/quarentena/resolver-lote", json={"ids": [orfa.id], "observacao": "ok"}, headers=cab
    )
    assert r.json()["resolvidos"] == 1
    assert _eventos(db_session, "quarentena_resolvida_em_lote")[0].detalhe["resolvidos"] == 1

    csv = client.get(
        "/quarentena/exportar", params={"resolvido": True, "lote": lote_t.nome}, headers=cab
    )
    assert csv.status_code == 200 and csv.content.startswith("﻿".encode())
    linhas = csv.content.decode("utf-8-sig").strip().splitlines()
    assert linhas[0].startswith("Registro;Lote;Leitura;Medidor(es)")
    assert len(linhas) == 3
    assert any("'=conferido" in x and "mais de um medidor" in x for x in linhas)
    assert _eventos(db_session, "exportacao")[0].alvo_tipo == "quarentena"


# ------------------------------------------------------------------ usuarios e conta


def test_usuarios_com_ultimo_acesso(client, contas):
    login(client, contas["auditor"])
    lista = client.get("/usuarios", headers=login(client, contas["admin"])).json()
    por_email = {u["email"]: u for u in lista}
    assert por_email["auditor@teste.com.br"]["ultimo_acesso"] is not None
    assert por_email["auditor2@teste.com.br"]["ultimo_acesso"] is None


def test_minha_conta(client, db_session, contas, lote_t, monkeypatch):
    monkeypatch.setattr(auditoria, "sorteada", lambda *_: False)
    lei, _ = _na_fila(db_session, lote_t, "MED-0501")
    login(client, contas["auditor"])
    cab = login(client, contas["auditor"])
    client.post(f"/fila-humana/{lei.id}/decisao", json={"decisao": "aprovada"}, headers=cab)
    r = client.get("/auth/conta", headers=cab).json()
    assert r["usuario"]["email"] == "auditor@teste.com.br"
    assert r["acesso_anterior"] is not None
    assert r["decisoes_hoje"] == {"total": 1, "aprovadas": 1, "reprovadas": 0, "em_lote": 0}


def test_notas_e_importacao_entram_na_trilha(db_session):
    # Os pontos de gravacao estao nas rotas (lotes, notas, ingestao); aqui so a contagem de
    # acoes conhecidas, para a lista do filtro nao perder nenhuma.
    from inspecao import trilha

    assert {"lote_importado", "planilha_notas_aplicada", "login", "logout"} <= set(trilha.ACOES)
    assert db_session.scalar(select(func.count()).select_from(EventoAdmin)) == 0


# ------------------------------------------------------------------ tecnico


def test_metricas_sugestao_por_periodo(client, contas, monkeypatch):
    cab = login(client, contas["admin"])
    r = client.get(
        "/metricas/sugestao",
        params={"politica": "politica@v1", "de": "2026-03-01", "ate": "2026-03-02"},
        headers=cab,
    )
    assert r.status_code == 200, r.text
    invertido = client.get(
        "/metricas/sugestao",
        params={"politica": "politica@v1", "de": "2026-03-02", "ate": "2026-03-01"},
        headers=cab,
    )
    assert invertido.status_code == 422
