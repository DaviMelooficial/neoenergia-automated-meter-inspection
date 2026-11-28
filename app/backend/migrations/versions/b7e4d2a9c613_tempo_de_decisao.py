"""tempo de decisao medido na tela (painel de operacao)

Revision ID: b7e4d2a9c613
Revises: a8c2e5f1d930
Create Date: 2026-11-28 09:00:00.000000

`revisoes_humanas.tempo_decisao_ms`: quanto o analista levou para decidir, medido no front.
Na decisao unitaria, do item aparecer na tela ate o clique; na decisao em lote, da abertura
da grade (ou do inicio da selecao) ate a confirmacao, dividido pelo numero de itens do lote.
Nulo quando nao foi medido (decisao anterior a esta migracao, cliente antigo, ou tempo acima
do teto de `schemas.TETO_TEMPO_DECISAO_MS`). Base das horas economizadas do painel de
operacao (`monitoramento.operacao`). Aditiva: sem dado a migrar; o downgrade remove a coluna.
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = 'b7e4d2a9c613'
down_revision: str | None = 'a8c2e5f1d930'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        'revisoes_humanas', sa.Column('tempo_decisao_ms', sa.Integer(), nullable=True)
    )
    op.create_check_constraint(
        'ck_revisoes_tempo_decisao_ms',
        'revisoes_humanas',
        'tempo_decisao_ms IS NULL OR tempo_decisao_ms >= 0',
    )


def downgrade() -> None:
    op.drop_constraint('ck_revisoes_tempo_decisao_ms', 'revisoes_humanas', type_='check')
    op.drop_column('revisoes_humanas', 'tempo_decisao_ms')
