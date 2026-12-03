"""rotulo substituido fora do indice unico e trilha protegida contra TRUNCATE (leva B)

Revision ID: a3d9f6e1c254
Revises: e7a3c5b9f142
Create Date: 2026-12-03 20:00:00.000000

- `uq_rotulos_foto_rodada_usuario` passa a valer so para o rotulo ATIVO
  (`substituido_em IS NULL`): a decisao reaberta ou desfeita deixa o rotulo antigo gravado e
  substituido, e a decisao nova da mesma pessoa na mesma foto grava o dela. Sem isso o INSERT
  violava o indice, a decisao caia no 409 e o `/proxima` devolvia a mesma leitura sem parar.
- `trg_eventos_admin_sem_truncate`: o gatilho append-only de `eventos_admin` cobria UPDATE e
  DELETE por linha; TRUNCATE (por instrucao) passa a ser recusado tambem.

Downgrade: volta o indice sem filtro. Antes, apaga os rotulos substituidos que colidiriam com
um ativo da mesma foto, rodada e usuario (ja estavam fora do active learning); remove o gatilho
de TRUNCATE.
"""
from collections.abc import Sequence

from alembic import op

revision: str = 'a3d9f6e1c254'
down_revision: str | None = 'e7a3c5b9f142'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_index('uq_rotulos_foto_rodada_usuario', table_name='rotulos')
    op.create_index(
        'uq_rotulos_foto_rodada_usuario',
        'rotulos',
        ['foto_id', 'rodada', 'usuario_id'],
        unique=True,
        postgresql_where='usuario_id IS NOT NULL AND substituido_em IS NULL',
    )
    op.execute(
        "CREATE TRIGGER trg_eventos_admin_sem_truncate BEFORE TRUNCATE ON eventos_admin "
        "FOR EACH STATEMENT EXECUTE FUNCTION eventos_admin_append_only()"
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_eventos_admin_sem_truncate ON eventos_admin")
    op.execute(
        """
        DELETE FROM rotulos r
         WHERE r.substituido_em IS NOT NULL AND r.usuario_id IS NOT NULL
           AND EXISTS (SELECT 1 FROM rotulos o
                        WHERE o.id <> r.id AND o.foto_id = r.foto_id AND o.rodada = r.rodada
                          AND o.usuario_id = r.usuario_id
                          AND (o.substituido_em IS NULL OR o.id > r.id))
        """
    )
    op.drop_index('uq_rotulos_foto_rodada_usuario', table_name='rotulos')
    op.create_index(
        'uq_rotulos_foto_rodada_usuario',
        'rotulos',
        ['foto_id', 'rodada', 'usuario_id'],
        unique=True,
        postgresql_where='usuario_id IS NOT NULL',
    )
