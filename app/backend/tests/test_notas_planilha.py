"""Codigos de ocorrencia: a ingestao usa o banco e so le a planilha quando o banco esta vazio
(no container o arquivo nao existe); o admin carrega a planilha pela tela com previa."""

import io
from pathlib import Path

import pytest
from openpyxl import Workbook
from sqlalchemy import delete, select

from inspecao.ingest import notas as notas_mod
from inspecao.models import NotaOcorrencia
from tests.usuarios_fixture import login

CABECALHO = ("NOTA", "DESCRIÇÃO", "NOTA EXIGE FOTO?")


def planilha(linhas, cabecalho=CABECALHO) -> bytes:
    livro = Workbook()
    aba = livro.active
    aba.append(cabecalho)
    for linha in linhas:
        aba.append(linha)
    buf = io.BytesIO()
    livro.save(buf)
    return buf.getvalue()


@pytest.fixture
def sem_notas(db_session):
    db_session.execute(delete(NotaOcorrencia))
    db_session.flush()


def test_banco_com_codigos_nao_le_a_planilha(db_session, sem_notas, tmp_path):
    db_session.add(NotaOcorrencia(codigo="Z901", descricao="x", exige_foto=True))
    db_session.flush()
    ausente = tmp_path / "nao_existe.xlsx"
    assert notas_mod.garantir_carregadas(db_session, ausente) == 1


def test_banco_vazio_carrega_da_planilha(db_session, sem_notas, tmp_path):
    arquivo = tmp_path / "notas.xlsx"
    arquivo.write_bytes(planilha([("Z901", "exige", "SIM"), ("Z902", "nao exige", "NAO")]))
    assert notas_mod.garantir_carregadas(db_session, arquivo) == 2
    assert db_session.get(NotaOcorrencia, "Z901").exige_foto is True
    assert db_session.get(NotaOcorrencia, "Z902").exige_foto is False


def test_banco_vazio_e_sem_planilha_falha_com_mensagem(db_session, sem_notas, tmp_path):
    with pytest.raises(notas_mod.NotasNaoCarregadas, match="Codigos de ocorrencia"):
        notas_mod.garantir_carregadas(db_session, tmp_path / "nao_existe.xlsx")


def test_job_de_ingestao_sem_planilha_usa_o_banco(db_session, tmp_path, monkeypatch):
    """O handler do worker nao depende do arquivo (Docker): com codigos no banco, ingere."""
    from inspecao.config import get_settings
    from inspecao.inference.detector import DetectorNulo
    from inspecao.jobs.handlers import Contexto, ingerir_lote
    from inspecao.models import Lote
    from inspecao.storage.local import LocalFileStorage
    from tests import lote_sintetico as ls

    staging = ls.criar_staging(tmp_path / "staging")
    ls.garantir_notas(db_session)
    monkeypatch.setattr(get_settings(), "ingest_staging_dir", staging)
    monkeypatch.setattr(get_settings(), "ingest_notas_xlsx", Path(tmp_path / "nao_existe.xlsx"))
    ctx = Contexto(
        settings=get_settings(),
        detector=DetectorNulo(),
        storage=LocalFileStorage(raiz=tmp_path / "storage"),
    )
    depois = ingerir_lote(ctx, db_session, {"lote": ls.LOTE})
    assert callable(depois)
    assert db_session.scalar(select(Lote).where(Lote.nome == ls.LOTE)).total_linhas == len(
        ls.LINHAS
    )


def test_previa_e_confirmacao_pela_api(client, contas, db_session, sem_notas):
    db_session.add_all(
        [
            NotaOcorrencia(codigo="A1", descricao="antiga", exige_foto=False),
            NotaOcorrencia(codigo="B2", descricao="igual", exige_foto=True),
            NotaOcorrencia(codigo="C3", descricao="sai da planilha", exige_foto=True),
        ]
    )
    db_session.flush()
    dados = planilha(
        [("A1", "nova descricao", "SIM"), ("B2", "igual", "SIM"), ("D4", "novo", "NAO")]
    )
    cab = login(client, contas["admin"])
    arquivo = {"arquivo": ("notas.xlsx", dados, "application/octet-stream")}

    r = client.post("/notas/planilha", files=arquivo, headers=cab)
    assert r.status_code == 200, r.text
    previa = r.json()
    assert previa["aplicado"] is False
    assert [n["codigo"] for n in previa["novos"]] == ["D4"]
    assert previa["alterados"] == [
        {
            "codigo": "A1",
            "descricao_antes": "antiga",
            "descricao": "nova descricao",
            "exige_foto_antes": False,
            "exige_foto": True,
        }
    ]
    assert previa["sem_mudanca"] == 1
    assert previa["ausentes_na_planilha"] == ["C3"]
    assert db_session.get(NotaOcorrencia, "D4") is None  # previa nao grava

    r = client.post("/notas/planilha?confirmar=true", files=arquivo, headers=cab)
    assert r.status_code == 200
    assert r.json()["aplicado"] is True
    db_session.expire_all()
    assert db_session.get(NotaOcorrencia, "A1").descricao == "nova descricao"
    assert db_session.get(NotaOcorrencia, "D4") is not None
    assert db_session.get(NotaOcorrencia, "C3") is not None  # ausente nao e apagado

    lista = client.get("/notas", headers=cab).json()
    assert [n["codigo"] for n in lista] == ["A1", "B2", "C3", "D4"]


@pytest.mark.parametrize(
    ("dados", "trecho"),
    [
        (b"nao sou xlsx", "nao e uma planilha"),
        (planilha([("Z1", "x", "SIM")], cabecalho=("COD", "X", "Y")), "cabecalho inesperado"),
        (planilha([("CODIGOMUITOLONGO", "x", "SIM")]), "mais de 10"),
        (planilha([("Z1", "x", "SIM"), ("Z1", "y", "NAO")]), "repetido"),
        (planilha([]), "nao tem codigos"),
        (planilha([("Z1", "x", "SIM"), ("Z2", "y", "TALVEZ")]), "linha 3: NOTA EXIGE FOTO?"),
        (planilha([("Z1", "x", None)]), "linha 2: NOTA EXIGE FOTO?"),
    ],
)
def test_planilha_invalida_422(client, contas, dados, trecho):
    r = client.post(
        "/notas/planilha",
        files={"arquivo": ("n.xlsx", dados, "application/octet-stream")},
        headers=login(client, contas["admin"]),
    )
    assert r.status_code == 422
    assert trecho in r.json()["detail"]


def test_so_admin(client, contas):
    cab = login(client, contas["supervisor"])
    assert client.get("/notas", headers=cab).status_code == 403
    r = client.post(
        "/notas/planilha",
        files={"arquivo": ("n.xlsx", planilha([("Z1", "x", "SIM")]), "application/x")},
        headers=cab,
    )
    assert r.status_code == 403


def test_sim_nao_com_e_sem_acento_e_codigo_normalizado():
    lidas = notas_mod.ler_planilha(
        io.BytesIO(planilha([(" t 111 ", "a", "sim"), ("b101", "b", "Não"), ("C1", "c", " NAO ")]))
    )
    assert [(n.codigo, n.exige_foto) for n in lidas] == [
        ("T111", True),
        ("B101", False),
        ("C1", False),
    ]


def test_openpyxl_le_com_defusedxml():
    import openpyxl.xml

    assert openpyxl.xml.DEFUSEDXML is True


def test_codigo_normalizado_igual_no_csv_e_na_planilha(db_session, sem_notas):
    """ "t111" num lado e "T111" no outro sao o mesmo codigo: nada de codigo nao mapeado."""
    from inspecao.ingest.parser import ler_csv, normalizar_codigo
    from inspecao.ingest.validacao import validar_lote
    from inspecao.models import Leitura, Lote

    assert normalizar_codigo(" t 111 ") == normalizar_codigo("T111") == "T111"
    cab = "Numero do medidor;Posicao do medidor lida;Nota de Leitura Atual;Foto do medidor"
    csv_texto = f"{cab}\r\n1;10;t111;NA\r\n2;20;T 112;NA\r\n"
    linhas = list(ler_csv(io.StringIO(csv_texto, newline="")))
    assert [ln.nota_codigo for ln in linhas] == ["T111", "T112"]

    # planilha com "T111" (normalizada) e um codigo antigo gravado minusculo, "t112"
    notas_mod.aplicar(
        db_session, notas_mod.ler_planilha(io.BytesIO(planilha([("T111", "a", "NAO")])))
    )
    db_session.add(NotaOcorrencia(codigo="t112", descricao="antigo", exige_foto=False))
    lote = Lote(nome="PSP_EXTRATLEITIMPL_020299_0001", csv_nome="x", checksum_csv="x")
    db_session.add(lote)
    db_session.flush()
    ids = {}
    for ln in linhas:
        leitura = Leitura(lote_id=lote.id, linha_csv=ln.linha_csv, status_atual="recebida")
        db_session.add(leitura)
        db_session.flush()
        ids[ln.linha_csv] = leitura.id
    from inspecao.estados import registrar_estado_inicial

    registrar_estado_inicial(db_session, ids.values(), "ingestao")
    resumo = validar_lote(db_session, lote.id, linhas, ids, set())
    assert "codigo_nao_mapeado" not in resumo.quarentena_por_tipo
