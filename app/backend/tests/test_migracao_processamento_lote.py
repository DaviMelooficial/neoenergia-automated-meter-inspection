"""Migracao d4e8a2c6f917 (processamento do lote): aditiva. Upgrade marca os lotes que ja
existem como `concluido` e grava as contagens a partir do banco; downgrade remove as colunas.
Dados commitados de verdade no banco de teste (descartavel) e apagados no fim. Ficticios."""

from sqlalchemy import inspect, text

from tests.conftest import RAIZ_BACKEND

ANTES = "c9a1e5b3d742"
LOTE = "PSP_EXTRATLEITIMPL_990226_0011"
LOTE_VAZIO = "PSP_EXTRATLEITIMPL_990226_0012"
COLUNAS = {"status_processamento", "erro_resumido", "contagens", "importado_por", "importado_em"}


def _cfg():
    from alembic.config import Config

    cfg = Config(str(RAIZ_BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(RAIZ_BACKEND / "migrations"))
    return cfg


def _colunas(engine) -> set[str]:
    return {c["name"] for c in inspect(engine).get_columns("lotes")}


def test_upgrade_e_downgrade_com_dados():
    from alembic import command

    from inspecao.db import engine

    cfg = _cfg()
    engine.dispose()
    command.downgrade(cfg, ANTES)
    try:
        assert not (COLUNAS & _colunas(engine))
        with engine.begin() as c:
            lote_id = c.scalar(
                text(
                    "INSERT INTO lotes (nome, csv_nome, checksum_csv, total_linhas, "
                    "total_fotos_disco) VALUES (:n, 'x.csv', :z, 2, 2) RETURNING id"
                ),
                {"n": LOTE, "z": "0" * 64},
            )
            vazio_id = c.scalar(
                text(
                    "INSERT INTO lotes (nome, csv_nome, checksum_csv, total_linhas, "
                    "total_fotos_disco) VALUES (:n, 'x.csv', :z, 0, 0) "
                    "RETURNING id"
                ),
                {"n": LOTE_VAZIO, "z": "1" * 64},
            )
            ids = []
            for linha in (2, 3):
                lid = c.scalar(
                    text(
                        "INSERT INTO leituras (lote_id, linha_csv, status_atual) "
                        "VALUES (:l, :n, 'fila_humana') RETURNING id"
                    ),
                    {"l": lote_id, "n": linha},
                )
                ids.append(lid)
                c.execute(
                    text(
                        "INSERT INTO leitura_medidores (leitura_id, numero, ordem) "
                        "VALUES (:i, :m, 0)"
                    ),
                    {"i": lid, "m": f"M{linha}"},
                )
            c.execute(
                text(
                    "INSERT INTO fotos (lote_id, leitura_id, principal, nome_arquivo, id_externo, "
                    "sequencia, caminho_storage, bytes, sha256) VALUES "
                    "(:l, :i, true, :a, '1', 0, :a, 1, :s), "
                    "(:l, NULL, false, :b, '2', 0, :b, 1, :s)"
                ),
                {
                    "l": lote_id,
                    "i": ids[0],
                    "a": f"{LOTE}_a.jpg",
                    "b": f"{LOTE}_b.jpg",
                    "s": "0" * 64,
                },
            )
            c.execute(
                text(
                    "INSERT INTO quarentena (lote_id, leitura_id, tipo, severidade) VALUES "
                    "(:l, :i, 'nota_exige_sem_foto', 'bloqueante'), "
                    "(:l, NULL, 'foto_orfa', 'informativo'), (:l, NULL, 'foto_orfa', 'informativo')"
                ),
                {"l": lote_id, "i": ids[1]},
            )
            # foto ausente como na ingestao: o mesmo nome citado duas vezes conta uma; o
            # arquivo que existe mas ja e de outra linha (`motivo`) nao e ausente
            c.execute(
                text(
                    "INSERT INTO quarentena (lote_id, leitura_id, tipo, severidade, detalhe) "
                    "VALUES (:l, :i, 'foto_referenciada_ausente', 'informativo', "
                    '\'{"foto_nome": "x.jpg"}\'), '
                    "(:l, :j, 'foto_referenciada_ausente', 'informativo', "
                    '\'{"foto_nome": "x.jpg"}\'), '
                    "(:l, :j, 'foto_referenciada_ausente', 'informativo', "
                    '\'{"foto_nome": "y.jpg", "motivo": "ligado a outra linha"}\')'
                ),
                {"l": lote_id, "i": ids[0], "j": ids[1]},
            )

        command.upgrade(cfg, "head")
        assert COLUNAS <= _colunas(engine)
        with engine.begin() as c:
            st, contagens, erro, por, em = c.execute(
                text(
                    "SELECT status_processamento, contagens, erro_resumido, importado_por, "
                    "importado_em FROM lotes WHERE id = :l"
                ),
                {"l": lote_id},
            ).one()
            vazio = c.scalar(text("SELECT contagens FROM lotes WHERE id = :l"), {"l": vazio_id})
        assert vazio["quarentena_por_severidade"] == {"bloqueante": 0, "informativo": 0}
        assert vazio["quarentena_por_tipo"] == {} and vazio["sem_foto"] == 0
        assert st == "concluido"
        assert (erro, por, em) == (None, None, None)
        assert contagens == {
            "leituras": 2,
            "medidores": 2,
            "fotos": 2,
            "fotos_orfas": 1,
            "fotos_ausentes": 1,
            "sem_foto": 1,
            "para_triagem": 1,
            "quarentena_por_severidade": {"bloqueante": 1, "informativo": 5},
            "quarentena_por_tipo": {
                "nota_exige_sem_foto": 1,
                "foto_orfa": 2,
                "foto_referenciada_ausente": 3,
            },
        }
        # a CHECK do status vale
        with engine.begin() as c:
            try:
                c.execute(
                    text("UPDATE lotes SET status_processamento = 'xyz' WHERE id = :l"),
                    {"l": lote_id},
                )
                raise AssertionError("CHECK nao barrou status invalido")
            except Exception as erro:  # IntegrityError
                assert "ck_lotes_status_processamento" in str(erro)

        command.downgrade(cfg, ANTES)
        assert not (COLUNAS & _colunas(engine))
        with engine.begin() as c:
            assert (
                c.scalar(text("SELECT count(*) FROM leituras WHERE lote_id = :l"), {"l": lote_id})
                == 2
            )
    finally:
        engine.dispose()
        command.upgrade(cfg, "head")
        with engine.begin() as c:
            c.execute(
                text("DELETE FROM lotes WHERE nome IN (:n, :v)"), {"n": LOTE, "v": LOTE_VAZIO}
            )
