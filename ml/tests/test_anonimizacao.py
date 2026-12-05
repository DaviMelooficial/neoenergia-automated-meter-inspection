"""Nome de foto do cliente fora do git: id anonimo, lote pela data e escolha da copia real.

Nomes ficticios (lote 990101, ids 1000...0001): nenhum existe na base.
"""

import csv
import hashlib
import re
from pathlib import Path

import pandas as pd
import pytest

from mlinsp import amostra_inspecao_m7, dados

NOME = "PSP_EXTRATLEITIMPL_990101_0000_10000000000000000001_000.jpg"
LOTE = "PSP_EXTRATLEITIMPL_990101_0000"
RAIZ = Path(__file__).resolve().parents[2]


def test_id_foto_e_sha256_truncado_e_so_vale_para_nome_do_cliente():
    esperado = "foto_" + hashlib.sha256(NOME.encode()).hexdigest()[:12]
    assert dados.id_foto(NOME) == dados.anonimizar(NOME) == esperado
    # id ja anonimo, nome de teste e lote passam iguais
    assert dados.anonimizar(esperado) == esperado
    assert dados.anonimizar("a.jpg") == "a.jpg"
    assert dados.lote_curto(LOTE) == "990101" and dados.lote_curto("990101") == "990101"


def test_rotulos_lab2_prefere_a_copia_real_e_para_sem_ela(tmp_path, capsys):
    versionado = tmp_path / "rotulos.csv"
    versionado.write_text("nome_arquivo\n", encoding="utf-8")
    with pytest.raises(SystemExit, match="rotulos_real.csv ausente"):
        dados.rotulos_lab2(versionado)
    # so quem nao junta rotulo e foto aceita o versionado, com aviso
    assert dados.rotulos_lab2(versionado, exigir_real=False) == versionado
    assert "rotulos_real.csv ausente" in capsys.readouterr().err

    real = tmp_path / dados.ROTULOS_LAB2_REAL
    real.write_text("nome_arquivo\n", encoding="utf-8")
    assert dados.rotulos_lab2(versionado) == real
    outro = tmp_path / "meus_rotulos.csv"
    assert dados.rotulos_lab2(outro) == outro


def test_rotulos_versionado_do_lab2_nao_tem_nome_de_foto():
    with (RAIZ / "lab-02" / "rotulos" / "rotulos.csv").open(encoding="utf-8") as f:
        nomes = [r["nome_arquivo"] for r in csv.DictReader(f)]
    assert len(nomes) == 500
    assert all(re.fullmatch(r"foto_[0-9a-f]{12}", n) for n in nomes)


def test_amostra_do_m7_grava_id_anonimo_e_preserva_inspecao_antiga(tmp_path):
    (tmp_path / "reports" / "r1").mkdir(parents=True)
    (tmp_path / "artifacts" / "m7" / "r1").mkdir(parents=True)
    (tmp_path / "reports" / "r1" / "qualidade.json").write_text(
        '{"limiar_rejeita": 0.9}', encoding="utf-8"
    )
    pd.DataFrame(
        {"arquivo": [NOME], "lote": [LOTE], "p_ilegivel": [0.99], "p_ruim_heuristica": [0.1]}
    ).to_csv(tmp_path / "artifacts" / "m7" / "r1" / "p_ilegivel_base.csv", index=False)
    destino = tmp_path / "reports" / "r1" / "inspecao_355.csv"
    # amostra gravada antes da anonimizacao, com o nome real e veredito
    destino.write_text(
        f"arquivo,lote,p_ilegivel,p_ruim_heuristica,legivel_inspecao,inspetor\n"
        f"{NOME},{LOTE},0.99,0.1,0,ana\n",
        encoding="utf-8",
    )
    amostra_inspecao_m7.gerar("r1", raiz=tmp_path)
    texto = destino.read_text(encoding="utf-8")
    assert NOME not in texto and LOTE not in texto
    g = pd.read_csv(destino, dtype=str, keep_default_na=False)
    assert g.loc[0, ["arquivo", "lote", "legivel_inspecao", "inspetor"]].tolist() == [
        dados.id_foto(NOME),
        "990101",
        "0",
        "ana",
    ]
