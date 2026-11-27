"""politica da sugestao e idempotencia do lote (solucao v2, gate de dados)

Revision ID: a8c2e5f1d930
Revises: f3b9d1c7e520
Create Date: 2026-11-27 18:00:00.000000

- `leituras.politica_sugestao` / `rodada_sugestao`: a politica (e a rodada do modelo, na
  v3) que produziu a sugestao vigente. p_reprovar e cena_prevista so se comparam dentro da
  mesma politica; a fila ordena por grupo de politica e a metrica agrupa por ela. Indice
  (status_atual, fila_sugerida, politica_sugestao, p_reprovar).
- indice de expressao `(motivo_sugerido -> 0 ->> 'motivo')`: filtro da fila pelo motivo
  top-1 sugerido.
- `revisoes_humanas.politica_sugestao` / `rodada_sugestao`: a mesma informacao no momento da
  decisao; `chave_lote` (idempotencia de `/fila-humana/decisao-lote`), com indice
  (usuario_id, chave_lote).

Dados (upgrade): leitura com fila sugerida (fora `sem_foto`) recebe a politica da ULTIMA
linha do historico gravada pela maquina (`ator` modelo:*) com `detalhe.politica`, e a rodada
dela quando houver (so a v3 grava). Revisao com fila sugerida recebe a da leitura (a
leitura decidida nao e mais recalculada). Downgrade: remove as colunas e os indices.
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = 'a8c2e5f1d930'
down_revision: str | None = 'f3b9d1c7e520'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('leituras', sa.Column('politica_sugestao', sa.String(length=40), nullable=True))
    op.add_column('leituras', sa.Column('rodada_sugestao', sa.String(length=60), nullable=True))
    op.create_index(
        'ix_leituras_fila_politica',
        'leituras',
        ['status_atual', 'fila_sugerida', 'politica_sugestao', 'p_reprovar'],
        unique=False,
    )
    # Filtro da fila pelo motivo top-1 sugerido (lote homogeneo montado no servidor).
    op.create_index(
        'ix_leituras_motivo_top1', 'leituras', [sa.text("(motivo_sugerido -> 0 ->> 'motivo')")]
    )
    op.add_column(
        'revisoes_humanas', sa.Column('politica_sugestao', sa.String(length=40), nullable=True)
    )
    op.add_column(
        'revisoes_humanas', sa.Column('rodada_sugestao', sa.String(length=60), nullable=True)
    )
    op.add_column('revisoes_humanas', sa.Column('chave_lote', sa.String(length=64), nullable=True))
    op.create_index(
        'ix_revisoes_chave_lote', 'revisoes_humanas', ['usuario_id', 'chave_lote'], unique=False
    )
    op.execute(
        """
        WITH ultima AS (
            SELECT DISTINCT ON (h.leitura_id) h.leitura_id,
                   h.detalhe->>'politica' AS politica, h.detalhe->>'rodada' AS rodada
              FROM historico_status h
              JOIN leituras l ON l.id = h.leitura_id
             WHERE l.fila_sugerida IS NOT NULL AND l.fila_sugerida <> 'sem_foto'
               AND h.ator LIKE 'modelo:%' AND h.detalhe->>'politica' IS NOT NULL
             ORDER BY h.leitura_id, h.id DESC
        )
        UPDATE leituras l
           SET politica_sugestao = u.politica, rodada_sugestao = u.rodada
          FROM ultima u
         WHERE u.leitura_id = l.id
        """
    )
    op.execute(
        """
        UPDATE revisoes_humanas r
           SET politica_sugestao = l.politica_sugestao, rodada_sugestao = l.rodada_sugestao
          FROM leituras l
         WHERE l.id = r.leitura_id AND r.fila_sugerida IS NOT NULL
        """
    )


def downgrade() -> None:
    op.drop_index('ix_revisoes_chave_lote', table_name='revisoes_humanas')
    op.drop_column('revisoes_humanas', 'chave_lote')
    op.drop_column('revisoes_humanas', 'rodada_sugestao')
    op.drop_column('revisoes_humanas', 'politica_sugestao')
    op.drop_index('ix_leituras_motivo_top1', table_name='leituras')
    op.drop_index('ix_leituras_fila_politica', table_name='leituras')
    op.drop_column('leituras', 'rodada_sugestao')
    op.drop_column('leituras', 'politica_sugestao')
