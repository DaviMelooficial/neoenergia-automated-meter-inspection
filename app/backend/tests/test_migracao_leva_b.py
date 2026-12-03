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


LOTE_ROTULO = "PSP_EXTRATLEITIMPL_990526_0013"


def test_indice_do_rotulo_ativo_upgrade_e_downgrade():
    """a3d9f6e1c254: com o indice parcial, um rotulo substituido e um ativo da mesma foto e
    pessoa convivem; o downgrade apaga o substituido que colidiria e volta o indice cheio. O
    TRUNCATE de eventos_admin e recusado so com a migracao."""
    from alembic import command

    from inspecao.db import engine

    cfg = _cfg()
    engine.dispose()
    try:
        with engine.begin() as c:
            lote_id = c.scalar(
                text(
                    "INSERT INTO lotes (nome, csv_nome, checksum_csv, total_linhas, "
                    "total_fotos_disco) VALUES (:n, 'x.csv', :z, 1, 1) RETURNING id"
                ),
                {"n": LOTE_ROTULO, "z": "0" * 64},
            )
            foto = c.scalar(
                text(
                    "INSERT INTO fotos (lote_id, principal, nome_arquivo, id_externo, sequencia, "
                    "caminho_storage, bytes, sha256) VALUES (:l, false, :a, '1', 0, :a, 1, :s) "
                    "RETURNING id"
                ),
                {"l": lote_id, "a": f"{LOTE_ROTULO}_a.jpg", "s": "0" * 64},
            )
            usuario = c.scalar(
                text(
                    "INSERT INTO usuarios (nome, email, senha_hash, papel) VALUES "
                    "('m', 'migracao.rotulo@campo.example', 'x', 'auditor') RETURNING id"
                )
            )
            # o vinculo exato com a revisao nao importa aqui: rodada inspecao_m5 so tem
            # legivel e nao exige revisao, e o indice e por (foto, rodada, usuario)
            for substituido in ("now()", "NULL"):
                c.execute(
                    text(
                        "INSERT INTO rotulos (foto_id, usuario_id, rodada, legivel, "
                        f"substituido_em) VALUES (:f, :u, 'inspecao_m5', true, {substituido})"
                    ),
                    {"f": foto, "u": usuario},
                )
        command.downgrade(cfg, "e7a3c5b9f142")
        with engine.begin() as c:
            restantes = (
                c.execute(
                    text("SELECT substituido_em IS NULL FROM rotulos WHERE foto_id = :f"),
                    {"f": foto},
                )
                .scalars()
                .all()
            )
            assert restantes == [True]  # o substituido que colidiria saiu
            c.execute(text("TRUNCATE eventos_admin"))  # sem o gatilho de TRUNCATE, passa
        command.upgrade(cfg, "head")
        with engine.begin() as c:
            c.execute(
                text(
                    "INSERT INTO rotulos (foto_id, usuario_id, rodada, legivel, substituido_em) "
                    "VALUES (:f, :u, 'inspecao_m5', false, now())"
                ),
                {"f": foto, "u": usuario},
            )
        with engine.begin() as c:
            try:
                c.execute(text("TRUNCATE eventos_admin"))
                raise AssertionError("o gatilho nao barrou o TRUNCATE")
            except Exception as erro:
                assert "append-only" in str(erro)
    finally:
        engine.dispose()
        command.upgrade(cfg, "head")
        with engine.begin() as c:
            c.execute(text("DELETE FROM lotes WHERE nome = :n"), {"n": LOTE_ROTULO})
            c.execute(text("DELETE FROM usuarios WHERE email = 'migracao.rotulo@campo.example'"))
