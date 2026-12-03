"""Importacao de lote pela tela (POST /lotes/upload): ZIPs sinteticos, bons e maliciosos,
e o caminho inteiro ate o worker gravar o resultado no lote. Tudo ficticio (lote_sintetico)."""

import csv
import io
import stat
import zipfile

import pytest
from sqlalchemy import func, select

from inspecao.config import get_settings
from inspecao.enums import StatusJob, StatusLote, TipoJob
from inspecao.inference.detector import DetectorNulo
from inspecao.inference.politica import POLITICA_V0
from inspecao.ingest import upload as upload_mod
from inspecao.jobs import fila
from inspecao.jobs.handlers import Contexto
from inspecao.jobs.worker import processar_um
from inspecao.models import Job, Leitura, Lote, Quarentena
from inspecao.storage.local import LocalFileStorage
from tests import lote_sintetico as ls
from tests.usuarios_fixture import login

NOME_ZIP = f"{ls.LOTE}.zip"


def csv_bytes(cabecalho=ls.CABECALHO, linhas=ls.LINHAS) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";", lineterminator="\r\n")
    w.writerow(cabecalho)
    w.writerows(linhas)
    return buf.getvalue().encode("utf-8")


def montar_zip(entradas: list[tuple[str | zipfile.ZipInfo, bytes]]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for nome, dados in entradas:
            zf.writestr(nome, dados)
    return buf.getvalue()


def entradas_boas(pasta: str = "") -> list[tuple[str, bytes]]:
    jpg = ls.jpeg_bytes()
    return [(f"{pasta}BaseExtracao_01011999_Dia.csv", csv_bytes())] + [
        (f"{pasta}{nome}", jpg) for nome in ls.FOTOS_EM_DISCO
    ]


@pytest.fixture
def staging(tmp_path, monkeypatch):
    """Staging e storage temporarios para a API e para o worker."""
    pasta = tmp_path / "staging"
    pasta.mkdir()
    monkeypatch.setattr(get_settings(), "ingest_staging_dir", pasta)
    return pasta


@pytest.fixture
def com_notas(db_session):
    ls.garantir_notas(db_session)


def enviar(client, cabecalhos, dados: bytes, nome: str = NOME_ZIP):
    return client.post(
        "/lotes/upload",
        files={"arquivo": (nome, dados, "application/zip")},
        headers=cabecalhos,
    )


# ------------------------------------------------------------------ conferencia do ZIP


def receber(tmp_path, entradas, lote=ls.LOTE):
    caminho = tmp_path / "envio.zip"
    caminho.write_bytes(montar_zip(entradas))
    staging = tmp_path / "st"
    return upload_mod.receber_zip(caminho, lote, staging), staging


def test_zip_bom_extrai_na_pasta_do_lote(tmp_path):
    r, staging = receber(tmp_path, entradas_boas())
    assert r.pasta == staging / ls.LOTE
    assert r.fotos == len(ls.FOTOS_EM_DISCO)
    assert r.leituras == len(ls.LINHAS)
    assert sorted(p.name for p in r.pasta.iterdir()) == sorted(
        ["BaseExtracao_01011999_Dia.csv", *ls.FOTOS_EM_DISCO]
    )
    # nada de temporario sobrando no staging
    assert [p.name for p in staging.iterdir()] == [ls.LOTE]


def test_zip_com_a_pasta_do_lote_e_aceito_e_lixo_do_mac_ignorado(tmp_path):
    entradas = entradas_boas(pasta=f"{ls.LOTE}/") + [
        ("__MACOSX/._foto.jpg", b"x"),
        (f"{ls.LOTE}/.DS_Store", b"x"),
    ]
    r, _ = receber(tmp_path, entradas)
    assert r.fotos == len(ls.FOTOS_EM_DISCO)
    assert not (r.pasta / ".DS_Store").exists()


@pytest.mark.parametrize(
    ("entrada", "trecho"),
    [
        ("../fora.jpg", "caminho nao permitido"),
        (f"{ls.LOTE}/../../x.jpg", "caminho nao permitido"),
        ("/etc/passwd", "caminho nao permitido"),
        ("C:/x.jpg", "caminho nao permitido"),
        ("sub\\x.jpg", "caminho nao permitido"),
        ("outra/x.jpg", "fora da raiz"),
        (f"{ls.LOTE}/sub/x.jpg", "fora da raiz"),
    ],
)
def test_traversal_e_subpasta_sao_recusados(tmp_path, entrada, trecho):
    with pytest.raises(upload_mod.UploadInvalido, match=trecho):
        receber(tmp_path, [*entradas_boas(), (entrada, ls.jpeg_bytes())])
    assert not (tmp_path / "st" / ls.LOTE).exists()


def test_symlink_e_recusado(tmp_path):
    info = zipfile.ZipInfo(ls.foto(55))
    info.external_attr = (stat.S_IFLNK | 0o777) << 16
    with pytest.raises(upload_mod.UploadInvalido, match="symlink"):
        receber(tmp_path, [*entradas_boas(), (info, b"/etc/passwd")])


def test_bomba_pelo_tamanho_declarado(tmp_path, monkeypatch):
    monkeypatch.setattr(upload_mod, "MAX_DESCOMPACTADO", 50_000)
    grande = b"\xff\xd8" + bytes(2_000_000)  # comprime para quase nada
    with pytest.raises(upload_mod.UploadInvalido, match="500 MB"):
        receber(tmp_path, [*entradas_boas(), (ls.foto(77), grande)])


def test_bomba_pelos_bytes_reais_mesmo_com_cabecalho_mentindo(tmp_path):
    caminho = tmp_path / "z.zip"
    caminho.write_bytes(montar_zip([(ls.foto(1), b"\xff\xd8" + bytes(100_000))]))
    with zipfile.ZipFile(caminho) as zf:
        info = zf.infolist()[0]
        with pytest.raises(upload_mod.UploadInvalido, match="500 MB"):
            upload_mod._extrair(zf, info, tmp_path / "saida.jpg", restante=10_000)


def test_teto_de_entradas(tmp_path, monkeypatch):
    monkeypatch.setattr(upload_mod, "MAX_ENTRADAS", 3)
    with pytest.raises(upload_mod.UploadInvalido, match="mais de 3"):
        receber(tmp_path, entradas_boas())


@pytest.mark.parametrize(
    ("entrada", "trecho"),
    [
        (f"{ls.LOTE}_00000000000000000001_000.png", "so .csv e .jpg"),
        ("leiame.txt", "so .csv e .jpg"),
        ("foto_qualquer.jpg", "fora do padrao"),
        ("PSP_EXTRATLEITIMPL_020299_0000_00000000000000000001_000.jpg", "fora do padrao"),
    ],
)
def test_extensao_ou_nome_fora_do_padrao(tmp_path, entrada, trecho):
    with pytest.raises(upload_mod.UploadInvalido, match=trecho):
        receber(tmp_path, [*entradas_boas(), (entrada, ls.jpeg_bytes())])


def test_exatamente_um_csv(tmp_path):
    with pytest.raises(upload_mod.UploadInvalido, match="exatamente 1 CSV; tem 2"):
        receber(tmp_path, [*entradas_boas(), ("Outro.csv", csv_bytes())])
    with pytest.raises(upload_mod.UploadInvalido, match="exatamente 1 CSV; tem 0"):
        receber(tmp_path, entradas_boas()[1:])


def test_csv_com_cabecalho_errado(tmp_path):
    ruim = [("BaseExtracao.csv", csv_bytes(cabecalho=["a", "b", "c", "d"]))]
    with pytest.raises(upload_mod.UploadInvalido, match="cabecalho esperado"):
        receber(tmp_path, ruim + entradas_boas()[1:])
    assert not (tmp_path / "st" / ls.LOTE).exists()


def test_jpeg_falso(tmp_path):
    entradas = entradas_boas()
    entradas[1] = (entradas[1][0], b"<html>nao sou foto</html>")
    with pytest.raises(upload_mod.UploadInvalido, match="nao e uma imagem JPEG"):
        receber(tmp_path, entradas)
    assert not (tmp_path / "st" / ls.LOTE).exists()


def test_arquivo_que_nao_e_zip(tmp_path):
    caminho = tmp_path / "x.zip"
    caminho.write_bytes(b"isto nao e zip")
    with pytest.raises(upload_mod.UploadInvalido, match="nao e um ZIP"):
        upload_mod.receber_zip(caminho, ls.LOTE, tmp_path / "st")


def test_pasta_do_lote_ja_existente(tmp_path):
    (tmp_path / "st" / ls.LOTE).mkdir(parents=True)
    with pytest.raises(upload_mod.LoteJaExiste):
        receber(tmp_path, entradas_boas())


@pytest.mark.parametrize("nome", ["lote.zip", f"{ls.LOTE}.rar", f"{ls.LOTE}_x.zip", None])
def test_nome_do_lote_pelo_nome_do_zip(nome):
    with pytest.raises(upload_mod.UploadInvalido):
        upload_mod.validar_nome_lote(nome)
    assert upload_mod.validar_nome_lote(f"C:\\Users\\x\\{NOME_ZIP}") == ls.LOTE


# ------------------------------------------------------------------ API e worker


def test_upload_pela_api_ate_o_lote_concluido(
    client, contas, db_session, staging, com_notas, tmp_path
):
    r = enviar(client, login(client, contas["supervisor"]), montar_zip(entradas_boas()))
    assert r.status_code == 202, r.text
    corpo = r.json()
    assert corpo["lote"] == ls.LOTE
    assert (corpo["leituras"], corpo["fotos"]) == (len(ls.LINHAS), len(ls.FOTOS_EM_DISCO))
    assert (staging / ls.LOTE).is_dir()

    lote = db_session.get(Lote, corpo["lote_id"])
    assert lote.status_processamento == StatusLote.RECEBIDO.value
    assert lote.importado_por == contas["supervisor"].id
    assert lote.importado_em is not None
    job = db_session.get(Job, corpo["job_id"])
    assert (job.tipo, job.payload, job.max_tentativas) == (
        TipoJob.INGERIR_LOTE.value,
        {"lote": ls.LOTE, "reprocessar": False},
        1,
    )

    ctx = Contexto(
        settings=get_settings(),
        detector=DetectorNulo(),
        storage=LocalFileStorage(raiz=tmp_path / "storage"),
        politica=POLITICA_V0,
    )
    [reivindicado] = fila.reivindicar(db_session, "teste", lote=1)
    assert processar_um(ctx, db_session, reivindicado)

    db_session.expire_all()
    lote = db_session.get(Lote, corpo["lote_id"])
    assert lote.status_processamento == StatusLote.CONCLUIDO.value
    assert lote.importado_por == contas["supervisor"].id  # mesmo registro, sem DELETE
    assert lote.contagens["leituras"] == len(ls.LINHAS)
    assert lote.contagens["fotos"] == len(ls.FOTOS_EM_DISCO)
    assert lote.contagens["fotos_orfas"] == 1
    assert lote.contagens["sem_foto"] == len(ls.LINHAS_SEM_FOTO)
    n_quarentena = db_session.scalar(
        select(func.count()).select_from(Quarentena).where(Quarentena.lote_id == lote.id)
    )
    assert lote.contagens["quarentena_por_severidade"]["bloqueante"] >= 3
    assert sum(lote.contagens["quarentena_por_tipo"].values()) == n_quarentena
    assert sum(lote.contagens["quarentena_por_severidade"].values()) == n_quarentena
    assert (
        db_session.scalar(select(Leitura.id).where(Leitura.lote_id == lote.id).limit(1)) is not None
    )

    # mesmo lote de novo: 409 (banco), e nada muda no staging
    r2 = enviar(client, login(client, contas["supervisor"]), montar_zip(entradas_boas()))
    assert r2.status_code == 409
    assert "ja foi importado" in r2.json()["detail"]


def test_falha_na_ingestao_marca_o_lote_como_falhou(
    client, contas, db_session, staging, com_notas, tmp_path, monkeypatch
):
    r = enviar(client, login(client, contas["supervisor"]), montar_zip(entradas_boas()))
    assert r.status_code == 202, r.text
    from inspecao.jobs import handlers

    def quebra(*a, **k):
        raise OSError("disco cheio")

    monkeypatch.setattr("inspecao.ingest.batch.ingerir", quebra)
    ctx = Contexto(
        settings=get_settings(),
        detector=DetectorNulo(),
        storage=LocalFileStorage(raiz=tmp_path / "storage"),
        politica=POLITICA_V0,
    )
    [job] = fila.reivindicar(db_session, "teste", lote=1)
    assert not processar_um(ctx, db_session, job)
    db_session.expire_all()
    lote = db_session.get(Lote, r.json()["lote_id"])
    assert lote.status_processamento == StatusLote.FALHOU.value
    assert lote.erro_resumido == handlers.resumo_do_erro(OSError("x"))
    assert "traceback" not in lote.erro_resumido.lower()
    assert db_session.get(Job, job.id).status == StatusJob.ERRO.value

    # A tela mostra o motivo e o job; tentar de novo (admin) reaproveita o registro.
    det = client.get(f"/lotes/{lote.id}", headers=login(client, contas["supervisor"])).json()
    assert det["status_processamento"] == "falhou"
    assert det["ultimo_job"]["erro_resumido"] == lote.erro_resumido
    monkeypatch.undo()
    monkeypatch.setattr(get_settings(), "ingest_staging_dir", staging)
    r3 = client.post(
        "/ingest/batch",
        json={"lote": ls.LOTE, "reprocessar": True},
        headers=login(client, contas["admin"]),
    )
    assert r3.status_code == 202, r3.text
    [job2] = fila.reivindicar(db_session, "teste", lote=1)
    assert processar_um(ctx, db_session, job2)
    db_session.expire_all()
    lote = db_session.get(Lote, lote.id)
    assert lote.status_processamento == StatusLote.CONCLUIDO.value
    assert lote.erro_resumido is None


def test_upload_recusado_nao_deixa_nada(client, contas, db_session, staging, com_notas):
    entradas = entradas_boas()
    entradas[2] = (entradas[2][0], b"falso")
    r = enviar(client, login(client, contas["supervisor"]), montar_zip(entradas))
    assert r.status_code == 422
    assert "JPEG" in r.json()["detail"]
    assert list(staging.iterdir()) == []
    assert db_session.scalar(select(Lote).where(Lote.nome == ls.LOTE)) is None


def test_upload_com_pasta_ja_no_servidor(client, contas, staging, com_notas):
    (staging / ls.LOTE).mkdir()
    r = enviar(client, login(client, contas["supervisor"]), montar_zip(entradas_boas()))
    assert r.status_code == 409
    assert "ja estao no servidor" in r.json()["detail"]


def test_upload_sem_codigos_de_ocorrencia(client, contas, db_session, staging):
    from inspecao.models import NotaOcorrencia

    db_session.query(NotaOcorrencia).delete()
    db_session.flush()
    r = enviar(client, login(client, contas["supervisor"]), montar_zip(entradas_boas()))
    assert r.status_code == 409
    assert "Codigos de ocorrencia" in r.json()["detail"]
    assert list(staging.iterdir()) == []


def test_upload_nome_errado_e_permissao(client, contas, staging, com_notas):
    r = enviar(client, login(client, contas["supervisor"]), montar_zip(entradas_boas()), "x.zip")
    assert r.status_code == 422
    r = enviar(client, login(client, contas["auditor"]), montar_zip(entradas_boas()))
    assert r.status_code == 403
    assert list(staging.iterdir()) == []
