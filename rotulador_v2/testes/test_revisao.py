"""Pagina de revisao do piloto: agrupamento, diferenca de digitos, grupo 2 e escape de HTML.

Dados inventados em pasta temporaria (nao sao leituras de medidor).
"""

import contextlib
import csv
import importlib.util
import io
import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

PASTA_APP = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("revisao_v2", PASTA_APP / "revisao.py")
R = importlib.util.module_from_spec(spec)
spec.loader.exec_module(R)

# Valores inventados (nao sao leituras de medidor).
L1, L1_POS5, L1_LONGA, DECL = "4718293", "4718593", "47182935", "5260417"
LOTE = "111111"
COLUNAS_ROT = (["nome_arquivo", "lote", "conjunto", "rotulador", "cena", "legivel", "leitura"]
               + R.CAMPOS_MOTIVO + ["quadro", "pulada", "segundos_na_foto", "gravado_em"])


def foto(i):
    return "PSP_EXTRATLEITIMPL_%s_0001_%07d_000.jpg" % (LOTE, i)


def rot(nome, rotulador, cena="digital", legivel="1", leitura="", quadro="certo", pulada="0", **motivos):
    r = {c: "" for c in COLUNAS_ROT}
    r.update({"nome_arquivo": nome, "lote": LOTE, "conjunto": "piloto", "rotulador": rotulador,
              "cena": cena, "legivel": legivel, "leitura": leitura, "quadro": quadro, "pulada": pulada})
    for m in R.MOTIVOS:
        r["motivo_" + m] = motivos.get(m, "0" if legivel == "0" and cena != "sem_display" else "")
    return r


class TestDigitos(unittest.TestCase):
    def test_mesmo_tamanho_posicao(self):
        sub, rotulo = R.classificar_leitura(L1, L1_POS5)
        self.assertEqual(sub, "leitura_digitos")
        self.assertIn("1 dígito diferente: posição 5", rotulo)
        ma, mb = R.marcar(L1, L1_POS5)
        self.assertEqual([i for i, m in enumerate(ma) if m], [4])
        self.assertEqual(ma, mb)

    def test_dois_digitos(self):
        outra = "9718203"
        sub, rotulo = R.classificar_leitura(L1, outra)
        self.assertEqual(sub, "leitura_digitos")
        self.assertIn("2 dígitos diferentes: posição 1, 6", rotulo)

    def test_tamanhos_diferentes_marca_so_o_extra(self):
        sub, rotulo = R.classificar_leitura(L1, L1_LONGA)
        self.assertEqual(sub, "leitura_tamanho")
        self.assertIn("7 × 8", rotulo)
        ma, mb = R.marcar(L1, L1_LONGA)
        self.assertEqual(ma, [False] * 7)
        self.assertEqual([i for i, m in enumerate(mb) if m], [7])

    def test_zeros_a_esquerda(self):
        sub, _ = R.classificar_leitura("00" + L1, L1)
        self.assertEqual(sub, "leitura_zeros")
        ma, mb = R.marcar("00" + L1, L1)
        self.assertEqual(ma, [True, True] + [False] * 7)
        self.assertEqual(mb, [False] * 7)
        ma, mb = R.marcar("00" + L1, L1, ignorar_zeros=True)
        self.assertFalse(any(ma) or any(mb))
        ma, _ = R.marcar("0" + L1, L1_POS5, ignorar_zeros=True)
        self.assertEqual([i for i, m in enumerate(ma) if m], [5])

    def test_sem_zeros(self):
        self.assertEqual(R.sem_zeros("000"), "0")
        self.assertEqual(R.sem_zeros(""), "")
        self.assertEqual(R.sem_zeros(" 0" + L1 + " "), L1)


class TestAgrupamento(unittest.TestCase):
    def test_cena(self):
        a, b = {"cena": "digital"}, {"cena": "sem_display"}
        self.assertEqual(R.filtros_do_desacordo(["cena"], a, b), ["g1", "cena", "cena_display"])
        b = {"cena": "eletromecanico"}
        self.assertEqual(R.filtros_do_desacordo(["cena"], a, b), ["g1", "cena", "cena_tipo"])

    def test_motivo_principal_v21_v22(self):
        a, b = {"cena": "digital"}, {"cena": "digital"}
        self.assertEqual(R.filtros_do_desacordo(["motivo"], a, b), ["g1", "motivos", "motivo_principal"])
        r = R.resposta_publica({"rotulador": "ana", "cena": "digital", "legivel": "0", "motivo": "distancia"})
        self.assertEqual(r["motivos"], ["distancia"])
        r = R.resposta_publica({"rotulador": "bia", "cena": "digital", "legivel": "0", "motivo_reflexo": "1",
                                "motivo_enquadramento": "1"})
        self.assertEqual(r["motivos"], ["reflexo", "enquadramento"])

    def test_varios_campos(self):
        a = {"cena": "digital", "leitura": L1}
        b = {"cena": "digital", "leitura": L1_LONGA}
        f = R.filtros_do_desacordo(["leitura", "quadro", "motivo_foco", "motivo_reflexo"], a, b)
        self.assertEqual(f, ["g1", "leitura", "leitura_tamanho", "motivos", "motivo_foco",
                             "motivo_reflexo", "quadro"])


def funcoes_js(*nomes):
    """Codigo das funcoes do script da pagina, da palavra function ate a chave que fecha o corpo
    (as funcoes testadas nao tem chave dentro de texto ou de expressao regular)."""
    partes = []
    for nome in nomes:
        inicio = R.MODELO.index("\nfunction %s(" % nome) + 1
        i, nivel = R.MODELO.index("{", inicio), 0
        while True:
            nivel += {"{": 1, "}": -1}.get(R.MODELO[i], 0)
            i += 1
            if nivel == 0:
                break
        partes.append(R.MODELO[inicio:i])
    return "\n".join(partes)


def rodar_node(codigo):
    node = shutil.which("node")
    if node is None:
        raise AssertionError("node e necessario para testar o script da pagina")
    return json.loads(subprocess.run([node, "-e", codigo], check=True, capture_output=True, text=True).stdout)


class TestScriptDaPagina(unittest.TestCase):
    def test_csv_exportado_neutraliza_formula_e_volta_no_importar(self):
        codigo = funcoes_js("semFormula", "comFormula", "campoCsv", "lerCsv") + """
const campos = ["=1+1", "+x", "-regra", "@soma", "\\tx", "normal, com virgula", "0031", "", "a=b"];
const linha = campos.map(campoCsv).join(",");
const lido = lerCsv(linha + "\\r\\n")[0];
console.log(JSON.stringify({exportado: campos.map(campoCsv), volta: lido.map(comFormula)}));
"""
        r = rodar_node(codigo)
        self.assertEqual(r["exportado"][:5], ["'=1+1", "'+x", "'-regra", "'@soma", "'\tx"])
        self.assertEqual(r["exportado"][5:], ['"normal, com virgula"', "0031", "", "a=b"])
        self.assertEqual(r["volta"], ["=1+1", "+x", "-regra", "@soma", "\tx", "normal, com virgula", "0031", "", "a=b"])

    def test_partir_de_converte_enquadramento_em_distancia(self):
        codigo = "const D = %s;\n" % json.dumps({"de_v20": R.DE_V20, "motivos": R.MOTIVOS_PRINCIPAIS}) + \
            funcoes_js("motivoInicial") + """
console.log(JSON.stringify([["enquadramento", "foco"], ["distancia"], ["outro"], [], ["inventado"]]
  .map(m => motivoInicial({motivos: m}))));
"""
        self.assertEqual(rodar_node(codigo), ["distancia", "distancia", "outro", "", ""])


class TestPagina(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.base = self.tmp / "Base cliente"
        self.pasta_lote = self.base / ("PSP_EXTRATLEITIMPL_%s_0001" % LOTE)
        self.pasta_lote.mkdir(parents=True)
        dados = self.base / "_rotulador_v2"
        (dados / "piloto" / "saida").mkdir(parents=True)

        # Rotulos: 1 desacordo de cena, 1 de leitura; grupo 2: foto 3 (entra), 4 (igual sem zeros),
        # 5 (um pulou), 6 (um marcou nao legivel), 7 (sem declarada).
        pares = {
            1: (rot(foto(1), "ana", cena="digital", legivel="0", quadro="errado", foco="1"),
                rot(foto(1), "bia", cena="sem_display", legivel="0", quadro="")),
            2: (rot(foto(2), "ana", leitura=L1), rot(foto(2), "bia", leitura=L1_POS5)),
            3: (rot(foto(3), "ana", leitura=L1), rot(foto(3), "bia", leitura=L1)),
            4: (rot(foto(4), "ana", leitura="0" + L1), rot(foto(4), "bia", leitura="0" + L1)),
            5: (rot(foto(5), "ana", leitura=L1), rot(foto(5), "bia", leitura="", pulada="1")),
            6: (rot(foto(6), "ana", leitura=L1), rot(foto(6), "bia", legivel="0", leitura="")),
            7: (rot(foto(7), "ana", leitura=L1), rot(foto(7), "bia", leitura=L1)),
        }
        for nome in ("ana", "bia"):
            (dados / "piloto" / "rotulos_v2" / nome).mkdir(parents=True)
            with open(dados / "piloto" / "rotulos_v2" / nome / "piloto.csv", "w", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=COLUNAS_ROT)
                w.writeheader()
                w.writerows(p[0 if nome == "ana" else 1] for p in pares.values())

        cols = ["nome_arquivo", "rotulador_a", "rotulador_b", "campos"] + [
            c + s for c in ["cena", "legivel", "leitura", "quadro"] + R.CAMPOS_MOTIVO for s in ("_a", "_b")]
        with open(dados / "piloto" / "saida" / "piloto_desacordos.csv", "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=cols)
            w.writeheader()
            for i, campos in ((1, "cena"), (2, "leitura")):
                a, b = pares[i]
                linha = {"nome_arquivo": foto(i), "rotulador_a": "ana", "rotulador_b": "bia", "campos": campos}
                for c in ["cena", "legivel", "leitura", "quadro"] + R.CAMPOS_MOTIVO:
                    linha[c + "_a"], linha[c + "_b"] = a[c], b[c]
                w.writerow(linha)

        with open(dados / "amostra.csv", "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["arquivo", "conjunto", "ordem", "lote", "estrato", "x0", "y0", "x1", "y1"])
            for i in range(1, 8):
                caixa = [10, 20, 110, 60] if i == 2 else ["", "", "", ""]
                w.writerow([foto(i), "piloto", i, LOTE, "comum"] + caixa)

        with open(self.pasta_lote / "BaseExtracao_01011111_Dia.csv", "w", newline="", encoding="latin-1") as f:
            f.write("Numero do medidor;Posicao do medidor lida;Nota de Leitura Atual;Foto do medidor\n")
            for i in range(1, 7):
                decl = {3: DECL, 4: L1}.get(i, L1)
                f.write("%d;%s;Leitura não realizada;%s\n" % (100 + i, decl, foto(i)))
        for i in range(1, 8):
            (self.pasta_lote / foto(i)).write_bytes(b"")

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def gerar(self, *extra):
        with contextlib.redirect_stdout(io.StringIO()):
            R.main(["--base", str(self.base)] + list(extra))
        texto = (self.base / "_rotulador_v2" / "piloto" / "revisao" / "index.html").read_text(encoding="utf-8")
        bruto = re.search(r'<script type="application/json" id="dados">(.*?)</script>', texto, re.DOTALL).group(1)
        return texto, json.loads(bruto)

    def test_grupos_e_contagens(self):
        _, dados = self.gerar()
        n = {f["id"]: f["n"] for f in dados["filtros"]}
        self.assertEqual(n["g1"], 2)
        self.assertEqual(n["cena_display"], 1)
        self.assertEqual(n["leitura_digitos"], 1)
        self.assertEqual(n["g2"], 1)
        fotos = {f["nome"]: f for f in dados["fotos"]}
        self.assertEqual(set(fotos), {foto(1), foto(2), foto(3)})
        f3 = fotos[foto(3)]
        self.assertEqual(f3["declarada"], DECL)
        self.assertEqual(f3["nota"], "Leitura não realizada")
        self.assertEqual(len(f3["marcas_decl"]["leitura"]), len(L1))
        f2 = fotos[foto(2)]
        self.assertEqual(f2["caixa"], [10, 20, 110, 60])
        self.assertIn("posição 5", f2["leitura_rotulo"])
        self.assertIsNone(fotos[foto(1)]["caixa"])
        self.assertEqual(fotos[foto(1)]["respostas"][0]["motivos"], ["foco"])

    def test_imagem_relativa_e_copia(self):
        _, dados = self.gerar()
        img = dados["fotos"][0]["img"]
        destino = self.base / "_rotulador_v2" / "piloto" / "revisao"
        self.assertTrue(img.startswith("../../../PSP_EXTRATLEITIMPL_"))
        self.assertTrue((destino / img.replace("%20", " ")).exists())
        _, dados = self.gerar("--copiar-fotos")
        self.assertTrue(dados["fotos"][0]["img"].startswith("fotos/"))
        self.assertTrue((destino / "fotos" / foto(1)).exists())

    def test_escape_de_campos(self):
        maligno = '</script><img src=x onerror="alert(1)">&'
        p = self.base / "_rotulador_v2" / "piloto" / "saida" / "piloto_desacordos.csv"
        with open(p, encoding="utf-8", newline="") as f:
            linhas = list(csv.DictReader(f))
        linhas[1]["leitura_a"] = maligno
        with open(p, "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(linhas[0]))
            w.writeheader()
            w.writerows(linhas)
        texto, dados = self.gerar()
        self.assertNotIn("<img src=x", texto)
        self.assertEqual(texto.count("</script>"), 2)  # so os fechamentos dos dois scripts da pagina
        self.assertIn(maligno, [r["leitura"] for f in dados["fotos"] for r in f["respostas"]])

    def test_so_piloto(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as e:
            R.main(["--base", str(self.base), "--conjunto", "principal"])
        self.assertEqual(e.exception.code, 2)
        self.assertFalse((self.base / "_rotulador_v2" / "principal").exists())

    def test_motivos_da_v22_no_formulario(self):
        _, dados = self.gerar()
        self.assertEqual(dados["motivos"], ["reflexo", "foco", "obstrucao", "display_apagado", "distancia", "outro"])
        self.assertEqual((dados["de_v20"], dados["conjunto"]), ({"enquadramento": "distancia"}, "piloto"))

    def test_titulo_escapado(self):
        html = R.gerar_html([], {k: 0 for k, _ in R.ARVORE}, "<b>x</b>")
        self.assertIn("<title>&lt;b&gt;x&lt;/b&gt;</title>", html)


if __name__ == "__main__":
    unittest.main()
