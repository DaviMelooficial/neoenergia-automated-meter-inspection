"""Sorteio do rotulador v2: exclusoes, disjuncao, estratificacao, pesos e semente.

So biblioteca padrao: `python3 -m unittest discover -s rotulador_v2/testes` (ou pytest).
Nomes de foto inventados; nenhum dado do cliente.
"""

import contextlib
import csv
import io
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
    """4 lotes de tamanhos diferentes; ~12% sem display e ~10% eletromecanico em cada lote."""
    pool, categorias = {}, {}
    for lote, n in (("111111", 900), ("222222", 700), ("333333", 500), ("444444", 400)):
        for i in range(n):
            a = foto(lote, i)
            pool[a] = lote
            categorias[a] = "sem_display" if i % 8 == 0 else ("eletromecanico" if i % 10 == 1 else "comum")
    return pool, categorias


PLANO = (("piloto", 200, (("sem_display", 0.25),)),
         ("principal", 1000, (("sem_display", 0.25), ("eletromecanico", 0.10))))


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
        self.pool, self.cat = pool_ficticio()
        self.amostra = P.sortear(self.pool, self.cat, PLANO, 7)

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

    def test_fracoes_dos_estratos(self):
        piloto = Counter(r["estrato"] for r in self.conj("piloto"))
        self.assertEqual(piloto, Counter({"sem_display": 50, "comum": 150}))
        principal = Counter(r["estrato"] for r in self.conj("principal"))
        self.assertEqual(principal, Counter({"sem_display": 250, "eletromecanico": 100, "comum": 650}))
        for r in self.amostra:
            self.assertEqual(r["categoria"], self.cat[r["arquivo"]])
            self.assertEqual(r["lote"], self.pool[r["arquivo"]])
            if r["conjunto"] == "piloto":  # no piloto o eletromecanico esta dentro do comum
                self.assertEqual(r["estrato"], "sem_display" if r["categoria"] == "sem_display" else "comum")
            else:
                self.assertEqual(r["estrato"], r["categoria"])
        # estrato de reforco proporcional ao lote dentro do conjunto
        por_lote = Counter(r["lote"] for r in self.conj("principal") if r["estrato"] == "eletromecanico")
        cota = Counter(r["lote"] for r in self.conj("principal"))
        for lote, k in por_lote.items():
            self.assertLessEqual(abs(k - 100 * cota[lote] / 1000), 1)

    def test_peso_e_inverso_da_inclusao(self):
        for nome in ("piloto", "principal"):
            linhas = self.conj(nome)
            # soma dos pesos = tamanho do pool (cada celula soma N_celula)
            self.assertAlmostEqual(sum(r["peso"] for r in linhas), len(self.pool), delta=0.01)
            for r in linhas:
                self.assertAlmostEqual(r["peso"], r["n_celula_pool"] / r["n_celula_amostra"], places=5)
                n_cat = sum(1 for a in self.pool if self.pool[a] == r["lote"] and self.cat[a] == r["categoria"])
                self.assertEqual(r["n_categoria_pool"], n_cat)

    def test_ordem_e_permutacao(self):
        for nome, n in (("piloto", 200), ("principal", 1000)):
            self.assertEqual(sorted(r["ordem"] for r in self.conj(nome)), list(range(1, n + 1)))

    def test_semente_reproduz_e_muda(self):
        self.assertEqual(P.sortear(self.pool, self.cat, PLANO, 7), self.amostra)
        outra = P.sortear(self.pool, self.cat, PLANO, 8)
        self.assertNotEqual([r["arquivo"] for r in outra], [r["arquivo"] for r in self.amostra])

    def test_mudar_o_principal_nao_muda_o_piloto(self):
        so_sem_display = (PLANO[0], ("principal", 1000, (("sem_display", 0.25),)))
        outra = P.sortear(self.pool, self.cat, so_sem_display, 7)
        piloto = [(r["arquivo"], r["ordem"]) for r in self.amostra if r["conjunto"] == "piloto"]
        self.assertEqual([(r["arquivo"], r["ordem"]) for r in outra if r["conjunto"] == "piloto"], piloto)

    def test_estrato_curto_e_completado_pelo_outro(self):
        pool = {foto("111111", i): "111111" for i in range(50)}
        cat = {a: "comum" for a in pool}
        cat[foto("111111", 0)] = "sem_display"
        amostra = P.sortear(pool, cat, (("piloto", 20, (("sem_display", 0.5),)),), 1)
        self.assertEqual(len(amostra), 20)
        self.assertEqual(sum(r["estrato"] == "sem_display" for r in amostra), 1)
        # comum curto: completa com o reforco
        cat = {a: "sem_display" for a in pool}
        cat[foto("111111", 0)] = "comum"
        amostra = P.sortear(pool, cat, (("piloto", 20, (("sem_display", 0.25),)),), 1)
        self.assertEqual(Counter(r["estrato"] for r in amostra), Counter({"sem_display": 19, "comum": 1}))

    def test_maiores_restos(self):
        self.assertEqual(P.maiores_restos({"a": 1, "b": 1, "c": 1}, 2), {"a": 1, "b": 1, "c": 0})
        self.assertEqual(sum(P.maiores_restos({"a": 7, "b": 3}, 5).values()), 5)

    def test_categoria(self):
        self.assertEqual(P.categoria("ocorrencia"), "sem_display")
        self.assertEqual(P.categoria("nao_medidor"), "sem_display")
        self.assertEqual(P.categoria("eletromecanico"), "eletromecanico")
        self.assertEqual(P.categoria("digital"), "comum")


class TestFaixaDigitos(unittest.TestCase):
    def test_percentis_do_tamanho_sem_zeros_a_esquerda(self):
        # Valores inventados, todos com 7 ou mais digitos significativos (acima do maximo das leituras
        # reais, 6: nao colidem): 100 leituras, 1 com 7 digitos, 97 com 8 (parte com zeros a esquerda),
        # 2 com 10; mais 1 nao numerica.
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            for lote, valores in (("111111", ["7351942"] + ["48261937"] * 50),
                                  ("222222", ["00048261937"] * 47 + ["9182736450"] * 2 + ["x1"])):
                pasta = base / ("PSP_EXTRATLEITIMPL_%s_0001" % lote)
                pasta.mkdir()
                with open(pasta / "BaseExtracao_x.csv", "w", encoding="latin-1", newline="") as f:
                    f.write("Numero do medidor;Posicao do medidor lida;Nota de Leitura Atual;Foto do medidor\n")
                    for i, v in enumerate(valores):
                        f.write("%d;%s;Atual;f%d.jpg\n" % (i, v, i))
            p1, p99, n, contagem, fora = P.faixa_digitos(base)
            with contextlib.redirect_stdout(io.StringIO()) as out:
                P.etapa_faixa_digitos(type("A", (), {"base": base})())
        self.assertEqual((n, fora), (100, 1))
        # o criterio do rotulador e "acima do maximo observado"; o print mostra so tamanhos
        self.assertIn("maximo observado: 10.", out.getvalue())
        self.assertIn("FAIXA_DIGITOS = (1, 10)", out.getvalue())
        self.assertNotIn("48261937", out.getvalue())
        self.assertEqual(contagem, Counter({8: 97, 10: 2, 7: 1}))
        self.assertEqual((p1, p99), (7, 10))  # rank mais proximo: 1o e 99o de 100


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
                               "categoria": "comum", "n_categoria_pool": 1,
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
