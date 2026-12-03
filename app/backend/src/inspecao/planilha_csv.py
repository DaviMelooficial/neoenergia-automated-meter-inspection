"""CSV para o Excel em pt-BR, no padrao da exportacao de decisoes (`routers.exportacoes`):
`;`, UTF-8 com BOM e protecao de formula (`_seguro`). Usado pelas exportacoes da leva B
(Consulta, Quarentena)."""

import csv
import io
from collections.abc import Iterable, Iterator
from datetime import datetime
from typing import Any

from fastapi.responses import StreamingResponse

from inspecao.auditoria import RECIFE
from inspecao.routers.exportacoes import FORMATO_DATA, _seguro

LOTE_LINHAS = 1000


def _texto(valor: Any) -> Any:
    if isinstance(valor, datetime):
        return valor.astimezone(RECIFE).strftime(FORMATO_DATA)
    if isinstance(valor, bool):
        return "sim" if valor else "não"
    if valor is None:
        return ""
    return _seguro(valor)


def em_partes(colunas: list[str], linhas: Iterable[list[Any]]) -> Iterator[bytes]:
    buffer = io.StringIO()
    escritor = csv.writer(buffer, delimiter=";", lineterminator="\r\n")
    escritor.writerow(colunas)
    yield "﻿".encode() + buffer.getvalue().encode()
    buffer.seek(0)
    buffer.truncate()
    for i, linha in enumerate(linhas, start=1):
        escritor.writerow([_texto(v) for v in linha])
        if i % LOTE_LINHAS == 0:
            yield buffer.getvalue().encode()
            buffer.seek(0)
            buffer.truncate()
    if buffer.tell():
        yield buffer.getvalue().encode()


def resposta(nome: str, colunas: list[str], linhas: Iterable[list[Any]]) -> StreamingResponse:
    return StreamingResponse(
        em_partes(colunas, linhas),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{nome}"'},
    )
