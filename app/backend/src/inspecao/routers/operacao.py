"""Lotes, leituras, fotos e ingestao."""

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from inspecao import lotes as lotes_mod
from inspecao import trilha
from inspecao.auth.deps import Admin, Auditor
from inspecao.config import get_settings
from inspecao.consulta import tem_auditoria_pendente
from inspecao.db import get_db
from inspecao.enums import AcaoAdmin, Papel, StatusJob, StatusLeitura, TipoJob
from inspecao.ingest.batch import LoteComDecisoes, perdas_do_reprocessamento
from inspecao.ingest.parser import normalizar_codigo
from inspecao.jobs import fila
from inspecao.models import Foto, Job, Leitura, Lote, NotaOcorrencia, Quarentena, Usuario
from inspecao.motivo_sugerido import motivo_tem_significado
from inspecao.rotulagem.servico import eh_admin
from inspecao.schemas import (
    FotoOut,
    IngestBatchIn,
    JobOut,
    LeituraOut,
    LeituraResumoOut,
    LoteOut,
    NotaOut,
)
from inspecao.storage.local import LocalFileStorage

router = APIRouter(tags=["operacao"])
DB = Annotated[Session, Depends(get_db)]


def foto_para_saida(foto: Foto) -> FotoOut:
    return FotoOut(
        id=foto.id,
        nome_arquivo=foto.nome_arquivo,
        sequencia=foto.sequencia,
        principal=foto.principal,
        largura=foto.largura,
        altura=foto.altura,
        bytes=foto.bytes,
        url=f"/api/fotos/{foto.id}/arquivo",
    )


def leitura_resumo(leitura: Leitura) -> LeituraResumoOut:
    principal = next((f for f in leitura.fotos if f.principal), None)
    return LeituraResumoOut(
        id=leitura.id,
        lote=leitura.lote.nome,
        linha_csv=leitura.linha_csv,
        medidores=[m.numero for m in sorted(leitura.medidores, key=lambda m: m.ordem)],
        posicao_lida=leitura.posicao_lida,
        nota_codigo=leitura.nota_codigo,
        status_atual=leitura.status_atual,
        foto_principal=foto_para_saida(principal) if principal else None,
        reservado_por=leitura.reservado_por,
        reservado_ate=leitura.reservado_ate,
        criado_em=leitura.criado_em,
        fila_sugerida=leitura.fila_sugerida,
        p_reprovar=leitura.p_reprovar,
        motivo_sugerido=leitura.motivo_sugerido,
        cena_prevista=leitura.cena_prevista,
        politica_sugestao=leitura.politica_sugestao,
        rodada_sugestao=leitura.rodada_sugestao,
        motivo_com_significado=(
            motivo_tem_significado(
                leitura.politica_sugestao, leitura.cena_prevista, leitura.fila_sugerida
            )
            if leitura.fila_sugerida
            else None
        ),
    )


def carregar_leitura(db: Session, leitura_id: int) -> Leitura:
    leitura = db.scalar(
        select(Leitura)
        .where(Leitura.id == leitura_id)
        .options(
            selectinload(Leitura.lote),
            selectinload(Leitura.medidores),
            selectinload(Leitura.fotos).selectinload(Foto.inferencias),
            selectinload(Leitura.historico),
            selectinload(Leitura.revisoes),
        )
    )
    if leitura is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "leitura nao encontrada")
    return leitura


def leitura_completa(db: Session, leitura: Leitura) -> LeituraOut:
    resumo = leitura_resumo(leitura)
    # O codigo gravado pode ser anterior a normalizacao (" t 111"): busca pela forma canonica.
    nota = (
        db.get(NotaOcorrencia, normalizar_codigo(leitura.nota_codigo))
        if leitura.nota_codigo
        else None
    )
    quarentena = db.scalars(
        select(Quarentena).where(Quarentena.leitura_id == leitura.id).order_by(Quarentena.id)
    ).all()
    return LeituraOut(
        **resumo.model_dump(),
        nota=NotaOut.model_validate(nota) if nota else None,
        fotos=[foto_para_saida(f) for f in sorted(leitura.fotos, key=lambda f: f.sequencia)],
        historico=leitura.historico,
        inferencias=[i for f in leitura.fotos for i in f.inferencias],
        quarentena=quarentena,
        revisoes=leitura.revisoes,
    )


@router.get("/lotes", response_model=list[LoteOut])
def listar_lotes(db: DB, usuario: Auditor) -> list[LoteOut]:
    """Lotes com o processamento da importacao, o andamento da fila (pendentes por fila,
    decididas, % concluido) e o prazo D+1 (mesma regra do painel de operacao)."""
    lotes = db.scalars(select(Lote).order_by(Lote.data_extracao, Lote.nome)).all()
    saida = []
    for lote, calculado in zip(lotes, lotes_mod.resumir(db, lotes, datetime.now(UTC)), strict=True):
        item = lote_out(lote, calculado)
        if not eh_admin(usuario):
            item.por_status = juntar_decididas(item.por_status)
        saida.append(item)
    return saida


def lote_out(lote: Lote, calculado: dict, modelo: type[LoteOut] = LoteOut, **extra) -> LoteOut:
    """O lote do banco com os campos calculados (`lotes.resumir`), validados."""
    return modelo.model_validate(LoteOut.model_validate(lote).model_dump() | calculado | extra)


def juntar_decididas(por_status: dict[str, int]) -> dict[str, int]:
    """Para quem nao e admin, os status finais conferiveis viram uma chave `decidida`: a
    contagem por lote, junto com o lote do item de auditoria, entregaria a decisao
    anterior (lote de uma leitura so, ou diferenca antes e depois de liberar)."""
    saida: dict[str, int] = {}
    for status_, n in por_status.items():
        chave = STATUS_OCULTO if status_ in DECISOES_OCULTAS else status_
        saida[chave] = saida.get(chave, 0) + n
    return saida


# Decisoes que um segundo revisor pode conferir (auditoria amostral, M8): as humanas e as
# da maquina (auto-aprovada, auto-rejeitada / rejeitada na qualidade).
DECISOES_OCULTAS = {
    StatusLeitura.APROVADA_HUMANO.value,
    StatusLeitura.REPROVADA_HUMANO.value,
    StatusLeitura.AUTO_APROVADA.value,
    StatusLeitura.AUTO_REJEITADA.value,
    StatusLeitura.REJEITADA_QUALIDADE.value,
}
STATUS_OCULTO = "decidida"


def ocultar_decisao(
    db: Session, saida: LeituraOut, leitura: Leitura, usuario: Usuario
) -> LeituraOut:
    """Leitura decidida vista por quem nao pode ver a decisao: status vira `decidida`, e saem
    revisoes, historico, inferencias e a sugestao da maquina (os scores entregariam a decisao e
    a origem da maquina).

    Quem ve: o admin, sempre; quem decidiu a leitura; e o supervisor (leva B, decisao do Davi),
    exceto quando a leitura tem auditoria amostral pendente, ate o segundo revisor decidir
    (`consulta.auditoria_pendente`). O supervisor nao audita (so o papel auditor), entao saber
    que ha conferencia nao quebra a cegueira de ninguem.

    Para o papel auditor vale para TODA leitura decidida, em auditoria ou nao: bloquear so as
    que estao em auditoria faria do proprio bloqueio um oraculo de "esta leitura foi sorteada".
    O custo e pequeno: quem nao decidiu nao precisa da decisao para trabalhar.
    """
    autores = {r.usuario_id for r in leitura.revisoes}
    if leitura.status_atual not in DECISOES_OCULTAS or usuario.id in autores or eh_admin(usuario):
        return saida
    if Papel(usuario.papel) is Papel.SUPERVISOR and not tem_auditoria_pendente(db, leitura.id):
        return saida
    oculto = {"status_atual": STATUS_OCULTO}
    # A sugestao da maquina (solucao v2) e score tambem: sai junto com as inferencias.
    sugestao = {
        "fila_sugerida": None,
        "p_reprovar": None,
        "motivo_sugerido": None,
        "cena_prevista": None,
        "politica_sugestao": None,
        "rodada_sugestao": None,
        "motivo_com_significado": None,
    }
    return saida.model_copy(
        update=oculto | sugestao | {"revisoes": [], "historico": [], "inferencias": []}
    )


@router.get("/leituras/{leitura_id}", response_model=LeituraOut)
def obter_leitura(leitura_id: int, db: DB, usuario: Auditor) -> LeituraOut:
    """Leitura completa; decisao final alheia oculta (ver `ocultar_decisao`)."""
    leitura = carregar_leitura(db, leitura_id)
    return ocultar_decisao(db, leitura_completa(db, leitura), leitura, usuario)


@router.get("/fotos/{foto_id}/arquivo")
def arquivo_da_foto(foto_id: int, db: DB, _: Auditor) -> Response:
    foto = db.get(Foto, foto_id)
    if foto is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "foto nao encontrada")
    try:
        dados = LocalFileStorage().abrir(foto.caminho_storage)
    except FileNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "arquivo ausente do storage") from None
    return Response(
        content=dados,
        media_type="image/jpeg",
        headers={"Cache-Control": "private, max-age=3600", "ETag": f'"{foto.sha256[:16]}"'},
    )


@router.post(
    "/ingest/batch",
    response_model=JobOut,
    status_code=status.HTTP_202_ACCEPTED,
    responses={
        409: {
            "description": "reprocessamento recusado (o lote tem decisoes humanas; `detail` "
            "traz as contagens), arquivos ausentes ou importacao ja em andamento"
        }
    },
)
def disparar_ingestao(dados: IngestBatchIn, db: DB, admin: Admin) -> JobOut:
    """Enfileira a ingestao; quem executa e o worker. Reprocessar um lote ja ingerido apaga
    os dados dele: recusado (409) se houver revisao humana, auditoria decidida ou rotulo, e o
    worker confere de novo antes do DELETE."""
    s = get_settings()
    if not (s.caminho_absoluto(s.ingest_staging_dir) / dados.lote).is_dir():
        raise HTTPException(
            status.HTTP_409_CONFLICT, "os arquivos do lote nao estao no servidor; importe o ZIP"
        )
    lote = db.scalar(select(Lote).where(Lote.nome == dados.lote))
    if lote is not None and dados.reprocessar:
        perdas = perdas_do_reprocessamento(db, lote.id)
        if any(perdas.values()):
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                {
                    "codigo": "lote_com_decisoes",
                    "mensagem": str(LoteComDecisoes(lote.nome, perdas)),
                    **perdas,
                },
            )
    em_andamento = db.scalar(
        select(Job.id).where(
            Job.tipo == TipoJob.INGERIR_LOTE.value,
            Job.payload["lote"].astext == dados.lote,
            Job.status.in_([StatusJob.PENDENTE.value, StatusJob.PROCESSANDO.value]),
        )
    )
    if em_andamento:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "ja ha uma importacao deste lote em andamento"
        )
    job = fila.enfileirar(
        db,
        TipoJob.INGERIR_LOTE,
        {"lote": dados.lote, "reprocessar": dados.reprocessar},
        max_tentativas=1,  # ingestao nao e idempotente no meio: nao repetir as cegas
    )
    trilha.registrar(
        db,
        admin.id,
        AcaoAdmin.LOTE_REPROCESSADO if dados.reprocessar else AcaoAdmin.LOTE_IMPORTADO,
        "lote",
        dados.lote,
        {"job_id": job.id, "origem": "arquivos do servidor"},
    )
    db.commit()
    return JobOut.model_validate(job)


@router.post("/ingest/webhook", status_code=status.HTTP_501_NOT_IMPLEMENTED)
def webhook_desativado(_: Admin) -> dict:
    """Endpoint reservado. Fica desativado ate a integracao com o sistema de campo."""
    return {"detail": "webhook desativado: integracao com o sistema de campo ainda nao negociada"}
