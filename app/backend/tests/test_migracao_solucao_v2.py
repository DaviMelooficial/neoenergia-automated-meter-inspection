"""Migracao f3b9d1c7e520 (solucao v2): upgrade devolve as decisoes automaticas e as sem foto
para a fila humana com a fila sugerida; downgrade desfaz o que continua pendente.

Dados commitados de verdade (downgrade e upgrade nao rodam dentro da transacao de teste),
em SQL puro com o esquema anterior, e apagados no fim. Tudo ficticio.
"""

from sqlalchemy import text

from tests.conftest import RAIZ_BACKEND

ANTES = "d2f6a8c4e913"
LOTE = "PSP_EXTRATLEITIMPL_990126_0077"


def _cfg():
    from alembic.config import Config

    cfg = Config(str(RAIZ_BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(RAIZ_BACKEND / "migrations"))
    return cfg


def _leitura(c, lote_id, linha, status, com_foto=True) -> int:
    lid = c.scalar(
        text(
            "INSERT INTO leituras (lote_id, linha_csv, status_atual) "
            "VALUES (:l, :n, :s) RETURNING id"
        ),
        {"l": lote_id, "n": linha, "s": status},
    )
    c.execute(
        text(
            "INSERT INTO historico_status (leitura_id, status, ator) "
            "VALUES (:i, 'recebida', 'ingestao')"
        ),
        {"i": lid},
    )
    if com_foto:
        c.execute(
            text(
                "INSERT INTO fotos (lote_id, leitura_id, principal, nome_arquivo, id_externo, "
                "sequencia, caminho_storage, bytes, sha256) "
                "VALUES (:l, :i, true, :nome, :ext, 0, :nome, 1, :sha)"
            ),
            {
                "l": lote_id,
                "i": lid,
                "nome": f"{LOTE}_{linha:020d}_000.jpg",
                "ext": f"{linha:020d}",
                "sha": f"{linha:064d}",
            },
        )
    return lid


def _historico(c, lid, status, ator, confianca=None, detalhe=None) -> int:
    return c.scalar(
        text(
            "INSERT INTO historico_status (leitura_id, status, ator, confianca, detalhe) "
            "VALUES (:i, :s, :a, :c, CAST(:d AS jsonb)) RETURNING id"
        ),
        {"i": lid, "s": status, "a": ator, "c": confianca, "d": detalhe},
    )


def _auditoria(c, lid, hid, revisor=None) -> int:
    decidida = (
        ", revisor_id, decisao, decidida_em) "
        "VALUES (:i, 'auto_rejeitada', :h, :r, 'aprovada', now())"
        if revisor
        else ") VALUES (:i, 'auto_rejeitada', :h)"
    )
    return c.scalar(
        text(
            "INSERT INTO auditorias_amostrais (leitura_id, origem, historico_id"
            + decidida
            + " RETURNING id"
        ),
        {"i": lid, "h": hid, "r": revisor},
    )


def test_migracao_upgrade_e_downgrade_com_dados():
    from alembic import command

    from inspecao.db import engine

    cfg = _cfg()
    engine.dispose()
    command.downgrade(cfg, ANTES)
    v1 = '{"politica": "politica@v1", "decisao": "%s"}'
    try:
        with engine.begin() as c:
            lote_id = c.scalar(
                text(
                    "INSERT INTO lotes (nome, csv_nome, checksum_csv, total_linhas, "
                    "total_fotos_disco) VALUES (:n, 'x.csv', :z, 7, 6) RETURNING id"
                ),
                {"n": LOTE, "z": "0" * 64},
            )
            revisor = c.scalar(
                text(
                    "INSERT INTO usuarios (nome, email, senha_hash, papel) "
                    "VALUES ('r', 'revisor.migracao@campo.example', 'x', 'auditor') RETURNING id"
                )
            )
            rej = _leitura(c, lote_id, 2, "rejeitada_qualidade")
            h_rej = _historico(
                c, rej, "rejeitada_qualidade", "modelo:heuristica@v1", 0.97, v1 % "rejeitar"
            )
            aud_pendente = _auditoria(c, rej, h_rej)
            rej_auditada = _leitura(c, lote_id, 3, "rejeitada_qualidade")
            h = _historico(
                c, rej_auditada, "rejeitada_qualidade", "modelo:heuristica@v1", 0.9, v1 % "rejeitar"
            )
            aud_decidida = _auditoria(c, rej_auditada, h, revisor)
            auto_ap = _leitura(c, lote_id, 4, "auto_aprovada")
            _historico(c, auto_ap, "auto_aprovada", "modelo:x@v9", 0.01)
            sem = _leitura(c, lote_id, 5, "sem_foto", com_foto=False)
            _historico(c, sem, "sem_foto", "ingestao")
            fila_hum = _leitura(c, lote_id, 6, "fila_humana")
            _historico(c, fila_hum, "fila_humana", "modelo:heuristica@v1", 0.4, v1 % "humano")
            fila_seg = _leitura(c, lote_id, 7, "fila_humana")
            _historico(
                c, fila_seg, "validacao_leitura", "modelo:heuristica@v1", 0.02, v1 % "seguir"
            )
            _historico(c, fila_seg, "fila_humana", "sistema")
            # na fila antes do upgrade e sem foto principal: ganha `sem_foto`, e o downgrade
            # nao a manda para o estado sem_foto (ela nao veio da ingestao nova)
            fila_sem = _leitura(c, lote_id, 9, "fila_humana", com_foto=False)
            _historico(c, fila_sem, "fila_humana", "sistema")

        command.upgrade(cfg, "head")
        with engine.begin() as c:
            estado = {
                lid: (st, fila, p)
                for lid, st, fila, p in c.execute(
                    text(
                        "SELECT id, status_atual, fila_sugerida, p_reprovar FROM leituras "
                        "WHERE lote_id = :l"
                    ),
                    {"l": lote_id},
                )
            }
            assert estado == {
                rej: ("fila_humana", "sugere_reprovar", 0.97),
                # decisao automatica ja auditada: a decisao do auditor (aprovada) vira a humana
                rej_auditada: ("aprovada_humano", "sugere_reprovar", 0.9),
                auto_ap: ("fila_humana", "confirmar_leitura", 0.01),
                sem: ("fila_humana", "sem_foto", None),
                fila_hum: ("fila_humana", "atencao", 0.4),
                fila_seg: ("fila_humana", "confirmar_leitura", 0.02),
                fila_sem: ("fila_humana", "sem_foto", None),
            }
            # a8c2e5f1d930: politica da sugestao vigente, da ultima linha da maquina
            politicas = dict(
                c.execute(
                    text("SELECT id, politica_sugestao FROM leituras WHERE lote_id = :l"),
                    {"l": lote_id},
                ).all()
            )
            assert politicas == {
                rej: "politica@v1",
                rej_auditada: "politica@v1",
                auto_ap: None,  # a linha antiga nao tinha politica no detalhe
                sem: None,
                fila_hum: "politica@v1",
                fila_seg: "politica@v1",
                fila_sem: None,
            }
            ultima = c.execute(
                text(
                    "SELECT status, ator, detalhe FROM historico_status WHERE leitura_id = :i "
                    "ORDER BY id DESC LIMIT 1"
                ),
                {"i": rej},
            ).one()
            assert ultima.status == "fila_humana" and ultima.ator == "sistema"
            assert ultima.detalhe == {
                "motivo": "solucao_v2_sem_decisao_automatica",
                "de": "rejeitada_qualidade",
                "fila_sugerida": "sugere_reprovar",
                "auditorias_invalidadas": [aud_pendente],
            }
            auds = dict(
                c.execute(
                    text(
                        "SELECT id, invalidada_em IS NOT NULL FROM auditorias_amostrais "
                        "WHERE leitura_id IN (:a, :b)"
                    ),
                    {"a": rej, "b": rej_auditada},
                ).all()
            )
            # a pendente deixa de valer; a decidida continua como medida daquela decisao
            assert auds == {aud_pendente: True, aud_decidida: False}
            revisao = c.execute(
                text(
                    "SELECT id, usuario_id, decisao, fila_sugerida FROM revisoes_humanas "
                    "WHERE leitura_id = :i"
                ),
                {"i": rej_auditada},
            ).one()
            assert (revisao.usuario_id, revisao.decisao, revisao.fila_sugerida) == (
                revisor,
                "aprovada",
                "sugere_reprovar",
            )
            ultima_aud = c.execute(
                text(
                    "SELECT status, ator, detalhe FROM historico_status WHERE leitura_id = :i "
                    "ORDER BY id DESC LIMIT 1"
                ),
                {"i": rej_auditada},
            ).one()
            assert (ultima_aud.status, ultima_aud.ator) == ("aprovada_humano", f"usuario:{revisor}")
            assert ultima_aud.detalhe == {
                "migracao": "solucao_v2_decisao_da_auditoria",
                "origem": "auditoria",
                "de": "rejeitada_qualidade",
                "auditoria_id": aud_decidida,
                "revisao_id": revisao.id,
                "auditorias_invalidadas": [],
            }
            colunas = set(
                c.scalars(
                    text(
                        "SELECT column_name FROM information_schema.columns "
                        "WHERE table_name = 'revisoes_humanas'"
                    )
                )
            )
            assert {"em_lote", "fila_sugerida"} <= colunas

            # Depois da migracao: o analista decide a auto-aprovada antiga, e a ingestao nova
            # manda uma sem foto para a fila.
            c.execute(
                text("UPDATE leituras SET status_atual = 'aprovada_humano' WHERE id = :i"),
                {"i": auto_ap},
            )
            _historico(c, auto_ap, "aprovada_humano", f"usuario:{revisor}")
            nova_sem = _leitura(c, lote_id, 8, "fila_humana", com_foto=False)
            c.execute(
                text("UPDATE leituras SET fila_sugerida = 'sem_foto' WHERE id = :i"),
                {"i": nova_sem},
            )
            _historico(
                c, nova_sem, "fila_humana", "ingestao", detalhe='{"fila_sugerida": "sem_foto"}'
            )

        command.downgrade(cfg, ANTES)
        with engine.begin() as c:
            estado = dict(
                c.execute(
                    text("SELECT id, status_atual FROM leituras WHERE lote_id = :l"),
                    {"l": lote_id},
                ).all()
            )
            assert estado == {
                rej: "rejeitada_qualidade",
                rej_auditada: "rejeitada_qualidade",
                auto_ap: "aprovada_humano",  # decisao humana nao e desfeita
                sem: "sem_foto",
                fila_hum: "fila_humana",
                fila_seg: "fila_humana",
                fila_sem: "fila_humana",
                nova_sem: "sem_foto",
            }
            assert not c.scalar(
                text(
                    "SELECT count(*) FROM historico_status h JOIN leituras l "
                    "ON l.id = h.leitura_id WHERE l.lote_id = :l "
                    "AND h.detalhe->>'motivo' = 'solucao_v2_sem_decisao_automatica' "
                    "AND l.status_atual <> 'aprovada_humano'"
                ),
                {"l": lote_id},
            )
            assert c.scalar(
                text("SELECT invalidada_em IS NULL FROM auditorias_amostrais WHERE id = :i"),
                {"i": aud_pendente},
            )
            assert not c.scalar(
                text("SELECT count(*) FROM revisoes_humanas WHERE leitura_id = :i"),
                {"i": rej_auditada},
            )
            ultima_nova = c.execute(
                text(
                    "SELECT status, detalhe FROM historico_status WHERE leitura_id = :i "
                    "ORDER BY id DESC LIMIT 1"
                ),
                {"i": nova_sem},
            ).one()
            assert ultima_nova.status == "sem_foto"
            assert ultima_nova.detalhe == {"motivo": "downgrade_solucao_v2"}
    finally:
        engine.dispose()
        command.upgrade(cfg, "head")
        with engine.begin() as c:
            c.execute(text("DELETE FROM lotes WHERE nome = :n"), {"n": LOTE})
            c.execute(text("DELETE FROM usuarios WHERE email = 'revisor.migracao@campo.example'"))
