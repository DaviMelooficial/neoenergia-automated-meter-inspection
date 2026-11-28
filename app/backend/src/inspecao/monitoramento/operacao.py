"""Painel de operacao: o ganho em horas de decidir em lote e o acompanhamento da fila.

Tudo sai de decisoes de contas reais (`contas_teste`): conta de teste continua decidindo,
mas nao vira medida. Dias e periodos em America/Recife.

Horas economizadas (o numero principal), por fila sugerida F e no periodo:

    horas = soma, sobre as fotos de F decididas EM LOTE com tempo medido, de
            (tempo unitario de referencia de F - tempo por foto gravado no lote)

- tempo por foto no lote: `revisoes_humanas.tempo_decisao_ms` da revisao em lote (o front
  mede da abertura da grade, ou do inicio da selecao, ate a confirmacao, e a API divide
  pelo numero de itens do lote);
- tempo unitario de referencia: a MEDIA dos tempos das decisoes UNITARIAS de F com tempo
  medido (todo o historico ate o fim do periodo), quando ha ao menos
  `MIN_AMOSTRAS_UNITARIAS`; abaixo disso, a referencia inicial medida no rotulador do
  projeto (`REFERENCIA_INICIAL_S`): foto prevista sem display 1,7 s; `confirmar_leitura`
  (foto provavelmente legivel) 7,9 s; `sugere_reprovar` e `atencao` (provavelmente
  ilegivel) 6,1 s. A fila `sem_foto` e a leitura sem fila nao tem referencia inicial: so
  entram com medicao propria;
- foto em lote sem tempo medido (decisao antiga, tempo acima do teto) ou sem referencia nao
  entra na conta e e contada a parte (`fotos_sem_medicao`, `fotos_sem_referencia`).

A diferenca nao e cortada em zero: se o lote for mais lento que a unitaria, a conta mostra.
"""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any, Literal

from sqlalchemy import and_, case, func, select
from sqlalchemy.orm import Session

from inspecao.auditoria import RECIFE
from inspecao.contas_teste import usuario_real
from inspecao.enums import (
    MOTIVO_REPROVACAO_PARA_ANALISTA,
    DecisaoHumana,
    FilaSugerida,
    MotivoReprovacao,
    StatusLeitura,
)
from inspecao.models import Leitura, Lote, RevisaoHumana, Usuario
from inspecao.monitoramento.sugestao import LADO_SUGERIDO

Periodo = Literal["hoje", "7d", "30d"]
DIAS_PERIODO: dict[str, int] = {"hoje": 1, "7d": 7, "30d": 30}

MIN_AMOSTRAS_UNITARIAS = 30

# Segundos por foto medidos no rotulador do projeto (lab-02), por tipo de foto.
REFERENCIA_INICIAL_S: dict[str, float] = {
    "sem_display": 1.7,
    "ilegivel": 6.1,
    "legivel": 7.9,
}

# Prazo: a foto e conferida ate o fim do dia seguinte ao da extracao (D+1). "atencao" quando
# faltam ate ATENCAO_ANTES_DO_PRAZO para vencer.
ATENCAO_ANTES_DO_PRAZO = timedelta(hours=6)


@dataclass(frozen=True)
class Janela:
    periodo: str
    de: datetime
    ate: datetime
    dias: list[date]


def janela(periodo: Periodo, agora: datetime) -> Janela:
    """Do inicio do dia (Recife) de `DIAS_PERIODO - 1` dias atras ate `agora`."""
    hoje = agora.astimezone(RECIFE).date()
    primeiro = hoje - timedelta(days=DIAS_PERIODO[periodo] - 1)
    de = datetime.combine(primeiro, time.min, tzinfo=RECIFE)
    dias = [primeiro + timedelta(days=i) for i in range(DIAS_PERIODO[periodo])]
    return Janela(periodo=periodo, de=de, ate=agora, dias=dias)


def _dia_recife(coluna):
    return func.date(func.timezone("America/Recife", coluna))


# Tipo de foto para a referencia inicial: sem display pela cena prevista (so a v3 a grava);
# senao pela fila sugerida.
_TIPO_FOTO = case(
    (Leitura.cena_prevista == "sem_display", "sem_display"),
    (RevisaoHumana.fila_sugerida == FilaSugerida.CONFIRMAR_LEITURA.value, "legivel"),
    (
        RevisaoHumana.fila_sugerida.in_(
            [FilaSugerida.SUGERE_REPROVAR.value, FilaSugerida.ATENCAO.value]
        ),
        "ilegivel",
    ),
    else_=None,
)


def _no_periodo(j: Janela):
    return and_(
        RevisaoHumana.criado_em >= j.de,
        RevisaoHumana.criado_em <= j.ate,
        usuario_real(RevisaoHumana.usuario_id),
    )


def _referencias_unitarias(db: Session, ate: datetime) -> dict[str | None, tuple[int, float]]:
    """Por fila: (amostras, media em segundos) das unitarias com tempo medido."""
    linhas = db.execute(
        select(
            RevisaoHumana.fila_sugerida,
            func.count(),
            func.avg(RevisaoHumana.tempo_decisao_ms),
        )
        .where(
            RevisaoHumana.em_lote.is_(False),
            RevisaoHumana.tempo_decisao_ms.is_not(None),
            RevisaoHumana.criado_em <= ate,
            usuario_real(RevisaoHumana.usuario_id),
        )
        .group_by(RevisaoHumana.fila_sugerida)
    ).all()
    return {f: (int(n), float(media) / 1000) for f, n, media in linhas}


def horas_economizadas(db: Session, j: Janela) -> dict[str, Any]:
    unitarias = _referencias_unitarias(db, j.ate)
    dia = _dia_recife(RevisaoHumana.criado_em)
    linhas = db.execute(
        select(
            dia,
            RevisaoHumana.fila_sugerida,
            _TIPO_FOTO,
            func.count(RevisaoHumana.tempo_decisao_ms),
            func.coalesce(func.sum(RevisaoHumana.tempo_decisao_ms), 0),
            func.count(),
        )
        .join(Leitura, Leitura.id == RevisaoHumana.leitura_id)
        .where(RevisaoHumana.em_lote.is_(True), _no_periodo(j))
        .group_by(dia, RevisaoHumana.fila_sugerida, _TIPO_FOTO)
    ).all()

    por_dia: dict[date, float] = defaultdict(float)
    filas: dict[str | None, dict[str, Any]] = {}
    sem_medicao = sem_referencia = 0
    for d, fila, tipo, n_medidas, soma_ms, n in linhas:
        amostras, media_unit = unitarias.get(fila, (0, None))
        medida = amostras >= MIN_AMOSTRAS_UNITARIAS
        f = filas.setdefault(
            fila,
            {
                "fila": fila,
                "fotos_lote": 0,
                "fotos_lote_medidas": 0,
                "segundos_lote": 0.0,
                "amostras_unitarias": amostras,
                "segundos_unitario_medido": media_unit,
                "referencia": "medida" if medida else "inicial",
                "segundos_economizados": 0.0,
                "fotos_sem_referencia": 0,
            },
        )
        f["fotos_lote"] += n
        sem_medicao += n - n_medidas
        if n_medidas == 0:
            continue
        ref_s = media_unit if medida else REFERENCIA_INICIAL_S.get(tipo) if tipo else None
        if ref_s is None:
            sem_referencia += n_medidas
            f["fotos_sem_referencia"] += n_medidas
            continue
        economia = n_medidas * ref_s - soma_ms / 1000
        f["fotos_lote_medidas"] += n_medidas
        f["segundos_lote"] += soma_ms / 1000
        f["segundos_economizados"] += economia
        por_dia[d] += economia

    lista = []
    for fila in [x.value for x in FilaSugerida] + [None]:
        f = filas.get(fila)
        if f is None:
            continue
        medidas = f.pop("fotos_lote_medidas")
        segundos_lote = f.pop("segundos_lote")
        f["segundos_lote_por_foto"] = segundos_lote / medidas if medidas else None
        f["fotos_lote_medidas"] = medidas
        f["horas"] = f.pop("segundos_economizados") / 3600
        lista.append(f)
    contadas = sum(f["fotos_lote_medidas"] for f in lista)
    return {
        "horas": sum(f["horas"] for f in lista) if contadas else None,
        "fotos_contadas": contadas,
        "fotos_sem_medicao": sem_medicao,
        "fotos_sem_referencia": sem_referencia,
        "referencia_inicial": any(
            f["referencia"] == "inicial" and f["fotos_lote_medidas"] > 0 for f in lista
        ),
        "min_amostras_unitarias": MIN_AMOSTRAS_UNITARIAS,
        "por_fila": lista,
        "por_dia": [{"dia": d, "horas": por_dia.get(d, 0.0) / 3600} for d in j.dias],
    }


def decididas(db: Session, j: Janela) -> dict[str, int]:
    total, em_lote = db.execute(
        select(func.count(), func.count().filter(RevisaoHumana.em_lote.is_(True))).where(
            _no_periodo(j)
        )
    ).one()
    return {"total": int(total), "em_lote": int(em_lote), "uma_a_uma": int(total - em_lote)}


def pendencias(db: Session) -> list[dict[str, Any]]:
    contagem = dict(
        db.execute(
            select(Leitura.fila_sugerida, func.count())
            .where(Leitura.status_atual == StatusLeitura.FILA_HUMANA.value)
            .group_by(Leitura.fila_sugerida)
        ).all()
    )
    saida = [{"fila": f.value, "total": int(contagem.get(f.value, 0))} for f in FilaSugerida]
    if contagem.get(None):
        saida.append({"fila": None, "total": int(contagem[None])})
    return saida


def _inicio_do_lote(lote: Lote) -> datetime:
    """Hora da extracao (Recife): data do lote mais `hora_extracao` (HHMM); sem data, a
    ingestao."""
    if lote.data_extracao is None:
        return lote.ingerido_em
    hora = time.min
    texto = (lote.hora_extracao or "").replace(":", "")
    if len(texto) >= 4 and texto[:4].isdigit():
        hh, mm = int(texto[:2]), int(texto[2:4])
        if hh < 24 and mm < 60:
            hora = time(hh, mm)
    return datetime.combine(lote.data_extracao, hora, tzinfo=RECIFE)


def prazo(db: Session, agora: datetime) -> dict[str, Any]:
    """O lote mais antigo com leitura pendente frente ao D+1: prazo = fim do dia seguinte
    ao da extracao (Recife)."""
    pendentes = (
        select(Leitura.lote_id, func.count().label("n"))
        .where(Leitura.status_atual == StatusLeitura.FILA_HUMANA.value)
        .group_by(Leitura.lote_id)
        .subquery()
    )
    lotes = db.execute(
        select(Lote, pendentes.c.n).join(pendentes, pendentes.c.lote_id == Lote.id)
    ).all()
    if not lotes:
        return {
            "status": "sem_pendencia",
            "lote": None,
            "extraido_em": None,
            "prazo_em": None,
            "idade_horas": None,
            "pendentes_no_lote": 0,
            "lotes_pendentes": 0,
            "lotes_atrasados": 0,
        }

    def vencimento(lote: Lote) -> datetime:
        dia = _inicio_do_lote(lote).astimezone(RECIFE).date()
        return datetime.combine(dia + timedelta(days=2), time.min, tzinfo=RECIFE)

    lote, n = min(lotes, key=lambda x: (_inicio_do_lote(x[0]), x[0].id))
    vence = vencimento(lote)
    if agora >= vence:
        estado = "atrasado"
    elif vence - agora <= ATENCAO_ANTES_DO_PRAZO:
        estado = "atencao"
    else:
        estado = "ok"
    return {
        "status": estado,
        "lote": lote.nome,
        "extraido_em": _inicio_do_lote(lote),
        "prazo_em": vence,
        "idade_horas": (agora - _inicio_do_lote(lote)).total_seconds() / 3600,
        "pendentes_no_lote": int(n),
        "lotes_pendentes": len(lotes),
        "lotes_atrasados": sum(1 for x, _ in lotes if agora >= vencimento(x)),
    }


def ritmo(db: Session, j: Janela) -> dict[str, Any]:
    """Fotos por hora de decisao medida na tela, no total e por analista."""
    # Sem join com usuarios: `usuario_real` e um EXISTS em usuarios, que o join correlacionaria.
    linhas = db.execute(
        select(
            RevisaoHumana.usuario_id,
            func.count(),
            func.count(RevisaoHumana.tempo_decisao_ms),
            func.coalesce(func.sum(RevisaoHumana.tempo_decisao_ms), 0),
        )
        .where(_no_periodo(j))
        .group_by(RevisaoHumana.usuario_id)
    ).all()
    nomes = dict(
        db.execute(
            select(Usuario.id, Usuario.nome).where(Usuario.id.in_([x[0] for x in linhas]))
        ).all()
    )

    def por_hora(n: int, ms: int) -> float | None:
        return n / (ms / 3_600_000) if n and ms > 0 else None

    analistas = [
        {
            "usuario_id": uid,
            "nome": nomes.get(uid, f"#{uid}"),
            "decididas": int(total),
            "fotos_medidas": int(medidas),
            "horas_medidas": int(ms) / 3_600_000,
            "fotos_por_hora": por_hora(int(medidas), int(ms)),
        }
        for uid, total, medidas, ms in linhas
    ]
    analistas.sort(key=lambda a: (-a["decididas"], a["nome"]))
    medidas = sum(a["fotos_medidas"] for a in analistas)
    ms_total = sum(int(x[3]) for x in linhas)
    return {"fotos_por_hora": por_hora(medidas, ms_total), "por_analista": analistas}


def reprovacoes_por_motivo(db: Session, j: Janela) -> list[dict[str, Any]]:
    linhas = db.execute(
        select(RevisaoHumana.motivo, func.count())
        .where(_no_periodo(j), RevisaoHumana.decisao == DecisaoHumana.REPROVADA.value)
        .group_by(RevisaoHumana.motivo)
    ).all()
    saida = [
        {"motivo": MOTIVO_REPROVACAO_PARA_ANALISTA[MotivoReprovacao(m)], "total": int(n)}
        for m, n in linhas
        if m is not None
    ]
    saida.sort(key=lambda x: (-x["total"], x["motivo"].value))
    return saida


def acerto_da_fila(db: Session, j: Janela) -> dict[str, Any]:
    """Nas decisoes UMA A UMA das filas que sugerem um lado (`sugere_reprovar` -> reprovar,
    `confirmar_leitura` -> aprovar), a fracao em que o analista decidiu o lado sugerido.
    Lote fica de fora: aprovar em lote o que a fila sugere concorda por construcao."""
    linhas = db.execute(
        select(RevisaoHumana.fila_sugerida, RevisaoHumana.decisao, func.count())
        .where(
            _no_periodo(j),
            RevisaoHumana.em_lote.is_(False),
            RevisaoHumana.fila_sugerida.in_([f.value for f in LADO_SUGERIDO]),
        )
        .group_by(RevisaoHumana.fila_sugerida, RevisaoHumana.decisao)
    ).all()
    por_fila: dict[str, dict[str, int]] = {
        f.value: {"concordou": 0, "total": 0} for f in LADO_SUGERIDO
    }
    for fila, decisao, n in linhas:
        por_fila[fila]["total"] += n
        if LADO_SUGERIDO[FilaSugerida(fila)].value == decisao:
            por_fila[fila]["concordou"] += n
    total = sum(x["total"] for x in por_fila.values())
    concordou = sum(x["concordou"] for x in por_fila.values())
    return {
        "concordou": concordou,
        "total": total,
        "taxa": concordou / total if total else None,
        "por_fila": [
            {"fila": f, **v, "taxa": v["concordou"] / v["total"] if v["total"] else None}
            for f, v in por_fila.items()
        ],
    }


def painel(db: Session, periodo: Periodo, agora: datetime) -> dict[str, Any]:
    j = janela(periodo, agora)
    return {
        "periodo": periodo,
        "de": j.de,
        "ate": j.ate,
        "horas_economizadas": horas_economizadas(db, j),
        "decididas": decididas(db, j),
        "pendencias": pendencias(db),
        "prazo": prazo(db, agora),
        "ritmo": ritmo(db, j),
        "reprovacoes_por_motivo": reprovacoes_por_motivo(db, j),
        "acerto_da_fila": acerto_da_fila(db, j),
    }
