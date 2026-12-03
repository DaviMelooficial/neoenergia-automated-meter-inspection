"""Fila humana: listagem, resumo por fila sugerida, reserva de item e decisao do auditor,
uma a uma ou em lote.

Solucao v2: toda leitura passa por aqui; a maquina so sugere a fila
(`leituras.fila_sugerida`) e quem aprova ou reprova e o analista, sempre com clique.
Dentro da fila sugerida a ordem segue o score: `sugere_reprovar` do maior p_reprovar para
o menor (o mais certo primeiro), `confirmar_leitura` do menor para o maior. Scores de
politicas diferentes nao estao na mesma escala: a ordem agrupa pela politica da sugestao
(`leituras.politica_sugestao`), a vigente primeiro e depois as antigas, e ordena pelo score
dentro de cada grupo; o filtro `politica` restringe a uma so.

Motivo sugerido sem significado (`inspecao.motivo_sugerido`; na v3: foto prevista sem
display, ou fila `confirmar_leitura`, em que o modelo preve a foto legivel) fica fora do
filtro `motivo` e da contagem `filas[].motivos`. As fotos sem display contam em
`filas[].cenas` e no filtro `cena`. Nas politicas legadas o motivo conta como sempre.
"""

from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import (
    Integer,
    case,
    cast,
    exists,
    func,
    literal_column,
    nulls_last,
    or_,
    select,
)
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from inspecao import auditoria
from inspecao.auth.deps import Auditor
from inspecao.db import get_db
from inspecao.enums import (
    MOTIVO_REPROVACAO_PARA_ANALISTA,
    CenaPrevista,
    DecisaoHumana,
    FilaSugerida,
    MotivoAnalista,
    MotivoReprovacao,
    StatusLeitura,
)
from inspecao.estados import transicionar
from inspecao.inference.detector import DetectorMalConfigurado
from inspecao.models import Leitura, LeituraMedidor, Lote, RevisaoHumana, Usuario
from inspecao.monitoramento import sinais
from inspecao.motivo_sugerido import motivo_tem_significado_sql, politica_tem_cena_sql
from inspecao.rotulagem import producao
from inspecao.routers.operacao import carregar_leitura, leitura_completa, leitura_resumo
from inspecao.schemas import (
    DecisaoFilaIn,
    DecisaoLoteIn,
    DecisaoLoteItemOut,
    DecisaoLoteOut,
    LeituraOut,
    LeituraResumoOut,
    Pagina,
    PoliticaVigenteOut,
    ResumoCenaOut,
    ResumoFilaHumanaOut,
    ResumoFilaOut,
    ResumoMotivoOut,
    RevisaoOut,
    tempo_lote_por_foto,
    tempo_unitario,
)
from inspecao.tipo_foto import tipo_foto

router = APIRouter(prefix="/fila-humana", tags=["fila-humana"])
DB = Annotated[Session, Depends(get_db)]

RESERVA = timedelta(minutes=10)
ITEM_INDISPONIVEL = "item indisponivel para decisao"
LEITURA_NAO_ENCONTRADA = "leitura nao encontrada"
FILA_MUDOU = "a fila sugerida do item mudou desde a listagem"
JA_DECIDIDA_POR_VOCE = "item ja decidido por voce"
CHAVE_COM_OUTRA_DECISAO = "chave_idempotencia ja usada neste item com outra decisao ou motivo"


def _agora() -> datetime:
    return datetime.now(UTC)


def _livre_para(usuario_id: int):
    """Item sem reserva, com reserva vencida, ou reservado pelo proprio usuario."""
    return or_(
        Leitura.reservado_ate.is_(None),
        Leitura.reservado_ate < func.now(),
        Leitura.reservado_por == usuario_id,
    )


def _politica_ativa_ou_nada():
    try:
        return sinais.politica_ativa()
    except DetectorMalConfigurado:
        return None


def _politica_vigente() -> str | None:
    """A politica do detector configurado, ou None se a API nao consegue resolve-la (a
    ordem cai so na versao da politica, da mais nova para a mais antiga)."""
    ativa = _politica_ativa_ou_nada()
    return ativa.versao if ativa else None


def _ordem_do_score(fila: FilaSugerida | None) -> tuple:
    """Ordem pelo score dentro da fila filtrada, por grupo de politica (a vigente primeiro,
    depois as outras da versao mais nova para a mais antiga, pelo numero); vazia nas filas
    sem lado sugerido."""
    if fila is FilaSugerida.SUGERE_REPROVAR:
        score = nulls_last(Leitura.p_reprovar.desc())
    elif fila is FilaSugerida.CONFIRMAR_LEITURA:
        score = nulls_last(Leitura.p_reprovar.asc())
    else:
        return ()
    vigente = _politica_vigente()
    grupo = (case((Leitura.politica_sugestao == vigente, 0), else_=1),) if vigente else ()
    # Numero da versao, nao a string: politica@v10 vem antes de politica@v9.
    numero = cast(func.substring(Leitura.politica_sugestao, r"@v(\d+)$"), Integer)
    return (*grupo, nulls_last(numero.desc()), Leitura.politica_sugestao, score)


# O motivo mais provavel da maquina (top-1 de `motivo_sugerido`). A mesma expressao do
# indice `ix_leituras_motivo_top1` (migracao a8c2e5f1d930), para o planner usa-lo.
# Literal (e nao `.op("->")(0)`): com parametros ligados a expressao nao casaria com a do
# indice no plano generico.
MOTIVO_TOP1 = literal_column("(leituras.motivo_sugerido -> 0 ->> 'motivo')")

# Motivo sugerido com significado (regra unica em `inspecao.motivo_sugerido`): na v3, so
# foto com display em `sugere_reprovar` ou `atencao`; nas legadas, sempre.
MOTIVO_COM_SIGNIFICADO = motivo_tem_significado_sql(
    Leitura.politica_sugestao, Leitura.cena_prevista, Leitura.fila_sugerida
)


def _na_fila(
    fila: FilaSugerida | None,
    politica: str | None = None,
    motivo: str | None = None,
    sem_sugestao: bool = False,
    cena: CenaPrevista | None = None,
):
    if fila is not None and sem_sugestao:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "use `fila` ou `sem_sugestao`, nao os dois"
        )
    condicao = Leitura.status_atual == StatusLeitura.FILA_HUMANA
    if fila:
        condicao = condicao & (Leitura.fila_sugerida == fila.value)
    if sem_sugestao:
        condicao = condicao & Leitura.fila_sugerida.is_(None)
    if politica:
        condicao = condicao & (Leitura.politica_sugestao == politica)
    if motivo:
        # so onde o motivo tem significado (v3: com display, sugere_reprovar ou atencao)
        condicao = condicao & (MOTIVO_TOP1 == str(motivo)) & MOTIVO_COM_SIGNIFICADO
    if cena:
        # so politica com cena (v3): a v1 grava cena em outro vocabulario
        condicao = (
            condicao
            & (Leitura.cena_prevista == cena.value)
            & politica_tem_cena_sql(Leitura.politica_sugestao)
        )
    return condicao


Politica = Annotated[
    str | None, Query(description="so sugestoes desta politica (ex.: politica@v3)")
]
MotivoTop1 = Annotated[
    MotivoAnalista | None,
    Query(
        description="so leituras cujo motivo sugerido mais provavel (top-1) e este, e so onde "
        "o motivo tem significado: na v3, foto com display em sugere_reprovar ou atencao "
        "(sem_display: use `cena`); nas politicas legadas, todas"
    ),
]
CenaFiltro = Annotated[
    CenaPrevista | None,
    Query(
        description="so leituras com esta cena prevista, de politica com cena (a v3; a v1 "
        "grava cena em outro vocabulario e fica de fora)"
    ),
]
SemSugestao = Annotated[
    bool,
    Query(description="so leituras sem fila sugerida (dado anterior a solucao v2)"),
]
Medidor = Annotated[
    str | None,
    Query(max_length=60, description="so a leitura deste medidor (numero exato)"),
]


def _do_medidor(medidor: str | None):
    """Condicao do filtro `medidor` (indice `leitura_medidores.numero`), ou None."""
    if not medidor or not medidor.strip():
        return None
    return exists().where(
        LeituraMedidor.leitura_id == Leitura.id, LeituraMedidor.numero == medidor.strip()
    )


@router.get("", response_model=Pagina[LeituraResumoOut])
def listar(
    db: DB,
    usuario: Auditor,
    lote: str | None = None,
    nota: str | None = None,
    fila: FilaSugerida | None = None,
    politica: Politica = None,
    motivo: MotivoTop1 = None,
    sem_sugestao: SemSugestao = False,
    cena: CenaFiltro = None,
    medidor: Medidor = None,
    ordenar: Annotated[
        Literal["antigas", "recentes", "score"] | None,
        Query(
            description="`score`: o score da fila (sem `fila`, maior p_reprovar primeiro); "
            "`antigas`/`recentes`: so pela data do lote; vazio: score com `fila`, senao antigas"
        ),
    ] = None,
    pagina: int = Query(1, ge=1),
    por_pagina: int = Query(50, ge=1, le=200),
) -> Pagina[LeituraResumoOut]:
    """Itens livres para o usuario. Com `fila`, so a fila sugerida pedida, ordenada pelo
    score (`sugere_reprovar`: maior p_reprovar primeiro; `confirmar_leitura`: menor
    primeiro) e desempatada pela data do lote, salvo `ordenar` explicito. `medidor`: so a
    leitura daquele numero de medidor."""
    # Join com Lote sempre: a ordem "antigas" e por data de extracao do lote,
    # nao por id (os lotes nao foram ingeridos em ordem cronologica).
    base = (
        select(Leitura)
        .join(Lote)
        .where(_na_fila(fila, politica, motivo, sem_sugestao, cena), _livre_para(usuario.id))
    )
    if lote:
        base = base.where(Lote.nome == lote)
    if nota:
        base = base.where(Leitura.nota_codigo == nota)
    if (do_medidor := _do_medidor(medidor)) is not None:
        base = base.where(do_medidor)

    total = db.scalar(select(func.count()).select_from(base.subquery()))
    if ordenar == "score" and fila is None:
        score: tuple = (nulls_last(Leitura.p_reprovar.desc()),)
    elif ordenar in (None, "score"):
        score = _ordem_do_score(fila)
    else:
        score = ()
    ordem = score + (
        (Lote.data_extracao.desc(), Leitura.id.desc())
        if ordenar == "recentes"
        else (Lote.data_extracao.asc(), Leitura.id.asc())
    )
    itens = db.scalars(
        base.options(
            selectinload(Leitura.lote), selectinload(Leitura.medidores), selectinload(Leitura.fotos)
        )
        .order_by(*ordem)
        .offset((pagina - 1) * por_pagina)
        .limit(por_pagina)
    ).all()
    return Pagina(
        itens=[leitura_resumo(i) for i in itens], total=total, pagina=pagina, por_pagina=por_pagina
    )


@router.get("/resumo", response_model=ResumoFilaHumanaOut)
def resumo(
    db: DB, usuario: Auditor, lote: str | None = None, politica: Politica = None
) -> ResumoFilaHumanaOut:
    """Contagem da fila humana por fila sugerida: `total` pendente e `livres` para este
    usuario (sem reserva ativa de outro). As 4 filas vem sempre, mesmo vazias; cada uma
    com a contagem por motivo top-1 sugerido (`motivos`, so os presentes; na v3 so fotos
    com display) e por cena prevista (`cenas`, so as presentes). Traz tambem a politica
    vigente (a do detector configurado)."""
    livre = case((_livre_para(usuario.id), 1), else_=0)
    contar = (func.count(), func.coalesce(func.sum(livre), 0))
    consulta = (
        select(Leitura.fila_sugerida, *contar)
        .where(_na_fila(None, politica))
        .group_by(Leitura.fila_sugerida)
    )
    # Mesma expressao do indice ix_leituras_motivo_top1.
    por_motivo = (
        select(Leitura.fila_sugerida, MOTIVO_TOP1, *contar)
        .where(_na_fila(None, politica), MOTIVO_TOP1.is_not(None), MOTIVO_COM_SIGNIFICADO)
        .group_by(Leitura.fila_sugerida, MOTIVO_TOP1)
    )
    por_cena = (
        select(Leitura.fila_sugerida, Leitura.cena_prevista, *contar)
        .where(
            _na_fila(None, politica),
            Leitura.cena_prevista.in_([c.value for c in CenaPrevista]),
            politica_tem_cena_sql(Leitura.politica_sugestao),
        )
        .group_by(Leitura.fila_sugerida, Leitura.cena_prevista)
    )
    if lote:
        consulta = consulta.join(Lote).where(Lote.nome == lote)
        por_motivo = por_motivo.join(Lote).where(Lote.nome == lote)
        por_cena = por_cena.join(Lote).where(Lote.nome == lote)
    contagem = {f: (int(t), int(n)) for f, t, n in db.execute(consulta).all()}
    motivos: dict[str | None, list[ResumoMotivoOut]] = {}
    for f, motivo, t, n in db.execute(por_motivo).all():
        motivos.setdefault(f, []).append(ResumoMotivoOut(motivo=motivo, total=t, livres=n))
    for lista in motivos.values():
        lista.sort(key=lambda m: (-m.total, m.motivo.value))
    cenas: dict[str | None, list[ResumoCenaOut]] = {}
    for f, cena, t, n in db.execute(por_cena).all():
        cenas.setdefault(f, []).append(ResumoCenaOut(cena=cena, total=t, livres=n))
    ordem_cena = list(CenaPrevista)
    for lista in cenas.values():
        lista.sort(key=lambda c: ordem_cena.index(c.cena))

    def fila_out(f: str | None) -> ResumoFilaOut:
        total, livres = contagem.get(f, (0, 0))
        return ResumoFilaOut(
            fila=f,
            total=total,
            livres=livres,
            motivos=motivos.get(f, []),
            cenas=cenas.get(f, []),
        )

    filas = [fila_out(f.value) for f in FilaSugerida]
    if None in contagem:  # leitura sem sugestao: so dado anterior a solucao v2
        filas.append(fila_out(None))
    ativa = _politica_ativa_ou_nada()
    return ResumoFilaHumanaOut(
        total=sum(f.total for f in filas),
        livres=sum(f.livres for f in filas),
        filas=filas,
        politica_vigente=(
            PoliticaVigenteOut(versao=ativa.versao, rodada=ativa.rodada) if ativa else None
        ),
    )


def consulta_proxima(
    usuario_id: int,
    lote: str | None = None,
    excluir: list[int] | None = None,
    fila: FilaSugerida | None = None,
    politica: str | None = None,
    motivo: str | None = None,
    sem_sugestao: bool = False,
    cena: CenaPrevista | None = None,
    medidor: str | None = None,
    nota: str | None = None,
):
    """SELECT ... FOR UPDATE OF leituras SKIP LOCKED do proximo item livre.

    `of=Leitura` e essencial: sem ele o lock cai tambem na linha de `lotes`
    compartilhada por todas as leituras do lote, e o segundo auditor a filtrar
    pelo mesmo lote receberia "fila vazia".
    """
    consulta = (
        select(Leitura.id)
        .join(Lote)
        .where(_na_fila(fila, politica, motivo, sem_sugestao, cena), _livre_para(usuario_id))
        # Reserva propria primeiro. case() em vez de boolean DESC: NULL DESC viria antes.
        # Depois o score da fila pedida (`_ordem_do_score`), depois a data do lote.
        .order_by(
            case((Leitura.reservado_por == usuario_id, 0), else_=1),
            *_ordem_do_score(fila),
            Lote.data_extracao,
            Leitura.id,
        )
        .with_for_update(of=Leitura, skip_locked=True)
        .limit(1)
    )
    if lote:
        consulta = consulta.where(Lote.nome == lote)
    if excluir:
        # Itens que o auditor pulou nesta sessao: ficam na fila para os outros.
        consulta = consulta.where(Leitura.id.not_in(excluir))
    if (do_medidor := _do_medidor(medidor)) is not None:
        consulta = consulta.where(do_medidor)
    if nota:
        consulta = consulta.where(Leitura.nota_codigo == nota)
    return consulta


@router.post("/proxima", response_model=LeituraOut)
def proxima(
    db: DB,
    usuario: Auditor,
    lote: str | None = None,
    excluir: Annotated[list[int] | None, Query(max_length=200)] = None,
    fila: FilaSugerida | None = None,
    politica: Politica = None,
    motivo: MotivoTop1 = None,
    sem_sugestao: SemSugestao = False,
    cena: CenaFiltro = None,
    medidor: Medidor = None,
    nota: Annotated[str | None, Query(description="so leituras desta nota")] = None,
) -> LeituraOut:
    """Reserva o proximo item para este usuario por 10 minutos.

    `FOR UPDATE SKIP LOCKED` garante que dois auditores clicando ao mesmo tempo
    recebem itens diferentes. `excluir` recebe os ids pulados na sessao; `fila` restringe
    a uma fila sugerida, na ordem do score dela.
    """
    leitura_id = db.scalar(
        consulta_proxima(
            usuario.id, lote, excluir, fila, politica, motivo, sem_sugestao, cena, medidor, nota
        )
    )
    if leitura_id is None:
        db.rollback()
        raise HTTPException(status.HTTP_404_NOT_FOUND, "fila vazia")

    leitura = db.get(Leitura, leitura_id)
    leitura.reservado_por = usuario.id
    leitura.reservado_ate = _agora() + RESERVA
    db.commit()
    return leitura_completa(db, carregar_leitura(db, leitura_id))


@router.post("/{leitura_id}/liberar", status_code=status.HTTP_204_NO_CONTENT)
def liberar(leitura_id: int, db: DB, usuario: Auditor) -> None:
    """Devolve a reserva do proprio usuario ("pular"). Reserva alheia nao e tocada.

    Com lock de linha: se a reserva venceu e outro auditor acabou de pegar o
    item, a checagem de dono acontece ja com a linha travada e nada e apagado.
    """
    leitura = db.scalar(select(Leitura).where(Leitura.id == leitura_id).with_for_update())
    if leitura is None:
        db.rollback()
        raise HTTPException(status.HTTP_404_NOT_FOUND, "leitura nao encontrada")
    if leitura.reservado_por == usuario.id:
        leitura.reservado_por = None
        leitura.reservado_ate = None
    db.commit()


def _validar_motivo(decisao: DecisaoHumana, motivo: MotivoReprovacao | None) -> None:
    if decisao is DecisaoHumana.REPROVADA and motivo is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "reprovacao exige motivo")
    if decisao is DecisaoHumana.APROVADA and motivo is not None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "aprovacao nao leva motivo")


def _disponivel(leitura: Leitura, usuario_id: int) -> bool:
    """Na fila humana e sem reserva ativa de outro analista (a propria vale)."""
    reservada_por_outro = (
        leitura.reservado_por not in (None, usuario_id)
        and leitura.reservado_ate is not None
        and leitura.reservado_ate > _agora()
    )
    return leitura.status_atual == StatusLeitura.FILA_HUMANA and not reservada_por_outro


def _aplicar_decisao(
    db: Session,
    leitura: Leitura,
    usuario: Usuario,
    decisao: DecisaoHumana,
    motivo: MotivoReprovacao | None,
    observacao: str | None,
    em_lote: bool,
    chave_lote: str | None = None,
    tempo_decisao_ms: int | None = None,
) -> RevisaoHumana:
    """Grava a revisao, transiciona, solta a reserva, registra o rotulo de producao e
    sorteia a auditoria, sem commit. A leitura ja esta travada e disponivel."""
    revisao = RevisaoHumana(
        leitura_id=leitura.id,
        usuario_id=usuario.id,
        decisao=decisao.value,
        motivo=motivo.value if motivo else None,
        observacao=observacao,
        em_lote=em_lote,
        fila_sugerida=leitura.fila_sugerida,
        politica_sugestao=leitura.politica_sugestao,
        rodada_sugestao=leitura.rodada_sugestao,
        chave_lote=chave_lote,
        tempo_decisao_ms=tempo_decisao_ms,
        tipo_foto=tipo_foto(leitura.cena_prevista, leitura.fila_sugerida),
    )
    db.add(revisao)

    destino = (
        StatusLeitura.APROVADA_HUMANO
        if decisao is DecisaoHumana.APROVADA
        else StatusLeitura.REPROVADA_HUMANO
    )
    detalhe = {"motivo": revisao.motivo} if revisao.motivo else {}
    if em_lote:
        detalhe["em_lote"] = True
    transicionar(db, leitura, destino, ator=f"usuario:{usuario.id}", detalhe=detalhe or None)
    leitura.reservado_por = None
    leitura.reservado_ate = None
    # Active learning e auditoria amostral (M8), na transacao da decisao: se o rotulo
    # de producao ou a auditoria nao entram, a decisao tambem nao.
    producao.registrar(db, leitura.id, usuario.id, decisao, motivo, revisao_id=revisao.id)
    auditoria.sortear(db, revisao)
    return revisao


@router.post(
    "/{leitura_id}/decisao", response_model=RevisaoOut, status_code=status.HTTP_201_CREATED
)
def decidir(leitura_id: int, dados: DecisaoFilaIn, db: DB, usuario: Auditor) -> RevisaoOut:
    """Motivo em `motivo` (enum gravado) ou em `motivo_analista` (vocabulario v2.2:
    `reflexo`, `foco`, `obstrucao`, `distancia`, `display_apagado`, `outro`).
    `tempo_decisao_ms`: tela ativa da foto carregada ate o clique (painel de operacao)."""
    _validar_motivo(dados.decisao, dados.motivo)

    leitura = db.scalar(select(Leitura).where(Leitura.id == leitura_id).with_for_update())
    if leitura is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, LEITURA_NAO_ENCONTRADA)
    if not _disponivel(leitura, usuario.id):
        # Texto constante para "ja decidida", "reabriu na maquina" e "reservada por
        # outro": ecoar o status entregaria a decisao a um segundo revisor (M8).
        raise HTTPException(status.HTTP_409_CONFLICT, ITEM_INDISPONIVEL)

    try:
        revisao = _aplicar_decisao(
            db,
            leitura,
            usuario,
            dados.decisao,
            dados.motivo,
            dados.observacao,
            em_lote=False,
            tempo_decisao_ms=tempo_unitario(dados.tempo_decisao_ms),
        )
        db.commit()
    except IntegrityError as erro:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, ITEM_INDISPONIVEL) from erro
    db.refresh(revisao)
    return RevisaoOut.model_validate(revisao)


DECIDIDA_HUMANO = (StatusLeitura.APROVADA_HUMANO.value, StatusLeitura.REPROVADA_HUMANO.value)


def _recusa(
    leitura_id: int,
    recusa: str,
    erro: str,
    gravada: tuple[str, str | None] | None = None,
    pedida: tuple[str, str | None] | None = None,
) -> DecisaoLoteItemOut:
    """`gravada`/`pedida`: (decisao, motivo gravado) do analista no item e do lote."""
    extra = {}
    if gravada is not None:
        decisao, motivo = gravada
        extra = {
            "decisao_gravada": decisao,
            "motivo_gravado": (
                MOTIVO_REPROVACAO_PARA_ANALISTA[MotivoReprovacao(motivo)] if motivo else None
            ),
            "difere_do_pedido": gravada != pedida,
        }
    return DecisaoLoteItemOut(id=leitura_id, ok=False, erro=erro, recusa=recusa, **extra)


@router.post("/decisao-lote", response_model=DecisaoLoteOut)
def decidir_em_lote(dados: DecisaoLoteIn, db: DB, usuario: Auditor) -> DecisaoLoteOut:
    """A mesma decisao para ate 200 leituras, num clique do analista.

    Cada id e conferido como na decisao unitaria (na fila humana e sem reserva ativa de
    outro analista) e decidido num savepoint proprio: um item recusado nao derruba os
    outros. Cada aceito ganha a sua `RevisaoHumana` (`em_lote = true`), a transicao, o
    rotulo de producao e o sorteio de auditoria, como na unitaria; tudo num commit so.
    As leituras sao travadas em ordem de id (dois lotes concorrentes nao se travam em
    ciclo); a resposta volta na ordem pedida.

    Recusas (`recusa`): `nao_encontrada`; `fila_mudou` (com `fila`, a fila sugerida atual
    do item e outra: o recalculo mudou a sugestao depois da listagem); `ja_decidida_por_voce`
    (o proprio analista ja decidiu o item: reenvio); `indisponivel` (texto constante da
    unitaria, para decidida por outro, reservada por outro ou fora da fila). Com
    `chave_idempotencia`, o item que este analista ja decidiu com a mesma chave volta
    `ok=true` com a revisao gravada, se a decisao e o motivo forem os mesmos; senao,
    `chave_com_outra_decisao`. `tempo_lote_ms` dividido pelos itens aceitos e o
    tempo gravado em cada revisao aceita (painel de operacao). Reenvio CONCORRENTE com a mesma
    chave: a segunda requisicao nao ve as revisoes da primeira antes do commit dela; espera o
    lock da leitura e responde `ja_decidida_por_voce` para esses itens. Nunca ha dupla
    decisao (o lock da leitura e a checagem de status garantem)."""
    _validar_motivo(dados.decisao, dados.motivo)
    chave = dados.chave_idempotencia
    ja_gravadas: dict[int, tuple[int, str, str | None]] = {}
    if chave is not None:
        ja_gravadas = {
            lid: (rid, decisao, motivo)
            for lid, rid, decisao, motivo in db.execute(
                select(
                    RevisaoHumana.leitura_id,
                    RevisaoHumana.id,
                    RevisaoHumana.decisao,
                    RevisaoHumana.motivo,
                ).where(
                    RevisaoHumana.usuario_id == usuario.id,
                    RevisaoHumana.chave_lote == chave,
                    RevisaoHumana.leitura_id.in_(dados.ids),
                )
            )
        }
    pedida = (dados.decisao.value, dados.motivo.value if dados.motivo else None)
    aceitas_agora: list[RevisaoHumana] = []
    resultado: dict[int, DecisaoLoteItemOut] = {}
    for leitura_id in sorted(dados.ids):
        if leitura_id in ja_gravadas:
            revisao_id, *gravada = ja_gravadas[leitura_id]
            if tuple(gravada) != pedida:
                resultado[leitura_id] = _recusa(
                    leitura_id,
                    "chave_com_outra_decisao",
                    CHAVE_COM_OUTRA_DECISAO,
                    tuple(gravada),
                    pedida,
                )
            else:
                resultado[leitura_id] = DecisaoLoteItemOut(
                    id=leitura_id, ok=True, revisao_id=revisao_id
                )
            continue
        leitura = db.scalar(select(Leitura).where(Leitura.id == leitura_id).with_for_update())
        if leitura is None:
            resultado[leitura_id] = _recusa(leitura_id, "nao_encontrada", LEITURA_NAO_ENCONTRADA)
            continue
        minha = (
            db.execute(
                select(RevisaoHumana.decisao, RevisaoHumana.motivo)
                .where(
                    RevisaoHumana.leitura_id == leitura.id,
                    RevisaoHumana.usuario_id == usuario.id,
                )
                .order_by(RevisaoHumana.id.desc())
                .limit(1)
            ).first()
            if leitura.status_atual in DECIDIDA_HUMANO
            else None
        )
        if minha is not None:
            resultado[leitura_id] = _recusa(
                leitura_id, "ja_decidida_por_voce", JA_DECIDIDA_POR_VOCE, tuple(minha), pedida
            )
            continue
        if not _disponivel(leitura, usuario.id):
            resultado[leitura_id] = _recusa(leitura_id, "indisponivel", ITEM_INDISPONIVEL)
            continue
        if dados.fila is not None and leitura.fila_sugerida != dados.fila.value:
            resultado[leitura_id] = _recusa(leitura_id, "fila_mudou", FILA_MUDOU)
            continue
        try:
            with db.begin_nested():
                revisao = _aplicar_decisao(
                    db,
                    leitura,
                    usuario,
                    dados.decisao,
                    dados.motivo,
                    dados.observacao,
                    em_lote=True,
                    chave_lote=chave,
                )
        except IntegrityError:
            db.expire(leitura)
            resultado[leitura_id] = _recusa(leitura_id, "indisponivel", ITEM_INDISPONIVEL)
            continue
        aceitas_agora.append(revisao)
        resultado[leitura_id] = DecisaoLoteItemOut(id=leitura_id, ok=True, revisao_id=revisao.id)
    # Tempo por foto: o do lote dividido pelos itens ACEITOS nesta requisicao.
    por_foto = tempo_lote_por_foto(dados.tempo_lote_ms, len(aceitas_agora))
    for revisao in aceitas_agora:
        revisao.tempo_decisao_ms = por_foto
    db.commit()
    itens = [resultado[i] for i in dados.ids]
    aceitas = sum(i.ok for i in itens)
    return DecisaoLoteOut(
        decisao=dados.decisao, aceitas=aceitas, recusadas=len(itens) - aceitas, itens=itens
    )
