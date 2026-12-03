"""Parametros de operacao editaveis pelo admin (tabela `configuracoes`, leva B).

Hoje so o prazo D+1 (`prazo`): quantas horas a leitura tem para ser conferida, contadas de uma
ancora. O padrao reproduz a regra anterior, que e HIPOTESE a confirmar com a Neoenergia: fim do
dia seguinte ao da extracao = 48 h a partir da meia-noite (Recife) do dia da extracao. Sem linha
no banco vale o padrao; o admin grava pela tela Processamento.
"""

from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from typing import Literal

from sqlalchemy.orm import Session

from inspecao.models import Configuracao

AncoraPrazo = Literal["dia_da_extracao", "hora_da_extracao", "importacao"]
CHAVE_PRAZO = "prazo"


@dataclass(frozen=True)
class RegraPrazo:
    """`ancora`: `dia_da_extracao` (meia-noite de Recife do dia do lote), `hora_da_extracao`
    (dia e hora do nome do lote) ou `importacao` (quando o lote entrou no sistema). `horas`:
    o prazo a partir da ancora. `atencao_horas`: antes de vencer, quando o lote fica em
    atencao. `hipotese`: a regra ainda nao foi confirmada com a Neoenergia."""

    ancora: AncoraPrazo = "dia_da_extracao"
    horas: int = 48
    atencao_horas: int = 6
    hipotese: bool = True


PRAZO_PADRAO = RegraPrazo()


def regra_do_prazo(db: Session) -> RegraPrazo:
    linha = db.get(Configuracao, CHAVE_PRAZO)
    if linha is None:
        return PRAZO_PADRAO
    valor = {k: v for k, v in linha.valor.items() if k in RegraPrazo.__dataclass_fields__}
    return RegraPrazo(**valor)


def gravar_prazo(db: Session, regra: RegraPrazo, usuario_id: int) -> Configuracao:
    """Upsert, sem commit."""
    linha = db.get(Configuracao, CHAVE_PRAZO)
    if linha is None:
        linha = Configuracao(chave=CHAVE_PRAZO, valor=asdict(regra))
        db.add(linha)
    else:
        linha.valor = asdict(regra)
    linha.atualizado_por = usuario_id
    linha.atualizado_em = datetime.now(UTC)
    db.flush()
    return linha
