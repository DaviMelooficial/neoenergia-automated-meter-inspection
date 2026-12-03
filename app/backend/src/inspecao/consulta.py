"""Consulta de leituras, linha do tempo, reabertura de decisao e divergencias (leva B).

Visibilidade (decisao do Davi): o supervisor ve decisao, analista e historico de toda leitura,
EXCETO das que tem auditoria amostral pendente: nelas a decisao fica oculta, como para o
analista que nao decidiu (`routers.operacao.ocultar_decisao`), ate o segundo revisor decidir.
O admin ve tudo. Na listagem, a leitura oculta aparece com a situacao `decidida`, sem analista
nem data, e fica de fora dos filtros e da ordem que dependem da decisao (situacao aprovada ou
reprovada, `decidido_por`, periodo pela decisao): senao o filtro diria a decisao.

Reabrir (supervisor e acima, motivo obrigatorio): a leitura decidida por humano volta para a
fila humana e um analista decide de novo; nada e decidido aqui. A revisao original fica
intacta; o historico ganha a linha da reabertura (quem e por que,
`estados.reabrir_decisao_humana`) e a trilha de atividades tambem. O rotulo `producao` da
decisao antiga sai do active learning (`rotulos.substituido_em`); a decisao nova grava o dela.
Recusa se a leitura tem auditoria pendente ou esta reservada por alguem. A fila sugerida fica
como estava.

Desfazer (o proprio analista): a mesma reabertura, so sobre a propria decisao uma a uma e so
nos `JANELA_DESFAZER` segundos depois dela. A auditoria pendente que o sorteio acabou de criar
para essa decisao e invalidada (a decisao deixou de existir), como faz o recalculo da maquina;
se outro revisor ja a reservou, nao desfaz. Toda recusa ao analista e o mesmo texto, para o
desfazer nao dizer se a decisao foi sorteada.

Exportacao: a decisao exportada e o status final da leitura com a ULTIMA revisao
(`routers.exportacoes`). Leitura reaberta fica pendente e sai da exportacao de decididas ate
ser decidida de novo; a exportacao seguinte traz a decisao nova.
"""

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any, Literal

from sqlalchemy import (
    and_,
    case,
    exists,
    false,
    func,
    literal,
    literal_column,
    select,
    true,
    update,
)
from sqlalchemy.dialects.postgresql import aggregate_order_by
from sqlalchemy.orm import Session, aliased

from inspecao import trilha
from inspecao.auditoria import RECIFE
from inspecao.enums import (
    MOTIVO_REPROVACAO_PARA_ANALISTA,
    AcaoAdmin,
    DecisaoHumana,
    FilaSugerida,
    MotivoReprovacao,
    StatusLeitura,
)
from inspecao.estados import reabrir_decisao_humana
from inspecao.ingest.batch import STATUS_DECIDIDOS, STATUS_EM_PROCESSAMENTO
from inspecao.models import (
    AuditoriaAmostral,
    HistoricoStatus,
    Leitura,
    LeituraMedidor,
    Lote,
    RevisaoHumana,
    Rotulo,
    TratamentoDivergencia,
    Usuario,
)

Situacao = Literal["pendente", "aprovada", "reprovada", "em_processamento"]
Ordem = Literal["ingestao", "decisao", "lote", "situacao", "nota"]
PeriodoPor = Literal["ingestao", "decisao"]

APROVADAS = (StatusLeitura.APROVADA_HUMANO.value, StatusLeitura.AUTO_APROVADA.value)
REPROVADAS = (
    StatusLeitura.REPROVADA_HUMANO.value,
    StatusLeitura.AUTO_REJEITADA.value,
    StatusLeitura.REJEITADA_QUALIDADE.value,
)
HUMANAS = (StatusLeitura.APROVADA_HUMANO.value, StatusLeitura.REPROVADA_HUMANO.value)
# `sem_foto` (estado antigo, anterior a solucao v2) e leitura que espera a fila Sem foto.
PENDENTES = (StatusLeitura.FILA_HUMANA.value, StatusLeitura.SEM_FOTO.value)
SITUACAO_OCULTA = "decidida"
BARRA = literal_column("'/'")

# Desfazer da tela do analista: 10 s de botao na tela, mais folga para a rede e o relogio.
JANELA_DESFAZER = timedelta(seconds=15)

AUDITORIA_PENDENTE_NA_LEITURA = "a decisão está em conferência pela auditoria; aguarde o fim dela"
RESERVADA = "a leitura está aberta com um analista agora; tente de novo em alguns minutos"
NAO_DECIDIDA = "a leitura não tem decisão de analista para reabrir"
NAO_DESFEITA = "não foi possível desfazer: a decisão segue gravada"


class RecusaReabertura(Exception):
    """A reabertura nao pode acontecer. `mensagem` vai para a tela."""

    def __init__(self, mensagem: str) -> None:
        super().__init__(mensagem)
        self.mensagem = mensagem


def auditoria_pendente(coluna_leitura_id):
    """A leitura tem auditoria amostral pendente e valida (o segundo revisor nao decidiu)."""
    return exists().where(
        AuditoriaAmostral.leitura_id == coluna_leitura_id,
        AuditoriaAmostral.decisao.is_(None),
        AuditoriaAmostral.invalidada_em.is_(None),
    )


def tem_auditoria_pendente(db: Session, leitura_id: int) -> bool:
    return bool(
        db.scalar(
            select(
                exists().where(
                    AuditoriaAmostral.leitura_id == leitura_id,
                    AuditoriaAmostral.decisao.is_(None),
                    AuditoriaAmostral.invalidada_em.is_(None),
                )
            )
        )
    )


def _inicio(d: date) -> datetime:
    return datetime.combine(d, time.min, tzinfo=RECIFE)


@dataclass(frozen=True)
class FiltroConsulta:
    medidor: str | None = None
    lote: str | None = None
    nota: str | None = None
    situacao: Situacao | None = None
    fila_sugerida: FilaSugerida | None = None
    de: date | None = None
    ate: date | None = None
    periodo_por: PeriodoPor = "ingestao"
    decidido_por: int | None = None
    leitura_id: int | None = None


def _ultima_revisao():
    return (
        select(
            RevisaoHumana.id.label("revisao_id"),
            RevisaoHumana.usuario_id,
            RevisaoHumana.decisao,
            RevisaoHumana.motivo,
            RevisaoHumana.em_lote,
            RevisaoHumana.criado_em,
        )
        .where(RevisaoHumana.leitura_id == Leitura.id)
        .order_by(RevisaoHumana.id.desc())
        .limit(1)
        .lateral("ultima")
    )


def decidiu(coluna_leitura_id, usuario_id: int | None):
    """A pessoa tem revisao na leitura: ela sempre ve a propria decisao."""
    if usuario_id is None:
        return false()
    return exists().where(
        RevisaoHumana.leitura_id == coluna_leitura_id, RevisaoHumana.usuario_id == usuario_id
    )


def _transicao_final():
    """A linha do historico em que a leitura entrou no status atual: a data da decisao
    automatica antiga (a mesma regra da exportacao de decisoes)."""
    return (
        select(HistoricoStatus.criado_em)
        .where(
            HistoricoStatus.leitura_id == Leitura.id,
            HistoricoStatus.status == Leitura.status_atual,
        )
        .order_by(HistoricoStatus.id.desc())
        .limit(1)
        .lateral("transicao")
    )


def consulta_base(filtro: FiltroConsulta, ve_tudo: bool, usuario_id: int | None = None):
    """SELECT da consulta, sem ordem nem pagina. `ve_tudo`: admin (nada oculto). `usuario_id`:
    quem consulta (a propria decisao nunca fica oculta)."""
    rev = _ultima_revisao()
    hist = _transicao_final()
    medidores = (
        select(
            func.string_agg(
                LeituraMedidor.numero, aggregate_order_by(BARRA, LeituraMedidor.ordem)
            ).label("numeros")
        )
        .where(LeituraMedidor.leitura_id == Leitura.id)
        .scalar_subquery()
    )
    decidida = Leitura.status_atual.in_(STATUS_DECIDIDOS)
    oculta = (
        false()
        if ve_tudo
        else and_(decidida, auditoria_pendente(Leitura.id), ~decidiu(Leitura.id, usuario_id))
    )
    humana = Leitura.status_atual.in_(HUMANAS)
    # humana: a ultima revisao; automatica antiga: a transicao para o status final
    decidido_em = case((humana, rev.c.criado_em), (decidida, hist.c.criado_em), else_=None)
    reaberturas = (
        select(func.count())
        .select_from(HistoricoStatus)
        .where(
            HistoricoStatus.leitura_id == Leitura.id,
            HistoricoStatus.detalhe["reabertura"].astext == "true",
        )
        .scalar_subquery()
    )
    consulta = (
        select(
            Leitura.id,
            Lote.nome.label("lote"),
            Lote.id.label("lote_id"),
            Leitura.linha_csv,
            medidores.label("medidores"),
            Leitura.nota_codigo,
            Leitura.status_atual,
            Leitura.fila_sugerida,
            Leitura.criado_em.label("ingerido_em"),
            oculta.label("oculta"),
            rev.c.usuario_id.label("decidido_por_id"),
            Usuario.nome.label("decidido_por_nome"),
            decidido_em.label("decidido_em"),
            rev.c.motivo,
            rev.c.em_lote,
            reaberturas.label("reaberturas"),
        )
        .select_from(Leitura)
        .join(Lote, Lote.id == Leitura.lote_id)
        .outerjoin(rev, true())
        .outerjoin(hist, true())
        .outerjoin(Usuario, and_(Usuario.id == rev.c.usuario_id, humana))
    )
    nao_oculta = ~oculta if not ve_tudo else true()
    f = filtro
    if f.leitura_id is not None:
        consulta = consulta.where(Leitura.id == f.leitura_id)
    if f.medidor:
        consulta = consulta.where(
            exists().where(
                LeituraMedidor.leitura_id == Leitura.id, LeituraMedidor.numero == f.medidor.strip()
            )
        )
    if f.lote:
        consulta = consulta.where(Lote.nome == f.lote)
    if f.nota:
        consulta = consulta.where(Leitura.nota_codigo == f.nota)
    if f.fila_sugerida:
        # a oculta sai sem a fila sugerida (score): o filtro nao pode dize-la
        consulta = consulta.where(Leitura.fila_sugerida == f.fila_sugerida.value, nao_oculta)
    if f.situacao == "pendente":
        consulta = consulta.where(Leitura.status_atual.in_(PENDENTES))
    elif f.situacao == "em_processamento":
        consulta = consulta.where(Leitura.status_atual.in_(STATUS_EM_PROCESSAMENTO))
    elif f.situacao == "aprovada":
        consulta = consulta.where(Leitura.status_atual.in_(APROVADAS), nao_oculta)
    elif f.situacao == "reprovada":
        consulta = consulta.where(Leitura.status_atual.in_(REPROVADAS), nao_oculta)
    if f.decidido_por is not None:
        consulta = consulta.where(humana, rev.c.usuario_id == f.decidido_por, nao_oculta)
    if f.de is not None or f.ate is not None:
        if f.periodo_por == "decisao":
            coluna = decidido_em
            consulta = consulta.where(decidida, nao_oculta)
        else:
            coluna = Leitura.criado_em
        if f.de is not None:
            consulta = consulta.where(coluna >= _inicio(f.de))
        if f.ate is not None:
            consulta = consulta.where(coluna < _inicio(f.ate + timedelta(days=1)))
    return consulta, oculta, decidido_em


def _ordem(ordem: Ordem, direcao: Literal["asc", "desc"], oculta, decidido_em) -> list:
    def d(col):
        return col.desc().nulls_last() if direcao == "desc" else col.asc().nulls_last()

    if ordem == "decisao":
        # a oculta nao tem data de decisao (senao a ordem a diria): vai para o fim
        principal = [d(case((oculta, None), else_=decidido_em))]
    elif ordem == "lote":
        principal = [d(Lote.data_extracao), d(Lote.nome), d(Leitura.linha_csv)]
    elif ordem == "situacao":
        principal = [d(case((oculta, SITUACAO_OCULTA), else_=Leitura.status_atual))]
    elif ordem == "nota":
        principal = [d(Leitura.nota_codigo)]
    else:
        principal = [d(Leitura.criado_em)]
    return [*principal, Leitura.id.desc() if direcao == "desc" else Leitura.id.asc()]


def situacao_de(status: str) -> str:
    if status in PENDENTES:
        return "pendente"
    if status in APROVADAS:
        return "aprovada"
    if status in REPROVADAS:
        return "reprovada"
    return "em_processamento"


def item(r) -> dict[str, Any]:
    oculta = bool(r.oculta)
    humana = r.status_atual in HUMANAS and not oculta
    decidida = r.status_atual in STATUS_DECIDIDOS and not oculta
    motivo = r.motivo if humana else None
    return {
        "id": r.id,
        "lote": r.lote,
        "lote_id": r.lote_id,
        "linha_csv": r.linha_csv,
        "medidores": r.medidores.split("/") if r.medidores else [],
        "nota_codigo": r.nota_codigo,
        "situacao": SITUACAO_OCULTA if oculta else situacao_de(r.status_atual),
        "decisao_oculta": oculta,
        "fila_sugerida": None if oculta else r.fila_sugerida,
        "ingerido_em": r.ingerido_em,
        "decidido_por_id": r.decidido_por_id if humana else None,
        "decidido_por_nome": r.decidido_por_nome if humana else None,
        "decidido_em": r.decidido_em if decidida else None,
        "motivo_analista": (
            MOTIVO_REPROVACAO_PARA_ANALISTA[MotivoReprovacao(motivo)] if motivo else None
        ),
        "em_lote": r.em_lote if humana else None,
        "reaberturas": int(r.reaberturas or 0),
    }


def listar(
    db: Session,
    filtro: FiltroConsulta,
    ve_tudo: bool,
    ordem: Ordem = "ingestao",
    direcao: Literal["asc", "desc"] = "desc",
    pagina: int = 1,
    por_pagina: int = 50,
    usuario_id: int | None = None,
) -> tuple[int, list[dict[str, Any]]]:
    consulta, oculta, decidido_em = consulta_base(filtro, ve_tudo, usuario_id)
    total = db.scalar(select(func.count()).select_from(consulta.subquery())) or 0
    linhas = db.execute(
        consulta.order_by(*_ordem(ordem, direcao, oculta, decidido_em))
        .offset((pagina - 1) * por_pagina)
        .limit(por_pagina)
    ).all()
    return int(total), [item(r) for r in linhas]


def contar(
    db: Session, filtro: FiltroConsulta, ve_tudo: bool, usuario_id: int | None = None
) -> int:
    consulta, _, _ = consulta_base(filtro, ve_tudo, usuario_id)
    return int(db.scalar(select(func.count()).select_from(consulta.subquery())) or 0)


def todas(
    db: Session,
    filtro: FiltroConsulta,
    ve_tudo: bool,
    ordem,
    direcao,
    usuario_id: int | None = None,
):
    """Todas as linhas do filtro, em streaming (exportacao)."""
    consulta, oculta, decidido_em = consulta_base(filtro, ve_tudo, usuario_id)
    for r in db.execute(
        consulta.order_by(*_ordem(ordem, direcao, oculta, decidido_em)).execution_options(
            yield_per=1000
        )
    ):
        yield item(r)


# ---------------------------------------------------------------- linha do tempo


def _nomes(db: Session, ids: set[int]) -> dict[int, str]:
    if not ids:
        return {}
    return dict(db.execute(select(Usuario.id, Usuario.nome).where(Usuario.id.in_(ids))).all())


def _usuario_do_ator(ator: str) -> int | None:
    if ator.startswith("usuario:"):
        try:
            return int(ator.split(":", 1)[1])
        except ValueError:
            return None
    return None


def _motivo_v22(motivo: str | None):
    return MOTIVO_REPROVACAO_PARA_ANALISTA[MotivoReprovacao(motivo)] if motivo else None


def linha_do_tempo(
    db: Session, leitura: Leitura, ve_tudo: bool, usuario_id: int | None = None
) -> dict[str, Any]:
    """Historico de status, revisoes, auditorias e tratamentos de divergencia, em ordem de
    tempo, com quem fez cada coisa. Decisao oculta (auditoria pendente, quem nao e admin): so
    os eventos ate a leitura entrar na fila, sem decisao, revisao nem auditoria."""
    decidida = leitura.status_atual in STATUS_DECIDIDOS
    autor = usuario_id is not None and bool(
        db.scalar(select(decidiu(literal(leitura.id), usuario_id)))
    )
    oculta = not ve_tudo and not autor and decidida and tem_auditoria_pendente(db, leitura.id)
    historico = db.scalars(
        select(HistoricoStatus)
        .where(HistoricoStatus.leitura_id == leitura.id)
        .order_by(HistoricoStatus.id)
    ).all()
    revisoes = db.scalars(
        select(RevisaoHumana)
        .where(RevisaoHumana.leitura_id == leitura.id)
        .order_by(RevisaoHumana.id)
    ).all()
    auditorias = db.scalars(
        select(AuditoriaAmostral)
        .where(AuditoriaAmostral.leitura_id == leitura.id)
        .order_by(AuditoriaAmostral.id)
    ).all()
    tratamentos = (
        db.scalars(
            select(TratamentoDivergencia).where(
                TratamentoDivergencia.auditoria_id.in_([a.id for a in auditorias])
            )
        ).all()
        if auditorias
        else []
    )
    ids = {r.usuario_id for r in revisoes}
    ids |= {a.revisor_id for a in auditorias if a.revisor_id}
    ids |= {t.usuario_id for t in tratamentos}
    ids |= {u for h in historico if (u := _usuario_do_ator(h.ator)) is not None}
    nomes = _nomes(db, ids)

    eventos: list[dict[str, Any]] = []
    for h in historico:
        detalhe = h.detalhe or {}
        uid = _usuario_do_ator(h.ator)
        if detalhe.get("reabertura"):
            tipo = "desfeita" if detalhe.get("desfazer") else "reaberta"
        elif h.status in STATUS_DECIDIDOS:
            tipo = "decisao_registrada"
        else:
            tipo = "status"
        if oculta and tipo != "status":
            continue
        eventos.append(
            {
                "tipo": tipo,
                "quando": h.criado_em,
                "ordem": (h.criado_em, 0, h.id),
                "status": h.status,
                "ator": h.ator if uid is None else None,
                "usuario_id": uid,
                "usuario_nome": nomes.get(uid) if uid else None,
                "motivo_texto": detalhe.get("motivo") if detalhe.get("reabertura") else None,
            }
        )
    if not oculta:
        for r in revisoes:
            eventos.append(
                {
                    "tipo": "decisao",
                    "quando": r.criado_em,
                    "ordem": (r.criado_em, 1, r.id),
                    "usuario_id": r.usuario_id,
                    "usuario_nome": nomes.get(r.usuario_id),
                    "decisao": r.decisao,
                    "motivo_analista": _motivo_v22(r.motivo),
                    "observacao": r.observacao,
                    "em_lote": r.em_lote,
                    "fila_sugerida": r.fila_sugerida,
                }
            )
        por_auditoria = {t.auditoria_id: t for t in tratamentos}
        for a in auditorias:
            eventos.append(
                {
                    "tipo": "auditoria_sorteada",
                    "quando": a.sorteada_em,
                    "ordem": (a.sorteada_em, 2, a.id),
                    "invalidada": a.invalidada_em is not None,
                }
            )
            if a.decisao is not None:
                original = next((r for r in revisoes if r.id == a.revisao_id), None)
                eventos.append(
                    {
                        "tipo": "auditoria_decidida",
                        "quando": a.decidida_em,
                        "ordem": (a.decidida_em, 3, a.id),
                        "usuario_id": a.revisor_id,
                        "usuario_nome": nomes.get(a.revisor_id),
                        "decisao": a.decisao,
                        "motivo_analista": _motivo_v22(a.motivo),
                        "observacao": a.observacao,
                        "concordou": (
                            original.decisao == a.decisao if original is not None else None
                        ),
                    }
                )
            if (t := por_auditoria.get(a.id)) is not None:
                eventos.append(
                    {
                        "tipo": f"divergencia_{t.acao}",
                        "quando": t.criado_em,
                        "ordem": (t.criado_em, 4, t.id),
                        "usuario_id": t.usuario_id,
                        "usuario_nome": nomes.get(t.usuario_id),
                        "motivo_texto": t.motivo,
                    }
                )
    eventos.sort(key=lambda e: e.pop("ordem"))
    return {"leitura_id": leitura.id, "decisao_oculta": oculta, "eventos": eventos}


# ---------------------------------------------------------------- reabrir


def _substituir_rotulo(db: Session, revisao_id: int) -> int:
    resultado = db.execute(
        update(Rotulo)
        .where(Rotulo.revisao_id == revisao_id, Rotulo.substituido_em.is_(None))
        .values(substituido_em=func.now())
    )
    return resultado.rowcount or 0


def reabrir(
    db: Session,
    leitura_id: int,
    usuario: Usuario,
    motivo: str,
    *,
    desfazer: bool = False,
    auditoria_id: int | None = None,
) -> tuple[Leitura, HistoricoStatus]:
    """Devolve a leitura decidida por humano para a fila humana. Sem commit; levanta
    `RecusaReabertura`. `desfazer`: o analista sobre a propria decisao, dentro da janela.
    `auditoria_id`: a divergencia que motivou (grava o tratamento `reaberta`)."""
    leitura = db.scalar(
        select(Leitura)
        .where(Leitura.id == leitura_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if leitura is None:
        raise LookupError("leitura nao encontrada")
    if leitura.status_atual not in HUMANAS:
        raise RecusaReabertura(NAO_DESFEITA if desfazer else NAO_DECIDIDA)
    ultima = db.scalar(
        select(RevisaoHumana)
        .where(RevisaoHumana.leitura_id == leitura.id)
        .order_by(RevisaoHumana.id.desc())
        .limit(1)
    )
    if ultima is None:
        raise RecusaReabertura(NAO_DESFEITA if desfazer else NAO_DECIDIDA)
    agora = datetime.now(UTC)
    reservada = (
        leitura.reservado_por is not None
        and leitura.reservado_ate is not None
        and leitura.reservado_ate > agora
    )
    if desfazer:
        recente = ultima.criado_em is not None and agora - ultima.criado_em <= JANELA_DESFAZER
        if ultima.usuario_id != usuario.id or ultima.em_lote or not recente or reservada:
            raise RecusaReabertura(NAO_DESFEITA)
        # A auditoria que o sorteio acabou de criar para esta decisao deixa de valer (a decisao
        # deixou de existir), como no recalculo; reservada por um revisor: nao desfaz.
        pendentes = db.scalars(
            select(AuditoriaAmostral)
            .where(
                AuditoriaAmostral.leitura_id == leitura.id,
                AuditoriaAmostral.decisao.is_(None),
                AuditoriaAmostral.invalidada_em.is_(None),
            )
            .with_for_update()
        ).all()
        for a in pendentes:
            em_uso = a.reservado_ate is not None and a.reservado_ate > agora
            if em_uso or a.revisao_id != ultima.id:
                raise RecusaReabertura(NAO_DESFEITA)
        for a in pendentes:
            a.invalidada_em = agora
            a.reservado_por = None
            a.reservado_ate = None
    else:
        if tem_auditoria_pendente(db, leitura.id):
            raise RecusaReabertura(AUDITORIA_PENDENTE_NA_LEITURA)
        if reservada:
            raise RecusaReabertura(RESERVADA)

    detalhe: dict[str, Any] = {"motivo": motivo, "revisao_id": ultima.id}
    if desfazer:
        detalhe["desfazer"] = True
    registro = reabrir_decisao_humana(db, leitura, f"usuario:{usuario.id}", detalhe)
    rotulos = _substituir_rotulo(db, ultima.id)
    if auditoria_id is not None:
        db.add(
            TratamentoDivergencia(
                auditoria_id=auditoria_id, acao="reaberta", usuario_id=usuario.id, motivo=motivo
            )
        )
        db.flush()
    trilha.registrar(
        db,
        usuario.id,
        AcaoAdmin.DECISAO_DESFEITA if desfazer else AcaoAdmin.DECISAO_REABERTA,
        "leitura",
        leitura.id,
        {
            "motivo": motivo,
            "revisao_id": ultima.id,
            "decisao_anterior": ultima.decisao,
            "rotulos_substituidos": rotulos,
            **({"auditoria_id": auditoria_id} if auditoria_id is not None else {}),
        },
    )
    return leitura, registro


# ---------------------------------------------------------------- divergencias

SituacaoDivergencia = Literal["pendente", "reaberta", "mantida", "superada"]


def _divergencias_base():
    """Auditorias de decisao de fila decididas em que o segundo revisor decidiu o outro lado
    (aprovada x reprovada) do analista."""
    analista = Usuario.__table__.alias("analista")
    revisor = Usuario.__table__.alias("revisor")
    tratador = Usuario.__table__.alias("tratador")
    outra = aliased(RevisaoHumana)
    ultima_id = (
        select(func.max(outra.id))
        .where(outra.leitura_id == AuditoriaAmostral.leitura_id)
        .correlate(AuditoriaAmostral)
        .scalar_subquery()
    )
    vigente = and_(RevisaoHumana.id == ultima_id, Leitura.status_atual.in_(HUMANAS))
    situacao = case(
        (TratamentoDivergencia.id.is_not(None), TratamentoDivergencia.acao),
        (vigente, "pendente"),
        else_="superada",
    )
    medidores = (
        select(
            func.string_agg(LeituraMedidor.numero, aggregate_order_by(BARRA, LeituraMedidor.ordem))
        )
        .where(LeituraMedidor.leitura_id == Leitura.id)
        .scalar_subquery()
    )
    consulta = (
        select(
            AuditoriaAmostral.id.label("auditoria_id"),
            AuditoriaAmostral.codigo,
            Leitura.id.label("leitura_id"),
            Lote.nome.label("lote"),
            Leitura.linha_csv,
            medidores.label("medidores"),
            RevisaoHumana.usuario_id.label("analista_id"),
            analista.c.nome.label("analista_nome"),
            RevisaoHumana.decisao.label("decisao_analista"),
            RevisaoHumana.motivo.label("motivo_analista"),
            RevisaoHumana.criado_em.label("decidida_em"),
            AuditoriaAmostral.revisor_id,
            revisor.c.nome.label("revisor_nome"),
            AuditoriaAmostral.decisao.label("decisao_revisor"),
            AuditoriaAmostral.motivo.label("motivo_revisor"),
            AuditoriaAmostral.decidida_em.label("conferida_em"),
            situacao.label("situacao"),
            tratador.c.nome.label("tratada_por_nome"),
            TratamentoDivergencia.criado_em.label("tratada_em"),
            TratamentoDivergencia.motivo.label("tratamento_motivo"),
        )
        .select_from(AuditoriaAmostral)
        .join(RevisaoHumana, RevisaoHumana.id == AuditoriaAmostral.revisao_id)
        .join(Leitura, Leitura.id == AuditoriaAmostral.leitura_id)
        .join(Lote, Lote.id == Leitura.lote_id)
        .join(analista, analista.c.id == RevisaoHumana.usuario_id)
        .join(revisor, revisor.c.id == AuditoriaAmostral.revisor_id)
        .outerjoin(
            TratamentoDivergencia, TratamentoDivergencia.auditoria_id == AuditoriaAmostral.id
        )
        .outerjoin(tratador, tratador.c.id == TratamentoDivergencia.usuario_id)
        .where(
            AuditoriaAmostral.origem == "fila",
            AuditoriaAmostral.decisao.is_not(None),
            AuditoriaAmostral.decisao != RevisaoHumana.decisao,
        )
    )
    return consulta, situacao


def divergencias(
    db: Session,
    situacao: SituacaoDivergencia | None = "pendente",
    lote: str | None = None,
    pagina: int = 1,
    por_pagina: int = 50,
) -> tuple[int, list[dict[str, Any]]]:
    consulta, coluna = _divergencias_base()
    if situacao:
        consulta = consulta.where(coluna == situacao)
    if lote:
        consulta = consulta.where(Lote.nome == lote)
    total = db.scalar(select(func.count()).select_from(consulta.subquery())) or 0
    linhas = db.execute(
        consulta.order_by(AuditoriaAmostral.decidida_em.desc(), AuditoriaAmostral.id.desc())
        .offset((pagina - 1) * por_pagina)
        .limit(por_pagina)
    ).all()
    return int(total), [
        {
            "auditoria": r.codigo,
            "leitura_id": r.leitura_id,
            "lote": r.lote,
            "linha_csv": r.linha_csv,
            "medidores": r.medidores.split("/") if r.medidores else [],
            "analista_id": r.analista_id,
            "analista_nome": r.analista_nome,
            "decisao_analista": DecisaoHumana(r.decisao_analista),
            "motivo_analista": _motivo_v22(r.motivo_analista),
            "decidida_em": r.decidida_em,
            "revisor_id": r.revisor_id,
            "revisor_nome": r.revisor_nome,
            "decisao_revisor": DecisaoHumana(r.decisao_revisor),
            "motivo_revisor": _motivo_v22(r.motivo_revisor),
            "conferida_em": r.conferida_em,
            "situacao": r.situacao,
            "tratada_por_nome": r.tratada_por_nome,
            "tratada_em": r.tratada_em,
            "tratamento_motivo": r.tratamento_motivo,
        }
        for r in linhas
    ]


def divergencia_pendente(db: Session, codigo) -> tuple[int, int] | None:
    """(auditoria_id, leitura_id) da divergencia pendente com este codigo, ou None."""
    consulta, coluna = _divergencias_base()
    r = db.execute(consulta.where(AuditoriaAmostral.codigo == codigo, coluna == "pendente")).first()
    return (r.auditoria_id, r.leitura_id) if r is not None else None


def manter(db: Session, codigo, usuario: Usuario, motivo: str | None) -> bool:
    """Registra que a decisao do analista fica (sem commit). Trava a leitura antes de conferir
    que a divergencia segue pendente: um `reabrir` concorrente (que trava a mesma linha) ou
    termina antes, e a divergencia deixa de estar pendente, ou espera esta. False: nao ha mais
    divergencia pendente com esse codigo."""
    achada = divergencia_pendente(db, codigo)
    if achada is None:
        return False
    db.execute(select(Leitura.id).where(Leitura.id == achada[1]).with_for_update())
    # relida depois da trava (consulta SQL, nao o mapa de identidade: ve o que ja foi commitado)
    achada = divergencia_pendente(db, codigo)
    if achada is None:
        return False
    auditoria_id, leitura_id = achada
    db.add(
        TratamentoDivergencia(
            auditoria_id=auditoria_id, acao="mantida", usuario_id=usuario.id, motivo=motivo
        )
    )
    db.flush()
    trilha.registrar(
        db,
        usuario.id,
        AcaoAdmin.DIVERGENCIA_MANTIDA,
        "leitura",
        leitura_id,
        {"auditoria_id": auditoria_id, **({"motivo": motivo} if motivo else {})},
    )
    return True


def decisoes_do_dia(db: Session, usuario_id: int, agora: datetime) -> dict[str, int]:
    """Decisoes do usuario hoje (Recife) na fila humana: total, aprovadas, reprovadas e em
    lote. Conta as revisoes gravadas (uma decisao desfeita continua contada)."""
    hoje = agora.astimezone(RECIFE).date()
    total, aprovadas, em_lote = db.execute(
        select(
            func.count(),
            func.count().filter(RevisaoHumana.decisao == DecisaoHumana.APROVADA.value),
            func.count().filter(RevisaoHumana.em_lote.is_(True)),
        ).where(
            RevisaoHumana.usuario_id == usuario_id,
            RevisaoHumana.criado_em >= _inicio(hoje),
            RevisaoHumana.criado_em < _inicio(hoje + timedelta(days=1)),
        )
    ).one()
    return {
        "total": int(total),
        "aprovadas": int(aprovadas),
        "reprovadas": int(total - aprovadas),
        "em_lote": int(em_lote),
    }


def ultimo_acesso(db: Session, ids: list[int]) -> dict[int, datetime]:
    from inspecao.enums import EventoAcesso
    from inspecao.models import LogAcesso

    if not ids:
        return {}
    return dict(
        db.execute(
            select(LogAcesso.usuario_id, func.max(LogAcesso.criado_em))
            .where(LogAcesso.usuario_id.in_(ids), LogAcesso.evento == EventoAcesso.LOGIN.value)
            .group_by(LogAcesso.usuario_id)
        ).all()
    )
