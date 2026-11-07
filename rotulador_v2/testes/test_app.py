"""App do rotulador v2: validacao do formulario, gravacao/retomada do CSV e cegueira.

Sobe o servidor de verdade numa pasta temporaria com fotos e manifesto inventados.
"""

import csv
import importlib.util
import json
import re
import shutil
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

PASTA_APP = Path(__file__).resolve().parent.parent
# Valores inventados (nao sao leituras de medidor).
LEITURA_A, LEITURA_B = "0031597", "0864203"


def foto(i):
    return "PSP_EXTRATLEITIMPL_111111_0001_%07d_000.jpg" % i


def carregar_app(pasta):
    spec = importlib.util.spec_from_file_location("rotulador_teste_%d" % id(pasta), pasta / "rotulador.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        for nome in ("rotulador.py", "pagina.html"):
            shutil.copy2(PASTA_APP / nome, self.tmp / nome)
        (self.tmp / "imagens").mkdir()
        linhas = [("piloto", 1, foto(1), "10,20,110,60"), ("piloto", 2, foto(2), ""),
                  ("piloto", 3, foto(3), "5,5,50,30"), ("principal", 1, foto(4), "1,1,9,9")]
        with open(self.tmp / "manifesto.csv", "w", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            w.writerow(["arquivo", "conjunto", "ordem", "x0", "y0", "x1", "y1"])
            for conj, ordem, a, caixa in linhas:
                w.writerow([a, conj, ordem] + (caixa.split(",") if caixa else ["", "", "", ""]))
                (self.tmp / "imagens" / a).write_bytes(b"\xff\xd8jpg")
        self.app = carregar_app(self.tmp)

    def tearDown(self):
        shutil.rmtree(self.tmp)


class TestValidacao(Base):
    def linha(self, **dados):
        base = {"arquivo": foto(1), "segundos": 3}
        base.update(dados)
        return self.app.montar_linha("ana", "piloto", base)

    def test_legivel_exige_leitura_so_digitos(self):
        with self.assertRaises(ValueError):
            self.linha(cena="digital", quadro="certo", legivel=1, leitura="")
        with self.assertRaises(ValueError):
            self.linha(cena="digital", quadro="certo", legivel=1, leitura="12a4")
        l = self.linha(cena="digital", quadro="certo", legivel=1, leitura=LEITURA_A)
        self.assertEqual(l["leitura"], LEITURA_A)  # zeros a esquerda preservados
        self.assertEqual((l["motivo"], l["esquema"]), ("", "v2.2"))

    def test_leitura_fora_da_faixa_e_aceita(self):
        # A faixa so gera aviso na pagina; o servidor grava (a pessoa confirmou com o segundo Enter).
        longa = "1" * (self.app.FAIXA_DIGITOS[1] + 1)
        self.assertEqual(self.linha(cena="digital", quadro="certo", legivel=1, leitura=longa)["leitura"], longa)
        with self.assertRaises(ValueError):  # o limite duro continua MAX_DIGITOS
            self.linha(cena="digital", quadro="certo", legivel=1, leitura="1" * (self.app.MAX_DIGITOS + 1))

    def test_motivo_principal_unico_so_se_ilegivel(self):
        with self.assertRaises(ValueError):
            self.linha(cena="digital", quadro="certo", legivel=1, leitura=LEITURA_A, motivo="reflexo")
        with self.assertRaises(ValueError):  # ilegivel sem motivo
            self.linha(cena="digital", quadro="errado", legivel=0)
        with self.assertRaises(ValueError):  # ilegivel com leitura
            self.linha(cena="digital", quadro="errado", legivel=0, leitura=LEITURA_A, motivo="foco")
        for invalido in ("inventado", "enquadramento", ["foco", "outro"]):  # enquadramento voltou como distancia
            with self.assertRaises(ValueError):
                self.linha(cena="digital", quadro="errado", legivel=0, motivo=invalido)
        with self.assertRaises(ValueError):  # formato da v2.0 (varios motivos) recusado
            self.linha(cena="digital", quadro="errado", legivel=0, motivos={"foco": 1})
        l = self.linha(cena="eletromecanico", quadro="errado", legivel=0, motivo="obstrucao")
        self.assertEqual((l["motivo"], l["leitura"]), ("obstrucao", ""))
        self.assertFalse([c for c in l if c.startswith("motivo_")])
        l = self.linha(cena="digital", quadro="errado", legivel=0, motivo="distancia")  # nova na v2.2
        self.assertEqual((l["motivo"], l["esquema"]), ("distancia", "v2.2"))

    def test_motivos_da_pagina_nas_teclas_q_a_y(self):
        # A pagina e o servidor tem os mesmos motivos, na ordem das teclas: Q W E R T como na v2.1, Y nova.
        pagina = (self.tmp / "pagina.html").read_text(encoding="utf-8")
        botoes = re.findall(r'data-mot="([a-z_]+)"><span class="radio"></span><kbd>([A-Z])</kbd>', pagina)
        self.assertEqual(botoes, list(zip(self.app.MOTIVOS, "QWERTY")))
        teclas = re.search(r"const TECLA_MOT = (\{.*?\});", pagina).group(1)
        self.assertEqual(json.loads(re.sub(r"(\w+):", r'"\1":', teclas)),
                         dict(zip("qwerty", self.app.MOTIVOS)))

    def test_sem_display_legivel_nao_automatico(self):
        l = self.linha(cena="sem_display")
        self.assertEqual((l["legivel"], l["leitura"], l["quadro"], l["motivo"]), (0, "", "", ""))
        with self.assertRaises(ValueError):
            self.linha(cena="sem_display", legivel=1)
        with self.assertRaises(ValueError):
            self.linha(cena="sem_display", motivo="reflexo")

    def test_quadro_depende_da_caixa(self):
        with self.assertRaises(ValueError):  # foto com caixa: certo/errado obrigatorio
            self.linha(cena="digital", legivel=1, leitura=LEITURA_A)
        with self.assertRaises(ValueError):
            self.linha(cena="digital", quadro="sem_quadro", legivel=1, leitura=LEITURA_A)
        sem = self.app.montar_linha("ana", "piloto", {"arquivo": foto(2), "cena": "digital",
                                                      "quadro": "sem_quadro", "legivel": 1, "leitura": LEITURA_B})
        self.assertEqual(sem["quadro"], "sem_quadro")
        with self.assertRaises(ValueError):  # sem caixa nao aceita certo
            self.app.montar_linha("ana", "piloto", {"arquivo": foto(2), "cena": "digital",
                                                    "quadro": "certo", "legivel": 1, "leitura": LEITURA_B})

    def test_cena_obrigatoria_e_foto_do_conjunto(self):
        with self.assertRaises(ValueError):
            self.linha(legivel=0)
        with self.assertRaises(ValueError):
            self.app.montar_linha("ana", "piloto", {"arquivo": foto(4), "cena": "sem_display"})

    def test_pulada_registra(self):
        l = self.linha(pulada=True)
        self.assertEqual((l["pulada"], l["cena"], l["legivel"]), (1, "", ""))
        self.assertEqual(self.linha(pulada=1)["pulada"], 1)
        for invalido in ("sim", 2, [1], 1.0):
            with self.assertRaises(ValueError):
                self.linha(pulada=invalido)

    def test_segundos_finitos_e_limitados(self):
        base = {"cena": "sem_display"}
        self.assertEqual(self.linha(segundos=float("inf"), **base)["segundos_na_foto"], 0.0)
        self.assertEqual(self.linha(segundos=float("nan"), **base)["segundos_na_foto"], 0.0)
        self.assertEqual(self.linha(segundos=1e12, **base)["segundos_na_foto"], 86400.0)
        self.assertEqual(self.linha(segundos=-5, **base)["segundos_na_foto"], 0.0)
        self.assertEqual(self.linha(segundos="abc", **base)["segundos_na_foto"], 0.0)

    def test_tmp_unico_e_limpo(self):
        self.app.gravar_rotulos("ana", "piloto", {})
        self.assertEqual([p.name for p in (self.tmp / "rotulos_v2" / "ana").iterdir()], ["piloto.csv"])

    def test_replace_tenta_de_novo_antes_de_desistir(self):
        real, chamadas = self.app.os.replace, []

        def falha_duas(a, b):
            chamadas.append(1)
            if len(chamadas) <= 2:
                raise PermissionError("em uso")
            return real(a, b)

        self.app.ESPERA_GRAVAR = 0
        self.app.os.replace = falha_duas
        try:
            self.app.gravar_rotulos("ana", "piloto", {})
        finally:
            self.app.os.replace = real
        self.assertEqual(len(chamadas), 3)

        def sempre_falha(a, b):
            raise PermissionError("em uso")

        self.app.os.replace = sempre_falha
        try:
            with self.assertRaises(OSError):
                self.app.gravar_rotulos("ana", "piloto", {})
        finally:
            self.app.os.replace = real
        self.assertEqual([p.name for p in (self.tmp / "rotulos_v2" / "ana").iterdir()], ["piloto.csv"])


class TestServidor(Base):
    def setUp(self):
        super().setUp()
        self.srv, self.porta = self.app.subir(18900)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = "http://127.0.0.1:%d" % self.porta

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        super().tearDown()

    def get(self, caminho, cabecalhos=None):
        with urllib.request.urlopen(urllib.request.Request(self.url + caminho, headers=cabecalhos or {})) as r:
            return r.read()

    def post(self, caminho, corpo):
        req = urllib.request.Request(self.url + caminho, json.dumps(corpo).encode(),
                                     {"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            with e:
                return e.code, json.loads(e.read())

    def test_fluxo_gravacao_e_retomada(self):
        cfg = json.loads(self.get("/api/config"))
        self.assertEqual([(c["id"], c["total"]) for c in cfg["conjuntos"]], [("piloto", 3), ("principal", 1)])
        self.assertEqual(cfg["faixa_digitos"], list(self.app.FAIXA_DIGITOS))
        self.assertEqual(self.post("/api/sessao", {"nome": "Ana Teste", "conjunto": "piloto"})[0], 200)
        p = json.loads(self.get("/api/proxima?nome=ana_teste&conjunto=piloto"))
        self.assertEqual((p["arquivo"], p["caixa"]), (foto(1), [10, 20, 110, 60]))
        st, r = self.post("/api/rotulo", {"nome": "Ana Teste", "conjunto": "piloto", "arquivo": foto(1),
                                          "cena": "digital", "quadro": "certo", "legivel": 1,
                                          "leitura": LEITURA_A, "segundos": 4.2})
        self.assertEqual((st, r["feitas"]), (200, 1))
        st, r = self.post("/api/rotulo", {"nome": "Ana Teste", "conjunto": "piloto", "arquivo": foto(2),
                                          "pulada": True, "segundos": 1})
        self.assertEqual(r["feitas"], 2)
        st, r = self.post("/api/rotulo", {"nome": "Ana Teste", "conjunto": "piloto", "arquivo": foto(3),
                                          "cena": "digital", "quadro": "certo", "legivel": 1, "leitura": ""})
        self.assertEqual(st, 400)  # validacao do servidor
        # retomada: novo processo do app le o CSV e continua da foto 3
        app2 = carregar_app(self.tmp)
        self.assertEqual(app2.proxima("ana_teste", "piloto"), foto(3))
        self.assertEqual(app2.proxima("ana_teste", "principal"), foto(4))  # progresso separado
        # correcao da anterior: o rotulo volta para a pagina e regrava sem duplicar
        r = json.loads(self.get("/api/rotulo?nome=ana_teste&conjunto=piloto&arquivo=" + foto(1)))
        self.assertEqual(r["rotulo"]["leitura"], LEITURA_A)
        st, _ = self.post("/api/rotulo", {"nome": "Ana Teste", "conjunto": "piloto", "arquivo": foto(1),
                                          "cena": "digital", "quadro": "errado", "legivel": 0,
                                          "motivo": "reflexo", "versao": r["rotulo"]["versao"]})
        self.assertEqual(st, 200)
        r = json.loads(self.get("/api/rotulo?nome=ana_teste&conjunto=piloto&arquivo=" + foto(1)))
        self.assertEqual((r["rotulo"]["motivo"], r["rotulo"]["leitura"]), ("reflexo", ""))
        with open(self.tmp / "rotulos_v2" / "ana_teste" / "piloto.csv", encoding="utf-8") as f:
            linhas = list(csv.DictReader(f))
        self.assertEqual([l["nome_arquivo"] for l in linhas], [foto(1), foto(2)])
        self.assertEqual(list(linhas[0]), self.app.COLUNAS)
        self.assertEqual((linhas[0]["legivel"], linhas[0]["leitura"], linhas[0]["motivo"], linhas[0]["esquema"]),
                         ("0", "", "reflexo", "v2.2"))
        self.assertEqual(linhas[1]["pulada"], "1")
        self.assertFalse((self.tmp / "rotulos_v2" / "ana_teste" / "principal.csv").exists())

    def test_segunda_aba_nao_sobrescreve_em_silencio(self):
        corpo = {"nome": "ana", "conjunto": "piloto", "arquivo": foto(1), "cena": "digital",
                 "quadro": "certo", "legivel": 1, "leitura": LEITURA_A, "versao": None}
        self.assertEqual(self.post("/api/rotulo", corpo)[0], 200)
        # outra aba recebeu a mesma foto como nova (versao null) e salva outra leitura
        st, r = self.post("/api/rotulo", dict(corpo, leitura=LEITURA_B))
        self.assertEqual((st, r.get("conflito")), (409, True))
        self.assertIn(foto(1), r["erro"])  # o alerta nomeia a foto
        gravado = json.loads(self.get("/api/rotulo?nome=ana&conjunto=piloto&arquivo=" + foto(1)))["rotulo"]
        self.assertEqual(gravado["leitura"], LEITURA_A)
        # com a versao certa (correcao pela mesma aba) grava
        st, _ = self.post("/api/rotulo", dict(corpo, leitura=LEITURA_B, versao=gravado["versao"]))
        self.assertEqual(st, 200)

    def csv_v20(self, nome, linhas):
        """CSV no cabecalho da v2.0 (seis motivo_*), como os do piloto ja entregues."""
        pasta = self.tmp / "rotulos_v2" / nome
        pasta.mkdir(parents=True)
        cab = ("nome_arquivo,lote,conjunto,rotulador,cena,legivel,leitura,motivo_reflexo,motivo_foco,"
               "motivo_obstrucao,motivo_enquadramento,motivo_display_apagado,motivo_outro,quadro,pulada,"
               "segundos_na_foto,gravado_em\r\n")
        caminho = pasta / "piloto.csv"
        caminho.write_bytes((cab + "".join(l + "\r\n" for l in linhas)).encode("utf-8"))
        return caminho

    def test_csv_v20_com_rotulos_e_recusado_sem_mexer_no_arquivo(self):
        caminho = self.csv_v20("velho", [foto(1) + ",111111,piloto,velho,digital,0,,1,1,0,0,0,0,certo,0,3.1,"
                                         "2026-10-01T10:00:00.000"])
        antes = caminho.read_bytes()
        estado = json.loads(self.get("/api/estado?nome=velho&conjunto=piloto"))
        self.assertEqual((estado["feitas"], estado["esquema_antigo"]), (1, True))
        st, r = self.post("/api/sessao", {"nome": "velho", "conjunto": "piloto"})
        self.assertEqual((st, r.get("esquema_antigo")), (409, True))
        self.assertIn("versao anterior", r["erro"])
        st, r = self.post("/api/rotulo", {"nome": "velho", "conjunto": "piloto", "arquivo": foto(2),
                                          "cena": "sem_display"})
        self.assertEqual((st, r.get("esquema_antigo")), (409, True))
        self.assertEqual(caminho.read_bytes(), antes)
        self.assertEqual([p.name for p in caminho.parent.iterdir()], ["piloto.csv"])  # nada de tmp
        # outro conjunto do mesmo nome segue normal, no esquema novo
        self.assertEqual(self.post("/api/sessao", {"nome": "velho", "conjunto": "principal"})[0], 200)
        self.assertFalse(json.loads(self.get("/api/estado?nome=velho&conjunto=principal"))["esquema_antigo"])

    def test_csv_v20_so_com_cabecalho_ganha_o_cabecalho_novo(self):
        caminho = self.csv_v20("vazio", [])
        self.assertFalse(json.loads(self.get("/api/estado?nome=vazio&conjunto=piloto"))["esquema_antigo"])
        self.assertEqual(self.post("/api/sessao", {"nome": "vazio", "conjunto": "piloto"})[0], 200)
        st, _ = self.post("/api/rotulo", {"nome": "vazio", "conjunto": "piloto", "arquivo": foto(1),
                                          "cena": "sem_display"})
        self.assertEqual(st, 200)
        with open(caminho, encoding="utf-8", newline="") as f:
            leitor = csv.DictReader(f)
            linhas = list(leitor)
        self.assertEqual(leitor.fieldnames, self.app.COLUNAS)
        self.assertEqual([(l["nome_arquivo"], l["cena"], l["esquema"]) for l in linhas], [(foto(1), "sem_display", "v2.2")])

    def csv_v21(self, nome, esquemas):
        """CSV com o cabecalho da v2.1/v2.2 (iguais) e uma linha sem display por esquema dado."""
        pasta = self.tmp / "rotulos_v2" / nome
        pasta.mkdir(parents=True)
        caminho = pasta / "piloto.csv"
        with open(caminho, "w", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            w.writerow(self.app.COLUNAS)
            for i, esquema in enumerate(esquemas, 1):
                w.writerow([foto(i), "111111", "piloto", nome, "sem_display", "0", "", "", "", "0", "2.0",
                            "2026-10-29T13:0%d:00.000" % i, esquema])
        return caminho

    def test_csv_v21_com_rotulos_e_recusado_sem_mexer_no_arquivo(self):
        # Mesmo cabecalho, outra regra de cena: a v2.2 nao continua num CSV com linhas da v2.1.
        caminho = self.csv_v21("v21", ["v2.1", "v2.1"])
        antes = caminho.read_bytes()
        estado = json.loads(self.get("/api/estado?nome=v21&conjunto=piloto"))
        self.assertEqual((estado["feitas"], estado["esquema_antigo"]), (2, True))
        st, r = self.post("/api/sessao", {"nome": "v21", "conjunto": "piloto"})
        self.assertEqual((st, r.get("esquema_antigo")), (409, True))
        self.assertIn("outra regra de cena", r["erro"])
        st, r = self.post("/api/rotulo", {"nome": "v21", "conjunto": "piloto", "arquivo": foto(3),
                                          "cena": "sem_display"})
        self.assertEqual((st, r.get("esquema_antigo")), (409, True))
        self.assertEqual(caminho.read_bytes(), antes)
        # uma linha so da v2.1 no meio de linhas v2.2 tambem trava
        caminho = self.csv_v21("misto", ["v2.2", "v2.1"])
        self.assertTrue(json.loads(self.get("/api/estado?nome=misto&conjunto=piloto"))["esquema_antigo"])

    def test_csv_v22_continua(self):
        self.csv_v21("v22", ["v2.2"])
        self.assertFalse(json.loads(self.get("/api/estado?nome=v22&conjunto=piloto"))["esquema_antigo"])
        self.assertEqual(self.post("/api/sessao", {"nome": "v22", "conjunto": "piloto"})[0], 200)
        self.assertEqual(self.app.proxima("v22", "piloto"), foto(2))
        st, _ = self.post("/api/rotulo", {"nome": "v22", "conjunto": "piloto", "arquivo": foto(2),
                                          "cena": "sem_display"})
        self.assertEqual(st, 200)

    def test_host_estranho_recusado(self):
        with self.assertRaises(urllib.error.HTTPError) as e:
            self.get("/img/" + foto(1), {"Host": "rebind.example:%d" % self.porta})
        e.exception.close()
        self.assertEqual(e.exception.code, 403)
        self.assertTrue(self.get("/img/" + foto(1), {"Host": "localhost:%d" % self.porta}))

    def test_content_length_ausente_ou_negativo(self):
        import http.client

        for cab in ({}, {"Content-Length": "-1"}):
            c = http.client.HTTPConnection("127.0.0.1", self.porta)
            c.putrequest("POST", "/api/sessao", skip_accept_encoding=True)
            c.putheader("Content-Type", "application/json")
            for k, v in cab.items():
                c.putheader(k, v)
            c.endheaders()
            r = c.getresponse()
            r.read()
            c.close()
            self.assertIn(r.status, (400, 411))

    def test_origem_estranha_recusada(self):
        req = urllib.request.Request(self.url + "/api/sessao", json.dumps({"nome": "x", "conjunto": "piloto"}).encode(),
                                     {"Content-Type": "application/json", "Origin": "http://evil.example"})
        with self.assertRaises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(req)
        e.exception.close()
        self.assertEqual(e.exception.code, 403)

    def test_imagem_fora_do_manifesto(self):
        with self.assertRaises(urllib.error.HTTPError) as e:
            self.get("/img/..%2Fmanifesto.csv")
        e.exception.close()
        self.assertEqual(e.exception.code, 404)


class TestCegueira(Base):
    """Nada servido pelo app pode conter leitura declarada, nota de leitura ou previsao de modelo."""

    PROIBIDOS = ("posicao", "Posicao", "declarad", "nota", "Nota", "p_legivel", "cena_modelo",
                 "estrato", "peso", "Numero do medidor")

    def test_respostas_e_pagina_sem_campos_proibidos(self):
        srv, porta = self.app.subir(18950)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            url = "http://127.0.0.1:%d" % porta
            textos = []
            for caminho in ("/", "/api/config", "/api/estado?nome=b&conjunto=piloto",
                            "/api/proxima?nome=b&conjunto=piloto",
                            "/api/rotulo?nome=b&conjunto=piloto&arquivo=" + foto(1)):
                with urllib.request.urlopen(url + caminho) as r:
                    textos.append(r.read().decode("utf-8"))
        finally:
            srv.shutdown()
            srv.server_close()
        for t in textos[1:]:
            chaves = json.dumps(json.loads(t))
            for p in self.PROIBIDOS:
                self.assertNotIn(p, chaves)
        pagina = textos[0]
        for p in ("posicao", "declarad", "p_legivel", "cena_modelo", "estrato"):
            self.assertNotIn(p, pagina)

    def test_arquivos_do_pacote_nao_falam_do_sorteio_nem_do_declarado(self):
        sys.path.insert(0, str(PASTA_APP))
        import preparar

        for nome in preparar.ARQUIVOS_APP:
            texto = (PASTA_APP / nome).read_text(encoding="utf-8")
            for p in ("posicao", "Posicao", "p_legivel", "cena_modelo", "estrato", "peso",
                      "BaseExtracao", "Nota de Leitura", "qualidade@v1"):
                self.assertNotIn(p, texto, "%s menciona %s" % (nome, p))

    def test_manifesto_do_app_so_le_colunas_permitidas(self):
        # Mesmo que um manifesto viesse com colunas extras, o app nao as guarda nem serve.
        with open(self.tmp / "manifesto.csv", "w", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            w.writerow(["arquivo", "conjunto", "ordem", "x0", "y0", "x1", "y1", "posicao_lida", "p_legivel"])
            w.writerow([foto(1), "piloto", 1, 1, 2, 3, 4, LEITURA_B, "0.9"])
        app = carregar_app(self.tmp)
        estado = json.dumps([app.ORDEM, app.CAIXAS, app.CONJUNTO_DE, app.conjuntos_disponiveis()])
        self.assertNotIn(LEITURA_B, estado)
        self.assertNotIn("0.9", estado)


if __name__ == "__main__":
    unittest.main()
