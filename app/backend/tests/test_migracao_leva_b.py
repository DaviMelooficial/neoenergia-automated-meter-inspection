"""Migracao e7a3c5b9f142 (leva B): aditiva. Upgrade cria `rotulos.substituido_em`,
`tratamentos_divergencia`, `eventos_admin` (com o gatilho append-only) e `configuracoes`, sem
mudar dado existente; downgrade remove tudo. Dados ficticios commitados no banco de teste
(descartavel) e apagados no fim."""

from sqlalchemy import inspect, text

from tests.conftest import RAIZ_BACKEND

ANTES = "d4e8a2c6f917"
TABELAS = {"tratamentos_divergencia", "eventos_admin", "configuracoes"}
LOTE = "PSP_EXTRATLEITIMPL_990526_0012"


def _cfg():
    from alembic.config import Config

    cfg = Config(str(RAIZ_BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(RAIZ_BACKEND / "migrations"))
    return cfg


def _estado(engine) -> tuple[set[str], bool]:
    insp = inspect(engine)
    tabelas = set(insp.get_table_names()) & TABELAS
    coluna = "substituido_em" in {c["name"] for c in insp.get_columns("rotulos")}
    return tabelas, coluna


def test_upgrade_e_downgrade():
    from alembic import command

    from inspecao.db import engine

    cfg = _cfg()
    engine.dispose()
    command.downgrade(cfg, ANTES)
    try:
        assert _estado(engine) == (set(), False)
        with engine.begin() as c:
            lote_id = c.scalar(
                text(
                    "INSERT INTO lotes (nome, csv_nome, checksum_csv, total_linhas, "
                    "total_fotos_disco) VALUES (:n, 'x.csv', :z, 1, 0) RETURNING id"
                ),
                {"n": LOTE, "z": "0" * 64},
            )
            c.execute(
                text(
                    "INSERT INTO leituras (lote_id, linha_csv, status_atual) "
                    "VALUES (:l, 2, 'aprovada_humano')"
                ),
                {"l": lote_id},
            )

        command.upgrade(cfg, "head")
        assert _estado(engine) == (TABELAS, True)
        with engine.begin() as c:
            # dado existente intacto
            assert (
                c.scalar(
                    text("SELECT status_atual FROM leituras WHERE lote_id = :l"), {"l": lote_id}
                )
                == "aprovada_humano"
            )
            evento = c.scalar(
                text("INSERT INTO eventos_admin (acao) VALUES ('exportacao') RETURNING id")
            )
        with engine.begin() as c:
            try:
                c.execute(text("DELETE FROM eventos_admin WHERE id = :i"), {"i": evento})
                raise AssertionError("o gatilho nao barrou o DELETE")
            except Exception as erro:
                assert "append-only" in str(erro)

        command.downgrade(cfg, ANTES)
        assert _estado(engine) == (set(), False)
        with engine.begin() as c:
            assert (
                c.scalar(text("SELECT count(*) FROM leituras WHERE lote_id = :l"), {"l": lote_id})
                == 1
            )
    finally:
        engine.dispose()
        command.upgrade(cfg, "head")
        with engine.begin() as c:
            c.execute(text("DELETE FROM lotes WHERE nome = :n"), {"n": LOTE})
