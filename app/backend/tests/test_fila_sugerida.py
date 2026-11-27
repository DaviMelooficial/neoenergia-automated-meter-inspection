"""Fila humana da solucao v2: filtro e ordem por fila sugerida, resumo, decisao em lote,
motivo no vocabulario v2.2 e a concordancia sugestao x decisao (`/metricas/sugestao`).

Leituras montadas direto no banco (`m8_fixture`), com valores ficticios.
"""

from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import select

from inspecao import auditoria
from inspecao.enums import (
    MOTIVO_ANALISTA_PARA_REPROVACAO,
    MOTIVO_REPROVACAO_PARA_ANALISTA,
    MotivoAnalista,
    MotivoReprovacao,
)
from inspecao.enums import StatusLeitura as S
from inspecao.models import AuditoriaAmostral, HistoricoStatus, Leitura, RevisaoHumana, Rotulo
from inspecao.routers.fila_humana import ITEM_INDISPONIVEL, LEITURA_NAO_ENCONTRADA
from inspecao.schemas import LIMITE_DECISAO_LOTE
from tests import m8_fixture as fx
from tests.usuarios_fixture import login


@pytest.fixture
def lote_fila(db_session):
    return fx.lote(db_session, "0126_0021", date(2026, 1, 21))


@pytest.fixture
def reais(db_session):
    return fx.contas_reais(db_session)


def na_fila(db, lote, fila, p=None, motivo=None, cena=None, com_foto=True) -> Leitura:
    lei, _ = fx.leitura(db, lote, S.FILA_HUMANA, fx.scores(p or 0.0), com_foto=com_foto)
    lei.fila_sugerida, lei.p_reprovar = fila, p
    lei.motivo_sugerido, lei.cena_prevista = motivo, cena
    db.flush()
    return lei


def reservar(db, lei, usuario_id, minutos=10):
    lei.reservado_por = usuario_id
    lei.reservado_ate = datetime.now(UTC) + timedelta(minutes=minutos)
    db.flush()


# ------------------------------------------------------------------- motivo v2.2


def test_mapeamento_do_motivo_v22_e_bijecao_com_o_enum_gravado():
    assert set(MOTIVO_ANALISTA_PARA_REPROVACAO) == set(MotivoAnalista)
    assert set(MOTIVO_ANALISTA_PARA_REPROVACAO.values()) == set(MotivoReprovacao)
    for m in MotivoAnalista:
        assert MOTIVO_REPROVACAO_PARA_ANALISTA[MOTIVO_ANALISTA_PARA_REPROVACAO[m]] is m
    assert (
        MOTIVO_ANALISTA_PARA_REPROVACAO[MotivoAnalista.DISTANCIA]
        is MotivoReprovacao.ENQUADRAMENTO_INCORRETO
    )


def test_decisao_unitaria_aceita_motivo_v22_e_grava_o_enum_antigo(
    client, db_session, reais, lote_fila
):
    lei = na_fila(db_session, lote_fila, "sugere_reprovar", 0.9)
    r = client.post(
        f"/fila-humana/{lei.id}/decisao",
        json={"decisao": "reprovada", "motivo_analista": "obstrucao"},
        headers=login(client, reais["auditor"]),
    )
    assert r.status_code == 201, r.text
    corpo = r.json()
    assert (corpo["motivo"], corpo["motivo_analista"]) == ("tampa_suja", "obstrucao")
    assert (corpo["em_lote"], corpo["fila_sugerida"]) == (False, "sugere_reprovar")
    rotulo = db_session.scalar(select(Rotulo).where(Rotulo.revisao_id == corpo["id"]))
    assert (rotulo.legivel, rotulo.tampa_suja) == (False, True)


# ------------------------------------------------------------- listagem e resumo


def test_filtro_e_ordem_pelo_score_dentro_da_fila(client, db_session, reais, lote_fila):
    rep = [na_fila(db_session, lote_fila, "sugere_reprovar", p) for p in (0.85, 0.99, 0.9)]
    conf = [na_fila(db_session, lote_fila, "confirmar_leitura", p) for p in (0.3, 0.05, 0.1)]
    na_fila(db_session, lote_fila, "atencao", 0.75)
    na_fila(db_session, lote_fila, "sem_foto", com_foto=False)
    cab = login(client, reais["auditor"])

    def ids(fila):
        r = client.get("/fila-humana", params={"fila": fila}, headers=cab)
        assert r.status_code == 200
        return [i["id"] for i in r.json()["itens"]]

    assert ids("sugere_reprovar") == [rep[1].id, rep[2].id, rep[0].id]  # maior p primeiro
    assert ids("confirmar_leitura") == [conf[1].id, conf[2].id, conf[0].id]  # menor primeiro
    assert len(ids("atencao")) == 1 and len(ids("sem_foto")) == 1
    assert client.get("/fila-humana", headers=cab).json()["total"] == 8
    assert client.get("/fila-humana", params={"fila": "x"}, headers=cab).status_code == 422

    item = client.get("/fila-humana", params={"fila": "sugere_reprovar"}, headers=cab).json()
    primeiro = item["itens"][0]
    assert (primeiro["fila_sugerida"], primeiro["p_reprovar"]) == ("sugere_reprovar", 0.99)

    # /proxima na fila pedida segue a mesma ordem
    r = client.post("/fila-humana/proxima", params={"fila": "confirmar_leitura"}, headers=cab)
    assert r.status_code == 200 and r.json()["id"] == conf[1].id


def test_item_traz_motivo_sugerido_e_cena(client, db_session, reais, lote_fila):
    motivo = [{"motivo": "reflexo", "p": 0.7}, {"motivo": "foco", "p": 0.2}]
    lei = na_fila(db_session, lote_fila, "sugere_reprovar", 0.95, motivo, "digital")
    cab = login(client, reais["auditor"])
    item = client.get("/fila-humana", headers=cab).json()["itens"][0]
    assert item["id"] == lei.id
    assert item["motivo_sugerido"] == motivo and item["cena_prevista"] == "digital"
    det = client.get(f"/leituras/{lei.id}", headers=cab).json()
    assert det["motivo_sugerido"] == motivo and det["fila_sugerida"] == "sugere_reprovar"


def test_sugestao_some_da_leitura_decidida_alheia(client, db_session, reais, lote_fila):
    """A sugestao e score da maquina: sai junto com as inferencias quando a leitura
    decidida e vista por quem nao a decidiu (cegueira da auditoria, M8)."""
    lei = na_fila(db_session, lote_fila, "sugere_reprovar", 0.95, [{"motivo": "foco", "p": 1}])
    db_session.commit()
    client.post(
        f"/fila-humana/{lei.id}/decisao",
        json={"decisao": "aprovada"},
        headers=login(client, reais["auditor"]),
    )
    outro = client.get(f"/leituras/{lei.id}", headers=login(client, reais["auditor2"])).json()
    assert outro["status_atual"] == "decidida"
    assert (outro["fila_sugerida"], outro["p_reprovar"], outro["motivo_sugerido"]) == (
        None,
        None,
        None,
    )
    autor = client.get(f"/leituras/{lei.id}", headers=login(client, reais["auditor"])).json()
    assert autor["fila_sugerida"] == "sugere_reprovar"


def test_resumo_por_fila(client, db_session, reais, lote_fila):
    a = na_fila(db_session, lote_fila, "sugere_reprovar", 0.9)
    na_fila(db_session, lote_fila, "sugere_reprovar", 0.95)
    na_fila(db_session, lote_fila, "atencao", 0.75)
    na_fila(db_session, lote_fila, "sem_foto", com_foto=False)
    fx.leitura(db_session, lote_fila, S.APROVADA_HUMANO, fx.scores(0.1))  # fora da fila
    reservar(db_session, a, reais["auditor2"].id)
    r = client.get("/fila-humana/resumo", headers=login(client, reais["auditor"]))
    assert r.status_code == 200
    corpo = r.json()
    filas = {f["fila"]: (f["total"], f["livres"]) for f in corpo["filas"]}
    assert filas == {
        "sugere_reprovar": (2, 1),  # uma reservada por outro analista
        "atencao": (1, 1),
        "confirmar_leitura": (0, 0),
        "sem_foto": (1, 1),
    }
    assert (corpo["total"], corpo["livres"]) == (4, 3)
    # quem reservou ve a propria reserva como livre
    dono = client.get("/fila-humana/resumo", headers=login(client, reais["auditor2"])).json()
    assert dono["livres"] == 4
    vazio = client.get(
        "/fila-humana/resumo",
        params={"lote": "PSP_EXTRATLEITIMPL_999999_9999"},
        headers=login(client, reais["auditor"]),
    ).json()
    assert vazio["total"] == 0 and len(vazio["filas"]) == 4


def test_resumo_mostra_leitura_sem_sugestao(client, db_session, reais, lote_fila):
    na_fila(db_session, lote_fila, None, 0.5)
    corpo = client.get("/fila-humana/resumo", headers=login(client, reais["auditor"])).json()
    assert {"fila": None, "total": 1, "livres": 1} in corpo["filas"]


# ------------------------------------------------------------------ decisao em lote


def test_decisao_em_lote_aprova_varias_com_um_clique(
    client, db_session, reais, lote_fila, monkeypatch
):
    monkeypatch.setattr(auditoria, "sorteada", lambda *_: True)
    leituras = [na_fila(db_session, lote_fila, "confirmar_leitura", p) for p in (0.1, 0.2, 0.3)]
    ids = [x.id for x in leituras]
    db_session.commit()
    r = client.post(
        "/fila-humana/decisao-lote",
        json={"ids": ids, "decisao": "aprovada"},
        headers=login(client, reais["auditor"]),
    )
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert (corpo["aceitas"], corpo["recusadas"]) == (3, 0)
    assert [i["id"] for i in corpo["itens"]] == ids
    db_session.expire_all()
    for lei in leituras:
        x = db_session.get(Leitura, lei.id)
        assert x.status_atual == S.APROVADA_HUMANO.value and x.reservado_por is None
        assert x.historico[-1].detalhe == {"em_lote": True}
        assert x.historico[-1].ator == f"usuario:{reais['auditor'].id}"
    revisoes = db_session.scalars(
        select(RevisaoHumana).where(RevisaoHumana.leitura_id.in_(ids))
    ).all()
    assert len(revisoes) == 3
    assert all(r.em_lote and r.fila_sugerida == "confirmar_leitura" for r in revisoes)
    assert {i["revisao_id"] for i in corpo["itens"]} == {r.id for r in revisoes}
    # rotulo de producao e auditoria sorteada, como na unitaria
    rotulos = db_session.scalars(select(Rotulo).where(Rotulo.rodada == "producao")).all()
    assert len(rotulos) == 3 and all(r.legivel for r in rotulos)
    auds = db_session.scalars(select(AuditoriaAmostral)).all()
    assert len(auds) == 3 and {a.origem for a in auds} == {"fila"}


def test_decisao_em_lote_recusa_por_id_sem_derrubar_os_outros(client, db_session, reais, lote_fila):
    ok = na_fila(db_session, lote_fila, "sugere_reprovar", 0.95)
    reservada = na_fila(db_session, lote_fila, "sugere_reprovar", 0.9)
    reservar(db_session, reservada, reais["auditor2"].id)
    propria = na_fila(db_session, lote_fila, "sugere_reprovar", 0.85)
    reservar(db_session, propria, reais["auditor"].id)
    vencida = na_fila(db_session, lote_fila, "sugere_reprovar", 0.83)
    reservar(db_session, vencida, reais["auditor2"].id, minutos=-1)
    decidida, _ = fx.leitura(db_session, lote_fila, S.APROVADA_HUMANO, fx.scores(0.1))
    db_session.commit()
    inexistente = 10**12
    ids = [reservada.id, ok.id, inexistente, decidida.id, propria.id, vencida.id]
    r = client.post(
        "/fila-humana/decisao-lote",
        json={"ids": ids, "decisao": "reprovada", "motivo_analista": "foco"},
        headers=login(client, reais["auditor"]),
    )
    assert r.status_code == 200, r.text
    itens = {i["id"]: i for i in r.json()["itens"]}
    assert [i["id"] for i in r.json()["itens"]] == ids
    assert itens[reservada.id] == {
        "id": reservada.id,
        "ok": False,
        "revisao_id": None,
        "erro": ITEM_INDISPONIVEL,
    }
    assert itens[inexistente]["erro"] == LEITURA_NAO_ENCONTRADA
    assert itens[decidida.id]["erro"] == ITEM_INDISPONIVEL  # mesmo texto: sem oraculo
    assert all(itens[i.id]["ok"] for i in (ok, propria, vencida))
    assert (r.json()["aceitas"], r.json()["recusadas"]) == (3, 3)
    db_session.expire_all()
    assert db_session.get(Leitura, reservada.id).status_atual == S.FILA_HUMANA.value
    assert db_session.get(Leitura, reservada.id).reservado_por == reais["auditor2"].id
    rev = db_session.scalar(select(RevisaoHumana).where(RevisaoHumana.leitura_id == ok.id))
    assert (rev.decisao, rev.motivo, rev.em_lote) == ("reprovada", "fora_de_foco", True)
    hist = db_session.scalars(
        select(HistoricoStatus)
        .where(HistoricoStatus.leitura_id == ok.id)
        .order_by(HistoricoStatus.id.desc())
    ).first()
    assert hist.detalhe == {"motivo": "fora_de_foco", "em_lote": True}


def test_decisao_em_lote_sem_foto_exige_clique(client, db_session, reais, lote_fila):
    """Leitura sem foto espera o analista como as outras, e sai pelo clique dele."""
    sem = na_fila(db_session, lote_fila, "sem_foto", com_foto=False)
    db_session.commit()
    r = client.post(
        "/fila-humana/decisao-lote",
        json={"ids": [sem.id], "decisao": "reprovada", "motivo": "outro"},
        headers=login(client, reais["auditor"]),
    )
    assert r.json()["aceitas"] == 1
    db_session.expire_all()
    assert db_session.get(Leitura, sem.id).status_atual == S.REPROVADA_HUMANO.value


@pytest.mark.parametrize(
    "corpo",
    [
        {"ids": [], "decisao": "aprovada"},
        {"ids": list(range(1, LIMITE_DECISAO_LOTE + 2)), "decisao": "aprovada"},
        {"ids": [1, 1], "decisao": "aprovada"},
        {"ids": [1], "decisao": "reprovada"},  # reprovacao exige motivo
        {"ids": [1], "decisao": "aprovada", "motivo_analista": "foco"},  # aprovacao sem motivo
        {"ids": [1], "decisao": "reprovada", "motivo": "glare", "motivo_analista": "foco"},
        {"ids": [1], "decisao": "reprovada", "motivo": "foco"},  # v2.2 so em motivo_analista
        {"ids": [1], "decisao": "reprovada", "motivo": "inventado"},
        {"ids": [1], "decisao": "aprovar"},
    ],
)
def test_decisao_em_lote_valida_a_entrada(client, db_session, reais, corpo):
    r = client.post(
        "/fila-humana/decisao-lote", json=corpo, headers=login(client, reais["auditor"])
    )
    assert r.status_code == 422, r.text


def test_decisao_em_lote_no_limite(client, db_session, reais, lote_fila):
    ids = [10**12 + i for i in range(LIMITE_DECISAO_LOTE)]
    r = client.post(
        "/fila-humana/decisao-lote",
        json={"ids": ids, "decisao": "aprovada"},
        headers=login(client, reais["auditor"]),
    )
    assert r.status_code == 200 and r.json()["recusadas"] == LIMITE_DECISAO_LOTE


def test_permissao_da_fila_e_da_metrica(client, reais):
    corpo = {"ids": [1], "decisao": "aprovada"}
    assert client.post("/fila-humana/decisao-lote", json=corpo).status_code == 401
    assert client.get("/fila-humana/resumo").status_code == 401
    auditor = login(client, reais["auditor"])
    assert client.get("/metricas/sugestao", headers=auditor).status_code == 403
    assert client.get("/metricas/sugestao").status_code == 401


# ------------------------------------------------------- sugestao x decisao


def test_concordancia_sugestao_x_decisao_por_fila(client, db_session, reais, contas, lote_fila):
    m = [{"motivo": "reflexo", "p": 0.6}, {"motivo": "foco", "p": 0.3}]
    casos = [
        # (fila sugerida, decisao, motivo v2.2)
        ("sugere_reprovar", "reprovada", "reflexo"),  # concorda, motivo top-1
        ("sugere_reprovar", "reprovada", "foco"),  # concorda, motivo top-2
        ("sugere_reprovar", "reprovada", "distancia"),  # concorda, motivo fora do top-2
        ("sugere_reprovar", "aprovada", None),  # discorda
        ("confirmar_leitura", "aprovada", None),
        ("confirmar_leitura", "reprovada", "outro"),
        ("atencao", "aprovada", None),
    ]
    cab = login(client, reais["auditor"])
    for fila, decisao, motivo in casos:
        lei = na_fila(db_session, lote_fila, fila, 0.5, m)
        db_session.commit()
        corpo = {"decisao": decisao} | ({"motivo_analista": motivo} if motivo else {})
        assert client.post(f"/fila-humana/{lei.id}/decisao", json=corpo, headers=cab).is_success
    # decisao de conta de teste (E2E) nao conta
    lei = na_fila(db_session, lote_fila, "sugere_reprovar", 0.9, m)
    db_session.commit()
    client.post(
        f"/fila-humana/{lei.id}/decisao",
        json={"decisao": "aprovada"},
        headers=login(client, contas["auditor"]),
    )

    r = client.get("/metricas/sugestao", headers=login(client, reais["supervisor"]))
    assert r.status_code == 200
    corpo = r.json()
    assert corpo["decididas"] == len(casos)
    filas = {f["fila"]: f for f in corpo["filas"]}
    rep = filas["sugere_reprovar"]
    assert (rep["decididas"], rep["aprovadas"], rep["reprovadas"]) == (4, 1, 3)
    assert rep["concordancia"] == pytest.approx(3 / 4)
    assert rep["reprovadas_com_motivo_sugerido"] == 3
    assert rep["motivo_top1"] == pytest.approx(1 / 3)
    assert rep["motivo_top2"] == pytest.approx(2 / 3)
    conf = filas["confirmar_leitura"]
    assert (conf["decididas"], conf["concordancia"]) == (2, 0.5)
    assert conf["motivo_top1"] == 0.0  # "outro" nunca e sugerido
    assert filas["atencao"]["concordancia"] is None and filas["atencao"]["decididas"] == 1
    assert filas["sem_foto"]["decididas"] == 0 and filas["sem_foto"]["concordancia"] is None
