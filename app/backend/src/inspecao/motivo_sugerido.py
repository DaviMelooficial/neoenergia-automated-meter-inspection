"""Quando o motivo sugerido pela maquina tem significado: a regra unica, em Python e em SQL.

Contrato do `qualidade@v2.json` (`filas.motivo`): na v3 o motivo so tem significado para
foto com display E prevista ilegivel. Na pratica:

- politica com cena (`do_contrato`: a v3), cena prevista diferente de `sem_display` e fila
  sugerida em `sugere_reprovar` ou `atencao`. Em `confirmar_leitura` o modelo preve a foto
  legivel; em `sem_display` nao ha display para ter reflexo, foco etc.;
- politicas legadas (v0 a v2): sem cena no sentido da v3, o motivo vale como sempre valeu.

Quem usa: o filtro `motivo=` e `filas[].motivos` da fila humana, o top-k de motivo de
`/metricas/sugestao` e o campo `motivo_com_significado` da leitura (que o front le; ele
tambem decide "Sem display" so com `motivo_com_significado = false`, isto e, politica com
cena). `filas[].cenas` e o filtro `cena=` valem so para politica com cena
(`politica_tem_cena_sql`).
"""

from sqlalchemy import and_, or_
from sqlalchemy.sql.elements import ColumnElement

from inspecao.enums import CenaPrevista, FilaSugerida
from inspecao.inference.politica import POLITICAS

# Politicas que preveem cena (as `do_contrato`: a v3).
POLITICAS_COM_CENA: tuple[str, ...] = tuple(v for v, p in POLITICAS.items() if p.do_contrato)
# Filas em que a v3 preve a foto ilegivel: so nelas o motivo sugerido diz algo.
FILAS_COM_MOTIVO: tuple[str, ...] = (
    FilaSugerida.SUGERE_REPROVAR.value,
    FilaSugerida.ATENCAO.value,
)


def motivo_tem_significado(politica: str | None, cena: str | None, fila: str | None) -> bool:
    if politica not in POLITICAS_COM_CENA:
        return True
    return cena != CenaPrevista.SEM_DISPLAY.value and fila in FILAS_COM_MOTIVO


def politica_tem_cena_sql(politica) -> ColumnElement[bool]:
    """Sugestao de politica que preve cena no vocabulario da v3 (`cenas`, filtro `cena=`).
    A v1 tambem grava cena, mas em outro vocabulario: fica de fora."""
    return politica.in_(POLITICAS_COM_CENA)


def motivo_tem_significado_sql(politica, cena, fila) -> ColumnElement[bool]:
    """A mesma regra sobre colunas (ex.: `Leitura.politica_sugestao`, `.cena_prevista`,
    `.fila_sugerida`). Null-safe: politica nula conta como legada; cena nula, com display."""
    return or_(
        politica.is_(None),
        politica.not_in(POLITICAS_COM_CENA),
        and_(
            or_(cena.is_(None), cena != CenaPrevista.SEM_DISPLAY.value),
            fila.in_(FILAS_COM_MOTIVO),
        ),
    )
