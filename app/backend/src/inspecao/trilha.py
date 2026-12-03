"""Trilha de atividades (leva B): quem fez o que, quando e sobre o que.

`registrar` grava em `eventos_admin` na transacao da propria acao (sem commit): se a acao nao
entra, o registro tambem nao. `consultar` junta `eventos_admin` com os eventos de acesso de
`log_acesso` (login, logout, falhas, troca de senha), que ja existiam antes da leva B.
"""

from datetime import date, datetime, time, timedelta
from typing import Any

from sqlalchemy import String, cast, exists, func, literal, null, select, union_all
from sqlalchemy.orm import Session

from inspecao.auditoria import RECIFE
from inspecao.enums import AcaoAdmin, EventoAcesso
from inspecao.models import EventoAdmin, LogAcesso, Usuario

# Eventos de `log_acesso` que entram no registro (o refresh de token e ruido: a cada 15 min).
# `lote_descartado` tambem vai para `eventos_admin` desde a leva B; o de `log_acesso` continua
# valendo para os descartes anteriores.
EVENTOS_DE_ACESSO: tuple[str, ...] = (
    EventoAcesso.LOGIN.value,
    EventoAcesso.LOGOUT.value,
    EventoAcesso.LOGIN_FALHO.value,
    EventoAcesso.LOGIN_BLOQUEADO.value,
    EventoAcesso.SENHA_ALTERADA.value,
    EventoAcesso.LOTE_DESCARTADO.value,
)
# sem repeticao: lote_descartado existe nas duas fontes
JANELA_DESCARTE_S = 60
ACOES = list(dict.fromkeys([a.value for a in AcaoAdmin] + list(EVENTOS_DE_ACESSO)))


def registrar(
    db: Session,
    usuario_id: int | None,
    acao: AcaoAdmin,
    alvo_tipo: str | None = None,
    alvo_id: object = None,
    detalhe: dict[str, Any] | None = None,
) -> EventoAdmin:
    evento = EventoAdmin(
        usuario_id=usuario_id,
        acao=acao.value,
        alvo_tipo=alvo_tipo,
        alvo_id=None if alvo_id is None else str(alvo_id)[:160],
        detalhe=detalhe or None,
    )
    db.add(evento)
    db.flush()
    return evento


def _uniao():
    admin = select(
        literal("atividade").label("fonte"),
        EventoAdmin.id.label("id"),
        EventoAdmin.criado_em.label("quando"),
        EventoAdmin.usuario_id.label("usuario_id"),
        EventoAdmin.acao.label("acao"),
        EventoAdmin.alvo_tipo.label("alvo_tipo"),
        EventoAdmin.alvo_id.label("alvo_id"),
        EventoAdmin.detalhe.label("detalhe"),
        cast(null(), String).label("identificador"),
        cast(null(), String).label("ip"),
    )
    acesso = select(
        literal("acesso").label("fonte"),
        LogAcesso.id,
        LogAcesso.criado_em,
        LogAcesso.usuario_id,
        LogAcesso.evento,
        cast(null(), String),
        cast(null(), String),
        null(),
        LogAcesso.identificador,
        LogAcesso.ip_origem,
    ).where(
        LogAcesso.evento.in_(EVENTOS_DE_ACESSO),
        # descarte da leva B em diante: ja esta em eventos_admin, nao aparece duas vezes
        ~exists().where(
            LogAcesso.evento == EventoAcesso.LOTE_DESCARTADO.value,
            EventoAdmin.acao == AcaoAdmin.LOTE_DESCARTADO.value,
            func.concat("lote:", EventoAdmin.alvo_id) == LogAcesso.identificador,
            EventoAdmin.usuario_id == LogAcesso.usuario_id,
            # o mesmo descarte grava as duas linhas na mesma transacao: janela curta, para um
            # descarte antigo do mesmo lote (enviado de novo e descartado de novo) nao sumir
            func.abs(func.extract("epoch", EventoAdmin.criado_em - LogAcesso.criado_em))
            < JANELA_DESCARTE_S,
        ),
    )
    return union_all(admin, acesso).subquery()


def consultar(
    db: Session,
    usuario_id: int | None = None,
    acao: str | None = None,
    de: date | None = None,
    ate: date | None = None,
    pagina: int = 1,
    por_pagina: int = 50,
) -> tuple[int, list[dict[str, Any]]]:
    """Eventos das duas fontes, do mais recente para o mais antigo. `de`/`ate`: dias de
    Recife, inclusivos."""
    u = _uniao()
    filtros = []
    if usuario_id is not None:
        filtros.append(u.c.usuario_id == usuario_id)
    if acao:
        filtros.append(u.c.acao == acao)
    if de is not None:
        filtros.append(u.c.quando >= datetime.combine(de, time.min, tzinfo=RECIFE))
    if ate is not None:
        filtros.append(u.c.quando < datetime.combine(ate + timedelta(days=1), time.min, RECIFE))
    total = db.scalar(select(func.count()).select_from(u).where(*filtros)) or 0
    linhas = db.execute(
        select(u, Usuario.nome)
        .outerjoin(Usuario, Usuario.id == u.c.usuario_id)
        .where(*filtros)
        .order_by(u.c.quando.desc(), u.c.fonte, u.c.id.desc())
        .offset((pagina - 1) * por_pagina)
        .limit(por_pagina)
    ).all()
    return int(total), [
        {
            "fonte": r.fonte,
            "id": r.id,
            "quando": r.quando,
            "usuario_id": r.usuario_id,
            "usuario_nome": r.nome,
            "acao": r.acao,
            "alvo_tipo": r.alvo_tipo,
            "alvo_id": r.alvo_id,
            "detalhe": r.detalhe,
            # tentativa de login sem usuario: o e-mail digitado; lote descartado: o lote.
            # Nada de IP na tela.
            "identificador": (
                r.identificador if r.usuario_id is None or r.acao == "lote_descartado" else None
            ),
        }
        for r in linhas
    ]
