"""processamento do lote: status da importacao, erro, contagens e quem importou (leva A)

Revision ID: d4e8a2c6f917
Revises: c9a1e5b3d742
Create Date: 2026-12-03 10:00:00.000000

Aditiva. Em `lotes`:
- `status_processamento` (recebido | processando | concluido | falhou), padrao `concluido`:
  todo lote que ja existe foi ingerido por inteiro (a ingestao e uma transacao so);
- `erro_resumido`: o motivo da falha, em texto para a tela;
- `contagens` (JSONB): o resultado da ingestao. Os lotes que ja existem recebem as contagens
  do que esta no banco, com as mesmas chaves da ingestao: leituras, medidores, fotos, fotos
  orfas, fotos ausentes, sem foto, para triagem e quarentena por severidade (0 explicito) e
  por tipo (resolvida ou nao, como na ingestao);
- `importado_por` (FK usuarios, SET NULL) e `importado_em`: so o lote enviado pela tela.

Downgrade: remove as colunas e a CHECK.
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = 'd4e8a2c6f917'
down_revision: str | None = 'c9a1e5b3d742'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        'lotes',
        sa.Column(
            'status_processamento',
            sa.String(length=20),
            server_default='concluido',
            nullable=False,
        ),
    )
    op.create_check_constraint(
        'ck_lotes_status_processamento',
        'lotes',
        "status_processamento IN ('recebido', 'processando', 'concluido', 'falhou')",
    )
    op.add_column('lotes', sa.Column('erro_resumido', sa.Text(), nullable=True))
    op.add_column(
        'lotes', sa.Column('contagens', postgresql.JSONB(astext_type=sa.Text()), nullable=True)
    )
    op.add_column('lotes', sa.Column('importado_por', sa.Integer(), nullable=True))
    op.create_foreign_key(
        'fk_lotes_importado_por', 'lotes', 'usuarios', ['importado_por'], ['id'],
        ondelete='SET NULL',
    )
    op.add_column(
        'lotes', sa.Column('importado_em', sa.DateTime(timezone=True), nullable=True)
    )
    op.execute(
        """
        UPDATE lotes lt SET contagens = jsonb_build_object(
            'leituras', (SELECT count(*) FROM leituras l WHERE l.lote_id = lt.id),
            'medidores', (SELECT count(*) FROM leitura_medidores m
                            JOIN leituras l ON l.id = m.leitura_id WHERE l.lote_id = lt.id),
            'fotos', (SELECT count(*) FROM fotos f WHERE f.lote_id = lt.id),
            'fotos_orfas', (SELECT count(*) FROM fotos f
                              WHERE f.lote_id = lt.id AND f.leitura_id IS NULL),
            -- a mesma definicao da ingestao (`ingest.batch`): NOMES DISTINTOS de foto citados
            -- no CSV sem arquivo no lote. A quarentena tem uma linha por referencia e tambem
            -- marca (com `motivo`) o arquivo que existe mas ja esta ligado a outra linha, que
            -- nao e ausente: fica de fora
            'fotos_ausentes', (SELECT count(DISTINCT q.detalhe ->> 'foto_nome')
                                 FROM quarentena q
                                 WHERE q.lote_id = lt.id
                                   AND q.tipo = 'foto_referenciada_ausente'
                                   AND q.detalhe ->> 'motivo' IS NULL),
            -- sem foto principal: a ingestao manda para sem_foto; com ela, para a triagem
            'sem_foto', (SELECT count(*) FROM leituras l
                           WHERE l.lote_id = lt.id AND NOT EXISTS (
                               SELECT 1 FROM fotos f
                                WHERE f.leitura_id = l.id AND f.principal)),
            'para_triagem', (SELECT count(*) FROM leituras l
                               WHERE l.lote_id = lt.id AND EXISTS (
                                   SELECT 1 FROM fotos f
                                    WHERE f.leitura_id = l.id AND f.principal)),
            'quarentena_por_severidade', jsonb_build_object(
                'bloqueante', (SELECT count(*) FROM quarentena q
                                 WHERE q.lote_id = lt.id AND q.severidade = 'bloqueante'),
                'informativo', (SELECT count(*) FROM quarentena q
                                  WHERE q.lote_id = lt.id AND q.severidade = 'informativo')),
            'quarentena_por_tipo', COALESCE(
                (SELECT jsonb_object_agg(tipo, n) FROM (
                    SELECT q.tipo, count(*) AS n FROM quarentena q
                     WHERE q.lote_id = lt.id GROUP BY q.tipo) t),
                '{}'::jsonb)
        )
        """
    )


def downgrade() -> None:
    op.drop_column('lotes', 'importado_em')
    op.drop_constraint('fk_lotes_importado_por', 'lotes', type_='foreignkey')
    op.drop_column('lotes', 'importado_por')
    op.drop_column('lotes', 'contagens')
    op.drop_column('lotes', 'erro_resumido')
    op.drop_constraint('ck_lotes_status_processamento', 'lotes', type_='check')
    op.drop_column('lotes', 'status_processamento')
