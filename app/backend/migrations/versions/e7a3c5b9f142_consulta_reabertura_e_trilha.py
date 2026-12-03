"""consulta, reabertura de decisao, trilha de atividades e configuracao (leva B)

Revision ID: e7a3c5b9f142
Revises: d4e8a2c6f917
Create Date: 2026-12-03 18:00:00.000000

Aditiva:
- `rotulos.substituido_em`: o rotulo `producao` de uma decisao reaberta pelo supervisor (ou
  desfeita pelo proprio analista) sai do active learning sem ser apagado;
- `tratamentos_divergencia`: o que o supervisor fez com uma divergencia da auditoria amostral
  (`reaberta` ou `mantida`), um por auditoria;
- `eventos_admin`: trilha append-only de quem fez o que (o gatilho
  `trg_eventos_admin_append_only` recusa UPDATE e DELETE);
- `configuracoes`: parametros de operacao editaveis pelo admin (hoje, o prazo D+1).

Nenhum dado existente muda. Downgrade: remove as tres tabelas, o gatilho e a coluna (os
rotulos substituidos voltam a contar, como antes da leva B).
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = 'e7a3c5b9f142'
down_revision: str | None = 'd4e8a2c6f917'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APPEND_ONLY = """
CREATE FUNCTION eventos_admin_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'eventos_admin e append-only: % recusado', TG_OP;
END $$;
CREATE TRIGGER trg_eventos_admin_append_only
    BEFORE UPDATE OR DELETE ON eventos_admin
    FOR EACH ROW EXECUTE FUNCTION eventos_admin_append_only();
"""


def upgrade() -> None:
    op.add_column(
        'rotulos', sa.Column('substituido_em', sa.DateTime(timezone=True), nullable=True)
    )

    op.create_table(
        'tratamentos_divergencia',
        sa.Column('id', sa.BigInteger(), primary_key=True),
        sa.Column(
            'auditoria_id',
            sa.BigInteger(),
            sa.ForeignKey('auditorias_amostrais.id', ondelete='CASCADE'),
            nullable=False,
        ),
        sa.Column('acao', sa.String(length=20), nullable=False),
        sa.Column('usuario_id', sa.Integer(), sa.ForeignKey('usuarios.id'), nullable=False),
        sa.Column('motivo', sa.Text(), nullable=True),
        sa.Column(
            'criado_em', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint("acao IN ('reaberta', 'mantida')", name='ck_tratamentos_acao'),
        sa.UniqueConstraint('auditoria_id', name='uq_tratamentos_auditoria'),
    )

    op.create_table(
        'eventos_admin',
        sa.Column('id', sa.BigInteger(), primary_key=True),
        sa.Column('usuario_id', sa.Integer(), sa.ForeignKey('usuarios.id'), nullable=True),
        sa.Column('acao', sa.String(length=40), nullable=False),
        sa.Column('alvo_tipo', sa.String(length=30), nullable=True),
        sa.Column('alvo_id', sa.String(length=160), nullable=True),
        sa.Column('detalhe', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column(
            'criado_em', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index('ix_eventos_admin_criado_em', 'eventos_admin', ['criado_em'])
    op.create_index('ix_eventos_admin_usuario', 'eventos_admin', ['usuario_id', 'criado_em'])
    op.create_index('ix_eventos_admin_acao', 'eventos_admin', ['acao', 'criado_em'])
    op.execute(APPEND_ONLY)

    op.create_table(
        'configuracoes',
        sa.Column('chave', sa.String(length=60), primary_key=True),
        sa.Column('valor', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column('atualizado_por', sa.Integer(), sa.ForeignKey('usuarios.id'), nullable=True),
        sa.Column(
            'atualizado_em',
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_table('configuracoes')
    op.execute("DROP TRIGGER IF EXISTS trg_eventos_admin_append_only ON eventos_admin")
    op.execute("DROP FUNCTION IF EXISTS eventos_admin_append_only()")
    op.drop_index('ix_eventos_admin_acao', table_name='eventos_admin')
    op.drop_index('ix_eventos_admin_usuario', table_name='eventos_admin')
    op.drop_index('ix_eventos_admin_criado_em', table_name='eventos_admin')
    op.drop_table('eventos_admin')
    op.drop_table('tratamentos_divergencia')
    op.drop_column('rotulos', 'substituido_em')
