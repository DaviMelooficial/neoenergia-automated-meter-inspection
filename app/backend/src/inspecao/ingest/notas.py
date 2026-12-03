"""Leitura da planilha de notas de ocorrencia e upsert em notas_ocorrencia.

Planilha: uma aba, 62 linhas (1 cabecalho + 61 codigos), colunas
NOTA | DESCRICAO | NOTA EXIGE FOTO?  com valores SIM ou NAO.
"""

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Any

from openpyxl import load_workbook
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from inspecao.ingest.parser import normalizar_codigo
from inspecao.models import NotaOcorrencia

log = logging.getLogger(__name__)

# Cena esperada por codigo. So os codigos com volume real nos dados receberam
# mapeamento. Ver doc 02 do plano, secao 6.1: todos esperam o display, e e por
# isso que o classificador de cena nao e treinavel com a base atual.
CENA_ESPERADA = {
    "T181": "display_medidor",
    "P111": "display_medidor",
    "L101": "display_medidor",
    "T111": "display_medidor",
    "B111": "display_medidor",
    "L131": "display_medidor",
    "T161": "display_medidor",
    "M141": "display_medidor",
}


@dataclass(slots=True)
class NotaPlanilha:
    codigo: str
    descricao: str
    exige_foto: bool


class PlanilhaInvalida(ValueError):
    """A planilha nao tem o formato NOTA | DESCRICAO | NOTA EXIGE FOTO?. Mensagem para a tela."""


class NotasNaoCarregadas(RuntimeError):
    """Banco sem codigos de ocorrencia e sem a planilha para carregar. Mensagem para a tela."""


# Tamanho maximo do codigo (notas_ocorrencia.codigo e String(10)).
TAMANHO_CODIGO = 10


# NOTA EXIGE FOTO?: so SIM ou NAO (com ou sem acento, sem diferenciar maiusculas). Celula
# vazia ou outro texto e recusado: tratar como NAO tiraria a exigencia de foto em silencio.
_SIM_NAO = {"SIM": True, "NAO": False, "NÃO": False}


def _exige_foto(valor: object, numero: int) -> bool:
    texto = str(valor or "").strip().upper()
    if texto not in _SIM_NAO:
        raise PlanilhaInvalida(
            f"linha {numero}: NOTA EXIGE FOTO? deve ser SIM ou NAO, veio {texto or 'vazio'!r}"
        )
    return _SIM_NAO[texto]


def ler_planilha(origem: Path | IO[bytes]) -> list[NotaPlanilha]:
    """Le a primeira aba. `origem` e o caminho ou o arquivo ja aberto (upload da tela).
    O openpyxl usa o defusedxml (dependencia do backend) para o XML do arquivo enviado.

    Confere o cabecalho (NOTA na primeira coluna, DESCRI... na segunda) e o tamanho do
    codigo: uma planilha trocada por engano nao vira 60 codigos sem sentido."""
    try:
        livro = load_workbook(origem, read_only=True, data_only=True)
    except Exception as erro:  # zip corrompido, nao e xlsx, etc.
        raise PlanilhaInvalida("o arquivo nao e uma planilha Excel (.xlsx) valida") from erro
    try:
        aba = livro[livro.sheetnames[0]]
        linhas = aba.iter_rows(max_col=3, values_only=True)
        cabecalho = [str(c or "").strip().upper() for c in next(linhas, ())]
        if len(cabecalho) < 3 or cabecalho[0] != "NOTA" or not cabecalho[1].startswith("DESCRI"):
            raise PlanilhaInvalida(
                "cabecalho inesperado: a primeira linha deve ser NOTA | DESCRICAO | "
                "NOTA EXIGE FOTO?"
            )
        notas: list[NotaPlanilha] = []
        vistos: set[str] = set()
        for numero, (codigo, descricao, exige) in enumerate(linhas, start=2):
            if not codigo:
                continue
            # A mesma normalizacao do CSV (`parser.normalizar_codigo`).
            texto = normalizar_codigo(codigo)
            if len(texto) > TAMANHO_CODIGO:
                raise PlanilhaInvalida(f"linha {numero}: codigo com mais de 10 caracteres")
            if texto in vistos:
                raise PlanilhaInvalida(f"linha {numero}: codigo {texto} repetido")
            vistos.add(texto)
            notas.append(
                NotaPlanilha(
                    codigo=texto,
                    descricao=str(descricao or "").strip(),
                    exige_foto=_exige_foto(exige, numero),
                )
            )
        return notas
    finally:
        livro.close()


def comparar(sessao: Session, notas: list[NotaPlanilha]) -> dict[str, Any]:
    """Previa do que a planilha muda no banco: codigos novos, alterados (descricao ou exige
    foto) e os do banco que nao estao na planilha. Estes NAO sao apagados (leituras antigas
    citam o codigo); a previa so avisa."""
    atuais = {n.codigo: n for n in sessao.scalars(select(NotaOcorrencia)).all()}
    novos, alterados = [], []
    for n in notas:
        antes = atuais.get(n.codigo)
        if antes is None:
            novos.append({"codigo": n.codigo, "descricao": n.descricao, "exige_foto": n.exige_foto})
        elif antes.descricao != n.descricao or antes.exige_foto != n.exige_foto:
            alterados.append(
                {
                    "codigo": n.codigo,
                    "descricao_antes": antes.descricao,
                    "descricao": n.descricao,
                    "exige_foto_antes": antes.exige_foto,
                    "exige_foto": n.exige_foto,
                }
            )
    na_planilha = {n.codigo for n in notas}
    ausentes = sorted(c for c in atuais if c not in na_planilha)
    return {
        "total_planilha": len(notas),
        "novos": novos,
        "alterados": alterados,
        "sem_mudanca": len(notas) - len(novos) - len(alterados),
        "ausentes_na_planilha": ausentes,
    }


def total_no_banco(sessao: Session) -> int:
    return sessao.scalar(select(func.count()).select_from(NotaOcorrencia)) or 0


def garantir_carregadas(sessao: Session, caminho: Path) -> int:
    """A ingestao usa os codigos do banco. A planilha so e lida quando o banco ainda nao tem
    nenhum (primeira carga num banco novo); depois disso ela entra pela tela Codigos de
    ocorrencia (`POST /notas/planilha`). Sem codigos e sem planilha: `NotasNaoCarregadas`,
    em vez de ingerir tudo como codigo nao mapeado."""
    n = total_no_banco(sessao)
    if n:
        return n
    if not caminho.is_file():
        raise NotasNaoCarregadas(
            "os codigos de ocorrencia ainda nao foram carregados: um administrador envia a "
            "planilha em Codigos de ocorrencia"
        )
    return sincronizar(sessao, caminho)


def sincronizar(sessao: Session, origem: Path | IO[bytes]) -> int:
    """Faz upsert das notas. Uma planilha atualizada entra sem migracao."""
    return aplicar(sessao, ler_planilha(origem))


def aplicar(sessao: Session, notas: list[NotaPlanilha]) -> int:
    """Upsert das notas lidas. Nao apaga codigo ausente da planilha."""
    if not notas:
        log.warning("planilha de notas vazia")
        return 0

    linhas = [
        {
            "codigo": n.codigo,
            "descricao": n.descricao,
            "exige_foto": n.exige_foto,
            "cena_esperada": CENA_ESPERADA.get(n.codigo),
        }
        for n in notas
    ]

    stmt = insert(NotaOcorrencia).values(linhas)
    stmt = stmt.on_conflict_do_update(
        index_elements=["codigo"],
        set_={
            "descricao": stmt.excluded.descricao,
            "exige_foto": stmt.excluded.exige_foto,
            "cena_esperada": stmt.excluded.cena_esperada,
        },
    )
    sessao.execute(stmt)
    log.info("notas de ocorrencia sincronizadas: %d", len(linhas))
    return len(linhas)
