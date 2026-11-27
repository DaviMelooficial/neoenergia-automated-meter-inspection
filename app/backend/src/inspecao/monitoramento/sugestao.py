"""Concordancia sugestao da maquina x decisao do analista, por fila sugerida (solucao v2).

Substitui, como medida da maquina, o erro das decisoes automaticas (que deixaram de
existir): a maquina so sugere a fila, e cada decisao do analista grava a fila que estava
sugerida (`revisoes_humanas.fila_sugerida`). Por fila:
- `concordancia`: em `sugere_reprovar`, a fracao que o analista reprovou; em
  `confirmar_leitura`, a fracao que aprovou; `atencao` e `sem_foto` nao sugerem lado
  (nula);
- `motivo_top1` / `motivo_top2`: entre as reprovadas cuja leitura tinha motivo sugerido,
  a fracao em que o motivo do analista (traduzido para o v2.2) e o primeiro da maquina,
  ou um dos dois primeiros. O motivo sugerido fica gravado na leitura e nao muda depois
  da decisao (decisao humana nunca e reaberta).
So decisoes de contas reais (`contas_teste`). Decisao sem fila gravada (anterior a solucao
v2) fica de fora.
"""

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
from inspecao.models import Leitura, RevisaoHumana

LADO_SUGERIDO: dict[FilaSugerida, DecisaoHumana] = {
    FilaSugerida.SUGERE_REPROVAR: DecisaoHumana.REPROVADA,
    FilaSugerida.CONFIRMAR_LEITURA: DecisaoHumana.APROVADA,
}


def _fracao(n: int, d: int) -> float | None:
    return n / d if d else None


def concordancia_por_fila(db: Session) -> dict[str, Any]:
    linhas = db.execute(
        select(
            RevisaoHumana.fila_sugerida,
            RevisaoHumana.decisao,
            RevisaoHumana.motivo,
            RevisaoHumana.em_lote,
            Leitura.motivo_sugerido,
        )
        .join(Leitura, Leitura.id == RevisaoHumana.leitura_id)
        .where(RevisaoHumana.fila_sugerida.is_not(None), usuario_real(RevisaoHumana.usuario_id))
    ).all()
    filas = []
    for fila in FilaSugerida:
        da_fila = [linha for linha in linhas if linha[0] == fila.value]
        aprovadas = sum(d == DecisaoHumana.APROVADA.value for _, d, *_ in da_fila)
        reprovadas = len(da_fila) - aprovadas
        lado = LADO_SUGERIDO.get(fila)
        concordam = sum(d == lado.value for _, d, *_ in da_fila) if lado else 0
        top1 = top2 = com_motivo = 0
        for _, decisao, motivo, _lote, sugerido in da_fila:
            if decisao != DecisaoHumana.REPROVADA.value or not sugerido or motivo is None:
                continue
            com_motivo += 1
            do_analista = MOTIVO_REPROVACAO_PARA_ANALISTA[MotivoReprovacao(motivo)].value
            ordem = [s.get("motivo") for s in sugerido]
            top1 += ordem[:1] == [do_analista]
            top2 += do_analista in ordem[:2]
        filas.append(
            {
                "fila": fila,
                "decididas": len(da_fila),
                "aprovadas": aprovadas,
                "reprovadas": reprovadas,
                "em_lote": sum(bool(linha[3]) for linha in da_fila),
                "concordancia": _fracao(concordam, len(da_fila)) if lado else None,
                "reprovadas_com_motivo_sugerido": com_motivo,
                "motivo_top1": _fracao(top1, com_motivo),
                "motivo_top2": _fracao(top2, com_motivo),
            }
        )
    return {"decididas": len(linhas), "filas": filas}
