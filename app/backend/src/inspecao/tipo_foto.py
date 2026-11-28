"""Tipo de foto para o tempo de decisao (painel de operacao): o estrato da referencia de tempo.

- `sem_display`: cena prevista sem display (so a politica com cena, a v3, grava esse valor);
- `legivel`: fila sugerida `confirmar_leitura` (o modelo preve a foto legivel);
- `ilegivel`: fila `sugere_reprovar` ou `atencao` com display;
- nulo: `sem_foto` e leitura sem fila sugerida (sem referencia: ficam fora da conta).

Gravado na revisao no momento da decisao (`revisoes_humanas.tipo_foto`): um recalculo da
sugestao depois nao muda o passado.
"""

from enum import StrEnum


class TipoFoto(StrEnum):
    SEM_DISPLAY = "sem_display"
    ILEGIVEL = "ilegivel"
    LEGIVEL = "legivel"


def tipo_foto(cena_prevista: str | None, fila_sugerida: str | None) -> TipoFoto | None:
    if fila_sugerida in (None, "sem_foto"):
        return None
    if cena_prevista == "sem_display":
        return TipoFoto.SEM_DISPLAY
    if fila_sugerida == "confirmar_leitura":
        return TipoFoto.LEGIVEL
    if fila_sugerida in ("sugere_reprovar", "atencao"):
        return TipoFoto.ILEGIVEL
    return None
