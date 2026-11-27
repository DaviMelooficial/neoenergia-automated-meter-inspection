"""fila sugerida (solucao v2): a maquina so sugere, toda leitura vai para a fila humana

Revision ID: f3b9d1c7e520
Revises: d2f6a8c4e913
Create Date: 2026-11-27 10:00:00.000000

Decisao do cliente: nada e aprovado ou reprovado sem clique humano. A maquina sugere uma
fila (`sugere_reprovar`, `atencao`, `confirmar_leitura`, `sem_foto`) e o analista decide.

Esquema:
- `leituras`: `fila_sugerida` (CHECK com as 4 filas), `p_reprovar`, `motivo_sugerido`
  (jsonb, top-2 v2.2) e `cena_prevista`; indice (status_atual, fila_sugerida, p_reprovar)
  para filtrar a fila e ordenar pelo score;
- `revisoes_humanas`: `em_lote` (decisao em lote) e `fila_sugerida` (o que a maquina
  sugeria quando o analista decidiu).

Dados (upgrade):
0. Leitura em estado automatico cuja decisao ja foi conferida por um auditor humano
   (auditoria amostral decidida, a mais recente): a decisao do AUDITOR vira a decisao humana
   da leitura. Ganha uma `revisoes_humanas` do auditor (decisao, motivo, observacao e data da
   auditoria) e uma linha de historico `aprovada_humano`/`reprovada_humano` (`ator`
   usuario:<auditor>, `detalhe.migracao` `solucao_v2_decisao_da_auditoria`, `origem`
   auditoria, `auditoria_id`, `revisao_id`, `de`). A auditoria segue valendo como medida da
   decisao da maquina. A migracao conta essas leituras no log (no banco do projeto, 0).
1. Toda outra leitura em `rejeitada_qualidade`, `auto_rejeitada`, `auto_aprovada` ou
   `sem_foto` volta para `fila_humana` (nenhuma delas tem decisao humana: esses estados so
   eram alcancados pela maquina ou pela ingestao). Fila sugerida: rejeitada_qualidade e
   auto_rejeitada -> `sugere_reprovar`; auto_aprovada -> `confirmar_leitura`; sem_foto ->
   `sem_foto`. `p_reprovar` = a confianca (p_ruim) da linha do historico que pos a leitura
   no estado. Cada uma ganha uma linha de historico (`ator` sistema, `detalhe.motivo`
   `solucao_v2_sem_decisao_automatica`, `detalhe.de` = estado anterior).
2. A auditoria amostral PENDENTE de cada decisao automatica desfeita e invalidada (como faz
   `estados.transicionar` quando a maquina reabre uma leitura); os ids vao no `detalhe` da
   linha do passo 1. Auditoria ja decidida continua valendo como medida daquela decisao.
3. Leitura ja na fila humana sem fila sugerida ganha uma: `confirmar_leitura` se a ultima
   saida da triagem pela maquina foi `seguir`, `sem_foto` se nao tem foto principal,
   `atencao` no resto; `p_reprovar` = a confianca daquela saida. `motivo_sugerido` e
   `cena_prevista` ficam nulos: saem da saida do detector, e `recalcular_decisao` os
   preenche sem abrir imagem.

Downgrade:
0. A leitura do passo 0 cuja linha da migracao ainda e a ultima volta ao estado
   automatico; a revisao e a linha criadas sao apagadas, e as auditorias pendentes
   invalidadas sao revalidadas.
1. A leitura do passo 1 que continua pendente na fila humana (a linha do historico da
   migracao ainda e a ultima) volta ao estado anterior; a linha e apagada e as auditorias
   invalidadas pela migracao que continuam pendentes sao revalidadas. As que o analista ja
   decidiu ficam decididas: decisao humana nao e desfeita.
2. Leitura sem foto que a INGESTAO NOVA mandou para a fila (linha `fila_humana` do ator
   `ingestao` no historico) e continua pendente volta para `sem_foto` (era o que a ingestao
   antiga fazia), com uma linha de historico do sistema. Leitura que ja estava na fila antes
   do upgrade nao e tocada.
3. As colunas e o indice sao removidos.
"""
import logging
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = 'f3b9d1c7e520'
down_revision: str | None = 'd2f6a8c4e913'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

MOTIVO = 'solucao_v2_sem_decisao_automatica'
MIGRACAO_AUDITORIA = 'solucao_v2_decisao_da_auditoria'
MOTIVO_DOWNGRADE = 'downgrade_solucao_v2'
FILAS = ('sugere_reprovar', 'atencao', 'confirmar_leitura', 'sem_foto')
FILA_DO_ESTADO = {
    'rejeitada_qualidade': 'sugere_reprovar',
    'auto_rejeitada': 'sugere_reprovar',
    'auto_aprovada': 'confirmar_leitura',
    'sem_foto': 'sem_foto',
}


log = logging.getLogger("alembic.runtime.migration")


def upgrade() -> None:
    op.add_column('leituras', sa.Column('fila_sugerida', sa.String(length=20), nullable=True))
    op.add_column('leituras', sa.Column('p_reprovar', sa.Float(), nullable=True))
    op.add_column(
        'leituras',
        sa.Column('motivo_sugerido', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )
    op.add_column('leituras', sa.Column('cena_prevista', sa.String(length=30), nullable=True))
    op.create_check_constraint(
        'ck_leituras_fila_sugerida',
        'leituras',
        'fila_sugerida IS NULL OR fila_sugerida IN ('
        + ', '.join(f"'{f}'" for f in FILAS)
        + ')',
    )
    op.create_index(
        'ix_leituras_fila_sugerida',
        'leituras',
        ['status_atual', 'fila_sugerida', 'p_reprovar'],
        unique=False,
    )
    op.add_column(
        'revisoes_humanas',
        sa.Column('em_lote', sa.Boolean(), server_default='false', nullable=False),
    )
    op.add_column(
        'revisoes_humanas', sa.Column('fila_sugerida', sa.String(length=20), nullable=True)
    )

    casos = ' '.join(f"WHEN '{e}' THEN '{f}'" for e, f in FILA_DO_ESTADO.items())
    estados = ', '.join(f"'{e}'" for e in FILA_DO_ESTADO)
    auditada = (
        "EXISTS (SELECT 1 FROM auditorias_amostrais a WHERE a.leitura_id = l.id "
        "AND a.origem <> 'fila' AND a.decisao IS NOT NULL)"
    )
    auditadas = op.get_bind().scalar(
        sa.text(
            f"SELECT count(*) FROM leituras l WHERE l.status_atual IN ({estados}) AND {auditada}"
        )
    )
    log.info(
        'solucao v2: %d leituras em estado automatico com auditoria decidida recebem a '
        'decisao do auditor como decisao humana',
        auditadas,
    )
    op.execute(
        f"""
        WITH aud AS (
            SELECT DISTINCT ON (l.id) l.id AS leitura_id, l.status_atual AS de,
                   a.id AS auditoria_id, a.revisor_id, a.decisao, a.motivo, a.observacao,
                   a.decidida_em,
                   (SELECT h.confianca FROM historico_status h
                     WHERE h.leitura_id = l.id AND h.status = l.status_atual
                     ORDER BY h.id DESC LIMIT 1) AS p
              FROM leituras l
              JOIN auditorias_amostrais a ON a.leitura_id = l.id
             WHERE l.status_atual IN ({estados})
               AND a.origem <> 'fila' AND a.decisao IS NOT NULL
             ORDER BY l.id, a.decidida_em DESC, a.id DESC
        ),
        invalidadas AS (
            UPDATE auditorias_amostrais a
               SET invalidada_em = now(), reservado_por = NULL, reservado_ate = NULL
              FROM aud
             WHERE a.leitura_id = aud.leitura_id
               AND a.origem <> 'fila'
               AND a.decisao IS NULL
               AND a.invalidada_em IS NULL
            RETURNING a.leitura_id, a.id
        ),
        por_leitura AS (
            SELECT leitura_id, jsonb_agg(id ORDER BY id) AS ids
              FROM invalidadas GROUP BY leitura_id
        ),
        revisoes AS (
            INSERT INTO revisoes_humanas
                   (leitura_id, usuario_id, decisao, motivo, observacao, criado_em,
                    fila_sugerida)
            SELECT leitura_id, revisor_id, decisao, motivo, observacao, decidida_em,
                   CASE de {casos} END
              FROM aud
            RETURNING id, leitura_id
        ),
        historico AS (
            INSERT INTO historico_status (leitura_id, status, ator, confianca, detalhe)
            SELECT aud.leitura_id,
                   CASE aud.decisao WHEN 'aprovada' THEN 'aprovada_humano'
                        ELSE 'reprovada_humano' END,
                   'usuario:' || aud.revisor_id, aud.p,
                   jsonb_strip_nulls(jsonb_build_object(
                       'migracao', '{MIGRACAO_AUDITORIA}',
                       'origem', 'auditoria',
                       'de', aud.de,
                       'auditoria_id', aud.auditoria_id,
                       'revisao_id', r.id,
                       'motivo', aud.motivo,
                       'auditorias_invalidadas', COALESCE(pl.ids, '[]'::jsonb)))
              FROM aud
              JOIN revisoes r ON r.leitura_id = aud.leitura_id
              LEFT JOIN por_leitura pl ON pl.leitura_id = aud.leitura_id
            RETURNING leitura_id
        )
        UPDATE leituras l
           SET status_atual = CASE aud.decisao WHEN 'aprovada' THEN 'aprovada_humano'
                                  ELSE 'reprovada_humano' END,
               fila_sugerida = CASE aud.de {casos} END,
               p_reprovar = aud.p
          FROM aud
         WHERE l.id = aud.leitura_id
           AND l.id IN (SELECT leitura_id FROM historico)
        """
    )
    op.execute(
        f"""
        WITH alvo AS (
            SELECT l.id, l.status_atual AS de,
                   (SELECT h.confianca FROM historico_status h
                     WHERE h.leitura_id = l.id AND h.status = l.status_atual
                     ORDER BY h.id DESC LIMIT 1) AS p
              FROM leituras l
             WHERE l.status_atual IN ({estados})
               AND NOT EXISTS (SELECT 1 FROM revisoes_humanas r WHERE r.leitura_id = l.id)
               AND NOT {auditada}
        ),
        invalidadas AS (
            UPDATE auditorias_amostrais a
               SET invalidada_em = now(), reservado_por = NULL, reservado_ate = NULL
              FROM alvo
             WHERE a.leitura_id = alvo.id
               AND a.origem <> 'fila'
               AND a.decisao IS NULL
               AND a.invalidada_em IS NULL
            RETURNING a.leitura_id, a.id
        ),
        por_leitura AS (
            SELECT leitura_id, jsonb_agg(id ORDER BY id) AS ids
              FROM invalidadas GROUP BY leitura_id
        ),
        historico AS (
            INSERT INTO historico_status (leitura_id, status, ator, confianca, detalhe)
            SELECT alvo.id, 'fila_humana', 'sistema', alvo.p,
                   jsonb_build_object(
                       'motivo', '{MOTIVO}',
                       'de', alvo.de,
                       'fila_sugerida', CASE alvo.de {casos} END,
                       'auditorias_invalidadas', COALESCE(pl.ids, '[]'::jsonb))
              FROM alvo LEFT JOIN por_leitura pl ON pl.leitura_id = alvo.id
            RETURNING leitura_id
        )
        UPDATE leituras l
           SET status_atual = 'fila_humana',
               fila_sugerida = CASE alvo.de {casos} END,
               p_reprovar = alvo.p
          FROM alvo
         WHERE l.id = alvo.id
           AND l.id IN (SELECT leitura_id FROM historico)
        """
    )
    op.execute(
        """
        WITH ultima AS (
            SELECT DISTINCT ON (h.leitura_id) h.leitura_id, h.confianca,
                   h.detalhe->>'decisao' AS decisao
              FROM historico_status h
              JOIN leituras l ON l.id = h.leitura_id
             WHERE l.status_atual = 'fila_humana' AND l.fila_sugerida IS NULL
               AND h.ator LIKE 'modelo:%'
               AND h.status IN ('rejeitada_qualidade', 'validacao_leitura', 'fila_humana')
             ORDER BY h.leitura_id, h.id DESC
        )
        UPDATE leituras l
           SET fila_sugerida = CASE
                   WHEN NOT EXISTS (SELECT 1 FROM fotos f
                                     WHERE f.leitura_id = l.id AND f.principal) THEN 'sem_foto'
                   WHEN u.decisao = 'seguir' THEN 'confirmar_leitura'
                   ELSE 'atencao' END,
               p_reprovar = u.confianca
          FROM leituras l2 LEFT JOIN ultima u ON u.leitura_id = l2.id
         WHERE l.id = l2.id
           AND l.status_atual = 'fila_humana' AND l.fila_sugerida IS NULL
        """
    )


def downgrade() -> None:
    op.execute(
        f"""
        WITH decididas AS (
            SELECT h.id AS historico_id, h.leitura_id, h.detalhe
              FROM historico_status h
              JOIN leituras l ON l.id = h.leitura_id
             WHERE h.detalhe->>'migracao' = '{MIGRACAO_AUDITORIA}'
               AND l.status_atual IN ('aprovada_humano', 'reprovada_humano')
               AND h.id = (SELECT max(h2.id) FROM historico_status h2
                            WHERE h2.leitura_id = h.leitura_id)
        ),
        revalidadas AS (
            UPDATE auditorias_amostrais a
               SET invalidada_em = NULL
              FROM decididas d
             WHERE a.leitura_id = d.leitura_id
               AND a.decisao IS NULL
               AND a.invalidada_em IS NOT NULL
               AND d.detalhe->'auditorias_invalidadas' @> to_jsonb(a.id)
        ),
        revisoes AS (
            DELETE FROM revisoes_humanas r
             USING decididas d
             WHERE r.id = (d.detalhe->>'revisao_id')::bigint
        ),
        restauradas AS (
            UPDATE leituras l
               SET status_atual = d.detalhe->>'de'
              FROM decididas d
             WHERE l.id = d.leitura_id
        )
        DELETE FROM historico_status h
         USING decididas d
         WHERE h.id = d.historico_id
        """
    )
    op.execute(
        f"""
        WITH migradas AS (
            SELECT h.id AS historico_id, h.leitura_id, h.detalhe
              FROM historico_status h
              JOIN leituras l ON l.id = h.leitura_id
             WHERE h.detalhe->>'motivo' = '{MOTIVO}'
               AND l.status_atual = 'fila_humana'
               AND h.id = (SELECT max(h2.id) FROM historico_status h2
                            WHERE h2.leitura_id = h.leitura_id)
        ),
        -- CTE de escrita roda inteira mesmo sem ser lida (Postgres).
        revalidadas AS (
            UPDATE auditorias_amostrais a
               SET invalidada_em = NULL
              FROM migradas m
             WHERE a.leitura_id = m.leitura_id
               AND a.decisao IS NULL
               AND a.invalidada_em IS NOT NULL
               AND m.detalhe->'auditorias_invalidadas' @> to_jsonb(a.id)
        ),
        restauradas AS (
            UPDATE leituras l
               SET status_atual = m.detalhe->>'de',
                   reservado_por = NULL, reservado_ate = NULL
              FROM migradas m
             WHERE l.id = m.leitura_id
        )
        DELETE FROM historico_status h
         USING migradas m
         WHERE h.id = m.historico_id
        """
    )
    op.execute(
        f"""
        WITH voltam AS (
            UPDATE leituras l
               SET status_atual = 'sem_foto', reservado_por = NULL, reservado_ate = NULL
             WHERE l.status_atual = 'fila_humana' AND l.fila_sugerida = 'sem_foto'
               AND EXISTS (SELECT 1 FROM historico_status h WHERE h.leitura_id = l.id
                            AND h.status = 'fila_humana' AND h.ator = 'ingestao')
            RETURNING l.id
        )
        INSERT INTO historico_status (leitura_id, status, ator, detalhe)
        SELECT id, 'sem_foto', 'sistema', '{{"motivo": "{MOTIVO_DOWNGRADE}"}}'::jsonb
          FROM voltam
        """
    )
    op.drop_column('revisoes_humanas', 'fila_sugerida')
    op.drop_column('revisoes_humanas', 'em_lote')
    op.drop_index('ix_leituras_fila_sugerida', table_name='leituras')
    op.drop_constraint('ck_leituras_fila_sugerida', 'leituras', type_='check')
    op.drop_column('leituras', 'cena_prevista')
    op.drop_column('leituras', 'motivo_sugerido')
    op.drop_column('leituras', 'p_reprovar')
    op.drop_column('leituras', 'fila_sugerida')
