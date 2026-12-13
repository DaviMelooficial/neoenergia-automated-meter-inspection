"""Rotulos v2.2 da entrega final: CSVs anonimos sem leitura, copias reais na mesma ordem, kappa.

Nomes de foto e leituras ficticios (lote 990101, ids 1000...000N): nenhum existe na base.
"""

import csv
import re
from pathlib import Path

import pytest

from mlinsp import rotulos_entrega as rotent
from mlinsp.dados import id_foto

RAIZ = Path(__file__).resolve().parents[2]
ENTREGA = RAIZ / "entrega-deep-learning" / "rotulos"
LOTE = "PSP_EXTRATLEITIMPL_990101_0000"
CAB_V20 = ("nome_arquivo,lote,conjunto,rotulador,cena,legivel,leitura,motivo_reflexo,motivo_foco,"
           "motivo_obstrucao,motivo_enquadramento,motivo_display_apagado,motivo_outro,quadro,pulada,"
           "segundos_na_foto,gravado_em")
CAB_CONS = ("nome_arquivo,lote,conjunto,n_rotuladores,esquema,origem,cena,legivel,leitura,motivo,"
            "origem_motivo,quadro,empate,estrato,peso")


def nome(i: int) -> str:
    return f"{LOTE}_{10000000000000000000 + i}_000.jpg"


def _escrever(caminho: Path, cabecalho: str, linhas: list[str]) -> None:
    caminho.parent.mkdir(parents=True, exist_ok=True)
    caminho.write_text("\n".join([cabecalho, *linhas]) + "\n", encoding="utf-8")


@pytest.fixture
def base(tmp_path):
    orig = tmp_path / "_rotulador_v2"
    _escrever(orig / "amostra.csv", "arquivo,x0", [f"{nome(i)},{'10' if i % 2 else ''}"
                                                   for i in range(1, 7)])
    # piloto: fotos 1-4, duas pessoas; a e b discordam so na cena da foto 4
    for pessoa, cena4 in (("ana", "digital"), ("bia", "sem_display")):
        linhas = [f"{nome(1)},{LOTE},piloto,{pessoa},digital,1,0012345,,,,,,,certo,0,3.1,t",
                  f"{nome(2)},{LOTE},piloto,{pessoa},digital,0,,1,0,0,0,0,0,errado,0,4.0,t",
                  f"{nome(3)},{LOTE},piloto,{pessoa},sem_display,0,,,,,,,,,0,1.0,t",
                  f"{nome(4)},{LOTE},piloto,{pessoa},{cena4},0,,,,,,,,,0,2.0,t"]
        # ordem de gravacao diferente da ordem do nome: o CSV anonimo sai na ordem do nome
        _escrever(orig / "piloto" / "rotulos_v2" / pessoa / "piloto.csv", CAB_V20, linhas[::-1])
    _escrever(orig / "piloto" / "saida_adjudicada" / "piloto_consolidado.csv", CAB_CONS, [
        f"{nome(4)},{LOTE},piloto,2,v2.0,adjudicado,sem_display,0,,,,,,sem_display,2.0",
        f"{nome(1)},{LOTE},piloto,2,v2.0,consenso,digital,1,0012345,,,certo,,comum,1.5",
        f"{nome(2)},{LOTE},piloto,2,v2.0,consenso,digital,0,,reflexo,consenso,errado,,comum,1.5",
        f"{nome(3)},{LOTE},piloto,2,v2.0,consenso,sem_display,0,,,,,,sem_display,2.0"])
    _escrever(orig / "principal" / "rotulos_v2" / "ana" / "principal.csv",
              "nome_arquivo,rotulador", [f"{nome(5)},ana", f"{nome(6)},ana"])
    _escrever(orig / "principal" / "saida" / "principal_consolidado.csv", CAB_CONS, [
        f"{nome(6)},{LOTE},principal,1,v2.2,um_rotulador,digital,1,0099999,,,certo,,comum,3.0",
        (f"{nome(5)},{LOTE},principal,1,v2.2,um_rotulador,eletromecanico,0,,foco,um_rotulador,"
        "errado,,eletromecanico,4.0")])
    return orig


def _ler(caminho: Path) -> tuple[list[str], list[dict]]:
    with caminho.open(encoding="utf-8", newline="") as f:
        leitor = csv.DictReader(f)
        return list(leitor.fieldnames), list(leitor)


def test_gerar_tira_nome_e_leitura_e_guarda_a_copia_real_na_ordem_do_consolidado(base, tmp_path):
    destino = tmp_path / "rotulos"
    cont = rotent.gerar(base, destino)
    assert cont == {"piloto_por_rotulador.csv": 8, "piloto_adjudicado.csv": 4, "principal.csv": 2}
    rotent.conferir_anonimo(destino)
    for arq in ("piloto_por_rotulador.csv", "piloto_adjudicado.csv", "principal.csv"):
        texto = (destino / arq).read_text(encoding="utf-8")
        assert "PSP_" not in texto and "0012345" not in texto and "0099999" not in texto
        cab, _ = _ler(destino / arq)
        assert "leitura" not in cab and "nome_arquivo" not in cab
    _, rot = _ler(destino / "piloto_por_rotulador.csv")
    assert [r["id_foto"] for r in rot[:4]] == [id_foto(nome(i)) for i in range(1, 5)]
    assert {r["lote"] for r in rot} == {"990101"} and {r["esquema"] for r in rot} == {"v2.0"}
    assert [r["caixa_detector"] for r in rot[:4]] == ["1", "0", "1", "0"]
    # copia real: mesmas linhas e ordem do consolidado, com o nome real e sem leitura
    cab, real = _ler(destino / "principal_real.csv")
    _, anon = _ler(destino / "principal.csv")
    assert cab[0] == "nome_arquivo" and "leitura" not in cab
    assert [r["nome_arquivo"] for r in real] == [nome(6), nome(5)]
    assert [id_foto(r["nome_arquivo"]) for r in real] == [r["id_foto"] for r in anon]
    assert [r["rotulador"] for r in anon] == ["ana", "ana"]
    assert rotent.caminhos_reais(destino) == [destino / "piloto_adjudicado_real.csv",
                                             destino / "principal_real.csv"]


def test_gerar_recusa_foto_em_dois_conjuntos(base, tmp_path):
    cons = base / "principal" / "saida" / "principal_consolidado.csv"
    cons.write_text(cons.read_text(encoding="utf-8").replace(nome(6), nome(1)), encoding="utf-8")
    with pytest.raises(SystemExit, match="id_foto repetido"):
        rotent.gerar(base, tmp_path / "rotulos")


def test_conferir_anonimo_e_caminhos_reais_param(base, tmp_path):
    destino = tmp_path / "rotulos"
    rotent.gerar(base, destino)
    (destino / "principal_real.csv").unlink()
    with pytest.raises(SystemExit, match="copia real ausente"):
        rotent.caminhos_reais(destino)
    arq = destino / "principal.csv"
    arq.write_text(arq.read_text(encoding="utf-8").replace(id_foto(nome(5)), nome(5)),
                   encoding="utf-8")
    with pytest.raises(SystemExit, match="nome de foto do cliente"):
        rotent.conferir_anonimo(destino)


def test_kappa_segue_as_regras_de_comparacao_do_consolidar(base, tmp_path):
    destino = tmp_path / "rotulos"
    rotent.gerar(base, destino)
    _, linhas = _ler(destino / "piloto_por_rotulador.csv")
    ks = {(k["campo"], k["caixa"]): k for k in rotent.kappas(linhas, reamostras=50)}
    # cena: 3 de 4 iguais; legivel e motivo so nas 2 fotos em que as duas viram display
    assert ks[("cena", None)]["n"] == 4 and ks[("cena", None)]["concordancia"] == 0.75
    assert ks[("legivel", None)]["n"] == 2 and ks[("legivel", None)]["kappa"] == 1.0
    assert ks[("motivo_reflexo", None)]["n"] == 1
    assert ks[("quadro", None)]["n"] == 2
    assert ks[("cena", "1")]["n"] + ks[("cena", "0")]["n"] == 4
    md = rotent.texto_kappa(linhas, list(ks.values()), rotent.carregar_consolidar_v2())
    assert "| cena | 4 |" in md and "ana" in md and "bia" in md


def test_rotulos_versionados_da_entrega_sao_anonimos_e_o_kappa_md_confere():
    rotent.conferir_anonimo(ENTREGA)
    ids = []
    for arq in ("piloto_adjudicado.csv", "principal.csv"):
        _, linhas = _ler(ENTREGA / arq)
        ids += [r["id_foto"] for r in linhas]
    assert len(ids) == len(set(ids)) == 1200
    assert all(re.fullmatch(r"foto_[0-9a-f]{12}", i) for i in ids)
    _, linhas = _ler(ENTREGA / "piloto_por_rotulador.csv")
    ks = rotent.kappas(linhas)
    texto = rotent.texto_kappa(linhas, ks, rotent.carregar_consolidar_v2())
    assert texto == (ENTREGA / "kappa.md").read_text(encoding="utf-8")


@pytest.mark.parametrize("valor", ["FOTO.JPG", "x.jpeg", "PSP_qualquer", "12345678901234567890"])
def test_conferir_linhas_pega_nome_de_foto_em_qualquer_forma(valor):
    with pytest.raises(SystemExit, match="nome de foto do cliente"):
        rotent.conferir_linhas("x.csv", ["id_foto", "estrato"], [{"id_foto": "foto_ab", "estrato": valor}])
    # peso com muitas casas decimais nao e id de 20 digitos
    rotent.conferir_linhas("x.csv", ["peso"], [{"peso": "10.476190476190476"}])


@pytest.mark.parametrize("coluna", ["leitura", "leitura_humana", "nome_arquivo", "arquivo"])
def test_conferir_linhas_recusa_coluna_de_leitura_ou_nome(coluna):
    with pytest.raises(SystemExit, match="coluna proibida"):
        rotent.conferir_linhas("x.csv", ["id_foto", coluna], [])


def test_gerar_confere_antes_de_gravar(base, tmp_path):
    cons = base / "principal" / "saida" / "principal_consolidado.csv"
    cons.write_text(cons.read_text(encoding="utf-8").replace(",comum,3.0", ",FOTO.JPEG,3.0"),
                    encoding="utf-8")
    destino = tmp_path / "rotulos"
    with pytest.raises(SystemExit, match="nome de foto do cliente"):
        rotent.gerar(base, destino)
    assert not list(destino.glob("*.csv"))


def test_gerar_sem_rotulagens_para(base, tmp_path):
    for arq in (base / "piloto" / "rotulos_v2").glob("*/piloto.csv"):
        arq.unlink()
    destino = tmp_path / "rotulos"
    with pytest.raises(SystemExit, match="0 linhas"):
        rotent.gerar(base, destino)
    assert not list(destino.glob("*.csv"))
    for arq in (base / "principal" / "rotulos_v2").glob("*/principal.csv"):
        arq.unlink()
    with pytest.raises(SystemExit, match="nenhuma rotulagem"):
        rotent.gerar(base, destino)


def test_kappa_exige_exatamente_dois_rotuladores(base, tmp_path):
    destino = tmp_path / "rotulos"
    rotent.gerar(base, destino)
    _, linhas = _ler(destino / "piloto_por_rotulador.csv")
    so_ana = [r for r in linhas if r["rotulador"] == "ana"]
    with pytest.raises(SystemExit, match="1 rotulador"):
        rotent.kappas(so_ana, reamostras=10)
    with pytest.raises(SystemExit, match="0 rotulador"):
        rotent.kappas([], reamostras=10)
    tres = linhas + [{**r, "rotulador": "caio"} for r in so_ana]
    with pytest.raises(SystemExit, match="3 rotulador"):
        rotent.kappas(tres, reamostras=10)


def test_texto_kappa_com_recorte_vazio_escreve_nd(base, tmp_path):
    destino = tmp_path / "rotulos"
    rotent.gerar(base, destino)
    _, linhas = _ler(destino / "piloto_por_rotulador.csv")
    linhas = [{**r, "caixa_detector": "1"} for r in linhas]  # nenhuma foto sem quadro
    cons = rotent.carregar_consolidar_v2()
    ks = rotent.kappas(linhas, reamostras=10, cons=cons)
    assert ks[-1]["caixa"] == "0" and ks[-1]["n"] == 0
    md = rotent.texto_kappa(linhas, ks, cons)
    assert "| legível, sem quadro | 0 | n/d | n/d a n/d | n/d |" in md
