"""Exportacao das decisoes (GET /exportacoes/decisoes): uma linha por leitura decidida, CSV
com `;` e BOM para o Excel, XLSX, filtros de lote, periodo e status. Dados ficticios."""

import csv
import io
from datetime import UTC, datetime, timedelta

import pytest
from openpyxl import load_workbook
from sqlalchemy import select, update

from inspecao.auditoria import RECIFE
from inspecao.config import get_settings
from inspecao.enums import DecisaoHumana, MotivoReprovacao, StatusLeitura
from inspecao.models import HistoricoStatus, Leitura, RevisaoHumana, Usuario
from inspecao.routers.exportacoes import COLUNAS
from inspecao.routers.fila_humana import _aplicar_decisao
from tests import lote_sintetico as ls
from tests.usuarios_fixture import login


@pytest.fixture
def decididas(db_session, contas, tmp_path, monkeypatch):
    """Lote sintetico com 2 decisoes humanas nas leituras sem foto (linhas 3 e 5): uma
    reprovada uma a uma com observacao que parece formula, uma aprovada em lote."""
    staging = ls.criar_staging(tmp_path / "staging")
    monkeypatch.setattr(get_settings(), "ingest_staging_dir", staging)
    _, lote, _ = ls.ingerir_sintetico(db_session, staging, tmp_path / "storage")
    auditor = db_session.get(Usuario, contas["auditor"].id)
    auditor.nome = "Ana Analista"

    def leitura(linha):
        return db_session.scalar(
            select(Leitura).where(Leitura.lote_id == lote.id, Leitura.linha_csv == linha)
        )

    _aplicar_decisao(
        db_session, leitura(3), auditor, DecisaoHumana.REPROVADA, MotivoReprovacao.GLARE,
        "=HYPERLINK(\"x\")", False,
    )  # fmt: skip
    _aplicar_decisao(db_session, leitura(5), auditor, DecisaoHumana.APROVADA, None, None, True)
    db_session.flush()
    return lote


def baixar_csv(client, cab, **params):
    r = client.get("/exportacoes/decisoes", params=params, headers=cab)
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("text/csv")
    assert "attachment" in r.headers["content-disposition"]
    assert r.content.startswith("﻿".encode())
    return list(csv.reader(io.StringIO(r.content.decode("utf-8-sig")), delimiter=";"))


def test_csv_uma_linha_por_decidida(client, contas, decididas):
    linhas = baixar_csv(client, login(client, contas["supervisor"]), lote=ls.LOTE)
    assert linhas[0] == COLUNAS
    assert len(linhas) == 3  # cabecalho + 2 decididas; as pendentes ficam fora
    reprovada, aprovada = (dict(zip(COLUNAS, x, strict=True)) for x in linhas[1:])
    assert reprovada["Lote"] == ls.LOTE
    assert reprovada["Linha do CSV"] == "3"
    assert reprovada["Medidor(es)"] == "1002"
    assert reprovada["Nota"] == "Z901"
    assert reprovada["Decisão"] == "reprovada"
    assert reprovada["Motivo"] == "Reflexo"  # vocabulario do analista, nao `glare`
    assert reprovada["Observação"] == '\'=HYPERLINK("x")'  # nao vira formula no Excel
    assert reprovada["Analista"] == "Ana Analista"
    assert reprovada["Decisão em lote"] == "não"
    assert reprovada["Fila sugerida"] == "Sem foto"
    assert reprovada["Quarentena bloqueante"] == "sim"  # nota exige foto e nao tem
    datetime.strptime(reprovada["Decidido em (America/Recife)"], "%d/%m/%Y %H:%M:%S")
    assert aprovada["Decisão"] == "aprovada" and aprovada["Motivo"] == ""
    assert aprovada["Decisão em lote"] == "sim"
    assert aprovada["Quarentena bloqueante"] == "não"


def test_hora_em_recife(client, contas, db_session, decididas):
    quando = datetime(2026, 12, 1, 2, 30, tzinfo=UTC)  # 23:30 de 30/11 em Recife
    db_session.execute(update(RevisaoHumana).values(criado_em=quando))
    db_session.flush()
    linhas = baixar_csv(client, login(client, contas["supervisor"]), lote=ls.LOTE)
    assert {x[10] for x in linhas[1:]} == {"30/11/2026 23:30:00"}

    # periodo pelo dia da decisao em Recife
    cab = login(client, contas["supervisor"])
    assert len(baixar_csv(client, cab, de="2026-11-30", ate="2026-11-30")) == 3
    assert len(baixar_csv(client, cab, de="2026-12-01")) == 1


def test_status_todas_inclui_pendentes_com_decisao_vazia(client, contas, decididas):
    linhas = baixar_csv(client, login(client, contas["supervisor"]), lote=ls.LOTE, status="todas")
    assert len(linhas) == 1 + len(ls.LINHAS)
    pendentes = [x for x in linhas[1:] if x[6] == ""]
    assert len(pendentes) == len(ls.LINHAS) - 2
    assert all(x[9] == "" and x[10] == "" for x in pendentes)
    # foto principal: id externo e arquivo
    linha2 = next(x for x in linhas[1:] if x[1] == "2")
    assert linha2[3] == f"{1:020d}" and linha2[4] == ls.foto(1)
    linha6 = next(x for x in linhas[1:] if x[1] == "6")
    assert linha6[2] == "2001/2002/F2003"


def test_decisao_automatica_antiga(client, contas, db_session, decididas):
    """Leitura decidida pela maquina antes da v2: sem analista, data do historico."""
    leitura = db_session.scalar(
        select(Leitura).where(Leitura.lote_id == decididas.id, Leitura.linha_csv == 9)
    )
    leitura.status_atual = StatusLeitura.AUTO_REJEITADA.value
    db_session.add(HistoricoStatus(leitura_id=leitura.id, status="auto_rejeitada", ator="modelo:x"))
    db_session.flush()
    linhas = baixar_csv(client, login(client, contas["supervisor"]), lote=ls.LOTE)
    auto = next(x for x in linhas[1:] if x[1] == "9")
    assert auto[6] == "reprovada" and auto[9] == "decisão automática" and auto[10] != ""


def test_xlsx(client, contas, decididas):
    r = client.get(
        "/exportacoes/decisoes",
        params={"lote": ls.LOTE, "formato": "xlsx"},
        headers=login(client, contas["supervisor"]),
    )
    assert r.status_code == 200
    assert "spreadsheetml" in r.headers["content-type"]
    livro = load_workbook(io.BytesIO(r.content))
    aba = livro.active
    linhas = list(aba.iter_rows(values_only=True))
    assert list(linhas[0]) == COLUNAS
    assert len(linhas) == 3
    assert isinstance(linhas[1][10], datetime)
    agora_recife = datetime.now(RECIFE).replace(tzinfo=None)
    assert abs(linhas[1][10] - agora_recife) < timedelta(minutes=5)
    # sem o prefixo do CSV: a celula e texto, nao formula
    assert linhas[1][8] == '=HYPERLINK("x")'
    assert aba.cell(row=2, column=9).data_type == "s"
    import zipfile

    with zipfile.ZipFile(io.BytesIO(r.content)) as z:
        planilha = z.read("xl/worksheets/sheet1.xml").decode()
    assert "<f>" not in planilha


def test_validacoes_e_permissao(client, contas, decididas):
    cab = login(client, contas["supervisor"])
    r = client.get("/exportacoes/decisoes", params={"status": "todas"}, headers=cab)
    assert r.status_code == 422
    r = client.get(
        "/exportacoes/decisoes", params={"de": "2026-12-02", "ate": "2026-12-01"}, headers=cab
    )
    assert r.status_code == 422
    r = client.get(
        "/exportacoes/decisoes", params={"lote": "PSP_EXTRATLEITIMPL_020299_0000"}, headers=cab
    )
    assert r.status_code == 404
    r = client.get("/exportacoes/decisoes", headers=login(client, contas["auditor"]))
    assert r.status_code == 403


def test_quarentena_bloqueante_so_pendente(client, contas, db_session, decididas):
    from inspecao.models import Quarentena

    leitura = db_session.scalar(
        select(Leitura).where(Leitura.lote_id == decididas.id, Leitura.linha_csv == 3)
    )
    for q in db_session.scalars(select(Quarentena).where(Quarentena.leitura_id == leitura.id)):
        q.resolvido = True
    db_session.flush()
    linhas = baixar_csv(client, login(client, contas["supervisor"]), lote=ls.LOTE)
    linha3 = next(x for x in linhas[1:] if x[1] == "3")
    assert linha3[13] == "não"


def test_motivo_fora_do_enum_nao_corta_o_arquivo(
    client, contas, db_session, decididas, caplog, monkeypatch
):
    from sqlalchemy import text

    from inspecao.routers import exportacoes

    monkeypatch.setattr(exportacoes.log, "disabled", False)
    monkeypatch.setattr(exportacoes, "_MOTIVOS_AVISADOS", set())
    # dado antigo fora do vocabulario (a CHECK do banco e contornada so nesta transacao)
    db_session.execute(
        text("ALTER TABLE revisoes_humanas DROP CONSTRAINT IF EXISTS ck_revisoes_motivo")
    )
    db_session.execute(
        update(RevisaoHumana).where(RevisaoHumana.motivo.is_not(None)).values(motivo="antigo_x")
    )
    db_session.flush()
    linhas = baixar_csv(client, login(client, contas["supervisor"]), lote=ls.LOTE)
    assert len(linhas) == 3
    assert next(x for x in linhas[1:] if x[1] == "3")[7] == "antigo_x"
    assert "motivo fora do vocabulario" in caplog.text
    # o aviso sai uma vez por valor, nao uma por linha nem por exportacao
    assert caplog.text.count("'antigo_x'") == 1
    baixar_csv(client, login(client, contas["supervisor"]), lote=ls.LOTE)
    assert caplog.text.count("'antigo_x'") == 1


def test_toda_decidida_tem_data_de_decisao(client, contas, db_session, decididas):
    """Humana (revisao) e automatica (historico): nenhuma linha decidida sai sem data."""
    leitura = db_session.scalar(
        select(Leitura).where(Leitura.lote_id == decididas.id, Leitura.linha_csv == 9)
    )
    leitura.status_atual = StatusLeitura.AUTO_APROVADA.value
    db_session.add(HistoricoStatus(leitura_id=leitura.id, status="auto_aprovada", ator="modelo:x"))
    db_session.flush()
    linhas = baixar_csv(client, login(client, contas["supervisor"]), status="todas", lote=ls.LOTE)
    decididas_csv = [x for x in linhas[1:] if x[6]]
    assert len(decididas_csv) == 3
    assert all(x[10] for x in decididas_csv)
    pendentes = [x for x in linhas[1:] if not x[6]]
    assert all(not x[10] for x in pendentes)


def test_em_auditoria_exporta_tudo_marcado(client, contas, db_session, decididas):
    """Regra do Davi: a decisao com auditoria pendente sai (entrega D+1), marcada na ultima
    coluna; o analista fica vazio para quem nao e admin, o resto continua."""
    from inspecao.models import AuditoriaAmostral

    assert COLUNAS[-1] == "Em auditoria" and COLUNAS[-2] == "Quarentena bloqueante"
    reprovada = db_session.scalar(
        select(Leitura).where(Leitura.lote_id == decididas.id, Leitura.linha_csv == 3)
    )
    rev = db_session.scalar(select(RevisaoHumana).where(RevisaoHumana.leitura_id == reprovada.id))
    db_session.add(
        AuditoriaAmostral(
            leitura_id=reprovada.id,
            origem="fila",
            revisao_id=rev.id,
            revisor_original_id=rev.usuario_id,
        )
    )
    db_session.flush()

    def por_linha(conta):
        linhas = baixar_csv(client, login(client, contas[conta]), lote=ls.LOTE)
        assert linhas[0] == COLUNAS
        return {x[1]: dict(zip(COLUNAS, x, strict=True)) for x in linhas[1:]}

    sup = por_linha("supervisor")
    assert len(sup) == 2  # nada fica de fora
    em_aud, livre = sup["3"], sup["5"]
    assert em_aud["Em auditoria"] == "sim" and em_aud["Analista"] == ""
    assert em_aud["Decisão"] == "reprovada" and em_aud["Motivo"] == "Reflexo"
    assert em_aud["Decidido em (America/Recife)"] != ""
    assert livre["Em auditoria"] == "não" and livre["Analista"] == "Ana Analista"

    adm = por_linha("admin")
    assert adm["3"]["Em auditoria"] == "sim" and adm["3"]["Analista"] == "Ana Analista"

    # XLSX: a mesma coluna no fim
    r = client.get(
        "/exportacoes/decisoes",
        params={"lote": ls.LOTE, "formato": "xlsx"},
        headers=login(client, contas["supervisor"]),
    )
    aba = load_workbook(io.BytesIO(r.content)).active
    cab = [c.value for c in aba[1]]
    assert cab == COLUNAS
    linhas = {str(row[1]): row for row in aba.iter_rows(min_row=2, values_only=True)}
    assert linhas["3"][-1] == "sim" and linhas["3"][COLUNAS.index("Analista")] in ("", None)
