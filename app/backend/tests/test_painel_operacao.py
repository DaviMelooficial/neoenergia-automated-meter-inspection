"""Painel de operacao (`/painel/operacao`): tempo de decisao gravado na fila humana e a conta
das horas economizadas, mais decididas, pendencias, prazo D+1, ritmo, motivos e acerto da
fila. Leituras e revisoes montadas direto no banco (`m8_fixture`), valores ficticios.
"""

from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import select

from inspecao import auditoria
from inspecao.enums import StatusLeitura as S
from inspecao.models import Leitura, RevisaoHumana
from inspecao.monitoramento import operacao
from inspecao.schemas import TETO_TEMPO_DECISAO_MS
from tests import m8_fixture as fx
from tests.usuarios_fixture import login

AGORA = datetime(2026, 11, 28, 15, 0, tzinfo=UTC)  # 12:00 em Recife


@pytest.fixture
def reais(db_session):
    return fx.contas_reais(db_session)


@pytest.fixture
def lote_fila(db_session):
    return fx.lote(db_session, "1126_0300", date(2026, 11, 26))


def na_fila(db, lote, fila, cena=None) -> Leitura:
    lei, _ = fx.leitura(db, lote, S.FILA_HUMANA, fx.scores(0.5))
    lei.fila_sugerida, lei.cena_prevista, lei.p_reprovar = fila, cena, 0.5
    db.flush()
    return lei


def revisao(
    db,
    lote,
    usuario_id,
    fila,
    *,
    em_lote,
    tempo_ms,
    decisao="aprovada",
    motivo=None,
    quando=AGORA - timedelta(hours=1),
    cena=None,
) -> RevisaoHumana:
    lei = na_fila(db, lote, fila, cena)
    lei.status_atual = (S.APROVADA_HUMANO if decisao == "aprovada" else S.REPROVADA_HUMANO).value
    rev = RevisaoHumana(
        leitura_id=lei.id,
        usuario_id=usuario_id,
        decisao=decisao,
        motivo=motivo,
        em_lote=em_lote,
        fila_sugerida=fila,
        tempo_decisao_ms=tempo_ms,
        criado_em=quando,
    )
    db.add(rev)
    db.flush()
    return rev


def calcular(db, periodo="7d"):
    return operacao.painel(db, periodo, AGORA)


# ------------------------------------------------------------- gravacao do tempo


def test_decisao_unitaria_grava_o_tempo_medido(client, db_session, reais, lote_fila, monkeypatch):
    monkeypatch.setattr(auditoria, "sorteada", lambda *_: False)
    a, b = (na_fila(db_session, lote_fila, "atencao") for _ in range(2))
    db_session.commit()
    h = login(client, reais["auditor"])
    r = client.post(
        f"/fila-humana/{a.id}/decisao", json={"decisao": "aprovada", "tempo_decisao_ms": 4200}
    )
    assert r.status_code == 401  # sem token
    r = client.post(
        f"/fila-humana/{a.id}/decisao",
        json={"decisao": "aprovada", "tempo_decisao_ms": 4200},
        headers=h,
    )
    assert r.status_code == 201, r.text
    assert r.json()["tempo_decisao_ms"] == 4200
    # acima do teto (aba esquecida): a decisao entra, o tempo fica nulo
    r = client.post(
        f"/fila-humana/{b.id}/decisao",
        json={"decisao": "aprovada", "tempo_decisao_ms": TETO_TEMPO_DECISAO_MS + 1},
        headers=h,
    )
    assert r.status_code == 201, r.text
    assert r.json()["tempo_decisao_ms"] is None


def test_tempo_negativo_e_recusado(client, db_session, reais, lote_fila):
    a = na_fila(db_session, lote_fila, "atencao")
    db_session.commit()
    r = client.post(
        f"/fila-humana/{a.id}/decisao",
        json={"decisao": "aprovada", "tempo_decisao_ms": -1},
        headers=login(client, reais["auditor"]),
    )
    assert r.status_code == 422


def test_lote_grava_o_tempo_dividido_pelos_itens(client, db_session, reais, lote_fila, monkeypatch):
    monkeypatch.setattr(auditoria, "sorteada", lambda *_: False)
    leituras = [na_fila(db_session, lote_fila, "confirmar_leitura") for _ in range(4)]
    ids = [x.id for x in leituras]
    db_session.commit()
    r = client.post(
        "/fila-humana/decisao-lote",
        json={"ids": ids, "decisao": "aprovada", "tempo_lote_ms": 10_000},
        headers=login(client, reais["auditor"]),
    )
    assert r.status_code == 200, r.text
    tempos = db_session.scalars(
        select(RevisaoHumana.tempo_decisao_ms).where(RevisaoHumana.leitura_id.in_(ids))
    ).all()
    assert tempos == [2500] * 4


def test_lote_sem_tempo_grava_nulo(client, db_session, reais, lote_fila, monkeypatch):
    monkeypatch.setattr(auditoria, "sorteada", lambda *_: False)
    lei = na_fila(db_session, lote_fila, "confirmar_leitura")
    db_session.commit()
    r = client.post(
        "/fila-humana/decisao-lote",
        json={"ids": [lei.id], "decisao": "aprovada"},
        headers=login(client, reais["auditor"]),
    )
    assert r.status_code == 200, r.text
    rev = db_session.scalar(select(RevisaoHumana).where(RevisaoHumana.leitura_id == lei.id))
    assert rev.tempo_decisao_ms is None


# ------------------------------------------------------------- horas economizadas


def test_horas_com_referencia_inicial_do_rotulador(db_session, reais, lote_fila):
    uid = reais["auditor"].id
    # 10 fotos de "sugere reprovar" em lote a 1 s cada: referencia ilegivel 6,1 s
    for _ in range(10):
        revisao(
            db_session,
            lote_fila,
            uid,
            "sugere_reprovar",
            em_lote=True,
            tempo_ms=1000,
            decisao="reprovada",
            motivo="glare",
        )
    # 4 sem display a 0,5 s: referencia 1,7 s
    for _ in range(4):
        revisao(
            db_session,
            lote_fila,
            uid,
            "sugere_reprovar",
            em_lote=True,
            tempo_ms=500,
            decisao="reprovada",
            motivo="outro",
            cena="sem_display",
        )
    # 5 de confirmar leitura a 2 s: referencia legivel 7,9 s
    for _ in range(5):
        revisao(db_session, lote_fila, uid, "confirmar_leitura", em_lote=True, tempo_ms=2000)
    h = calcular(db_session)["horas_economizadas"]
    esperado = (10 * (6.1 - 1.0) + 4 * (1.7 - 0.5) + 5 * (7.9 - 2.0)) / 3600
    assert h["horas"] == pytest.approx(esperado)
    assert h["referencia_inicial"] is True
    assert h["fotos_contadas"] == 19
    filas = {f["fila"]: f for f in h["por_fila"]}
    assert filas["sugere_reprovar"]["referencia"] == "inicial"
    assert filas["sugere_reprovar"]["fotos_lote"] == 14
    assert filas["confirmar_leitura"]["segundos_lote_por_foto"] == pytest.approx(2.0)
    # um ponto por dia do periodo, as horas no dia de hoje (Recife)
    assert [d["dia"] for d in h["por_dia"]][-1] == date(2026, 11, 28)
    assert len(h["por_dia"]) == 7
    assert h["por_dia"][-1]["horas"] == pytest.approx(esperado)
    assert sum(d["horas"] for d in h["por_dia"][:-1]) == 0


def test_horas_com_media_unitaria_medida_a_partir_do_minimo(db_session, reais, lote_fila):
    uid = reais["auditor"].id
    minimo = operacao.MIN_AMOSTRAS_UNITARIAS
    for _ in range(minimo - 1):
        revisao(db_session, lote_fila, uid, "atencao", em_lote=False, tempo_ms=9000)
    for _ in range(3):
        revisao(
            db_session,
            lote_fila,
            uid,
            "atencao",
            em_lote=True,
            tempo_ms=3000,
            decisao="reprovada",
            motivo="glare",
        )
    h = calcular(db_session)["horas_economizadas"]
    # abaixo do minimo: referencia inicial (ilegivel 6,1 s)
    assert h["horas"] == pytest.approx(3 * (6.1 - 3.0) / 3600)
    assert h["por_fila"][0]["referencia"] == "inicial"
    assert h["por_fila"][0]["amostras_unitarias"] == minimo - 1

    revisao(db_session, lote_fila, uid, "atencao", em_lote=False, tempo_ms=9000)
    h = calcular(db_session)["horas_economizadas"]
    # no minimo: a media medida da propria fila (9 s)
    assert h["horas"] == pytest.approx(3 * (9.0 - 3.0) / 3600)
    assert h["por_fila"][0]["referencia"] == "medida"
    assert h["por_fila"][0]["segundos_unitario_medido"] == pytest.approx(9.0)
    assert h["referencia_inicial"] is False


def test_horas_nao_inventa_sem_medicao_nem_referencia(db_session, reais, lote_fila):
    uid = reais["auditor"].id
    # lote sem tempo (decisao antiga) e lote de sem foto (sem referencia inicial)
    revisao(
        db_session,
        lote_fila,
        uid,
        "sugere_reprovar",
        em_lote=True,
        tempo_ms=None,
        decisao="reprovada",
        motivo="glare",
    )
    revisao(
        db_session,
        lote_fila,
        uid,
        "sem_foto",
        em_lote=True,
        tempo_ms=800,
        decisao="reprovada",
        motivo="outro",
    )
    h = calcular(db_session)["horas_economizadas"]
    assert h["horas"] is None
    assert (h["fotos_sem_medicao"], h["fotos_sem_referencia"], h["fotos_contadas"]) == (1, 1, 0)


def test_lote_mais_lento_que_a_unitaria_aparece_negativo(db_session, reais, lote_fila):
    revisao(
        db_session,
        lote_fila,
        reais["auditor"].id,
        "confirmar_leitura",
        em_lote=True,
        tempo_ms=10_000,
    )
    assert calcular(db_session)["horas_economizadas"]["horas"] == pytest.approx((7.9 - 10.0) / 3600)


def test_periodo_e_contas_de_teste(db_session, reais, contas, lote_fila):
    uid = reais["auditor"].id
    revisao(db_session, lote_fila, uid, "confirmar_leitura", em_lote=True, tempo_ms=1000)
    # ontem a noite em Recife (fora de "hoje", dentro de 7 dias)
    revisao(
        db_session,
        lote_fila,
        uid,
        "confirmar_leitura",
        em_lote=True,
        tempo_ms=1000,
        quando=datetime(2026, 11, 28, 2, 0, tzinfo=UTC),
    )
    # 10 dias atras: so em 30 dias
    revisao(
        db_session,
        lote_fila,
        uid,
        "confirmar_leitura",
        em_lote=False,
        tempo_ms=1000,
        quando=AGORA - timedelta(days=10),
    )
    # conta de teste nao conta
    revisao(
        db_session,
        lote_fila,
        contas["auditor"].id,
        "confirmar_leitura",
        em_lote=True,
        tempo_ms=1000,
    )
    assert calcular(db_session, "hoje")["decididas"] == {"total": 1, "em_lote": 1, "uma_a_uma": 0}
    assert calcular(db_session, "7d")["decididas"] == {"total": 2, "em_lote": 2, "uma_a_uma": 0}
    assert calcular(db_session, "30d")["decididas"] == {"total": 3, "em_lote": 2, "uma_a_uma": 1}
    dias = calcular(db_session, "7d")["horas_economizadas"]["por_dia"]
    assert dias[-2]["dia"] == date(2026, 11, 27) and dias[-2]["horas"] > 0


# ------------------------------------------------------------- demais blocos


def test_ritmo_motivos_e_acerto_da_fila(db_session, reais, lote_fila):
    a, b = reais["auditor"].id, reais["auditor2"].id
    # analista a: 3 unitarias de 4 s; analista b: 2 em lote de 1 s
    revisao(
        db_session,
        lote_fila,
        a,
        "sugere_reprovar",
        em_lote=False,
        tempo_ms=4000,
        decisao="reprovada",
        motivo="glare",
    )
    revisao(db_session, lote_fila, a, "sugere_reprovar", em_lote=False, tempo_ms=4000)
    revisao(db_session, lote_fila, a, "confirmar_leitura", em_lote=False, tempo_ms=4000)
    revisao(
        db_session,
        lote_fila,
        b,
        "sugere_reprovar",
        em_lote=True,
        tempo_ms=1000,
        decisao="reprovada",
        motivo="fora_de_foco",
    )
    revisao(
        db_session,
        lote_fila,
        b,
        "sugere_reprovar",
        em_lote=True,
        tempo_ms=1000,
        decisao="reprovada",
        motivo="glare",
    )
    # atencao nao sugere lado: fora do acerto
    revisao(db_session, lote_fila, a, "atencao", em_lote=False, tempo_ms=None)
    p = calcular(db_session)

    ritmo = {x["usuario_id"]: x for x in p["ritmo"]["por_analista"]}
    assert ritmo[a]["fotos_por_hora"] == pytest.approx(3600 / 4)
    assert ritmo[a]["decididas"] == 4 and ritmo[a]["fotos_medidas"] == 3
    assert ritmo[b]["fotos_por_hora"] == pytest.approx(3600 / 1)
    assert p["ritmo"]["fotos_por_hora"] == pytest.approx(5 / (14 / 3600))

    assert p["reprovacoes_por_motivo"] == [
        {"motivo": "reflexo", "total": 2},
        {"motivo": "foco", "total": 1},
    ]
    acerto = p["acerto_da_fila"]
    # unitarias: sugere_reprovar 1 de 2 reprovada; confirmar_leitura 1 de 1 aprovada
    assert (acerto["concordou"], acerto["total"]) == (2, 3)
    assert acerto["taxa"] == pytest.approx(2 / 3)


def test_pendencias_e_prazo_d1(db_session, reais):
    hoje = fx.lote(db_session, "1128_0400", date(2026, 11, 28))
    na_fila(db_session, hoje, "atencao")
    na_fila(db_session, hoje, "sem_foto")
    p = calcular(db_session)
    pend = {x["fila"]: x["total"] for x in p["pendencias"]}
    assert pend["atencao"] >= 1 and pend["sem_foto"] >= 1
    assert set(pend) >= {"sugere_reprovar", "atencao", "confirmar_leitura", "sem_foto"}

    # so o lote de hoje pendente: prazo no fim de amanha, ok
    pendentes = db_session.scalars(
        select(Leitura).where(Leitura.status_atual == S.FILA_HUMANA.value)
    ).all()
    for lei in pendentes:
        if lei.lote_id != hoje.id:
            lei.status_atual = S.APROVADA_HUMANO.value
    db_session.flush()
    prazo = operacao.prazo(db_session, AGORA)
    assert prazo["status"] == "ok" and prazo["lote"] == hoje.nome
    assert prazo["prazo_em"] == datetime(2026, 11, 30, 3, 0, tzinfo=UTC)  # 00:00 Recife
    # faltando menos de 6 h: atencao; depois do prazo: atrasado
    assert operacao.prazo(db_session, datetime(2026, 11, 29, 22, 0, tzinfo=UTC))["status"] == (
        "atencao"
    )
    atrasado = operacao.prazo(db_session, datetime(2026, 11, 30, 3, 0, tzinfo=UTC))
    assert atrasado["status"] == "atrasado" and atrasado["lotes_atrasados"] == 1

    # um lote mais antigo pendente vira o de referencia
    velho = fx.lote(db_session, "1120_0400", date(2026, 11, 20))
    na_fila(db_session, velho, "atencao")
    prazo = operacao.prazo(db_session, AGORA)
    assert prazo["lote"] == velho.nome and prazo["status"] == "atrasado"
    assert prazo["lotes_pendentes"] == 2 and prazo["lotes_atrasados"] == 1

    for lei in db_session.scalars(
        select(Leitura).where(Leitura.status_atual == S.FILA_HUMANA.value)
    ).all():
        lei.status_atual = S.APROVADA_HUMANO.value
    db_session.flush()
    assert operacao.prazo(db_session, AGORA)["status"] == "sem_pendencia"


def test_endpoint_permissao_e_formato(client, db_session, reais, contas, lote_fila):
    revisao(
        db_session,
        lote_fila,
        reais["auditor"].id,
        "confirmar_leitura",
        em_lote=True,
        tempo_ms=1000,
        quando=datetime.now(UTC),
    )
    db_session.commit()
    r = client.get("/painel/operacao", headers=login(client, reais["auditor"]))
    assert r.status_code == 403
    for papel in ("supervisor", "admin"):
        r = client.get(
            "/painel/operacao", params={"periodo": "hoje"}, headers=login(client, reais[papel])
        )
        assert r.status_code == 200, r.text
        corpo = r.json()
        assert corpo["periodo"] == "hoje"
        assert corpo["decididas"]["em_lote"] >= 1
        assert len(corpo["horas_economizadas"]["por_dia"]) == 1
        assert corpo["prazo"]["status"] in {"ok", "atencao", "atrasado", "sem_pendencia"}
    r = client.get(
        "/painel/operacao", params={"periodo": "90d"}, headers=login(client, reais["admin"])
    )
    assert r.status_code == 422
