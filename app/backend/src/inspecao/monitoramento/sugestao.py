"""Concordancia sugestao da maquina x decisao do analista, por fila sugerida (solucao v2).

Substitui, como medida da maquina, o erro das decisoes automaticas (que deixaram de
existir): a maquina so sugere a fila, e cada decisao do analista grava a fila e a politica
que estavam sugeridas (`revisoes_humanas.fila_sugerida`, `politica_sugestao`).

Separacoes, para o numero nao se medir sozinho:
- unitaria x lote: o numero principal e o da decisao UNITARIA. Aprovar em lote a fila
  `confirmar_leitura` concorda por construcao; o lote aparece a parte (`filas_lote`);
- por politica: o topo (`decididas`/`filas`) e de UMA politica, a pedida ou, sem filtro, a
  vigente (a do detector configurado). As outras (as rejeicoes convertidas pela migracao,
  qualquer recalculo com v1/v2) so aparecem em `por_politica`, que traz todas.

Por fila:
- `concordancia`: em `sugere_reprovar`, a fracao reprovada; em `confirmar_leitura`, a
  aprovada; `atencao` e `sem_foto` nao sugerem lado (nula);
- `motivo_top1` / `motivo_top2` (amplo): entre as reprovadas com motivo sugerido COM
  SIGNIFICADO (`inspecao.motivo_sugerido`: na v3, foto com display em `sugere_reprovar` ou
  `atencao`; nas legadas, todas), a fracao em que o motivo do analista (traduzido para o
  v2.2) e o 1o, ou um dos 2 primeiros, da maquina. Conta no denominador reprovacoes que o
  modelo nao sabe nomear (`outro`, `display_apagado`);
- `reprovadas_motivo_sem_significado`: as reprovadas com motivo sugerido que a regra tira
  do denominador (na v3; nulo nas legadas), para o numero nao sumir em silencio;
- `motivo_top1_modelo` / `motivo_top2_modelo`: o mesmo do amplo, so com o vocabulario do
  modelo (reflexo, foco, obstrucao, distancia): saem tambem as reprovacoes por `outro` e
  `display_apagado`. So existe para politica com cabeca de motivo (`do_contrato`, a v3):
  nas outras o motivo sugerido vem das classes de defeito e o campo fica nulo.
O motivo e a cena sugeridos ficam na leitura e nao mudam depois da decisao (decisao humana
nunca e reaberta). So decisoes de contas reais (`contas_teste`). Decisao sem fila gravada
(anterior a solucao v2) fica de fora.
"""

from collections.abc import Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from inspecao.contas_teste import usuario_real
from inspecao.enums import (
    MOTIVO_REPROVACAO_PARA_ANALISTA,
    DecisaoHumana,
    FilaSugerida,
    MotivoReprovacao,
)
from inspecao.estados import revisao_substituida
from inspecao.inference import politica as politica_mod
from inspecao.inference.politica import MOTIVOS_V2
from inspecao.models import Leitura, RevisaoHumana
from inspecao.motivo_sugerido import motivo_tem_significado

LADO_SUGERIDO: dict[FilaSugerida, DecisaoHumana] = {
    FilaSugerida.SUGERE_REPROVAR: DecisaoHumana.REPROVADA,
    FilaSugerida.CONFIRMAR_LEITURA: DecisaoHumana.APROVADA,
}


def _fracao(n: int, d: int) -> float | None:
    return n / d if d else None


def _reprovada_com_sugestao(linha) -> bool:
    return (
        linha.decisao == DecisaoHumana.REPROVADA.value
        and bool(linha.sugerido)
        and linha.motivo is not None
    )


def _sem_significado(linhas: Sequence) -> int:
    """Reprovadas com motivo sugerido que a regra (`motivo_sugerido`) tira do top-k."""
    return sum(
        _reprovada_com_sugestao(x) and not motivo_tem_significado(x.politica, x.cena, x.fila)
        for x in linhas
    )


def _topk(linhas: Sequence, so_do_modelo: bool) -> tuple[int, int, int]:
    """(denominador, acertos no top-1, acertos no top-2) entre as reprovadas cujo motivo
    sugerido tem significado (`inspecao.motivo_sugerido`)."""
    n = top1 = top2 = 0
    for linha in linhas:
        if not _reprovada_com_sugestao(linha):
            continue
        if not motivo_tem_significado(linha.politica, linha.cena, linha.fila):
            continue
        do_analista = MOTIVO_REPROVACAO_PARA_ANALISTA[MotivoReprovacao(linha.motivo)].value
        if so_do_modelo and do_analista not in MOTIVOS_V2:
            continue
        n += 1
        ordem = [s.get("motivo") for s in linha.sugerido]
        top1 += ordem[:1] == [do_analista]
        top2 += do_analista in ordem[:2]
    return n, top1, top2


def _tem_cabeca_de_motivo(politica: str | None) -> bool:
    registrada = politica_mod.POLITICAS.get(politica or "")
    return registrada is not None and registrada.do_contrato


def _por_fila(linhas: Sequence, do_modelo: bool) -> list[dict[str, Any]]:
    filas = []
    for fila in FilaSugerida:
        da_fila = [x for x in linhas if x.fila == fila.value]
        aprovadas = sum(x.decisao == DecisaoHumana.APROVADA.value for x in da_fila)
        lado = LADO_SUGERIDO.get(fila)
        concordam = sum(x.decisao == lado.value for x in da_fila) if lado else 0
        n, t1, t2 = _topk(da_fila, so_do_modelo=False)
        nm, t1m, t2m = _topk(da_fila, so_do_modelo=True) if do_modelo else (None, 0, 0)
        filas.append(
            {
                "fila": fila,
                "decididas": len(da_fila),
                "aprovadas": aprovadas,
                "reprovadas": len(da_fila) - aprovadas,
                "em_lote": sum(bool(x.em_lote) for x in da_fila),
                "concordancia": _fracao(concordam, len(da_fila)) if lado else None,
                "reprovadas_com_motivo_sugerido": n,
                "reprovadas_motivo_sem_significado": _sem_significado(da_fila)
                if do_modelo
                else None,
                "motivo_top1": _fracao(t1, n),
                "motivo_top2": _fracao(t2, n),
                "reprovadas_com_motivo_do_modelo": nm,
                "motivo_top1_modelo": _fracao(t1m, nm) if do_modelo else None,
                "motivo_top2_modelo": _fracao(t2m, nm) if do_modelo else None,
            }
        )
    return filas


def _blocos(linhas: Sequence, politica: str | None) -> dict[str, Any]:
    do_modelo = _tem_cabeca_de_motivo(politica)
    unitarias = [x for x in linhas if not x.em_lote and x.politica == politica]
    em_lote = [x for x in linhas if x.em_lote and x.politica == politica]
    return {
        "decididas": len(unitarias),
        "filas": _por_fila(unitarias, do_modelo),
        "decididas_em_lote": len(em_lote),
        "filas_lote": _por_fila(em_lote, do_modelo),
    }


def politicas_com_decisao(db: Session) -> list[str]:
    """As politicas com decisao de conta real sobre fila sugerida (as de `por_politica`), da
    mais nova para a mais antiga. Sem politica vigente, e a lista da consulta historica."""
    versoes = db.scalars(
        select(RevisaoHumana.politica_sugestao)
        .where(
            RevisaoHumana.fila_sugerida.is_not(None),
            RevisaoHumana.politica_sugestao.is_not(None),
            usuario_real(RevisaoHumana.usuario_id),
            ~revisao_substituida(RevisaoHumana.id, RevisaoHumana.leitura_id),
        )
        .distinct()
    ).all()
    return sorted(versoes, key=politica_mod.ordem_da_versao)


def concordancia_por_fila(
    db: Session, politica: str, de: datetime | None = None, ate: datetime | None = None
) -> dict[str, Any]:
    """Topo: so a `politica` (quem chama passa a pedida ou a vigente). `por_politica`:
    todas, inclusive a do topo. `de`/`ate` (instantes, ate exclusivo): so as decisoes do
    periodo."""
    consulta = (
        select(
            RevisaoHumana.fila_sugerida.label("fila"),
            RevisaoHumana.politica_sugestao.label("politica"),
            RevisaoHumana.decisao,
            RevisaoHumana.motivo,
            RevisaoHumana.em_lote,
            Leitura.motivo_sugerido.label("sugerido"),
            Leitura.cena_prevista.label("cena"),
        )
        .join(Leitura, Leitura.id == RevisaoHumana.leitura_id)
        .where(
            RevisaoHumana.fila_sugerida.is_not(None),
            usuario_real(RevisaoHumana.usuario_id),
            # decisao reaberta ou desfeita: a vigente e a nova (leva B)
            ~revisao_substituida(RevisaoHumana.id, RevisaoHumana.leitura_id),
        )
    )
    if de is not None:
        consulta = consulta.where(RevisaoHumana.criado_em >= de)
    if ate is not None:
        consulta = consulta.where(RevisaoHumana.criado_em < ate)
    linhas = db.execute(consulta).all()
    politicas = sorted({x.politica for x in linhas}, key=politica_mod.ordem_da_versao)
    por_politica = [{"politica": p} | _blocos(linhas, p) for p in politicas]
    return {"politica": politica, "por_politica": por_politica} | _blocos(linhas, politica)
