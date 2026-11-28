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
from inspecao.schemas import (
    MAX_LOTE_TOTAL_MS,
    MAX_POR_FOTO_MS,
    MIN_LOTE_POR_FOTO_MS,
    MIN_UNITARIA_MS,
    tempo_lote_por_foto,
    tempo_unitario,
)
from inspecao.tipo_foto import TipoFoto, tipo_foto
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
        tipo_foto=tipo_foto(cena, fila),
        tempo_decisao_ms=tempo_ms,
        criado_em=quando,
    )
    db.add(rev)
    db.flush()
    return rev


def calcular(db, periodo="7d"):
    return operacao.painel(db, periodo, AGORA)


REF = operacao.REFERENCIAS_PROCESSO_ANTIGO[0].segundos
SEM_DISPLAY, ILEGIVEL, LEGIVEL = (REF[t] for t in TipoFoto)


# ------------------------------------------------------------- gravacao do tempo


def _decidir(client, h, lei, ms):
    return client.post(
        f"/fila-humana/{lei.id}/decisao",
        json={"decisao": "aprovada", "tempo_decisao_ms": ms},
        headers=h,
    )


def test_unitaria_grava_tempo_e_tipo_e_limites_viram_nulo(
    client, db_session, reais, lote_fila, monkeypatch
):
    monkeypatch.setattr(auditoria, "sorteada", lambda *_: False)
    casos = [
        (4200, 4200),
        (MIN_UNITARIA_MS, MIN_UNITARIA_MS),
        (MIN_UNITARIA_MS - 1, None),  # abaixo de 1 s: nao medido
        (MAX_POR_FOTO_MS, MAX_POR_FOTO_MS),
        (MAX_POR_FOTO_MS + 1, None),  # acima de 120 s: nao medido, nunca cortado
        (None, None),
    ]
    leituras = [na_fila(db_session, lote_fila, "sugere_reprovar", "digital") for _ in casos]
    db_session.commit()
    assert _decidir(client, {}, leituras[0], 4200).status_code == 401
    h = login(client, reais["auditor"])
    for lei, (enviado, gravado) in zip(leituras, casos, strict=True):
        r = _decidir(client, h, lei, enviado)
        assert r.status_code == 201, r.text
        assert r.json()["tempo_decisao_ms"] == gravado, enviado
    rev = db_session.scalar(select(RevisaoHumana).where(RevisaoHumana.leitura_id == leituras[0].id))
    assert rev.tipo_foto == "ilegivel"


def test_tipo_foto_e_snapshot_da_decisao():
    assert tipo_foto("sem_display", "sugere_reprovar") == TipoFoto.SEM_DISPLAY
    assert tipo_foto("digital", "atencao") == TipoFoto.ILEGIVEL
    assert tipo_foto("digital", "confirmar_leitura") == TipoFoto.LEGIVEL
    assert tipo_foto(None, "sem_foto") is None
    assert tipo_foto("digital", None) is None


def test_tempo_negativo_e_recusado(client, db_session, reais, lote_fila):
    a = na_fila(db_session, lote_fila, "atencao")
    db_session.commit()
    r = _decidir(client, login(client, reais["auditor"]), a, -1)
    assert r.status_code == 422


def _lote(client, h, ids, total_ms):
    r = client.post(
        "/fila-humana/decisao-lote",
        json={"ids": ids, "decisao": "aprovada", "tempo_lote_ms": total_ms},
        headers=h,
    )
    assert r.status_code == 200, r.text
    return r.json()


def _tempos(db, ids):
    db.expire_all()
    return db.scalars(
        select(RevisaoHumana.tempo_decisao_ms)
        .where(RevisaoHumana.leitura_id.in_(ids))
        .order_by(RevisaoHumana.leitura_id)
    ).all()


def test_lote_divide_pelos_aceitos(client, db_session, reais, lote_fila, monkeypatch):
    monkeypatch.setattr(auditoria, "sorteada", lambda *_: False)
    leituras = [na_fila(db_session, lote_fila, "confirmar_leitura") for _ in range(4)]
    # uma ja decidida por outro: recusada, nao entra na divisao
    leituras[3].status_atual = S.APROVADA_HUMANO.value
    ids = [x.id for x in leituras]
    db_session.commit()
    corpo = _lote(client, login(client, reais["auditor"]), ids, 9_000)
    assert corpo["aceitas"] == 3
    assert _tempos(db_session, ids[:3]) == [3000] * 3


@pytest.mark.parametrize(
    ("n", "total", "por_foto"),
    [
        (4, 4 * MIN_LOTE_POR_FOTO_MS, MIN_LOTE_POR_FOTO_MS),
        (4, 4 * MIN_LOTE_POR_FOTO_MS - 4, None),  # abaixo de 0,2 s por foto
        (2, 2 * MAX_POR_FOTO_MS, MAX_POR_FOTO_MS),
        (2, 2 * MAX_POR_FOTO_MS + 2, None),  # acima de 120 s por foto
        (20, MAX_LOTE_TOTAL_MS, MAX_LOTE_TOTAL_MS // 20),
        (20, MAX_LOTE_TOTAL_MS + 20, None),  # lote acima de 30 min
        (2, None, None),
    ],
)
def test_lote_limites_viram_nulo(
    client, db_session, reais, lote_fila, monkeypatch, n, total, por_foto
):
    monkeypatch.setattr(auditoria, "sorteada", lambda *_: False)
    ids = [na_fila(db_session, lote_fila, "confirmar_leitura").id for _ in range(n)]
    db_session.commit()
    _lote(client, login(client, reais["auditor"]), ids, total)
    assert _tempos(db_session, ids) == [por_foto] * n


def test_funcoes_de_limite():
    assert tempo_unitario(999) is None and tempo_unitario(1000) == 1000
    assert tempo_lote_por_foto(1000, 0) is None
    assert tempo_lote_por_foto(MAX_LOTE_TOTAL_MS + 1, 10_000) is None


# ------------------------------------------------------------- horas economizadas


def test_formula_por_tipo_unitaria_e_lote(db_session, reais, lote_fila):
    uid = reais["auditor"].id
    # 10 ilegiveis em lote a 1 s, 4 sem display em lote a 0,5 s, 5 legiveis uma a uma a 2 s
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
            cena="digital",
        )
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
    for _ in range(5):
        revisao(
            db_session,
            lote_fila,
            uid,
            "confirmar_leitura",
            em_lote=False,
            tempo_ms=2000,
            cena="digital",
        )
    h = calcular(db_session)["horas_economizadas"]
    esperado = (10 * (ILEGIVEL - 1.0) + 4 * (SEM_DISPLAY - 0.5) + 5 * (LEGIVEL - 2.0)) / 3600
    assert h["horas"] == pytest.approx(esperado)
    assert (h["fotos_total"], h["fotos_medidas"], h["fotos_sem_tipo"]) == (19, 19, 0)
    tipos = {t["tipo"]: t for t in h["por_tipo"]}
    assert tipos["sem_display"]["fotos_medidas"] == 4
    assert tipos["legivel"]["segundos_sistema_por_foto"] == pytest.approx(2.0)
    assert tipos["legivel"]["segundos_referencia_por_foto"] == pytest.approx(LEGIVEL)
    assert h["referencia"]["provisoria"] is True
    assert h["referencia"]["versao"] == "rotulador-v2.2"
    assert len(h["por_dia"]) == 7 and h["por_dia"][-1]["dia"] == date(2026, 11, 28)
    assert h["por_dia"][-1]["horas"] == pytest.approx(esperado)
    assert sum(d["horas"] for d in h["por_dia"][:-1]) == 0


def test_referencia_do_rotulador_conferida():
    assert (SEM_DISPLAY, ILEGIVEL, LEGIVEL) == (1.1, 4.4, 6.65)


def test_cobertura_exclui_sem_tempo_e_sem_tipo(db_session, reais, lote_fila):
    uid = reais["auditor"].id
    revisao(db_session, lote_fila, uid, "atencao", em_lote=False, tempo_ms=3000, cena="digital")
    revisao(db_session, lote_fila, uid, "atencao", em_lote=False, tempo_ms=None, cena="digital")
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
    assert h["horas"] == pytest.approx((ILEGIVEL - 3.0) / 3600)
    assert (h["fotos_total"], h["fotos_com_tipo"], h["fotos_medidas"], h["fotos_sem_tipo"]) == (
        3,
        2,
        1,
        1,
    )


def test_sem_medicao_nao_inventa_horas(db_session, reais, lote_fila):
    revisao(
        db_session,
        lote_fila,
        reais["auditor"].id,
        "atencao",
        em_lote=True,
        tempo_ms=None,
        cena="digital",
    )
    h = calcular(db_session)["horas_economizadas"]
    assert h["horas"] is None and h["fotos_medidas"] == 0


def test_mais_lento_que_a_referencia_aparece_negativo(db_session, reais, lote_fila):
    revisao(
        db_session,
        lote_fila,
        reais["auditor"].id,
        "confirmar_leitura",
        em_lote=True,
        tempo_ms=10_000,
        cena="digital",
    )
    assert calcular(db_session)["horas_economizadas"]["horas"] == pytest.approx(
        (LEGIVEL - 10.0) / 3600
    )


def test_troca_de_referencia_vale_so_a_partir_do_dia(db_session, reais, lote_fila, monkeypatch):
    uid = reais["auditor"].id
    ontem = datetime(2026, 11, 27, 15, 0, tzinfo=UTC)
    revisao(
        db_session,
        lote_fila,
        uid,
        "atencao",
        em_lote=False,
        tempo_ms=2000,
        cena="digital",
        quando=ontem,
    )
    revisao(db_session, lote_fila, uid, "atencao", em_lote=False, tempo_ms=2000, cena="digital")
    medida = operacao.Referencia(
        versao="neoenergia-piloto",
        vigente_desde=date(2026, 11, 28),
        provisoria=False,
        origem="teste",
        segundos={TipoFoto.SEM_DISPLAY: 1.0, TipoFoto.ILEGIVEL: 10.0, TipoFoto.LEGIVEL: 5.0},
    )
    monkeypatch.setattr(
        operacao, "REFERENCIAS_PROCESSO_ANTIGO", (*operacao.REFERENCIAS_PROCESSO_ANTIGO, medida)
    )
    h = calcular(db_session)["horas_economizadas"]
    # ontem com a provisoria, hoje com a nova: o passado nao e reescrito
    assert h["por_dia"][-2]["horas"] == pytest.approx((ILEGIVEL - 2.0) / 3600)
    assert h["por_dia"][-1]["horas"] == pytest.approx((10.0 - 2.0) / 3600)
    assert h["referencia"]["versao"] == "neoenergia-piloto"
    assert h["referencia"]["provisoria"] is False
    assert h["versoes_no_periodo"] == ["neoenergia-piloto", "rotulador-v2.2"]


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
    assert acerto["min_amostras"] == operacao.MIN_AMOSTRAS_CONCORDANCIA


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

    # lote sem data de extracao: sem prazo calculavel, nunca "no prazo"
    sem_data = fx.lote(db_session, "1128_0900", date(2026, 11, 28))
    sem_data.data_extracao = None
    na_fila(db_session, sem_data, "atencao")
    prazo = operacao.prazo(db_session, AGORA)
    assert prazo["status"] == "sem_data" and prazo["lotes_sem_data"] == 1
    # com um lote datado tambem pendente, ele da o status e o sem data fica contado
    na_fila(db_session, velho, "atencao")
    prazo = operacao.prazo(db_session, AGORA)
    assert prazo["status"] == "atrasado" and prazo["lote"] == velho.nome
    assert prazo["lotes_sem_data"] == 1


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
        assert corpo["prazo"]["status"] in {
            "ok",
            "atencao",
            "atrasado",
            "sem_pendencia",
            "sem_data",
        }
    r = client.get(
        "/painel/operacao", params={"periodo": "90d"}, headers=login(client, reais["admin"])
    )
    assert r.status_code == 422
