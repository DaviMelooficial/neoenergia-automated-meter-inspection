"""Guarda do notebook e do zip da entrega: nome/id de foto, JPEG, copia real e coluna de leitura.

Ids e nomes ficticios: lote 990101 e ids que nao existem na base.
"""

import json
import zipfile

from mlinsp import dado_cliente as dc

# faz o papel de um id da base; montado em duas partes para o proprio teste passar na guarda do zip
ID_REAL_FALSO = "9876543210" * 2


def test_achados_texto():
    assert dc.achados_texto("auroc 0.00011157989501953125, n 292") == []
    assert dc.achados_texto("foto PSP_EXTRATLEITIMPL_990101_0000_10000000000000000001_000.jpg") == []
    assert dc.achados_texto("ficticio 12345678901234567890") == []
    assert dc.achados_texto(f"id {ID_REAL_FALSO}") == ["id de foto de 20 digitos"]
    assert "nome de foto do cliente" in dc.achados_texto(
        f"PSP_EXTRATLEITIMPL_990101_0000_{ID_REAL_FALSO}_000.jpg")
    # id real dentro de uma sequencia maior de digitos: so a base pega
    texto = f"x 7{ID_REAL_FALSO}7 y"
    assert dc.achados_texto(texto) == []
    assert dc.achados_texto(texto, {ID_REAL_FALSO}) == ["id real de foto da base"]


def test_ids_da_base(tmp_path):
    (tmp_path / "lote").mkdir()
    (tmp_path / "lote" / f"PSP_EXTRATLEITIMPL_990101_0000_{ID_REAL_FALSO}_000.JPG").write_bytes(b"")
    (tmp_path / "lote" / "planilha.csv").write_text("x", encoding="utf-8")
    assert dc.ids_da_base(tmp_path) == {ID_REAL_FALSO}
    assert dc.ids_da_base(None) == set() and dc.ids_da_base(tmp_path / "nao_existe") == set()


def _nb(tmp_path, saidas):
    p = tmp_path / "nb.ipynb"
    p.write_text(json.dumps({"cells": [{"cell_type": "code", "outputs": saidas}]}), encoding="utf-8")
    return p


def test_conferir_notebook(tmp_path):
    ok = _nb(tmp_path, [{"output_type": "stream", "text": ["auroc 0.923\n"]},
                        {"output_type": "display_data", "data": {"image/png": "AAA"}}])
    assert dc.conferir_notebook(ok) == ([], 1)
    ruim = _nb(tmp_path, [{"output_type": "stream", "text": [f"foto {ID_REAL_FALSO}\n"]},
                          {"output_type": "display_data", "data": {"image/jpeg": "AAA"}},
                          {"output_type": "error", "ename": "X"}])
    erros, _ = dc.conferir_notebook(ruim)
    assert len(erros) == 3


def _zip(tmp_path, arquivos):
    p = tmp_path / "e.zip"
    with zipfile.ZipFile(p, "w") as z:
        for nome, texto in arquivos.items():
            z.writestr(nome, texto)
    return p


def test_conferir_zip(tmp_path):
    ok = _zip(tmp_path, {
        "e/ml/reports/ocr_m9c_erros.csv": "finalista,localizacao,rotulo,previsto,n\nF4,auto,0,8,4\n",
        "e/ml/reports/ocr_metricas.csv": "abordagem,sem_leitura,acerto\nA,0.1,0.3\n",
        "e/README.md": "auroc 0.923"})
    assert dc.conferir_zip(ok) == ([], 3)
    ruim = _zip(tmp_path, {
        "e/foto.JPEG": "x",
        "e/rotulos/principal_real.csv": "id_foto\nfoto_ab\n",
        "e/a.csv": "id_foto,leitura_humana\nfoto_ab,1\n",
        "e/b.csv": "id_foto,rotulo\nfoto_ab,1\n",
        # a excecao da matriz por digito so aceita valor de um caractere
        "e/ml/reports/ocr_m9c_erros.csv": "finalista,rotulo,previsto,n\nF4,0123,8,4\n"})
    erros, _ = dc.conferir_zip(ruim)
    assert len(erros) == 5
    assert any("ocr_m9c_erros.csv: coluna de leitura ['rotulo']" in e for e in erros)
