"""Sorteio do rotulador v2: exclusoes, disjuncao, estratificacao, pesos e semente.

So biblioteca padrao: `python3 -m unittest discover -s rotulador_v2/testes` (ou pytest).
Nomes de foto inventados; nenhum dado do cliente.
"""

import csv
import sys
import tempfile
import unittest
import zipfile
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import preparar as P


def foto(lote, i):
    return "PSP_EXTRATLEITIMPL_%s_0001_%07d_000.jpg" % (lote, i)


def pool_ficticio():
    """4 lotes de tamanhos diferentes; ~12% de cada lote no estrato de reforco."""
    pool, reforco = {}, set()
    for lote, n in (("111111", 900), ("222222", 700), ("333333", 500), ("444444", 400)):
        for i in range(n):
            a = foto(lote, i)
            pool[a] = lote
            if i % 8 == 0:
                reforco.add(a)
    return pool, reforco


class TestPool(unittest.TestCase):
    def test_lote_do_arquivo(self):
        self.assertEqual(P.lote_do_arquivo(foto("123456", 7)), "123456")
        self.assertEqual(P.lote_do_arquivo("outra.jpg"), "")

    def test_exclusoes_saem_do_pool(self):
        lotes = {"111111": {foto("111111", i) for i in range(10)}}
        exclusoes = {"gabarito_m9": {foto("111111", 0)}, "dev_m9c": {foto("111111", 1)},
                     "lab2": {foto("111111", 2), foto("111111", 0)}}
        pool, removidas = P.montar_pool(lotes, exclusoes)
        self.assertEqual(len(pool), 7)
        for nomes in exclusoes.values():
            self.assertFalse(set(pool) & nomes)
        self.assertEqual(sum(removidas.values()), 3)  # foto em duas fontes conta uma vez

    def test_fotos_do_lote_tira_orfas(self):
        with tempfile.TemporaryDirectory() as d:
            pasta = Path(d) / "PSP_EXTRATLEITIMPL_111111_0001"
            pasta.mkdir()
            with open(pasta / "BaseExtracao_x.csv", "w", encoding="utf-8") as f:
                f.write("Numero do medidor;Foto do medidor\n1;a.jpg\n2;b.jpg\n3;a.jpg\n")
            (pasta / "a.jpg").write_bytes(b"x")
            (pasta / "c.jpg").write_bytes(b"x")
            validas, sem_foto, sem_csv = P.fotos_do_lote(pasta)
        self.assertEqual(validas, {"a.jpg"})
        self.assertEqual(sem_foto, {"b.jpg"})
        self.assertEqual(sem_csv, {"c.jpg"})

    def test_fonte_de_exclusao_ausente_para(self):
        with tempfile.TemporaryDirectory() as d, self.assertRaises(SystemExit):
            P.exclusoes_padrao(Path(d), Path(d))


class TestSorteio(unittest.TestCase):
    def setUp(self):
        self.pool, self.reforco = pool_ficticio()
        self.amostra = P.sortear(self.pool, self.reforco, (("piloto", 200), ("principal", 1000)), 0.25, 7)

    def conj(self, nome):
        return [r for r in self.amostra if r["conjunto"] == nome]

    def test_tamanhos_e_disjuncao(self):
        piloto, principal = self.conj("piloto"), self.conj("principal")
        self.assertEqual(len(piloto), 200)
        self.assertEqual(len(principal), 1000)
        a, b = {r["arquivo"] for r in piloto}, {r["arquivo"] for r in principal}
        self.assertEqual(len(a), 200)
        self.assertEqual(len(b), 1000)
        self.assertFalse(a & b)
        self.assertTrue((a | b) <= set(self.pool))

    def test_lote_proporcional_e_todos_presentes(self):
        tamanho = Counter(self.pool.values())
        for nome, n in (("piloto", 200), ("principal", 1000)):
            por_lote = Counter(r["lote"] for r in self.conj(nome))
            self.assertEqual(set(por_lote), set(tamanho))
            for lote, k in por_lote.items():
                self.assertLessEqual(abs(k - n * tamanho[lote] / len(self.pool)), 1)

    def test_fracao_do_reforco_e_estrato_coerente(self):
        for nome, n in (("piloto", 200), ("principal", 1000)):
            linhas = self.conj(nome)
            self.assertEqual(sum(r["estrato"] == "reforco" for r in linhas), round(n * 0.25))
            for r in linhas:
                self.assertEqual(r["estrato"] == "reforco", r["arquivo"] in self.reforco)
                self.assertEqual(r["lote"], self.pool[r["arquivo"]])

    def test_peso_e_inverso_da_inclusao(self):
        for nome in ("piloto", "principal"):
            linhas = self.conj(nome)
            # soma dos pesos = tamanho do pool (cada celula soma N_celula)
            self.assertAlmostEqual(sum(r["peso"] for r in linhas), len(self.pool), delta=0.01)
            for r in linhas:
                self.assertAlmostEqual(r["peso"], r["n_celula_pool"] / r["n_celula_amostra"], places=5)

    def test_ordem_e_permutacao(self):
        for nome, n in (("piloto", 200), ("principal", 1000)):
            self.assertEqual(sorted(r["ordem"] for r in self.conj(nome)), list(range(1, n + 1)))

    def test_semente_reproduz_e_muda(self):
        de_novo = P.sortear(self.pool, self.reforco, (("piloto", 200), ("principal", 1000)), 0.25, 7)
        self.assertEqual(de_novo, self.amostra)
        outra = P.sortear(self.pool, self.reforco, (("piloto", 200), ("principal", 1000)), 0.25, 8)
        self.assertNotEqual([r["arquivo"] for r in outra], [r["arquivo"] for r in self.amostra])

    def test_estrato_curto_e_completado_pelo_outro(self):
        pool = {foto("111111", i): "111111" for i in range(50)}
        reforco = {foto("111111", 0)}
        amostra = P.sortear(pool, reforco, (("piloto", 20),), 0.5, 1)
        self.assertEqual(len(amostra), 20)
        self.assertEqual(sum(r["estrato"] == "reforco" for r in amostra), 1)

    def test_maiores_restos(self):
        self.assertEqual(P.maiores_restos({"a": 1, "b": 1, "c": 1}, 2), {"a": 1, "b": 1, "c": 0})
        self.assertEqual(sum(P.maiores_restos({"a": 7, "b": 3}, 5).values()), 5)

    def test_reforco_e_so_sem_display(self):
        self.assertTrue(P.eh_reforco("ocorrencia"))
        self.assertTrue(P.eh_reforco("nao_medidor"))
        self.assertFalse(P.eh_reforco("digital"))
        self.assertFalse(P.eh_reforco("eletromecanico"))


class TestEmpacotar(unittest.TestCase):
    """O pacote so leva o app, as fotos do conjunto e um manifesto sem previsao nem leitura."""

    def test_pacote_piloto_e_zip(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            base, dados = d / "base", d / "dados"
            dados.mkdir()
            linhas = []
            for i, conj in enumerate(["piloto", "piloto", "principal"]):
                a = foto("111111", i)
                pasta = base / "PSP_EXTRATLEITIMPL_111111_0001"
                pasta.mkdir(parents=True, exist_ok=True)
                (pasta / a).write_bytes(b"jpg")
                linhas.append({"arquivo": a, "conjunto": conj, "ordem": i + 1, "lote": "111111",
                               "estrato": "comum", "peso": 1, "n_celula_pool": 1, "n_celula_amostra": 1,
                               "cena_modelo": "digital", "p_legivel": "0.9", "x0": 1, "y0": 2, "x1": 3, "y1": 4})
            with open(dados / "amostra.csv", "w", encoding="utf-8", newline="") as f:
                w = csv.DictWriter(f, fieldnames=P.COLUNAS_AMOSTRA)
                w.writeheader()
                w.writerows(linhas)
            destino = d / "rotulador_piloto"
            args = type("A", (), {"conjuntos": "piloto", "dados": dados, "destino": destino,
                                  "base": base, "zip": True})()
            P.etapa_empacotar(args)
            with open(destino / "manifesto.csv", encoding="utf-8") as f:
                man = list(csv.DictReader(f))
            self.assertEqual(list(man[0]), list(P.COLUNAS_MANIFESTO))
            self.assertEqual({r["conjunto"] for r in man}, {"piloto"})
            self.assertEqual(sorted(p.name for p in (destino / "imagens").iterdir()),
                             sorted(r["arquivo"] for r in linhas[:2]))
            with zipfile.ZipFile(destino.with_suffix(".zip")) as z:
                nomes = z.namelist()
            self.assertIn("rotulador_piloto/rotulador.py", nomes)
            self.assertFalse([n for n in nomes if foto("111111", 2) in n])
            self.assertFalse([n for n in nomes if n.endswith(".csv") and not n.endswith("manifesto.csv")])


if __name__ == "__main__":
    unittest.main()
