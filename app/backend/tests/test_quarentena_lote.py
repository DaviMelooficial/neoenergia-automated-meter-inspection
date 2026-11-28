"""Resolver quarentena em lote (`/quarentena/resolver-lote`): por ids e por filtro com a
contagem esperada. Registros montados direto no banco, valores ficticios."""

from datetime import date

import pytest
from sqlalchemy import select

from inspecao.models import Quarentena
from inspecao.schemas import LIMITE_QUARENTENA_FILTRO, LIMITE_QUARENTENA_IDS
from tests import m8_fixture as fx
from tests.usuarios_fixture import login

URL = "/quarentena/resolver-lote"


def registro(db, lote, tipo="foto_orfa", severidade="informativo", resolvido=False, detalhe=None):
    q = Quarentena(
        lote_id=lote.id,
        tipo=tipo,
        severidade=severidade,
        detalhe=detalhe,
        resolvido=resolvido,
        resolvido_por="usuario:0" if resolvido else None,
    )
    db.add(q)
    db.flush()
    return q


@pytest.fixture
def lote_a(db_session):
    return fx.lote(db_session, "1126_0500", date(2026, 11, 26))


@pytest.fixture
def lote_b(db_session):
    return fx.lote(db_session, "1127_0500", date(2026, 11, 27))


def test_por_ids_resolve_e_recusa_por_item(client, db_session, contas, lote_a):
    a = registro(db_session, lote_a, detalhe={"nome": "x.jpg"})
    b = registro(db_session, lote_a)
    ja = registro(db_session, lote_a, resolvido=True)
    db_session.commit()
    pedidos = [b.id, 999_999_999, a.id, ja.id]
    r = client.post(
        URL,
        json={"ids": pedidos, "observacao": "conferido com o campo"},
        headers=login(client, contas["supervisor"]),
    )
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert (corpo["resolvidos"], corpo["recusados"]) == (2, 2)
    assert [(i["id"], i["ok"], i["recusa"]) for i in corpo["itens"]] == [
        (b.id, True, None),
        (999_999_999, False, "nao_encontrado"),
        (a.id, True, None),
        (ja.id, False, "ja_resolvido"),
    ]
    db_session.expire_all()
    x = db_session.get(Quarentena, a.id)
    assert x.resolvido and x.resolvido_por == f"usuario:{contas['supervisor'].id}"
    assert x.resolvido_em is not None
    # detalhe original preservado, com a observacao e a marca de lote
    assert x.detalhe == {
        "nome": "x.jpg",
        "resolucao": "conferido com o campo",
        "resolucao_em_lote": True,
    }
    assert db_session.get(Quarentena, b.id).detalhe == {
        "resolucao": "conferido com o campo",
        "resolucao_em_lote": True,
    }
    # o ja resolvido nao foi tocado
    assert db_session.get(Quarentena, ja.id).resolvido_por == "usuario:0"


def test_sem_observacao_so_marca_o_lote(client, db_session, contas, lote_a):
    a = registro(db_session, lote_a)
    db_session.commit()
    r = client.post(URL, json={"ids": [a.id]}, headers=login(client, contas["admin"]))
    assert r.status_code == 200, r.text
    db_session.expire_all()
    assert db_session.get(Quarentena, a.id).detalhe == {"resolucao_em_lote": True}


def test_analista_recebe_403(client, db_session, contas, lote_a):
    a = registro(db_session, lote_a)
    db_session.commit()
    h = login(client, contas["auditor"])
    assert client.post(URL, json={"ids": [a.id]}, headers=h).status_code == 403
    r = client.post(URL, json={"filtro": {}, "esperado": 1}, headers=h)
    assert r.status_code == 403
    db_session.expire_all()
    assert not db_session.get(Quarentena, a.id).resolvido


def test_por_filtro_resolve_so_os_pendentes_do_filtro(client, db_session, contas, lote_a, lote_b):
    alvo = [registro(db_session, lote_a, tipo="foto_orfa") for _ in range(3)]
    registro(db_session, lote_a, tipo="foto_orfa", resolvido=True)
    outro_tipo = registro(db_session, lote_a, tipo="medidor_multiplo")
    outro_lote = registro(db_session, lote_b, tipo="foto_orfa")
    db_session.commit()
    r = client.post(
        URL,
        json={
            "filtro": {"tipo": "foto_orfa", "severidade": "informativo", "lote": lote_a.nome},
            "esperado": 3,
            "observacao": "fotos sem registro conferidas",
        },
        headers=login(client, contas["supervisor"]),
    )
    assert r.status_code == 200, r.text
    assert r.json() == {"resolvidos": 3, "recusados": 0, "itens": []}
    db_session.expire_all()
    for q in alvo:
        x = db_session.get(Quarentena, q.id)
        assert x.resolvido and x.detalhe["resolucao_em_lote"] is True
        assert x.detalhe["resolucao"] == "fotos sem registro conferidas"
    assert not db_session.get(Quarentena, outro_tipo.id).resolvido
    assert not db_session.get(Quarentena, outro_lote.id).resolvido


def test_por_filtro_com_esperado_divergente_e_409_sem_resolver(client, db_session, contas, lote_a):
    pend = [registro(db_session, lote_a, tipo="posicao_ausente") for _ in range(4)]
    db_session.commit()
    h = login(client, contas["supervisor"])
    filtro = {"tipo": "posicao_ausente", "lote": lote_a.nome}
    # a tela viu 3, mas agora sao 4: nada e resolvido
    r = client.post(URL, json={"filtro": filtro, "esperado": 3}, headers=h)
    assert r.status_code == 409
    assert r.json()["atual"] == 4
    db_session.expire_all()
    assert not any(db_session.get(Quarentena, q.id).resolvido for q in pend)
    # com a contagem nova, resolve
    r = client.post(URL, json={"filtro": filtro, "esperado": 4}, headers=h)
    assert r.status_code == 200 and r.json()["resolvidos"] == 4
    # de novo: nao ha mais pendentes, 409 com atual 0
    r = client.post(URL, json={"filtro": filtro, "esperado": 4}, headers=h)
    assert r.status_code == 409 and r.json()["atual"] == 0


@pytest.mark.parametrize(
    "corpo",
    [
        {"ids": []},
        {"ids": list(range(1, LIMITE_QUARENTENA_IDS + 2))},
        {"ids": [1, 1]},
        {"ids": [1], "esperado": 1},
        {"filtro": {}},
        {"filtro": {}, "esperado": 0},
        {"filtro": {}, "esperado": LIMITE_QUARENTENA_FILTRO + 1},
        {"ids": [1], "filtro": {}, "esperado": 1},
        {},
        {"filtro": {"tipo": "inventado"}, "esperado": 1},
    ],
)
def test_entrada_invalida_e_limites(client, contas, corpo):
    r = client.post(URL, json=corpo, headers=login(client, contas["supervisor"]))
    assert r.status_code == 422, (corpo, r.text)


def test_no_limite_de_ids(client, db_session, contas, lote_a):
    ids = [registro(db_session, lote_a).id for _ in range(LIMITE_QUARENTENA_IDS)]
    db_session.commit()
    r = client.post(URL, json={"ids": ids}, headers=login(client, contas["supervisor"]))
    assert r.status_code == 200, r.text
    assert r.json()["resolvidos"] == LIMITE_QUARENTENA_IDS
    db_session.expire_all()
    pendentes = db_session.scalars(
        select(Quarentena.id).where(Quarentena.id.in_(ids), Quarentena.resolvido.is_(False))
    ).all()
    assert pendentes == []


def test_filtro_acima_do_teto_e_409_com_a_contagem_real(
    client, db_session, contas, lote_a, monkeypatch
):
    from inspecao.routers import quarentena

    monkeypatch.setattr(quarentena, "LIMITE_QUARENTENA_FILTRO", 2)
    for _ in range(3):
        registro(db_session, lote_a, tipo="codigo_nao_mapeado")
    db_session.commit()
    r = client.post(
        URL,
        json={"filtro": {"tipo": "codigo_nao_mapeado", "lote": lote_a.nome}, "esperado": 2},
        headers=login(client, contas["supervisor"]),
    )
    assert r.status_code == 409 and r.json()["atual"] == 3
