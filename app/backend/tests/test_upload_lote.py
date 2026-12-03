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
        params={"nome": nome},
        content=dados,
        headers=cabecalhos | {"Content-Type": "application/zip"},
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
    # leva B: a importacao entra na trilha de atividades
    from inspecao.models import EventoAdmin

    evento = db_session.scalar(select(EventoAdmin).where(EventoAdmin.acao == "lote_importado"))
    assert (evento.usuario_id, evento.alvo_id) == (contas["supervisor"].id, ls.LOTE)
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


# ------------------------------------------------------------------ leva A, gate


@pytest.mark.parametrize(
    "nome",
    [
        "PSP_EXTRATLEITIMPL_\u0660\u0661\u0660\u0661\u0669\u0669_0000",  # digitos arabes
        "PSP_EXTRATLEITIMPL_\uff10\uff11\uff10\uff11\uff19\uff19_0000",  # fullwidth
        f"{ls.LOTE}\n",
    ],
)
def test_nome_nao_ascii_ou_com_quebra_de_linha_e_recusado(nome):
    with pytest.raises(upload_mod.UploadInvalido):
        upload_mod.validar_nome_lote(f"{nome}.zip")
    from inspecao.ingest.parser import PADRAO_FOTO, PADRAO_LOTE

    assert PADRAO_LOTE.match(nome) is None
    assert PADRAO_FOTO.match(f"{nome}_{1:020d}_000.jpg") is None
    assert PADRAO_FOTO.match(ls.foto(1) + "\n") is None


def test_foto_com_digitos_nao_ascii_no_zip_e_recusada(tmp_path):
    estranha = f"{ls.PREFIXO}{'\u0661' * 20}_000.jpg"
    with pytest.raises(upload_mod.UploadInvalido, match="fora do padrao"):
        receber(tmp_path, [*entradas_boas(), (estranha, ls.jpeg_bytes())])


def test_api_recusa_nome_nao_ascii(client, contas, staging, com_notas):
    r = enviar(
        client,
        login(client, contas["supervisor"]),
        montar_zip(entradas_boas()),
        "PSP_EXTRATLEITIMPL_\uff10\uff11\uff10\uff11\uff19\uff19_0000.zip",
    )
    assert r.status_code == 422
    assert list(staging.iterdir()) == []


def test_corpo_acima_do_teto_413_sem_nginx(client, contas, staging, com_notas, monkeypatch):
    monkeypatch.setattr(upload_mod, "MAX_ZIP", 1000)
    cab = login(client, contas["supervisor"])
    # pelo Content-Length declarado
    r = enviar(client, cab, bytes(5000))
    assert r.status_code == 413
    # e durante a leitura, sem Content-Length (corpo em pedacos)
    r = client.post(
        "/lotes/upload",
        params={"nome": NOME_ZIP},
        content=iter([bytes(600), bytes(600)]),
        headers=cab,
    )
    assert r.status_code == 413
    assert list(staging.iterdir()) == []  # o temporario foi apagado


def test_sem_espaco_507_e_limpa(client, contas, db_session, staging, com_notas, monkeypatch):
    import errno

    def cheio(*a, **k):
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(upload_mod, "_extrair", cheio)
    r = enviar(client, login(client, contas["supervisor"]), montar_zip(entradas_boas()))
    assert r.status_code == 507
    assert "sem espaco no servidor" in r.json()["detail"]
    assert list(staging.iterdir()) == []  # nem temporario do ZIP nem pasta extraida
    assert db_session.scalar(select(Lote).where(Lote.nome == ls.LOTE)) is None


def test_sem_espaco_ao_gravar_o_corpo(client, contas, staging, com_notas, monkeypatch):
    import errno
    import os as os_mod

    original = os_mod.fdopen

    class Cheio:
        def __init__(self, arquivo):
            self.arquivo = arquivo

        def __enter__(self):
            return self

        def __exit__(self, *a):
            self.arquivo.close()

        def write(self, _):
            raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(
        "inspecao.routers.lotes.os.fdopen", lambda fd, modo: Cheio(original(fd, modo))
    )
    r = enviar(client, login(client, contas["supervisor"]), montar_zip(entradas_boas()))
    assert r.status_code == 507
    assert list(staging.iterdir()) == []


def test_dois_envios_do_mesmo_lote_ao_mesmo_tempo(tmp_path):
    """So um extrai: o rename da pasta e atomico; o outro recebe LoteJaExiste."""
    from concurrent.futures import ThreadPoolExecutor

    staging = tmp_path / "st"
    zips = []
    for i in range(2):
        z = tmp_path / f"envio{i}.zip"
        z.write_bytes(montar_zip(entradas_boas()))
        zips.append(z)

    def um(z):
        try:
            upload_mod.receber_zip(z, ls.LOTE, staging)
            return "ok"
        except upload_mod.LoteJaExiste:
            return "ja_existe"

    with ThreadPoolExecutor(2) as ex:
        resultados = sorted(ex.map(um, zips))
    assert resultados == ["ja_existe", "ok"]
    assert [p.name for p in staging.iterdir()] == [ls.LOTE]
    assert len(list((staging / ls.LOTE).iterdir())) == 1 + len(ls.FOTOS_EM_DISCO)


def _lote_que_falhou(client, contas, db_session, tmp_path, monkeypatch):
    r = enviar(client, login(client, contas["supervisor"]), montar_zip(entradas_boas()))
    assert r.status_code == 202, r.text

    def quebra(*a, **k):
        raise OSError("disco cheio")

    with monkeypatch.context() as m:
        m.setattr("inspecao.ingest.batch.ingerir", quebra)
        ctx = Contexto(
            settings=get_settings(),
            detector=DetectorNulo(),
            storage=LocalFileStorage(raiz=tmp_path / "storage"),
            politica=POLITICA_V0,
        )
        [job] = fila.reivindicar(db_session, "teste", lote=1)
        assert not processar_um(ctx, db_session, job)
    db_session.expire_all()
    return r.json()["lote_id"]


def test_descartar_lote_que_falhou_e_reenviar(
    client, contas, db_session, staging, com_notas, tmp_path, monkeypatch
):
    from inspecao.models import LogAcesso

    lote_id = _lote_que_falhou(client, contas, db_session, tmp_path, monkeypatch)
    cab_sup = login(client, contas["supervisor"])
    assert client.delete(f"/lotes/{lote_id}", headers=cab_sup).status_code == 403

    cab = login(client, contas["admin"])
    assert client.delete(f"/lotes/{lote_id}", headers=cab).status_code == 204
    db_session.expire_all()
    assert db_session.get(Lote, lote_id) is None
    assert not (staging / ls.LOTE).exists()
    registro = db_session.scalar(select(LogAcesso).where(LogAcesso.evento == "lote_descartado"))
    assert (registro.usuario_id, registro.identificador) == (
        contas["admin"].id,
        f"lote:{ls.LOTE}",
    )
    # leva B: tambem na trilha, e o registro de atividades mostra o descarte uma vez so
    from inspecao.models import EventoAdmin

    evento = db_session.scalar(select(EventoAdmin).where(EventoAdmin.acao == "lote_descartado"))
    assert (evento.usuario_id, evento.alvo_id) == (contas["admin"].id, ls.LOTE)
    registro = client.get(
        "/registro-atividades", params={"acao": "lote_descartado"}, headers=cab
    ).json()
    assert registro["total"] == 1 and registro["itens"][0]["fonte"] == "atividade"
    # o mesmo lote pode ser enviado de novo
    r = enviar(client, cab_sup, montar_zip(entradas_boas()))
    assert r.status_code == 202, r.text


def test_descartar_so_lote_que_falhou(client, contas, db_session, staging, com_notas):
    r = enviar(client, login(client, contas["supervisor"]), montar_zip(entradas_boas()))
    lote_id = r.json()["lote_id"]  # recebido, job pendente
    cab = login(client, contas["admin"])
    r = client.delete(f"/lotes/{lote_id}", headers=cab)
    assert r.status_code == 409
    assert "falhou" in r.json()["detail"]
    assert (staging / ls.LOTE).is_dir()
    assert client.delete("/lotes/999999", headers=cab).status_code == 404


def test_descartar_recusa_com_importacao_na_fila(
    client, contas, db_session, staging, com_notas, tmp_path, monkeypatch
):
    lote_id = _lote_que_falhou(client, contas, db_session, tmp_path, monkeypatch)
    cab = login(client, contas["admin"])
    # "Tentar de novo" enfileira a ingestao: enquanto ela esta pendente, nada de descartar
    r = client.post("/ingest/batch", json={"lote": ls.LOTE, "reprocessar": True}, headers=cab)
    assert r.status_code == 202, r.text
    r = client.delete(f"/lotes/{lote_id}", headers=cab)
    assert r.status_code == 409
    assert "em andamento" in r.json()["detail"]
    job = db_session.get(
        Job, client.get(f"/lotes/{lote_id}", headers=cab).json()["ultimo_job"]["id"]
    )
    job.status = StatusJob.PROCESSANDO.value
    db_session.flush()
    assert client.delete(f"/lotes/{lote_id}", headers=cab).status_code == 409
    assert db_session.get(Lote, lote_id) is not None
    assert (staging / ls.LOTE).is_dir()


def test_checagem_do_upload_nao_deixa_transacao_aberta(db_session, com_notas, monkeypatch):
    """Antes de ler o corpo (que pode levar minutos), a transacao da checagem e fechada."""
    from inspecao.routers import lotes as rotas

    chamadas = []
    monkeypatch.setattr(db_session, "rollback", lambda: chamadas.append("rollback"))
    rotas._checar_antes(db_session, ls.LOTE)
    assert chamadas == ["rollback"]
