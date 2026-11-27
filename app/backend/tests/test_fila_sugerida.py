"""Fila humana da solucao v2: filtro e ordem por fila sugerida, resumo, decisao em lote,
motivo no vocabulario v2.2 e a concordancia sugestao x decisao (`/metricas/sugestao`).

Leituras montadas direto no banco (`m8_fixture`), com valores ficticios.
"""

from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import func, select

from inspecao import auditoria
from inspecao.enums import (
    MOTIVO_ANALISTA_PARA_REPROVACAO,
    MOTIVO_REPROVACAO_PARA_ANALISTA,
    MotivoAnalista,
    MotivoReprovacao,
)
from inspecao.enums import StatusLeitura as S
from inspecao.models import (
    AuditoriaAmostral,
    Foto,
    HistoricoStatus,
    Leitura,
    RevisaoHumana,
    Rotulo,
)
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


def na_fila(
    db, lote, fila, p=None, motivo=None, cena=None, com_foto=True, politica=None
) -> Leitura:
    lei, _ = fx.leitura(db, lote, S.FILA_HUMANA, fx.scores(p or 0.0), com_foto=com_foto)
    lei.fila_sugerida, lei.p_reprovar = fila, p
    lei.motivo_sugerido, lei.cena_prevista = motivo, cena
    lei.politica_sugestao = politica
    db.flush()
    return lei


@pytest.fixture
def v3_vigente(monkeypatch):
    """A API resolve a politica vigente pelo detector configurado; aqui, a v3."""
    from types import SimpleNamespace

    from inspecao.routers import metricas

    monkeypatch.setattr(
        metricas.sinais, "politica_ativa", lambda: SimpleNamespace(versao="politica@v3")
    )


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
    assert {"fila": None, "total": 1, "livres": 1, "motivos": [], "cenas": []} in corpo["filas"]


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
        "recusa": "indisponivel",
        # so a decisao do proprio analista volta; a de outro nao (sem oraculo)
        "decisao_gravada": None,
        "motivo_gravado": None,
        "difere_do_pedido": None,
    }
    assert itens[decidida.id]["decisao_gravada"] is None
    assert itens[inexistente]["erro"] == LEITURA_NAO_ENCONTRADA
    assert itens[decidida.id]["erro"] == ITEM_INDISPONIVEL  # mesmo texto: sem oraculo
    assert itens[inexistente]["recusa"] == "nao_encontrada"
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


def test_concordancia_sugestao_x_decisao_por_fila(
    client, db_session, reais, contas, lote_fila, v3_vigente
):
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
        lei = na_fila(db_session, lote_fila, fila, 0.5, m, politica="politica@v3")
        db_session.commit()
        corpo = {"decisao": decisao} | ({"motivo_analista": motivo} if motivo else {})
        assert client.post(f"/fila-humana/{lei.id}/decisao", json=corpo, headers=cab).is_success
    # decisao de conta de teste (E2E) nao conta
    lei = na_fila(db_session, lote_fila, "sugere_reprovar", 0.9, m, politica="politica@v3")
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
    # na v3, confirmar_leitura preve a foto legivel: o motivo sugerido nao tem significado,
    # a reprovacao sai do top-k e e contada a parte
    assert (conf["reprovadas_com_motivo_sugerido"], conf["motivo_top1"]) == (0, None)
    assert conf["reprovadas_motivo_sem_significado"] == 1
    assert rep["reprovadas_motivo_sem_significado"] == 0
    assert filas["atencao"]["concordancia"] is None and filas["atencao"]["decididas"] == 1
    assert filas["sem_foto"]["decididas"] == 0 and filas["sem_foto"]["concordancia"] is None


# ------------------------------------------- politica da sugestao (gate de dados)


def test_ordem_agrupa_pela_politica_vigente_e_filtra(
    client, db_session, reais, lote_fila, monkeypatch
):
    """Scores de politicas diferentes nao estao na mesma escala: a vigente vem primeiro,
    cada grupo pelo proprio score; `politica` filtra."""
    from inspecao.routers import fila_humana

    monkeypatch.setattr(fila_humana, "_politica_vigente", lambda: "politica@v3")
    v3 = [
        na_fila(db_session, lote_fila, "sugere_reprovar", p, politica="politica@v3")
        for p in (0.82, 0.95)
    ]
    v1 = [
        na_fila(db_session, lote_fila, "sugere_reprovar", p, politica="politica@v1")
        for p in (1.0, 0.9)
    ]
    v2 = na_fila(db_session, lote_fila, "sugere_reprovar", 0.99, politica="politica@v2")
    cab = login(client, reais["auditor"])
    itens = client.get("/fila-humana", params={"fila": "sugere_reprovar"}, headers=cab).json()
    assert [i["id"] for i in itens["itens"]] == [v3[1].id, v3[0].id, v2.id, v1[0].id, v1[1].id]
    assert itens["itens"][0]["politica_sugestao"] == "politica@v3"
    so_v1 = client.get(
        "/fila-humana", params={"fila": "sugere_reprovar", "politica": "politica@v1"}, headers=cab
    ).json()
    assert [i["id"] for i in so_v1["itens"]] == [v1[0].id, v1[1].id]
    resumo = client.get("/fila-humana/resumo", params={"politica": "politica@v3"}, headers=cab)
    assert resumo.json()["total"] == 2
    r = client.post(
        "/fila-humana/proxima",
        params={"fila": "sugere_reprovar", "politica": "politica@v1"},
        headers=cab,
    )
    assert r.json()["id"] == v1[0].id

    # sem politica vigente resolvida: da versao mais nova para a mais antiga
    monkeypatch.setattr(fila_humana, "_politica_vigente", lambda: None)
    itens = client.get(
        "/fila-humana", params={"fila": "sugere_reprovar"}, headers=login(client, reais["auditor2"])
    ).json()
    assert [i["politica_sugestao"] for i in itens["itens"]] == [
        "politica@v3",
        "politica@v3",
        "politica@v2",
        "politica@v1",
        "politica@v1",
    ][: len(itens["itens"])]


def test_revisao_grava_a_politica_da_sugestao(client, db_session, reais, lote_fila):
    lei = na_fila(db_session, lote_fila, "sugere_reprovar", 0.9, politica="politica@v3")
    lei.rodada_sugestao = "rodada-ficticia"
    db_session.commit()
    r = client.post(
        f"/fila-humana/{lei.id}/decisao",
        json={"decisao": "reprovada", "motivo": "glare"},
        headers=login(client, reais["auditor"]),
    )
    assert (r.json()["politica_sugestao"], r.json()["rodada_sugestao"]) == (
        "politica@v3",
        "rodada-ficticia",
    )


def test_lote_recusa_item_cuja_fila_mudou(client, db_session, reais, lote_fila):
    mesma = na_fila(db_session, lote_fila, "confirmar_leitura", 0.1)
    mudou = na_fila(db_session, lote_fila, "atencao", 0.75)  # recalculada depois da listagem
    db_session.commit()
    r = client.post(
        "/fila-humana/decisao-lote",
        json={"ids": [mesma.id, mudou.id], "decisao": "aprovada", "fila": "confirmar_leitura"},
        headers=login(client, reais["auditor"]),
    )
    itens = {i["id"]: i for i in r.json()["itens"]}
    assert itens[mesma.id]["ok"] is True
    assert (itens[mudou.id]["ok"], itens[mudou.id]["recusa"]) == (False, "fila_mudou")
    db_session.expire_all()
    assert db_session.get(Leitura, mudou.id).status_atual == S.FILA_HUMANA.value


def test_reenvio_do_lote_diferencia_ja_decidido_por_voce_e_aceita_chave(
    client, db_session, reais, lote_fila
):
    a = na_fila(db_session, lote_fila, "confirmar_leitura", 0.1)
    b = na_fila(db_session, lote_fila, "confirmar_leitura", 0.2)
    db_session.commit()
    cab = login(client, reais["auditor"])
    corpo = {"ids": [a.id, b.id], "decisao": "aprovada", "chave_idempotencia": "clique-1"}
    primeira = client.post("/fila-humana/decisao-lote", json=corpo, headers=cab).json()
    assert primeira["aceitas"] == 2
    # mesma chave: idempotente, devolve as mesmas revisoes
    de_novo = client.post("/fila-humana/decisao-lote", json=corpo, headers=cab).json()
    assert de_novo["aceitas"] == 2
    assert [i["revisao_id"] for i in de_novo["itens"]] == [
        i["revisao_id"] for i in primeira["itens"]
    ]
    assert (
        db_session.scalar(
            select(func.count())
            .select_from(RevisaoHumana)
            .where(RevisaoHumana.leitura_id.in_([a.id, b.id]))
        )
        == 2
    )
    # sem chave: recusa especifica para o proprio analista, constante para os outros
    sem_chave = {"ids": [a.id], "decisao": "aprovada"}
    r = client.post("/fila-humana/decisao-lote", json=sem_chave, headers=cab).json()
    assert r["itens"][0]["recusa"] == "ja_decidida_por_voce"
    outro = login(client, reais["auditor2"])
    r = client.post("/fila-humana/decisao-lote", json=sem_chave, headers=outro).json()
    assert (r["itens"][0]["recusa"], r["itens"][0]["erro"]) == ("indisponivel", ITEM_INDISPONIVEL)
    # a mesma chave de outro analista nao devolve a revisao alheia
    r = client.post(
        "/fila-humana/decisao-lote",
        json=corpo | {"ids": [a.id]},
        headers=outro,
    ).json()
    assert r["itens"][0]["ok"] is False


def test_metrica_separa_unitaria_lote_e_politica(client, db_session, reais, lote_fila, v3_vigente):
    cab = login(client, reais["auditor"])
    m = [{"motivo": "reflexo", "p": 0.6}, {"motivo": "foco", "p": 0.3}]
    # v3: 2 unitarias em sugere_reprovar (1 concorda), 3 confirmar_leitura aprovadas em lote
    for decisao in ("reprovada", "aprovada"):
        lei = na_fila(db_session, lote_fila, "sugere_reprovar", 0.9, m, politica="politica@v3")
        db_session.commit()
        corpo = {"decisao": decisao} | ({"motivo": "glare"} if decisao == "reprovada" else {})
        assert client.post(f"/fila-humana/{lei.id}/decisao", json=corpo, headers=cab).is_success
    ids = []
    for _ in range(3):
        ids.append(
            na_fila(db_session, lote_fila, "confirmar_leitura", 0.1, politica="politica@v3").id
        )
    db_session.commit()
    client.post("/fila-humana/decisao-lote", json={"ids": ids, "decisao": "aprovada"}, headers=cab)
    # v1 (convertida da rejeicao antiga): 1 unitaria reprovada
    lei = na_fila(db_session, lote_fila, "sugere_reprovar", 1.0, m, politica="politica@v1")
    db_session.commit()
    client.post(
        f"/fila-humana/{lei.id}/decisao",
        json={"decisao": "reprovada", "motivo": "outro"},
        headers=cab,
    )

    sup = login(client, reais["supervisor"])
    corpo = client.get("/metricas/sugestao", headers=sup).json()
    # topo: so a politica vigente (v3); a v1 so aparece em por_politica
    assert corpo["politica"] == "politica@v3"
    assert (corpo["decididas"], corpo["decididas_em_lote"]) == (2, 3)
    conf = next(f for f in corpo["filas"] if f["fila"] == "confirmar_leitura")
    assert (conf["decididas"], conf["concordancia"], conf["em_lote"]) == (0, None, 0)
    conf_lote = next(f for f in corpo["filas_lote"] if f["fila"] == "confirmar_leitura")
    assert (conf_lote["decididas"], conf_lote["concordancia"]) == (3, 1.0)
    por = {p["politica"]: p for p in corpo["por_politica"]}
    assert set(por) == {"politica@v1", "politica@v3"}
    rep_v3 = next(f for f in por["politica@v3"]["filas"] if f["fila"] == "sugere_reprovar")
    assert (rep_v3["decididas"], rep_v3["concordancia"]) == (2, 0.5)
    rep_v1 = next(f for f in por["politica@v1"]["filas"] if f["fila"] == "sugere_reprovar")
    assert (rep_v1["decididas"], rep_v1["concordancia"]) == (1, 1.0)
    # top-k: amplo conta o `outro` da v1; o do modelo nao
    rep = next(f for f in corpo["filas"] if f["fila"] == "sugere_reprovar")
    assert (rep["reprovadas_com_motivo_sugerido"], rep["motivo_top1"]) == (1, 1.0)
    assert (rep["reprovadas_com_motivo_do_modelo"], rep["motivo_top1_modelo"]) == (1, 1.0)
    # v1: o top-k amplo conta o `outro`; o do modelo nao se aplica (sem cabeca de motivo)
    assert (rep_v1["reprovadas_com_motivo_sugerido"], rep_v1["motivo_top1"]) == (1, 0.0)
    assert rep_v1["reprovadas_motivo_sem_significado"] is None  # legada: regra nao se aplica
    assert (rep_v1["reprovadas_com_motivo_do_modelo"], rep_v1["motivo_top1_modelo"]) == (
        None,
        None,
    )
    so_v1 = client.get("/metricas/sugestao", params={"politica": "politica@v1"}, headers=sup)
    assert so_v1.json()["politica"] == "politica@v1" and so_v1.json()["decididas"] == 1
    assert len(so_v1.json()["por_politica"]) == 2  # por_politica traz todas
    so_v3 = client.get("/metricas/sugestao", params={"politica": "politica@v3"}, headers=sup)
    assert so_v3.json()["politica"] == "politica@v3" and so_v3.json()["decididas"] == 2


def test_topk_exclui_sem_display_no_amplo_e_no_do_modelo(
    client, db_session, reais, lote_fila, v3_vigente
):
    """v3: reprovacao de foto prevista sem display sai dos dois top-k (amplo e do modelo) e
    entra em `reprovadas_motivo_sem_significado`."""
    m = [{"motivo": "foco", "p": 0.9}, {"motivo": "reflexo", "p": 0.05}]
    cab = login(client, reais["auditor"])
    for cena in ("sem_display", "digital"):
        lei = na_fila(
            db_session, lote_fila, "sugere_reprovar", 0.9, m, cena, politica="politica@v3"
        )
        db_session.commit()
        client.post(
            f"/fila-humana/{lei.id}/decisao",
            json={"decisao": "reprovada", "motivo_analista": "foco"},
            headers=cab,
        )
    corpo = client.get("/metricas/sugestao", headers=login(client, reais["supervisor"])).json()
    rep = next(f for f in corpo["filas"] if f["fila"] == "sugere_reprovar")
    assert (rep["reprovadas_com_motivo_sugerido"], rep["reprovadas_com_motivo_do_modelo"]) == (1, 1)
    assert rep["reprovadas_motivo_sem_significado"] == 1
    assert rep["motivo_top1"] == 1.0  # so a digital, que acertou


def test_toda_decisao_em_lote_fica_fora_do_active_learning(client, db_session, reais, lote_fila):
    """Aprovar `confirmar_leitura` e reprovar `sugere_reprovar` em lote concordam com a
    maquina por construcao: nenhum rotulo de lote entra no veredito de producao (que alimenta
    a concordancia maquina x humano, o drift e o contador da auto-aprovacao)."""
    from inspecao.monitoramento import sinais

    cab = login(client, reais["auditor"])
    aprovada_lote = na_fila(db_session, lote_fila, "confirmar_leitura", 0.1)
    reprovada_lote = na_fila(db_session, lote_fila, "sugere_reprovar", 0.95)
    unitaria = na_fila(db_session, lote_fila, "confirmar_leitura", 0.1)
    reprovada_unitaria = na_fila(db_session, lote_fila, "sugere_reprovar", 0.95)
    db_session.commit()
    client.post(
        "/fila-humana/decisao-lote",
        json={"ids": [aprovada_lote.id], "decisao": "aprovada"},
        headers=cab,
    )
    client.post(
        "/fila-humana/decisao-lote",
        json={"ids": [reprovada_lote.id], "decisao": "reprovada", "motivo": "fora_de_foco"},
        headers=cab,
    )
    client.post(f"/fila-humana/{unitaria.id}/decisao", json={"decisao": "aprovada"}, headers=cab)
    client.post(
        f"/fila-humana/{reprovada_unitaria.id}/decisao",
        json={"decisao": "reprovada", "motivo": "fora_de_foco"},
        headers=cab,
    )

    def foto(lei):
        return db_session.scalar(select(Foto.id).where(Foto.leitura_id == lei.id))

    padrao = sinais.veredito_producao(db_session)
    assert foto(aprovada_lote) not in padrao and foto(reprovada_lote) not in padrao
    assert padrao[foto(unitaria)] is True and padrao[foto(reprovada_unitaria)] is False
    todos = sinais.veredito_producao(db_session, incluir_lote=True)
    assert todos[foto(aprovada_lote)] is True and todos[foto(reprovada_lote)] is False


def test_dois_lotes_concorrentes_sem_deadlock_nem_dupla_decisao():
    """Dois analistas mandam lotes com ids sobrepostos ao mesmo tempo (duas conexoes, commit
    real). As travas em ordem de id evitam ciclo; cada leitura e decidida uma vez so."""
    import threading

    from sqlalchemy import text
    from sqlalchemy.orm import Session

    from inspecao.db import engine
    from inspecao.models import Usuario
    from inspecao.routers.fila_humana import decidir_em_lote
    from inspecao.schemas import DecisaoLoteIn

    with Session(engine, expire_on_commit=False) as s:
        lote = fx.lote(s, "0126_0031", date(2026, 1, 30))
        contas = fx.contas_reais(s)
        ids = [na_fila(s, lote, "confirmar_leitura", 0.1 * i).id for i in range(1, 9)]
        s.commit()
        lote_id = lote.id
    # sobreposicao total, em ordens opostas na requisicao
    pedidos = {"auditor": ids, "auditor2": list(reversed(ids))}
    resultados: dict = {}
    barreira = threading.Barrier(2)

    def decidir(nome):
        with Session(engine, expire_on_commit=False) as s:
            s.execute(text("SET lock_timeout = '10s'"))
            usuario = s.get(Usuario, contas[nome].id)
            barreira.wait()
            try:
                resultados[nome] = decidir_em_lote(
                    DecisaoLoteIn(ids=pedidos[nome], decisao="aprovada"), s, usuario
                )
            except Exception as erro:  # o teste falha abaixo com o erro
                resultados[nome] = erro
            s.rollback()
            s.execute(text("RESET lock_timeout"))
            s.commit()

    threads = [threading.Thread(target=decidir, args=(n,)) for n in pedidos]
    try:
        for t in threads:
            t.start()
        for t in threads:
            t.join(30)
        assert not any(t.is_alive() for t in threads)
        assert not any(isinstance(r, Exception) for r in resultados.values()), resultados
        aceitas = sum(r.aceitas for r in resultados.values())
        assert aceitas == len(ids)
        with Session(engine) as s:
            por_leitura = dict(
                s.execute(
                    select(RevisaoHumana.leitura_id, func.count())
                    .where(RevisaoHumana.leitura_id.in_(ids))
                    .group_by(RevisaoHumana.leitura_id)
                ).all()
            )
            assert por_leitura == dict.fromkeys(ids, 1)
    finally:
        with engine.begin() as c:
            c.execute(text("DELETE FROM lotes WHERE id = :i"), {"i": lote_id})
            c.execute(
                text("DELETE FROM revisoes_humanas WHERE leitura_id = ANY(:ids)"), {"ids": ids}
            )
            c.execute(
                text("DELETE FROM usuarios WHERE email LIKE :d"), {"d": f"%{fx.DOMINIO_REAL}"}
            )


def test_filtro_pelo_motivo_top1_e_sem_sugestao(client, db_session, reais, lote_fila):
    """Lote homogeneo montado no servidor: so o motivo mais provavel conta."""
    foco = [{"motivo": "foco", "p": 0.7}, {"motivo": "reflexo", "p": 0.2}]
    reflexo = [{"motivo": "reflexo", "p": 0.6}, {"motivo": "foco", "p": 0.3}]
    a = na_fila(db_session, lote_fila, "sugere_reprovar", 0.95, foco)
    b = na_fila(db_session, lote_fila, "sugere_reprovar", 0.9, foco)
    na_fila(db_session, lote_fila, "sugere_reprovar", 0.99, reflexo)  # foco so no top-2
    na_fila(db_session, lote_fila, "atencao", 0.75)  # sem motivo
    legado = na_fila(db_session, lote_fila, None, 0.5)
    cab = login(client, reais["auditor"])

    def ids(**params):
        r = client.get("/fila-humana", params=params, headers=cab)
        assert r.status_code == 200, r.text
        return [i["id"] for i in r.json()["itens"]]

    assert ids(fila="sugere_reprovar", motivo="foco") == [a.id, b.id]
    assert len(ids(motivo="reflexo")) == 1
    assert ids(sem_sugestao=True) == [legado.id]
    assert (
        client.get("/fila-humana", params={"motivo": "inventado"}, headers=cab).status_code == 422
    )
    assert ids(motivo="display_apagado") == []  # aceito: vocabulario das politicas legadas
    r = client.get("/fila-humana", params={"fila": "atencao", "sem_sugestao": True}, headers=cab)
    assert r.status_code == 422
    r = client.post("/fila-humana/proxima", params={"motivo": "foco"}, headers=cab)
    assert r.json()["id"] in (a.id, b.id)
    r = client.post("/fila-humana/proxima", params={"sem_sugestao": True}, headers=cab)
    assert r.json()["id"] == legado.id


def test_metrica_sem_politica_vigente_resolvida_e_503(client, reais, monkeypatch):
    from inspecao.inference.detector import DetectorMalConfigurado
    from inspecao.routers import metricas

    def falha():
        raise DetectorMalConfigurado("detector de qualidade mal configurado: teste")

    monkeypatch.setattr(metricas.sinais, "politica_ativa", falha)
    r = client.get("/metricas/sugestao", headers=login(client, reais["supervisor"]))
    assert r.status_code == 503 and "mal configurado" in r.json()["detail"]
    assert r.json()["politicas"] == []


def test_sem_politica_vigente_o_503_lista_as_historicas(
    client, db_session, reais, lote_fila, monkeypatch
):
    """Sem a vigente o topo nao existe (503), mas a consulta por uma politica historica
    continua: o 503 traz (aditivo) as politicas com decisao, e `politica=` responde 200."""
    from inspecao.inference.detector import DetectorMalConfigurado
    from inspecao.routers import metricas

    cab = login(client, reais["auditor"])
    for politica in ("politica@v1", "politica@v3"):
        lei = na_fila(db_session, lote_fila, "sugere_reprovar", 0.9, politica=politica)
        db_session.commit()
        r = client.post(
            f"/fila-humana/{lei.id}/decisao",
            json={"decisao": "reprovada", "motivo_analista": "foco"},
            headers=cab,
        )
        assert r.status_code == 201, r.text

    def falha():
        raise DetectorMalConfigurado("detector de qualidade mal configurado: teste")

    monkeypatch.setattr(metricas.sinais, "politica_ativa", falha)
    sup = login(client, reais["supervisor"])
    r = client.get("/metricas/sugestao", headers=sup)
    assert r.status_code == 503 and "mal configurado" in r.json()["detail"]
    assert r.json()["politicas"] == ["politica@v3", "politica@v1"]
    r = client.get("/metricas/sugestao", params={"politica": "politica@v1"}, headers=sup)
    assert r.status_code == 200 and r.json()["decididas"] == 1


def test_grupos_de_politica_pelo_numero_da_versao(
    client, db_session, reais, lote_fila, monkeypatch
):
    from inspecao.inference.politica import numero_da_versao, ordem_da_versao
    from inspecao.routers import fila_humana

    assert numero_da_versao("politica@v10") == 10 and numero_da_versao("x") is None
    assert sorted(["politica@v9", None, "politica@v10"], key=ordem_da_versao) == [
        "politica@v10",
        "politica@v9",
        None,
    ]
    monkeypatch.setattr(fila_humana, "_politica_vigente", lambda: None)
    v9 = na_fila(db_session, lote_fila, "sugere_reprovar", 0.99, politica="politica@v9")
    v10 = na_fila(db_session, lote_fila, "sugere_reprovar", 0.5, politica="politica@v10")
    r = client.get(
        "/fila-humana", params={"fila": "sugere_reprovar"}, headers=login(client, reais["auditor"])
    )
    assert [i["id"] for i in r.json()["itens"]] == [v10.id, v9.id]


def test_chave_reusada_com_outra_decisao_e_recusada(client, db_session, reais, lote_fila):
    a = na_fila(db_session, lote_fila, "sugere_reprovar", 0.9)
    db_session.commit()
    cab = login(client, reais["auditor"])
    corpo = {"ids": [a.id], "decisao": "reprovada", "motivo": "glare", "chave_idempotencia": "k"}
    assert client.post("/fila-humana/decisao-lote", json=corpo, headers=cab).json()["aceitas"] == 1
    outro_motivo = corpo | {"motivo": "fora_de_foco"}
    r = client.post("/fila-humana/decisao-lote", json=outro_motivo, headers=cab).json()
    assert (r["itens"][0]["ok"], r["itens"][0]["recusa"]) == (False, "chave_com_outra_decisao")
    outra_decisao = {"ids": [a.id], "decisao": "aprovada", "chave_idempotencia": "k"}
    r = client.post("/fila-humana/decisao-lote", json=outra_decisao, headers=cab).json()
    assert r["itens"][0]["recusa"] == "chave_com_outra_decisao"
    item = r["itens"][0]
    assert (item["decisao_gravada"], item["motivo_gravado"], item["difere_do_pedido"]) == (
        "reprovada",
        "reflexo",
        True,
    )


def test_ja_decidida_por_voce_diz_a_decisao_gravada(client, db_session, reais, lote_fila):
    """Lote que pede outra decisao para item que o analista ja decidiu (outra chave ou
    sem chave): a recusa continua `ja_decidida_por_voce`, e os campos aditivos dizem o
    que foi gravado e se difere do pedido."""
    a = na_fila(db_session, lote_fila, "sugere_reprovar", 0.9)
    b = na_fila(db_session, lote_fila, "sugere_reprovar", 0.8)
    db_session.commit()
    cab = login(client, reais["auditor"])
    r = client.post(
        f"/fila-humana/{a.id}/decisao",
        json={"decisao": "reprovada", "motivo_analista": "foco"},
        headers=cab,
    )
    assert r.status_code == 201
    corpo = {"ids": [b.id], "decisao": "aprovada", "fila": "sugere_reprovar"}
    assert client.post("/fila-humana/decisao-lote", json=corpo, headers=cab).json()["aceitas"] == 1

    pedido = {"ids": [a.id, b.id], "decisao": "aprovada", "fila": "sugere_reprovar"}
    r = client.post("/fila-humana/decisao-lote", json=pedido, headers=cab).json()
    resumo = [
        (i["recusa"], i["decisao_gravada"], i["motivo_gravado"], i["difere_do_pedido"])
        for i in r["itens"]
    ]
    assert resumo == [
        ("ja_decidida_por_voce", "reprovada", "foco", True),
        ("ja_decidida_por_voce", "aprovada", None, False),
    ]
    # outras recusas nao ganham os campos
    c = na_fila(db_session, lote_fila, "atencao", 0.5)
    db_session.commit()
    r = client.post("/fila-humana/decisao-lote", json=pedido | {"ids": [c.id]}, headers=cab)
    item = r.json()["itens"][0]
    assert item["recusa"] == "fila_mudou" and item["decisao_gravada"] is None


def test_resumo_traz_politica_vigente_e_motivos_top1(
    client, db_session, reais, lote_fila, monkeypatch
):
    from types import SimpleNamespace

    from inspecao.routers import fila_humana

    monkeypatch.setattr(
        fila_humana.sinais,
        "politica_ativa",
        lambda: SimpleNamespace(versao="politica@v3", rodada="rodada-ficticia"),
    )
    foco = [{"motivo": "foco", "p": 0.7}, {"motivo": "reflexo", "p": 0.2}]
    reflexo = [{"motivo": "reflexo", "p": 0.6}, {"motivo": "foco", "p": 0.3}]
    a = na_fila(db_session, lote_fila, "sugere_reprovar", 0.95, foco)
    na_fila(db_session, lote_fila, "sugere_reprovar", 0.9, foco)
    na_fila(db_session, lote_fila, "sugere_reprovar", 0.99, reflexo)
    na_fila(db_session, lote_fila, "atencao", 0.75, reflexo)
    na_fila(db_session, lote_fila, "confirmar_leitura", 0.1)  # sem motivo
    reservar(db_session, a, reais["auditor2"].id)
    corpo = client.get("/fila-humana/resumo", headers=login(client, reais["auditor"])).json()
    assert corpo["politica_vigente"] == {"versao": "politica@v3", "rodada": "rodada-ficticia"}
    filas = {f["fila"]: f["motivos"] for f in corpo["filas"]}
    assert filas["sugere_reprovar"] == [
        {"motivo": "foco", "total": 2, "livres": 1},
        {"motivo": "reflexo", "total": 1, "livres": 1},
    ]
    assert filas["atencao"] == [{"motivo": "reflexo", "total": 1, "livres": 1}]
    assert filas["confirmar_leitura"] == [] and filas["sem_foto"] == []


def _fila_com_cenas(db, lote):
    """sugere_reprovar na v3 com e sem display, mais uma legada (v2) com cena sem_display."""
    reflexo = [{"motivo": "reflexo", "p": 0.6}, {"motivo": "foco", "p": 0.3}]
    foco = [{"motivo": "foco", "p": 0.7}, {"motivo": "reflexo", "p": 0.2}]
    v3 = {"politica": "politica@v3"}
    ids = {
        "sem_display_1": na_fila(db, lote, "sugere_reprovar", 0.99, reflexo, "sem_display", **v3),
        "sem_display_2": na_fila(db, lote, "sugere_reprovar", 0.98, reflexo, "sem_display", **v3),
        "digital": na_fila(db, lote, "sugere_reprovar", 0.97, reflexo, "digital", **v3),
        "eletromecanico": na_fila(db, lote, "sugere_reprovar", 0.96, foco, "eletromecanico", **v3),
        "legada": na_fila(
            db, lote, "sugere_reprovar", 0.95, reflexo, "sem_display", politica="politica@v2"
        ),
    }
    db.commit()
    return {k: v.id for k, v in ids.items()}


def test_resumo_motivos_so_com_display_na_v3_e_cenas(client, db_session, reais, lote_fila):
    """v3: foto prevista sem display nao conta no motivo (motivo sem significado), conta em
    `cenas`. Legada: o motivo conta como antes, mesmo com cena sem_display."""
    _fila_com_cenas(db_session, lote_fila)
    corpo = client.get("/fila-humana/resumo", headers=login(client, reais["auditor"])).json()
    rep = next(f for f in corpo["filas"] if f["fila"] == "sugere_reprovar")
    assert rep["total"] == 5
    assert rep["motivos"] == [
        {"motivo": "reflexo", "total": 2, "livres": 2},  # digital (v3) + legada
        {"motivo": "foco", "total": 1, "livres": 1},
    ]
    assert rep["cenas"] == [
        {"cena": "digital", "total": 1, "livres": 1},
        {"cena": "eletromecanico", "total": 1, "livres": 1},
        {"cena": "sem_display", "total": 2, "livres": 2},  # a legada nao entra
    ]
    assert all(f["cenas"] == [] for f in corpo["filas"] if f["fila"] != "sugere_reprovar")


def test_filtros_motivo_e_cena(client, db_session, reais, lote_fila):
    ids = _fila_com_cenas(db_session, lote_fila)
    cab = login(client, reais["auditor"])

    def listar(**params):
        r = client.get("/fila-humana", params={"fila": "sugere_reprovar", **params}, headers=cab)
        assert r.status_code == 200, r.text
        return [i["id"] for i in r.json()["itens"]]

    # motivo: so com display na v3; a legada continua entrando
    assert listar(motivo="reflexo") == [ids["digital"], ids["legada"]]
    assert listar(motivo="foco") == [ids["eletromecanico"]]
    # cena= so vale para politica com cena: a legada fica de fora
    assert listar(cena="sem_display") == [ids["sem_display_1"], ids["sem_display_2"]]
    assert listar(cena="sem_display", politica="politica@v3") == [
        ids["sem_display_1"],
        ids["sem_display_2"],
    ]
    assert listar(cena="digital", motivo="reflexo") == [ids["digital"]]
    assert client.get("/fila-humana", params={"cena": "ocorrencia"}, headers=cab).status_code == 422
    r = client.post(
        "/fila-humana/proxima",
        params={"fila": "sugere_reprovar", "cena": "sem_display", "politica": "politica@v3"},
        headers=cab,
    )
    assert r.status_code == 200 and r.json()["id"] == ids["sem_display_1"]
    r = client.post(
        "/fila-humana/proxima", params={"fila": "sugere_reprovar", "motivo": "foco"}, headers=cab
    )
    assert r.json()["id"] == ids["eletromecanico"]


def test_motivo_so_em_sugere_reprovar_e_atencao_na_v3_e_nulos(client, db_session, reais, lote_fila):
    """Regra unica (`inspecao.motivo_sugerido`): na v3 o motivo so vale com display em
    sugere_reprovar ou atencao. Nulos: v3 com cena NULL conta como com display; politica
    NULL (mesmo com cena sem_display) conta como legada, com motivo."""
    reflexo = [{"motivo": "reflexo", "p": 0.6}, {"motivo": "foco", "p": 0.3}]
    v3 = {"politica": "politica@v3"}
    ids = {
        "atencao": na_fila(db_session, lote_fila, "atencao", 0.7, reflexo, "digital", **v3),
        "confirmar": na_fila(
            db_session, lote_fila, "confirmar_leitura", 0.1, reflexo, "digital", **v3
        ),
        "v3_cena_nula": na_fila(db_session, lote_fila, "sugere_reprovar", 0.9, reflexo, **v3),
        "politica_nula": na_fila(
            db_session, lote_fila, "sugere_reprovar", 0.8, reflexo, "sem_display"
        ),
    }
    db_session.commit()
    cab = login(client, reais["auditor"])
    corpo = client.get("/fila-humana/resumo", headers=cab).json()
    motivos = {f["fila"]: f["motivos"] for f in corpo["filas"]}
    assert motivos["atencao"] == [{"motivo": "reflexo", "total": 1, "livres": 1}]
    assert motivos["confirmar_leitura"] == []  # a v3 preve a foto legivel
    assert motivos["sugere_reprovar"] == [{"motivo": "reflexo", "total": 2, "livres": 2}]
    cenas = {f["fila"]: f["cenas"] for f in corpo["filas"]}
    assert cenas["sugere_reprovar"] == []  # cena nula e politica nula nao entram em cenas
    assert cenas["confirmar_leitura"] == [{"cena": "digital", "total": 1, "livres": 1}]

    def listar(**params):
        r = client.get("/fila-humana", params=params, headers=cab)
        return sorted(i["id"] for i in r.json()["itens"])

    assert listar(motivo="reflexo") == sorted(
        ids[k].id for k in ("atencao", "v3_cena_nula", "politica_nula")
    )
    assert listar(fila="confirmar_leitura", motivo="reflexo") == []
    assert listar(cena="sem_display") == []
    # o campo da leitura diz o mesmo
    sig = {
        k: client.get(f"/leituras/{v.id}", headers=cab).json()["motivo_com_significado"]
        for k, v in ids.items()
    }
    assert sig == {
        "atencao": True,
        "confirmar": False,
        "v3_cena_nula": True,
        "politica_nula": True,
    }


def test_resumo_sem_politica_vigente_resolvida(client, db_session, reais, monkeypatch):
    from inspecao.inference.detector import DetectorMalConfigurado
    from inspecao.routers import fila_humana

    def falha():
        raise DetectorMalConfigurado("teste")

    monkeypatch.setattr(fila_humana.sinais, "politica_ativa", falha)
    r = client.get("/fila-humana/resumo", headers=login(client, reais["auditor"]))
    assert r.status_code == 200 and r.json()["politica_vigente"] is None
