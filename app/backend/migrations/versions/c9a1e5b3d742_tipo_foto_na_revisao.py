"""tipo de foto gravado na revisao (estrato do tempo de referencia)

Revision ID: c9a1e5b3d742
Revises: b7e4d2a9c613
Create Date: 2026-11-28 14:00:00.000000

`revisoes_humanas.tipo_foto` (`sem_display`, `ilegivel`, `legivel` ou nulo), regra em
`inspecao.tipo_foto`: snapshot no momento da decisao, para que um recalculo da sugestao nao
mude o passado das horas economizadas.

Dados (upgrade): revisao ja gravada recebe o tipo pela fila que ela gravou e pela cena prevista
atual da leitura (leitura decidida nao e mais recalculada, entao e a cena da decisao).
Downgrade: remove a coluna.
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = 'c9a1e5b3d742'
down_revision: str | None = 'b7e4d2a9c613'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('revisoes_humanas', sa.Column('tipo_foto', sa.String(length=20), nullable=True))
    op.create_check_constraint(
        'ck_revisoes_tipo_foto',
        'revisoes_humanas',
        "tipo_foto IS NULL OR tipo_foto IN ('sem_display', 'ilegivel', 'legivel')",
    )
    op.execute(
        """
        UPDATE revisoes_humanas r
           SET tipo_foto = CASE
                 WHEN r.fila_sugerida IS NULL OR r.fila_sugerida = 'sem_foto' THEN NULL
                 WHEN l.cena_prevista = 'sem_display' THEN 'sem_display'
                 WHEN r.fila_sugerida = 'confirmar_leitura' THEN 'legivel'
                 WHEN r.fila_sugerida IN ('sugere_reprovar', 'atencao') THEN 'ilegivel'
               END
          FROM leituras l
         WHERE l.id = r.leitura_id
        """
    )


def downgrade() -> None:
    op.drop_constraint('ck_revisoes_tipo_foto', 'revisoes_humanas', type_='check')
    op.drop_column('revisoes_humanas', 'tipo_foto')
