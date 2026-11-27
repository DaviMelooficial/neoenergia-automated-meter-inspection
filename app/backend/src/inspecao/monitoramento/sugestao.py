"""Concordancia sugestao da maquina x decisao do analista, por fila sugerida (solucao v2).

Substitui, como medida da maquina, o erro das decisoes automaticas (que deixaram de
existir): a maquina so sugere a fila, e cada decisao do analista grava a fila e a politica
que estavam sugeridas (`revisoes_humanas.fila_sugerida`, `politica_sugestao`).

Separacoes, para o numero nao se medir sozinho:
- unitaria x lote: o numero principal e o da decisao UNITARIA. Aprovar em lote a fila
  `confirmar_leitura` concorda por construcao; o lote aparece a parte (`filas_lote`);
- por politica: as sugestoes da v3 nao se misturam com as das politicas antigas (as
  rejeicoes convertidas pela migracao e qualquer recalculo com v1/v2), em `por_politica`
  ou com o filtro `politica`.

Por fila:
- `concordancia`: em `sugere_reprovar`, a fracao reprovada; em `confirmar_leitura`, a
  aprovada; `atencao` e `sem_foto` nao sugerem lado (nula);
- `motivo_top1` / `motivo_top2` (amplo): entre as reprovadas com motivo sugerido, a fracao
  em que o motivo do analista (traduzido para o v2.2) e o 1o, ou um dos 2 primeiros, da
  maquina. Conta no denominador reprovacoes que o modelo nao sabe nomear;
- `motivo_top1_modelo` / `motivo_top2_modelo`: o mesmo, so com o vocabulario do modelo
  (reflexo, foco, obstrucao, distancia). Saem do denominador as reprovacoes por `outro` e
  `display_apagado` e as leituras com cena prevista `sem_display` (sem display, o motivo do
  modelo e so informativo).
O motivo e a cena sugeridos ficam na leitura e nao mudam depois da decisao (decisao humana
nunca e reaberta). So decisoes de contas reais (`contas_teste`). Decisao sem fila gravada
(anterior a solucao v2) fica de fora.
"""

from collections.abc import Sequence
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
from inspecao.inference.politica import MOTIVOS_V2
from inspecao.models import Leitura, RevisaoHumana

LADO_SUGERIDO: dict[FilaSugerida, DecisaoHumana] = {
    FilaSugerida.SUGERE_REPROVAR: DecisaoHumana.REPROVADA,
    FilaSugerida.CONFIRMAR_LEITURA: DecisaoHumana.APROVADA,
}
SEM_DISPLAY = "sem_display"


def _fracao(n: int, d: int) -> float | None:
    return n / d if d else None


def _topk(linhas: Sequence, so_do_modelo: bool) -> tuple[int, int, int]:
    """(denominador, acertos no top-1, acertos no top-2) entre as reprovadas."""
    n = top1 = top2 = 0
    for linha in linhas:
        if linha.decisao != DecisaoHumana.REPROVADA.value or not linha.sugerido:
            continue
        if linha.motivo is None:
            continue
        do_analista = MOTIVO_REPROVACAO_PARA_ANALISTA[MotivoReprovacao(linha.motivo)].value
        if so_do_modelo and (do_analista not in MOTIVOS_V2 or linha.cena == SEM_DISPLAY):
            continue
        n += 1
        ordem = [s.get("motivo") for s in linha.sugerido]
        top1 += ordem[:1] == [do_analista]
        top2 += do_analista in ordem[:2]
    return n, top1, top2


def _por_fila(linhas: Sequence) -> list[dict[str, Any]]:
    filas = []
    for fila in FilaSugerida:
        da_fila = [x for x in linhas if x.fila == fila.value]
        aprovadas = sum(x.decisao == DecisaoHumana.APROVADA.value for x in da_fila)
        lado = LADO_SUGERIDO.get(fila)
        concordam = sum(x.decisao == lado.value for x in da_fila) if lado else 0
        n, t1, t2 = _topk(da_fila, so_do_modelo=False)
        nm, t1m, t2m = _topk(da_fila, so_do_modelo=True)
        filas.append(
            {
                "fila": fila,
                "decididas": len(da_fila),
                "aprovadas": aprovadas,
                "reprovadas": len(da_fila) - aprovadas,
                "em_lote": sum(bool(x.em_lote) for x in da_fila),
                "concordancia": _fracao(concordam, len(da_fila)) if lado else None,
                "reprovadas_com_motivo_sugerido": n,
                "motivo_top1": _fracao(t1, n),
                "motivo_top2": _fracao(t2, n),
                "reprovadas_com_motivo_do_modelo": nm,
                "motivo_top1_modelo": _fracao(t1m, nm),
                "motivo_top2_modelo": _fracao(t2m, nm),
            }
        )
    return filas


def _blocos(linhas: Sequence) -> dict[str, Any]:
    unitarias = [x for x in linhas if not x.em_lote]
    em_lote = [x for x in linhas if x.em_lote]
    return {
        "decididas": len(unitarias),
        "filas": _por_fila(unitarias),
        "decididas_em_lote": len(em_lote),
        "filas_lote": _por_fila(em_lote),
    }


def concordancia_por_fila(db: Session, politica: str | None = None) -> dict[str, Any]:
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
        .where(RevisaoHumana.fila_sugerida.is_not(None), usuario_real(RevisaoHumana.usuario_id))
    )
    if politica is not None:
        consulta = consulta.where(RevisaoHumana.politica_sugestao == politica)
    linhas = db.execute(consulta).all()
    politicas = sorted({x.politica for x in linhas}, key=lambda p: (p is None, p or ""))
    por_politica = [
        {"politica": p} | _blocos([x for x in linhas if x.politica == p]) for p in politicas
    ]
    return {"politica": politica, "por_politica": por_politica} | _blocos(linhas)
