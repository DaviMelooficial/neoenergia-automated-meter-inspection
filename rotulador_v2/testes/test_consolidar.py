"""Consolidar v2: kappa com caso conhecido, IC por bootstrap, comparabilidade e maioria."""

import csv
import importlib.util
import shutil
import sys
import tempfile
import unittest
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
    r = {"cena": cena, "legivel": legivel, "leitura": leitura, "quadro": quadro}
    for m in C.CAMPOS_MOTIVO:
        r[m] = ""
    if cena in C.COM_DISPLAY and legivel in ("0", "1"):
        for m in C.MOTIVOS:
            r["motivo_" + m] = str(motivos.get(m, 0)) if legivel == "0" else "0"
    return r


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


class TestPontaAPonta(unittest.TestCase):
    def test_piloto_e_principal(self):
        tmp = Path(tempfile.mkdtemp())
        try:
            def gravar(nome, conjunto, linhas):
                pasta = tmp / "rotulos_v2" / nome
                pasta.mkdir(parents=True, exist_ok=True)
                with open(pasta / (conjunto + ".csv"), "w", encoding="utf-8", newline="") as f:
                    w = csv.DictWriter(f, fieldnames=C.COLUNAS)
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
            with open(saida / "principal_consolidado.csv", encoding="utf-8") as f:
                pri = list(csv.DictReader(f))
            self.assertEqual((pri[0]["leitura"], pri[0]["quadro"]), (LEITURA_B, "sem_quadro"))
        finally:
            shutil.rmtree(tmp)


if __name__ == "__main__":
    unittest.main()
