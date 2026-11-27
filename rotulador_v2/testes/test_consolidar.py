"""Consolidar v2: kappa com caso conhecido, IC por bootstrap, comparabilidade e maioria."""

import contextlib
import csv
import importlib.util
import io
import shutil
import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path

PASTA_APP = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("consolidar_v2", PASTA_APP / "consolidar.py")
C = importlib.util.module_from_spec(spec)
spec.loader.exec_module(C)

# Valores inventados (nao sao leituras de medidor).
LEITURA_A, LEITURA_B = "0031597", "0864203"


class TestKappa(unittest.TestCase):
    def test_caso_conhecido(self):
        # Tabela 2x2 classica: a=20 (sim,sim), b=5, c=10, d=15 (n=50).
        # po = 35/50 = 0.70; pe = (25*30 + 25*20)/2500 = 0.50; kappa = 0.40
        a = ["s"] * 20 + ["s"] * 5 + ["n"] * 10 + ["n"] * 15
        b = ["s"] * 20 + ["n"] * 5 + ["s"] * 10 + ["n"] * 15
        self.assertAlmostEqual(C.kappa_cohen(a, b), 0.40, places=10)

    def test_concordancia_perfeita_e_indefinido(self):
        self.assertAlmostEqual(C.kappa_cohen(list("abcab"), list("abcab")), 1.0)
        self.assertIsNone(C.kappa_cohen(list("aaaa"), list("aaaa")))
        self.assertIsNone(C.kappa_cohen([], []))

    def test_ic_contem_o_kappa_e_reproduz(self):
        a = ["s"] * 20 + ["s"] * 5 + ["n"] * 10 + ["n"] * 15
        b = ["s"] * 20 + ["n"] * 5 + ["s"] * 10 + ["n"] * 15
        k, lo, hi, nv = C.kappa_ic(a, b, reamostras=500)
        self.assertTrue(lo < k < hi)
        self.assertEqual(nv, 500)
        self.assertEqual(C.kappa_ic(a, b, reamostras=500), (k, lo, hi, nv))

    def test_wilson(self):
        lo, hi = C.wilson(8, 10)
        self.assertAlmostEqual(lo, 0.4902, places=3)
        self.assertAlmostEqual(hi, 0.9433, places=3)


def rot(cena, legivel="", leitura="", quadro="", **motivos):
    """Linha no esquema v2.0 (varios motivo_*), como as do piloto."""
    r = {"cena": cena, "legivel": legivel, "leitura": leitura, "quadro": quadro, "motivo": "", "esquema": "v2.0"}
    for m in C.CAMPOS_MOTIVO:
        r[m] = ""
    if cena in C.COM_DISPLAY and legivel in ("0", "1"):
        for m in C.MOTIVOS:
            r["motivo_" + m] = str(motivos.get(m, 0)) if legivel == "0" else "0"
    return r


def rot21(cena, legivel="", leitura="", quadro="", motivo="", esquema="v2.1"):
    """Linha no esquema v2.1 (motivo principal unico)."""
    r = {"cena": cena, "legivel": legivel, "leitura": leitura, "quadro": quadro, "motivo": motivo, "esquema": esquema}
    r.update({m: "" for m in C.CAMPOS_MOTIVO})
    return r


def rot22(cena, legivel="", leitura="", quadro="", motivo=""):
    """Linha no esquema v2.2 (mesmas colunas da v2.1, com distancia no motivo)."""
    return rot21(cena, legivel, leitura, quadro, motivo, esquema="v2.2")


class TestComparacao(unittest.TestCase):
    def test_comparaveis(self):
        a = rot("digital", "0", quadro="certo", reflexo=1)
        b = rot("digital", "1", LEITURA_A, quadro="errado")
        self.assertFalse(C.comparaveis("motivo_reflexo", a, b))
        self.assertFalse(C.comparaveis("leitura", a, b))
        self.assertTrue(C.comparaveis("quadro", a, b))
        self.assertFalse(C.comparaveis("quadro", rot("digital", "1", LEITURA_A, quadro="sem_quadro"), b))
        self.assertEqual(C.campos_em_desacordo(a, b), ["legivel", "quadro"])
        c = rot("digital", "1", LEITURA_B, quadro="certo")
        self.assertEqual(C.campos_em_desacordo(b, c), ["leitura", "quadro"])

    def test_motivo_v21_multiclasse_so_entre_v21(self):
        a, b = rot21("digital", "0", quadro="certo", motivo="foco"), rot21("eletromecanico", "0", quadro="errado", motivo="reflexo")
        self.assertTrue(C.comparaveis("motivo", a, b))
        self.assertFalse(C.comparaveis("motivo_foco", a, b))
        self.assertEqual(C.campos_em_desacordo(a, b), ["cena", "quadro", "motivo"])
        self.assertFalse(C.comparaveis("motivo", a, rot21("sem_display", "0")))
        self.assertFalse(C.comparaveis("motivo", a, rot21("digital", "1", LEITURA_A, "certo")))
        # par misto: cena, legivel e quadro sim; motivo nenhum (nem motivo nem motivo_*)
        velho = rot("digital", "0", quadro="errado", reflexo=1)
        self.assertEqual([c for c in C.CAMPOS_COMPARADOS if C.comparaveis(c, a, velho)], ["cena", "legivel", "quadro"])
        self.assertEqual(C.campos_em_desacordo(a, velho), ["quadro"])

    def test_motivo_v22_so_com_v22(self):
        a, b = rot22("digital", "0", quadro="certo", motivo="distancia"), rot22("digital", "0", quadro="certo", motivo="foco")
        self.assertTrue(C.comparaveis("motivo", a, b))
        self.assertEqual(C.campos_em_desacordo(a, b), ["motivo"])
        # v2.1 x v2.2: cena, legivel, quadro e leitura sim; motivo nao (a v2.2 tem distancia)
        c = rot21("digital", "0", quadro="certo", motivo="outro")
        self.assertEqual([x for x in C.CAMPOS_COMPARADOS if C.comparaveis(x, a, c)], ["cena", "legivel", "quadro"])
        self.assertTrue(C.comparaveis("leitura", rot22("digital", "1", LEITURA_A, "certo"), rot21("digital", "1", LEITURA_B, "certo")))

    def test_esquema_da_linha(self):
        self.assertEqual(C.esquema_da_linha("v2.1", {"esquema": "v2.2"}, "x"), "v2.2")
        self.assertEqual(C.esquema_da_linha("v2.1", {"esquema": "v2.1"}, "x"), "v2.1")
        self.assertEqual(C.esquema_da_linha("v2.0", {}, "x"), "v2.0")
        for ruim in ("", "v2.3"):
            with self.assertRaises(SystemExit):
                C.esquema_da_linha("v2.1", {"esquema": ruim}, "x")

    def test_esquema_do_cabecalho(self):
        self.assertEqual(C.esquema_do_cabecalho(["cena", "motivo", "esquema"], "x"), "v2.1")
        self.assertEqual(C.esquema_do_cabecalho(["cena"] + C.CAMPOS_MOTIVO, "x"), "v2.0")
        with self.assertRaises(SystemExit):
            C.esquema_do_cabecalho(["cena", "motivo_foco"], "x")

    def test_legivel_so_com_display_nos_dois(self):
        self.assertFalse(C.comparaveis("legivel", rot("sem_display", "0"), rot("digital", "0", quadro="certo", foco=1)))
        self.assertTrue(C.comparaveis("legivel", rot("digital", "1", LEITURA_A, "certo"),
                                      rot("eletromecanico", "0", quadro="errado", foco=1)))
        self.assertTrue(C.comparaveis("cena", rot("sem_display", "0"), rot("digital", "1", LEITURA_A, "certo")))

    def test_peso_unido(self):
        # lote L, categoria comum com N = 100 no pool: 3 no piloto + 2 no principal -> 100 / 5
        amostra = {"p%d" % i: {"lote": "L", "categoria": "comum", "n_categoria_pool": "100"} for i in range(5)}
        amostra["e"] = {"lote": "L", "categoria": "eletromecanico", "n_categoria_pool": "30"}
        pesos = C.peso_unido(amostra)
        self.assertAlmostEqual(pesos["p0"], 20.0)
        self.assertAlmostEqual(pesos["e"], 30.0)
        self.assertAlmostEqual(sum(pesos.values()), 130.0)

    def test_consolidar_foto(self):
        votos = [rot("digital", "1", LEITURA_A, "certo"), rot("digital", "1", LEITURA_A, "certo"),
                 rot("digital", "0", quadro="errado", foco=1)]
        s = C.consolidar_foto(votos)
        self.assertEqual((s["cena"], s["legivel"], s["leitura"], s["quadro"], s["motivo_foco"], s["empate"]),
                         ("digital", "1", LEITURA_A, "certo", "", ""))
        s = C.consolidar_foto([rot("sem_display", "0"), rot("sem_display", "0")])
        self.assertEqual((s["legivel"], s["leitura"], s["quadro"]), ("0", "", ""))
        s = C.consolidar_foto([rot("digital", "1", LEITURA_A, "certo"), rot("digital", "1", LEITURA_B, "certo")])
        self.assertEqual((s["leitura"], s["empate"]), ("", "leitura"))

    def test_consolidar_foto_v21_e_misto(self):
        votos = [rot21("digital", "0", quadro="certo", motivo="foco"), rot21("digital", "0", quadro="certo", motivo="foco"),
                 rot21("digital", "0", quadro="certo", motivo="reflexo")]
        s = C.consolidar_foto(votos)
        self.assertEqual((s["motivo"], s["motivo_foco"], s["empate"], s["esquema"]), ("foco", "", "", "v2.1"))
        s = C.consolidar_foto(votos[1:])
        self.assertEqual((s["motivo"], s["empate"]), ("", "motivo"))
        # misto: o motivo v2.1 vem so dos votos v2.1, os motivo_* so dos v2.0
        s = C.consolidar_foto([rot21("digital", "0", quadro="certo", motivo="obstrucao"),
                               rot("digital", "0", quadro="certo", reflexo=1)])
        self.assertEqual((s["motivo"], s["motivo_reflexo"], s["esquema"]), ("obstrucao", "1", "v2.0+v2.1"))
        s = C.consolidar_foto([rot21("digital", "1", LEITURA_A, "certo", ""), rot21("digital", "1", LEITURA_A, "certo", "")])
        self.assertEqual((s["legivel"], s["motivo"]), ("1", ""))


class TestOrigemEMotivo(unittest.TestCase):
    def test_origem(self):
        legivel = rot22("digital", "1", LEITURA_A, "certo")
        self.assertEqual(C.consolidar_foto([legivel])["origem"], "um_rotulador")
        # quadro diferente nao tira o consenso: o quadro nao entra no rotulo adjudicado
        self.assertEqual(C.consolidar_foto([legivel, rot22("digital", "1", LEITURA_A, "errado")])["origem"], "consenso")
        self.assertEqual(C.consolidar_foto([legivel, rot22("digital", "1", LEITURA_B, "certo")])["origem"], "empate")
        tres = [legivel, legivel, rot22("digital", "0", quadro="certo", motivo="foco")]
        self.assertEqual(C.consolidar_foto(tres)["origem"], "maioria")
        s = C.consolidar_foto([rot22("digital", "0", quadro="certo", motivo="distancia")] * 2)
        self.assertEqual((s["motivo"], s["origem"], s["origem_motivo"]), ("distancia", "consenso", "consenso"))
        s = C.consolidar_foto([rot22("digital", "0", quadro="certo", motivo="distancia"),
                               rot22("digital", "0", quadro="certo", motivo="reflexo")])
        self.assertEqual((s["motivo"], s["origem"], s["origem_motivo"]), ("", "empate", "empate"))
        s = C.consolidar_foto([legivel, legivel])
        self.assertEqual((s["motivo"], s["origem_motivo"]), ("", ""))  # legivel: motivo nao se aplica

    def test_motivo_v20_vira_unico_so_com_um_marcado(self):
        s = C.consolidar_foto([rot("digital", "0", quadro="certo", enquadramento=1)] * 2)
        self.assertEqual((s["motivo"], s["origem_motivo"], s["motivo_enquadramento"]), ("distancia", "consenso", "1"))
        s = C.consolidar_foto([rot("eletromecanico", "0", quadro="certo", reflexo=1)] * 2)
        self.assertEqual((s["motivo"], s["origem_motivo"]), ("reflexo", "consenso"))
        s = C.consolidar_foto([rot("digital", "0", quadro="certo", reflexo=1, foco=1)] * 2)
        self.assertEqual((s["motivo"], s["origem_motivo"], s["origem"]), ("", "ambiguo_v20", "consenso"))
        s = C.consolidar_foto([rot("digital", "0", quadro="certo")] * 2)  # nenhum marcado
        self.assertEqual((s["motivo"], s["origem_motivo"]), ("", "ambiguo_v20"))
        s = C.consolidar_foto([rot("digital", "0", quadro="certo", reflexo=1), rot("digital", "0", quadro="certo", foco=1)])
        self.assertEqual((s["motivo"], s["origem_motivo"], s["origem"]), ("", "empate", "empate"))
        s = C.consolidar_foto([rot("sem_display", "0")] * 2)
        self.assertEqual((s["motivo"], s["origem_motivo"], s["origem"]), ("", "", "consenso"))


class TestAdjudicacao(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def decisoes(self, linhas, bom=True):
        caminho = self.tmp / "decisoes.csv"
        with open(caminho, "w", encoding="utf-8-sig" if bom else "utf-8", newline="") as f:
            w = csv.writer(f)
            w.writerow(["nome_arquivo", "grupos", "tipos", "cena", "legivel", "leitura", "motivo_principal", "regra"])
            w.writerows(linhas)
        return caminho

    def test_ler_filtra_grupo_e_cena(self):
        caminho = self.decisoes([
            ["f0.jpg", "desacordo", "cena", "sem_display", "0", "", "", "regra livre"],
            ["f1.jpg", "declarada", "", "", "", "", "", ""],
            ["f2.jpg", "desacordo declarada", "leitura", "digital", "1", LEITURA_A, "", ""],
            ["f3.jpg", "desacordo", "quadro", "", "", "", "", ""],
            ["f4.jpg", "desacordo", "motivos", "digital", "0", "", "enquadramento", ""],
        ])
        dec, ign = C.ler_adjudicacao(str(caminho))
        self.assertEqual(sorted(dec), ["f0.jpg", "f2.jpg", "f4.jpg"])
        self.assertEqual(dec["f4.jpg"]["motivo"], "distancia")
        self.assertEqual(ign, Counter({"sem o grupo desacordo": 1, "desacordo sem cena decidida": 1}))

    def test_ler_recusa_conteudo_invalido_sem_mostrar_leitura(self):
        ruins = [["digital", "1", "12a" + LEITURA_A, ""], ["digital", "", "", "foco"], ["visor", "0", "", ""],
                 ["digital", "0", "", "inventado"]]
        for cena, legivel, leitura, motivo in ruins:
            caminho = self.decisoes([["f0.jpg", "desacordo", "", cena, legivel, leitura, motivo, ""]])
            with self.assertRaises(SystemExit) as e:
                C.ler_adjudicacao(str(caminho))
            self.assertNotIn(LEITURA_A, str(e.exception.code))
        caminho = self.decisoes([["f0.jpg", "desacordo", "", "sem_display", "0", "", "", ""]] * 2)
        with self.assertRaises(SystemExit):
            C.ler_adjudicacao(str(caminho))

    def test_aplicar_segue_as_regras_do_app(self):
        base = {"cena": "digital", "legivel": "1", "leitura": LEITURA_B, "motivo": "", "quadro": "certo",
                "empate": "cena legivel leitura quadro", "origem": "empate", "origem_motivo": "",
                **{c: "" for c in C.CAMPOS_MOTIVO}}
        ajustes = Counter()
        l = C.aplicar_decisao(dict(base), {"cena": "digital", "legivel": "0", "leitura": "", "motivo": ""}, ajustes)
        self.assertEqual((l["motivo"], l["origem_motivo"], l["origem"], l["leitura"], l["quadro"], l["empate"]),
                         ("distancia", "adjudicado_distancia", "adjudicado", "", "certo", "quadro"))
        l = C.aplicar_decisao(dict(base), {"cena": "eletromecanico", "legivel": "1", "leitura": LEITURA_A,
                                           "motivo": "obstrucao"}, ajustes)
        self.assertEqual((l["cena"], l["legivel"], l["leitura"], l["motivo"], l["origem_motivo"]),
                         ("eletromecanico", "1", LEITURA_A, "", ""))
        l = C.aplicar_decisao(dict(base, motivo_reflexo="1"), {"cena": "digital", "legivel": "0", "leitura": LEITURA_A,
                                                             "motivo": "reflexo"}, ajustes)
        self.assertEqual((l["leitura"], l["motivo"], l["origem_motivo"], l["motivo_reflexo"]), ("", "reflexo", "adjudicado", ""))
        l = C.aplicar_decisao(dict(base), {"cena": "sem_display", "legivel": "0", "leitura": "", "motivo": ""}, ajustes)
        self.assertEqual((l["legivel"], l["leitura"], l["quadro"], l["motivo"], l["empate"]), ("0", "", "", "", ""))
        self.assertEqual(ajustes, Counter({"legivel Sim com motivo: motivo descartado": 1,
                                           "legivel Nao com leitura: leitura descartada": 1}))

    def rodar(self, extra):
        argv = sys.argv
        sys.argv = ["consolidar.py", "--rotulos", str(self.tmp / "rotulos_v2"), "--saida", str(self.tmp / "saida"),
                    "--reamostras", "200", "--manifesto", str(self.tmp / "nao_existe.csv")] + extra
        try:
            with contextlib.redirect_stdout(io.StringIO()) as out:
                C.main()
        finally:
            sys.argv = argv
        return out.getvalue()

    def test_ponta_a_ponta_com_kappa_inalterado(self):
        v20 = [c for c in C.COLUNAS if c not in ("motivo", "esquema")]
        ana = [rot("digital", "1", LEITURA_A, "certo"), rot("digital", "0", quadro="certo", enquadramento=1),
               rot("digital", "0", quadro="certo", reflexo=1, foco=1), rot("sem_display", "0"),
               rot("digital", "1", LEITURA_A, "certo")]
        bia = [rot("digital", "1", LEITURA_A, "certo"), rot("digital", "0", quadro="certo", enquadramento=1),
               rot("digital", "0", quadro="certo", reflexo=1, foco=1), rot("digital", "0", quadro="errado", foco=1),
               rot("digital", "1", LEITURA_B, "certo")]
        for nome, linhas in (("ana", ana), ("bia", bia)):
            pasta = self.tmp / "rotulos_v2" / nome
            pasta.mkdir(parents=True)
            with open(pasta / "piloto.csv", "w", encoding="utf-8", newline="") as f:
                w = csv.DictWriter(f, fieldnames=v20, extrasaction="ignore")
                w.writeheader()
                for i, r in enumerate(linhas):
                    w.writerow({"nome_arquivo": "f%d.jpg" % i, "lote": "111111", "conjunto": "piloto",
                                "rotulador": nome, "pulada": "0", "segundos_na_foto": "1", "gravado_em": "", **r})
        self.rodar([])
        kappa_antes = (self.tmp / "saida" / "piloto_concordancia.md").read_text(encoding="utf-8")
        caminho = self.decisoes([
            ["f3.jpg", "desacordo", "cena", "digital", "0", "", "", "regra livre"],
            ["f4.jpg", "desacordo", "leitura", "digital", "1", LEITURA_A, "", ""],
            ["f9.jpg", "desacordo", "cena", "sem_display", "0", "", "", ""],
            ["f0.jpg", "declarada", "", "", "", "", "", ""],
        ])
        saida = self.rodar(["--adjudicacao", str(caminho)])
        self.assertEqual((self.tmp / "saida" / "piloto_concordancia.md").read_text(encoding="utf-8"), kappa_antes)
        with open(self.tmp / "saida" / "piloto_consolidado.csv", encoding="utf-8") as f:
            con = {r["nome_arquivo"]: r for r in csv.DictReader(f)}
        self.assertEqual([con["f%d.jpg" % i]["origem"] for i in range(5)],
                         ["consenso", "consenso", "consenso", "adjudicado", "adjudicado"])
        self.assertEqual((con["f1.jpg"]["motivo"], con["f1.jpg"]["origem_motivo"]), ("distancia", "consenso"))
        self.assertEqual((con["f2.jpg"]["motivo"], con["f2.jpg"]["origem_motivo"]), ("", "ambiguo_v20"))
        self.assertEqual((con["f3.jpg"]["cena"], con["f3.jpg"]["motivo"], con["f3.jpg"]["origem_motivo"], con["f3.jpg"]["empate"]),
                         ("digital", "distancia", "adjudicado_distancia", ""))
        self.assertEqual((con["f4.jpg"]["leitura"], con["f4.jpg"]["empate"]), (LEITURA_A, ""))
        md = (self.tmp / "saida" / "adjudicacao.md").read_text(encoding="utf-8")
        self.assertIn("2 aplicadas; 1 sem foto rotulada nos conjuntos; ignoradas: sem o grupo desacordo 1.", md)
        self.assertIn("| adjudicado | 2 |", md)
        self.assertIn("| consenso | 3 |", md)
        self.assertIn("| ambiguo_v20 | 1 |", md)
        self.assertIn("| adjudicado_distancia | 1 |", md)
        for texto in (md, saida):
            self.assertNotIn(LEITURA_A, texto)
            self.assertNotIn(LEITURA_B, texto)


class TestPontaAPonta(unittest.TestCase):
    def test_piloto_e_principal(self):
        tmp = Path(tempfile.mkdtemp())
        try:
            def gravar(nome, conjunto, linhas):
                pasta = tmp / "rotulos_v2" / nome
                pasta.mkdir(parents=True, exist_ok=True)
                with open(pasta / (conjunto + ".csv"), "w", encoding="utf-8", newline="") as f:
                    # cabecalho da v2.0, como os CSVs do piloto ja entregues
                    w = csv.DictWriter(f, fieldnames=[c for c in C.COLUNAS if c not in ("motivo", "esquema")],
                                       extrasaction="ignore")
                    w.writeheader()
                    for i, r in enumerate(linhas):
                        w.writerow({"nome_arquivo": "f%d.jpg" % i, "lote": "111111", "conjunto": conjunto,
                                    "rotulador": nome, "pulada": "0", "segundos_na_foto": "1",
                                    "gravado_em": "", **r})
            gravar("ana", "piloto", [rot("digital", "1", LEITURA_A, "certo"), rot("sem_display", "0"),
                                     rot("digital", "0", quadro="errado", reflexo=1)])
            gravar("bia", "piloto", [rot("digital", "1", LEITURA_A, "certo"), rot("digital", "0", quadro="certo", foco=1),
                                     rot("digital", "0", quadro="errado", reflexo=1)])
            gravar("ana", "principal", [rot("eletromecanico", "1", LEITURA_B, "sem_quadro")])
            with open(tmp / "rotulos_v2" / "bia" / "piloto.csv", "a", encoding="utf-8", newline="") as f:
                csv.writer(f).writerow(["f9.jpg", "111111", "piloto", "bia"] + [""] * 10 + ["1", "1", ""])
            with open(tmp / "manifesto.csv", "w", encoding="utf-8", newline="") as f:
                w = csv.writer(f)
                w.writerow(["arquivo", "conjunto", "ordem", "x0", "y0", "x1", "y1"])
                w.writerows([["f0.jpg", "piloto", 1, 1, 1, 9, 9], ["f1.jpg", "piloto", 2, "", "", "", ""],
                             ["f2.jpg", "piloto", 3, 1, 1, 9, 9]])
            saida = tmp / "saida_v2"
            argv = sys.argv
            sys.argv = ["consolidar.py", "--rotulos", str(tmp / "rotulos_v2"), "--saida", str(saida),
                        "--reamostras", "200", "--manifesto", str(tmp / "manifesto.csv")]
            try:
                C.main()
            finally:
                sys.argv = argv
            md = (saida / "piloto_concordancia.md").read_text(encoding="utf-8")
            self.assertIn("ana x bia (3 fotos em comum)", md)
            self.assertIn("nas 1 fotos em que os dois marcaram legivel: 1 = 100.0%", md)
            self.assertIn("Puladas por rotulador: ana 0, bia 1.", md)
            self.assertIn("Fora do par: 1 fotos (pulada por ana: 0; pulada por bia: 1; rotulada so por um: 0)", md)
            self.assertIn("| cena, com caixa | 2 |", md)
            self.assertIn("| cena, sem caixa | 1 |", md)
            self.assertIn("| legivel, com caixa | 2 |", md)
            self.assertIn("| legivel, sem caixa | 0 |", md)  # f1: ana marcou sem display
            self.assertIn("| legivel | 2 |", md)
            with open(saida / "piloto_desacordos.csv", encoding="utf-8") as f:
                des = list(csv.DictReader(f))
            self.assertEqual([d["nome_arquivo"] for d in des], ["f1.jpg"])
            self.assertEqual(des[0]["campos"], "cena")
            self.assertIn("Esquema: ana v2.0; bia v2.0.", md)
            self.assertNotIn("misturados", md)
            self.assertIn("| motivo_reflexo |", md)
            self.assertNotIn("| motivo |", md)
            with open(saida / "principal_consolidado.csv", encoding="utf-8") as f:
                pri = list(csv.DictReader(f))
            self.assertEqual((pri[0]["leitura"], pri[0]["quadro"]), (LEITURA_B, "sem_quadro"))
        finally:
            shutil.rmtree(tmp)

    def rodar(self, tmp, arquivos):
        """arquivos: {(nome, conjunto): (colunas, [linhas])}. Roda o main e devolve o relatorio."""
        for (nome, conjunto), (colunas, linhas) in arquivos.items():
            pasta = tmp / "rotulos_v2" / nome
            pasta.mkdir(parents=True, exist_ok=True)
            with open(pasta / (conjunto + ".csv"), "w", encoding="utf-8", newline="") as f:
                w = csv.DictWriter(f, fieldnames=colunas, extrasaction="ignore")
                w.writeheader()
                for i, r in enumerate(linhas):
                    w.writerow({"nome_arquivo": "f%d.jpg" % i, "lote": "111111", "conjunto": conjunto,
                                "rotulador": nome, "pulada": "0", "segundos_na_foto": "1", "gravado_em": "", **r})
        argv = sys.argv
        sys.argv = ["consolidar.py", "--rotulos", str(tmp / "rotulos_v2"), "--saida", str(tmp / "saida_v2"),
                    "--reamostras", "200", "--manifesto", str(tmp / "nao_existe.csv")]
        try:
            C.main()
        finally:
            sys.argv = argv
        return (tmp / "saida_v2" / "piloto_concordancia.md").read_text(encoding="utf-8")

    def test_piloto_v21_mede_kappa_do_motivo(self):
        tmp = Path(tempfile.mkdtemp())
        try:
            v21 = [c for c in C.COLUNAS if not c.startswith("motivo_")]
            ana = [rot21("digital", "0", quadro="certo", motivo="foco"), rot21("digital", "0", quadro="certo", motivo="reflexo"),
                   rot21("eletromecanico", "0", quadro="errado", motivo="obstrucao"), rot21("sem_display", "0")]
            bia = [rot21("digital", "0", quadro="certo", motivo="foco"), rot21("digital", "0", quadro="certo", motivo="foco"),
                   rot21("eletromecanico", "0", quadro="errado", motivo="obstrucao"), rot21("digital", "0", quadro="certo", motivo="foco")]
            md = self.rodar(tmp, {("ana", "piloto"): (v21, ana), ("bia", "piloto"): (v21, bia)})
            self.assertIn("Esquema: ana v2.1; bia v2.1.", md)
            # 3 fotos com os dois ilegiveis com display; po = 2/3
            self.assertIn("| motivo | 3 |", md)
            self.assertIn("66.7%", md)
            self.assertNotIn("| motivo_reflexo |", md)
            with open(tmp / "saida_v2" / "piloto_desacordos.csv", encoding="utf-8") as f:
                des = {d["nome_arquivo"]: d for d in csv.DictReader(f)}
            self.assertEqual(des["f1.jpg"]["campos"], "motivo")
            self.assertEqual((des["f1.jpg"]["motivo_a"], des["f1.jpg"]["motivo_b"]), ("reflexo", "foco"))
            with open(tmp / "saida_v2" / "piloto_consolidado.csv", encoding="utf-8") as f:
                con = {r["nome_arquivo"]: r for r in csv.DictReader(f)}
            self.assertEqual((con["f0.jpg"]["motivo"], con["f0.jpg"]["esquema"]), ("foco", "v2.1"))
        finally:
            shutil.rmtree(tmp)

    def test_piloto_com_esquemas_misturados_nao_compara_motivo(self):
        tmp = Path(tempfile.mkdtemp())
        try:
            v20 = [c for c in C.COLUNAS if c not in ("motivo", "esquema")]
            v21 = [c for c in C.COLUNAS if not c.startswith("motivo_")]
            ana = [rot("digital", "0", quadro="certo", reflexo=1), rot("digital", "1", LEITURA_A, "certo")]
            bia = [rot21("digital", "0", quadro="certo", motivo="reflexo"), rot21("digital", "1", LEITURA_A, "certo")]
            md = self.rodar(tmp, {("ana", "piloto"): (v20, ana), ("bia", "piloto"): (v21, bia)})
            self.assertIn("Esquema: ana v2.0; bia v2.1.", md)
            self.assertIn("**Esquemas misturados neste par.** Motivo nao e comparado nas 1 fotos", md)
            self.assertNotIn("| motivo |", md)
            self.assertNotIn("| motivo_reflexo |", md)
            self.assertIn("| legivel | 2 |", md)
            self.assertIn("nas 1 fotos em que os dois marcaram legivel: 1 = 100.0%", md)
            with open(tmp / "saida_v2" / "todos_os_rotulos.csv", encoding="utf-8") as f:
                todos = list(csv.DictReader(f))
            self.assertEqual(sorted((r["rotulador"], r["esquema"]) for r in todos),
                             [("ana", "v2.0"), ("ana", "v2.0"), ("bia", "v2.1"), ("bia", "v2.1")])
        finally:
            shutil.rmtree(tmp)

    def test_piloto_v21_x_v22_sinaliza_regra_de_cena(self):
        tmp = Path(tempfile.mkdtemp())
        try:
            v21 = [c for c in C.COLUNAS if not c.startswith("motivo_")]
            ana = [rot21("digital", "0", quadro="certo", motivo="outro"), rot21("sem_display", "0")]
            bia = [rot22("digital", "0", quadro="certo", motivo="distancia"), rot22("digital", "0", quadro="certo", motivo="foco")]
            md = self.rodar(tmp, {("ana", "piloto"): (v21, ana), ("bia", "piloto"): (v21, bia)})
            self.assertIn("Esquema: ana v2.1; bia v2.2.", md)
            self.assertIn("**Esquemas misturados neste par.** Motivo nao e comparado nas 1 fotos", md)
            self.assertIn("**Regra de cena diferente:**", md)
            self.assertNotIn("endureceu", md)
            self.assertNotIn("| motivo |", md)
            self.assertIn("| cena | 2 |", md)
            with open(tmp / "saida_v2" / "todos_os_rotulos.csv", encoding="utf-8") as f:
                self.assertEqual(sorted(r["esquema"] for r in csv.DictReader(f)), ["v2.1", "v2.1", "v2.2", "v2.2"])
        finally:
            shutil.rmtree(tmp)

    def test_piloto_v22_mede_kappa_do_motivo(self):
        tmp = Path(tempfile.mkdtemp())
        try:
            v21 = [c for c in C.COLUNAS if not c.startswith("motivo_")]
            ana = [rot22("digital", "0", quadro="certo", motivo="distancia"), rot22("digital", "0", quadro="certo", motivo="foco")]
            bia = [rot22("digital", "0", quadro="certo", motivo="distancia"), rot22("digital", "0", quadro="certo", motivo="reflexo")]
            md = self.rodar(tmp, {("ana", "piloto"): (v21, ana), ("bia", "piloto"): (v21, bia)})
            self.assertIn("| motivo | 2 |", md)
            self.assertNotIn("misturados", md)
        finally:
            shutil.rmtree(tmp)


if __name__ == "__main__":
    unittest.main()
