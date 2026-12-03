"""Painel de operacao: o ganho em horas do sistema frente ao processo antigo e o
acompanhamento da fila.

Tudo sai de decisoes de contas reais (`contas_teste`): conta de teste continua decidindo,
mas nao vira medida. Dias e periodos em America/Recife.

Decisao reaberta ou desfeita (leva B): a revisao antiga continua contando como TRABALHO
(decididas, ritmo, horas economizadas), mas sai das medidas de DECISAO (reprovacoes por motivo,
acerto da fila), em que vale a decisao vigente, a nova (`estados.revisao_substituida`).

Horas economizadas (sistema novo x processo antigo), no periodo:

    horas = soma, por tipo de foto T (sem display, ilegivel com display, legivel), de
            [fotos de T resolvidas no sistema COM tempo medido x referencia do processo
             antigo para T no dia da decisao] - tempo medido gasto nessas mesmas fotos

- vale para decisoes uma a uma e em lote (`revisoes_humanas.tempo_decisao_ms`, so tempo de
  tela ativa: pausa com a aba oculta e apos 60 s sem interacao). Uma a uma: da foto carregada
  ate o clique. Lote: da grade carregada e visivel ate a confirmacao, incluindo o tempo
  olhando as miniaturas, dividido pelos itens aceitos;
- o tipo e o snapshot gravado na revisao na hora da decisao (`revisoes_humanas.tipo_foto`,
  regra em `inspecao.tipo_foto`): recalculo da sugestao nao muda o passado;
- foto sem tempo medido fica fora da conta (cobertura: X de Y fotos com tempo medido);
  `sem_foto` e foto sem tipo tambem ficam fora, contadas a parte;
- a referencia vem de `REFERENCIAS_PROCESSO_ANTIGO`, versionada por data de vigencia: cada
  dia usa a vigente naquele dia, e trocar a referencia (quando a Neoenergia medir o processo
  antigo no piloto) nao reescreve os dias anteriores;
- a diferenca nao e cortada em zero: negativo quer dizer sem ganho no periodo.
"""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any, Literal

from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session

from inspecao.auditoria import RECIFE
from inspecao.configuracao import PRAZO_PADRAO, RegraPrazo, regra_do_prazo
from inspecao.contas_teste import usuario_real
from inspecao.enums import (
    MOTIVO_REPROVACAO_PARA_ANALISTA,
    DecisaoHumana,
    FilaSugerida,
    MotivoReprovacao,
    StatusLeitura,
)
from inspecao.estados import revisao_substituida
from inspecao.models import Leitura, Lote, RevisaoHumana, Usuario
from inspecao.monitoramento.sugestao import LADO_SUGERIDO
from inspecao.tipo_foto import TipoFoto

Periodo = Literal["hoje", "7d", "30d", "personalizado"]
DIAS_PERIODO: dict[str, int] = {"hoje": 1, "7d": 7, "30d": 30}
# Periodo personalizado (de/ate): teto de dias, para o painel nao virar consulta historica.
MAX_DIAS_PERSONALIZADO = 366


@dataclass(frozen=True)
class Referencia:
    """Segundos por foto do processo antigo, por tipo de foto, a partir de `vigente_desde`."""

    versao: str
    vigente_desde: date
    provisoria: bool
    origem: str
    segundos: dict[TipoFoto, float]


# O UNICO lugar da referencia do processo antigo. Para trocar: acrescente uma Referencia com a
# data a partir da qual ela vale (os dias anteriores seguem com a antiga).
REFERENCIAS_PROCESSO_ANTIGO: tuple[Referencia, ...] = (
    Referencia(
        versao="rotulador-v2.2",
        vigente_desde=date(2000, 1, 1),
        provisoria=True,
        # Mediana de `segundos_na_foto` no principal.csv do rotulador manual v2.2 (1.000 fotos,
        # um rotulador, esquema v2.2), por tipo: cena sem_display (267 fotos) 1,10 s; com
        # display e legivel=0 (311) 4,40 s; legivel=1 (422) 6,65 s. Conferido em 28/11/2026.
        # Provisoria: e o tempo de rotular (inclui digitar a leitura), nao o processo da
        # Neoenergia, que sera medido no piloto.
        origem="rotulador manual v2.2, mediana de 1.000 fotos (um rotulador)",
        segundos={
            TipoFoto.SEM_DISPLAY: 1.1,
            TipoFoto.ILEGIVEL: 4.4,
            TipoFoto.LEGIVEL: 6.65,
        },
    ),
)

# Concordancia com a fila sugerida: abaixo disso o painel mostra "poucos dados".
MIN_AMOSTRAS_CONCORDANCIA = 30

# Prazo: HIPOTESE a confirmar com a Neoenergia. Padrao: a foto e conferida ate o fim do dia
# seguinte ao da extracao do lote (D+1, contado da `data_extracao`, nao da ingestao). A regra
# (ancora, horas e a antecedencia da "atencao") vive em `inspecao.configuracao`, editavel pelo
# admin; o padrao e `PRAZO_PADRAO`.
ATENCAO_ANTES_DO_PRAZO = timedelta(hours=PRAZO_PADRAO.atencao_horas)


def referencia_do_dia(dia: date) -> Referencia:
    vigentes = [r for r in REFERENCIAS_PROCESSO_ANTIGO if r.vigente_desde <= dia]
    return max(vigentes, key=lambda r: r.vigente_desde)


@dataclass(frozen=True)
class Janela:
    periodo: str
    de: datetime
    ate: datetime
    dias: list[date]


def janela(
    periodo: Periodo, agora: datetime, de: date | None = None, ate: date | None = None
) -> Janela:
    """Do inicio do dia (Recife) de `DIAS_PERIODO - 1` dias atras ate `agora`. Periodo
    `personalizado`: de `de` 00:00 ate o fim de `ate` (dias de Recife), cortado em `agora`."""
    hoje = agora.astimezone(RECIFE).date()
    if periodo == "personalizado":
        if de is None or ate is None:
            raise ValueError("periodo personalizado exige de e ate")
        if de > ate:
            raise ValueError("o inicio vem depois do fim")
        if (ate - de).days + 1 > MAX_DIAS_PERSONALIZADO:
            raise ValueError(f"periodo maior que {MAX_DIAS_PERSONALIZADO} dias")
        fim = min(datetime.combine(ate + timedelta(days=1), time.min, tzinfo=RECIFE), agora)
        dias = [de + timedelta(days=i) for i in range((ate - de).days + 1)]
        return Janela(
            periodo=periodo, de=datetime.combine(de, time.min, tzinfo=RECIFE), ate=fim, dias=dias
        )
    primeiro = hoje - timedelta(days=DIAS_PERIODO[periodo] - 1)
    de = datetime.combine(primeiro, time.min, tzinfo=RECIFE)
    dias = [primeiro + timedelta(days=i) for i in range(DIAS_PERIODO[periodo])]
    return Janela(periodo=periodo, de=de, ate=agora, dias=dias)


def _dia_recife(coluna):
    return func.date(func.timezone("America/Recife", coluna))


def _no_periodo(j: Janela):
    # fim exclusivo: no personalizado `ate` e a meia-noite seguinte ao ultimo dia (ou agora);
    # nos fixos e agora (o instante seguinte, para nao perder a decisao deste microssegundo)
    fim = j.ate if j.periodo == "personalizado" else j.ate + timedelta(microseconds=1)
    return and_(
        RevisaoHumana.criado_em >= j.de,
        RevisaoHumana.criado_em < fim,
        usuario_real(RevisaoHumana.usuario_id),
    )


def horas_economizadas(db: Session, j: Janela) -> dict[str, Any]:
    dia = _dia_recife(RevisaoHumana.criado_em)
    linhas = db.execute(
        select(
            dia,
            RevisaoHumana.tipo_foto,
            func.count(),
            func.count(RevisaoHumana.tempo_decisao_ms),
            func.coalesce(func.sum(RevisaoHumana.tempo_decisao_ms), 0),
        )
        .where(_no_periodo(j))
        .group_by(dia, RevisaoHumana.tipo_foto)
    ).all()

    por_dia: dict[date, float] = defaultdict(float)
    tipos: dict[str, dict[str, Any]] = {
        t.value: {
            "tipo": t.value,
            "fotos": 0,
            "fotos_medidas": 0,
            "segundos_sistema": 0.0,
            "segundos_referencia": 0.0,
        }
        for t in TipoFoto
    }
    fotos_total = fotos_sem_tipo = 0
    for d, tipo, n, n_medidas, soma_ms in linhas:
        fotos_total += n
        if tipo is None:
            fotos_sem_tipo += n
            continue
        ref = referencia_do_dia(d).segundos[TipoFoto(tipo)]
        t = tipos[tipo]
        t["fotos"] += n
        t["fotos_medidas"] += n_medidas
        t["segundos_sistema"] += soma_ms / 1000
        t["segundos_referencia"] += n_medidas * ref
        por_dia[d] += n_medidas * ref - soma_ms / 1000

    por_tipo = []
    for t in tipos.values():
        medidas = t["fotos_medidas"]
        por_tipo.append(
            {
                "tipo": t["tipo"],
                "fotos": t["fotos"],
                "fotos_medidas": medidas,
                "segundos_sistema_por_foto": t["segundos_sistema"] / medidas if medidas else None,
                "segundos_referencia_por_foto": (
                    t["segundos_referencia"] / medidas if medidas else None
                ),
                "horas": (t["segundos_referencia"] - t["segundos_sistema"]) / 3600,
            }
        )
    medidas = sum(t["fotos_medidas"] for t in por_tipo)
    vigente = referencia_do_dia(j.dias[-1])
    usadas = sorted({referencia_do_dia(d).versao for d, *_ in linhas} or {vigente.versao})
    return {
        "horas": sum(t["horas"] for t in por_tipo) if medidas else None,
        "fotos_total": fotos_total,
        "fotos_com_tipo": fotos_total - fotos_sem_tipo,
        "fotos_medidas": medidas,
        "fotos_sem_tipo": fotos_sem_tipo,
        "referencia": {
            "versao": vigente.versao,
            "provisoria": vigente.provisoria,
            "origem": vigente.origem,
            "segundos": {k.value: v for k, v in vigente.segundos.items()},
        },
        "versoes_no_periodo": usadas,
        "por_tipo": por_tipo,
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
    """Hora da extracao (Recife): data do lote mais `hora_extracao` (HHMM, quando houver)."""
    hora = time.min
    texto = (lote.hora_extracao or "").replace(":", "")
    if len(texto) >= 4 and texto[:4].isdigit():
        hh, mm = int(texto[:2]), int(texto[2:4])
        if hh < 24 and mm < 60:
            hora = time(hh, mm)
    return datetime.combine(lote.data_extracao, hora, tzinfo=RECIFE)


def _ancora(lote: Lote, regra: RegraPrazo) -> datetime | None:
    """De onde o prazo conta (`RegraPrazo.ancora`); None se o lote nao tem o dado."""
    if regra.ancora == "importacao":
        return lote.importado_em or lote.ingerido_em
    if lote.data_extracao is None:
        return None
    if regra.ancora == "hora_da_extracao":
        return _inicio_do_lote(lote)
    return datetime.combine(lote.data_extracao, time.min, tzinfo=RECIFE)


def _vencimento(lote: Lote, regra: RegraPrazo = PRAZO_PADRAO) -> datetime | None:
    """Ancora + horas. Com o padrao (dia da extracao + 48 h): fim do dia seguinte ao da
    extracao (D+1), 00:00 de D+2 em Recife."""
    inicio = _ancora(lote, regra)
    return None if inicio is None else inicio + timedelta(hours=regra.horas)


def _estado_do_prazo(vence: datetime, agora: datetime, regra: RegraPrazo = PRAZO_PADRAO) -> str:
    if agora >= vence:
        return "atrasado"
    if vence - agora <= timedelta(hours=regra.atencao_horas):
        return "atencao"
    return "ok"


def prazo_do_lote(
    lote: Lote, pendentes: int, agora: datetime, regra: RegraPrazo = PRAZO_PADRAO
) -> dict[str, Any]:
    """O prazo D+1 de um lote, pela mesma regra do painel: `sem_pendencia` se nada dele
    esta na fila humana, `sem_data` sem a ancora (data de extracao), senao ok / atencao /
    atrasado."""
    vence = _vencimento(lote, regra)
    if vence is None:
        return {"status": "sem_pendencia" if not pendentes else "sem_data", "prazo_em": None}
    if not pendentes:
        return {"status": "sem_pendencia", "prazo_em": vence}
    return {"status": _estado_do_prazo(vence, agora, regra), "prazo_em": vence}


def regra_out(regra: RegraPrazo) -> dict[str, Any]:
    return {
        "ancora": regra.ancora,
        "horas": regra.horas,
        "atencao_horas": regra.atencao_horas,
        "hipotese": regra.hipotese,
    }


def prazo(db: Session, agora: datetime) -> dict[str, Any]:
    """O lote mais antigo com leitura pendente frente ao prazo (`inspecao.configuracao`;
    padrao D+1, hipotese: fim do dia seguinte ao da extracao, a confirmar com a Neoenergia).
    Lote sem a ancora (data de extracao) nao tem prazo calculavel: e contado em
    `lotes_sem_data`; so ele pendente da o status `sem_data`."""
    regra = regra_do_prazo(db)
    pendentes = (
        select(Leitura.lote_id, func.count().label("n"))
        .where(Leitura.status_atual == StatusLeitura.FILA_HUMANA.value)
        .group_by(Leitura.lote_id)
        .subquery()
    )
    lotes = db.execute(
        select(Lote, pendentes.c.n).join(pendentes, pendentes.c.lote_id == Lote.id)
    ).all()
    datados = [(lt, n) for lt, n in lotes if _vencimento(lt, regra) is not None]
    base = {
        "lote": None,
        "extraido_em": None,
        "prazo_em": None,
        "idade_horas": None,
        "pendentes_no_lote": 0,
        "lotes_pendentes": len(lotes),
        "lotes_atrasados": sum(1 for lt, _ in datados if agora >= _vencimento(lt, regra)),
        "lotes_sem_data": len(lotes) - len(datados),
        "regra": regra_out(regra),
    }
    if not lotes:
        return base | {"status": "sem_pendencia"}
    if not datados:
        return base | {"status": "sem_data"}

    def inicio(lt: Lote) -> datetime:
        """De onde contam a idade e o "desde": a ancora da regra (na de importacao, a chegada
        do lote); nas de extracao, a hora da extracao quando o nome traz."""
        if regra.ancora == "importacao" or lt.data_extracao is None:
            return _ancora(lt, regra)
        return _inicio_do_lote(lt)

    lote, n = min(datados, key=lambda x: (_vencimento(x[0], regra), inicio(x[0]), x[0].id))
    vence = _vencimento(lote, regra)
    return base | {
        "status": _estado_do_prazo(vence, agora, regra),
        "lote": lote.nome,
        "extraido_em": inicio(lote),
        "prazo_em": vence,
        "idade_horas": (agora - inicio(lote)).total_seconds() / 3600,
        "pendentes_no_lote": int(n),
    }


def resumo_do_prazo(db: Session, agora: datetime) -> dict[str, Any]:
    """Quantos lotes com leitura pendente estao atrasados e em atencao (regra vigente)."""
    regra = regra_do_prazo(db)
    pendentes = (
        select(Leitura.lote_id)
        .where(Leitura.status_atual == StatusLeitura.FILA_HUMANA.value)
        .distinct()
        .subquery()
    )
    estados = [
        _estado_do_prazo(vence, agora, regra)
        for lote in db.scalars(select(Lote).where(Lote.id.in_(select(pendentes))))
        if (vence := _vencimento(lote, regra)) is not None
    ]
    return {
        "lotes_atrasados": estados.count("atrasado"),
        "lotes_atencao": estados.count("atencao"),
        "regra": regra_out(regra),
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
        .where(
            _no_periodo(j),
            RevisaoHumana.decisao == DecisaoHumana.REPROVADA.value,
            ~revisao_substituida(RevisaoHumana.id, RevisaoHumana.leitura_id),
        )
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
            ~revisao_substituida(RevisaoHumana.id, RevisaoHumana.leitura_id),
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
        "min_amostras": MIN_AMOSTRAS_CONCORDANCIA,
        "por_fila": [
            {"fila": f, **v, "taxa": v["concordou"] / v["total"] if v["total"] else None}
            for f, v in por_fila.items()
        ],
    }


def painel(
    db: Session,
    periodo: Periodo,
    agora: datetime,
    de: date | None = None,
    ate: date | None = None,
) -> dict[str, Any]:
    j = janela(periodo, agora, de, ate)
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
