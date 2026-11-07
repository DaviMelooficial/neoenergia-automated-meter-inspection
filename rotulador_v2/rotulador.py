#!/usr/bin/env python3
# /// script
# requires-python = ">=3.8"
# dependencies = []
# ///
"""Rotulador de fotos de medidor, esquema v2.2 (cena, legivel, leitura, motivo, quadro).

Servidor local, so biblioteca padrao. Uso:

    python3 rotulador.py            # porta 8765 (ou a proxima livre)
    python3 rotulador.py 9000       # outra porta
    python3 rotulador.py --sem-navegador

Escuta apenas em 127.0.0.1. Os rotulos de cada pessoa ficam em
rotulos_v2/<nome>/<conjunto>.csv e sao gravados a cada foto.

Cegueira: o manifesto so tem arquivo, conjunto, ordem e a caixa do detector de display. O app
nunca recebe nem serve leitura declarada, nota de leitura ou previsao de modelo; a caixa e a
unica ajuda visual, e quem rotula julga se ela esta certa.

Esquema v2.1: motivo principal unico (coluna `motivo`) no lugar dos seis `motivo_*` da v2.0, e a
coluna `esquema`. Esquema v2.2 (calibracao do piloto): mesmas colunas da v2.1; "sem display" passa a
ser "nao da para identificar o tipo do medidor" e o motivo ganha `distancia`. Um CSV ja gravado em
outro esquema nunca e reescrito: o app se recusa a continuar nele (ver `conferir_esquema`); o
consolidar.py le os tres esquemas.
"""

import csv
import json
import math
import os
import re
import sys
import threading
import time
import unicodedata
import uuid
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from socketserver import ThreadingMixIn
from urllib.parse import parse_qs, unquote, urlparse

AQUI = os.path.dirname(os.path.abspath(__file__))
PASTA_IMAGENS = os.path.join(AQUI, "imagens")
PASTA_ROTULOS = os.path.join(AQUI, "rotulos_v2")
MANIFESTO = os.path.join(AQUI, "manifesto.csv")
PAGINA = os.path.join(AQUI, "pagina.html")

PORTA_PADRAO = 8765
TENTATIVAS_PORTA = 20
# No Windows o os.replace falha enquanto outro programa (Excel, antivirus, backup) le o CSV:
# algumas tentativas curtas antes de desistir.
TENTATIVAS_GRAVAR = 5
ESPERA_GRAVAR = 0.2
MAX_SEGUNDOS = 86400.0

NOMES_CONJUNTO = {"piloto": "Piloto", "principal": "Principal"}
CENAS = ("digital", "eletromecanico", "sem_display")
# Na ordem das teclas Q W E R T Y (distancia entrou na v2.2 com a ultima tecla, para nao mudar as outras).
MOTIVOS = ("reflexo", "foco", "obstrucao", "display_apagado", "outro", "distancia")
QUADROS = ("certo", "errado", "sem_quadro")
MAX_DIGITOS = 12
# Faixa de digitos significativos (sem zeros a esquerda) da leitura, das 13.669 leituras dos 4 lotes
# do cliente (nenhuma com zero a esquerda). O criterio efetivo e "mais que o maximo observado (6)":
# o limite de cima e o maximo, e o de baixo (1) nunca dispara, porque leitura digitada tem ao menos
# um digito significativo. Acima de 6 a pagina avisa e pede um segundo Enter; nao bloqueia.
# Conferir: preparar.py faixa-digitos (imprime a contagem por tamanho e o maximo).
FAIXA_DIGITOS = (1, 6)
ESQUEMA = "v2.2"
COLUNAS = ["nome_arquivo", "lote", "conjunto", "rotulador", "cena", "legivel", "leitura", "motivo",
           "quadro", "pulada", "segundos_na_foto", "gravado_em", "esquema"]

TRAVA = threading.Lock()


def normalizar_nome(nome):
    """'Joao da Silva' -> 'joao_da_silva' (minusculas, sem acento, so [a-z0-9_])."""
    sem_acento = unicodedata.normalize("NFKD", nome).encode("ascii", "ignore").decode()
    limpo = "".join(c if c.isalnum() else "_" for c in sem_acento.lower().strip())
    while "__" in limpo:
        limpo = limpo.replace("__", "_")
    return limpo.strip("_")[:40]


def lote_do_arquivo(arquivo):
    partes = arquivo.split("_")
    return partes[2] if len(partes) > 3 and partes[0] == "PSP" else ""


def carregar_manifesto(caminho=MANIFESTO):
    """({conjunto: [arquivo na ordem de apresentacao]}, {arquivo: caixa ou None}, {arquivo: conjunto})."""
    ordem, caixas, conjunto_de = {}, {}, {}
    if not os.path.exists(caminho):
        return {}, {}, {}
    with open(caminho, encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            arquivo, conjunto = r.get("arquivo", ""), r.get("conjunto", "")
            if not arquivo or conjunto not in NOMES_CONJUNTO:
                continue
            if arquivo in conjunto_de:
                raise SystemExit("Foto repetida no manifesto: %s" % arquivo)
            conjunto_de[arquivo] = conjunto
            ordem.setdefault(conjunto, []).append((int(r["ordem"]), arquivo))
            valores = [r.get(k, "") for k in ("x0", "y0", "x1", "y1")]
            caixas[arquivo] = [int(v) for v in valores] if all(valores) else None
    return ({c: [a for _, a in sorted(itens)] for c, itens in ordem.items()}, caixas, conjunto_de)


ORDEM, CAIXAS, CONJUNTO_DE = carregar_manifesto()


def conjuntos_disponiveis():
    return [{"id": c, "rotulo": NOMES_CONJUNTO[c], "total": len(ORDEM[c])}
            for c in NOMES_CONJUNTO if c in ORDEM]


def arquivo_csv(nome, conjunto):
    return os.path.join(PASTA_ROTULOS, nome, conjunto + ".csv")


class EsquemaAntigo(Exception):
    """O CSV deste nome e conjunto foi gravado em outro esquema (v2.0 com motivo_*, ou v2.1)."""


def situacao_csv(caminho):
    """(o CSV e do esquema atual?, tem alguma linha?). Esquema atual: cabecalho de COLUNAS e todas as
    linhas com esquema == ESQUEMA. A v2.1 tem o mesmo cabecalho; so a coluna esquema a separa."""
    with open(caminho, encoding="utf-8", newline="") as f:
        leitor = csv.reader(f)
        cabecalho = next(leitor, [])
        linhas = [l for l in leitor if any(c.strip() for c in l)]
    if cabecalho != COLUNAS:
        return False, bool(linhas)
    i = COLUNAS.index("esquema")
    return all(len(l) > i and l[i] == ESQUEMA for l in linhas), bool(linhas)


def conferir_esquema(nome, conjunto):
    """Recusa continuar num CSV gravado em outro esquema (v2.0 ou v2.1).

    Mais seguro que converter ou acrescentar: na v2.0 as linhas tem varios motivos por foto, e a
    regra de cena mudou de novo na v2.2, entao nao ha conversao fiel, misturar regras no mesmo
    arquivo confundiria a concordancia, e reescrever o arquivo poria em risco rotulos ja entregues.
    A unica excecao e um CSV antigo so com o cabecalho (sessao aberta sem nenhuma foto gravada):
    nao ha rotulo a perder, e ele passa a ter o cabecalho novo."""
    caminho = arquivo_csv(nome, conjunto)
    if not os.path.exists(caminho):
        return
    atual, tem_linhas = situacao_csv(caminho)
    if atual:
        return
    if not tem_linhas:
        gravar_rotulos(nome, conjunto, {})
        return
    raise EsquemaAntigo(
        "O arquivo %s foi gravado numa versao anterior do rotulador (outra regra de cena ou outros "
        "campos de motivo). Para nao misturar regras, esta versao nao continua nele e nao mexe nele. "
        "Use outro nome para rotular este conjunto, ou fale com o Davi." % os.path.relpath(caminho, AQUI))


def ler_rotulos(nome, conjunto):
    caminho = arquivo_csv(nome, conjunto)
    if not os.path.exists(caminho):
        return {}
    with open(caminho, encoding="utf-8", newline="") as f:
        return {r["nome_arquivo"]: r for r in csv.DictReader(f)}


def gravar_rotulos(nome, conjunto, rotulos):
    """Regrava o CSV inteiro de forma atomica (arquivo temporario + replace), na ordem do conjunto."""
    pasta = os.path.join(PASTA_ROTULOS, nome)
    os.makedirs(pasta, exist_ok=True)
    caminho = arquivo_csv(nome, conjunto)
    tmp = "%s.%d.%s.tmp" % (caminho, os.getpid(), uuid.uuid4().hex[:8])
    indice = {a: i for i, a in enumerate(ORDEM.get(conjunto, []))}
    try:
        with open(tmp, "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=COLUNAS)
            w.writeheader()
            for arquivo in sorted(rotulos, key=lambda a: indice.get(a, len(indice))):
                w.writerow(rotulos[arquivo])
        for tentativa in range(TENTATIVAS_GRAVAR):
            try:
                os.replace(tmp, caminho)
                return
            except OSError:
                if tentativa == TENTATIVAS_GRAVAR - 1:
                    raise
                time.sleep(ESPERA_GRAVAR)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def estado(nome, conjunto):
    feitos = ler_rotulos(nome, conjunto)
    total = len(ORDEM[conjunto])
    return {"nome": nome, "conjunto": conjunto, "feitas": len(feitos), "total": total,
            "restantes": total - len(feitos), "pasta": os.path.join(PASTA_ROTULOS, nome)}


def estado_inicio(nome, conjunto):
    """Estado da tela inicial, so leitura: diz se o CSV existente e de outro esquema."""
    e = estado(nome, conjunto)
    caminho = arquivo_csv(nome, conjunto)
    antigo = False
    if os.path.exists(caminho):
        atual, tem_linhas = situacao_csv(caminho)
        antigo = not atual and tem_linhas
    e["esquema_antigo"] = antigo
    return e


def proxima(nome, conjunto):
    """Primeira foto do conjunto, na ordem do manifesto (igual para todos), ainda nao gravada."""
    feitos = ler_rotulos(nome, conjunto)
    return next((a for a in ORDEM[conjunto] if a not in feitos), None)


class Conflito(Exception):
    """A foto ja tem rotulo gravado por outra aba ou sessao com o mesmo nome."""


def _segundos(valor):
    """Numero finito entre 0 e MAX_SEGUNDOS; qualquer outra coisa vira 0."""
    try:
        v = float(valor)
    except (TypeError, ValueError):
        return 0.0
    if not math.isfinite(v):
        return 0.0
    return round(min(max(v, 0.0), MAX_SEGUNDOS), 1)


def _pulada(valor):
    if valor is True or (type(valor) is int and valor == 1):
        return True
    if valor in (None, False) or (type(valor) is int and valor == 0):
        return False
    raise ValueError("pulada deve ser true ou 1")


def conferir_versao(existente, dados):
    """Conflito se a foto ja tem rotulo e a pagina nao estava editando exatamente essa versao.

    A pagina manda `versao` = gravado_em do rotulo que ela carregou (null para foto nova). Duas
    abas com o mesmo nome e conjunto receberiam a mesma foto nova; a segunda a salvar seria
    sobrescrita em silencio sem esta conferencia."""
    if existente is not None and dados.get("versao") != existente["gravado_em"]:
        raise Conflito("A foto %s ja foi rotulada em outra aba ou janela com o mesmo nome. Use uma "
                       "aba so; o rotulo gravado foi mantido." % existente["nome_arquivo"])


def _binario(valor, campo):
    if type(valor) is not int or valor not in (0, 1):
        raise ValueError("%s deve ser 0 ou 1" % campo)
    return valor


def montar_linha(nome, conjunto, dados):
    """Valida o rotulo vindo da pagina e devolve a linha do CSV.

    Regras: cena obrigatoria. Sem display: legivel 0, sem leitura, sem motivo, sem quadro.
    Com display: quadro certo/errado se o detector achou caixa, senao sem_quadro; legivel S/N;
    legivel 1 exige a leitura (so digitos) e nao aceita motivo; legivel 0 exige o motivo principal
    (um so) e nao aceita leitura. Leitura fora de FAIXA_DIGITOS e aceita (a pagina ja avisou).
    """
    arquivo = str(dados.get("arquivo", ""))
    if CONJUNTO_DE.get(arquivo) != conjunto:
        raise ValueError("foto desconhecida neste conjunto")
    segundos = _segundos(dados.get("segundos", 0))
    linha = {"nome_arquivo": arquivo, "lote": lote_do_arquivo(arquivo), "conjunto": conjunto,
             "rotulador": nome, "segundos_na_foto": segundos,
             "gravado_em": datetime.now().isoformat(timespec="milliseconds"),
             "cena": "", "legivel": "", "leitura": "", "motivo": "", "quadro": "", "pulada": 0,
             "esquema": ESQUEMA}
    if _pulada(dados.get("pulada")):
        linha["pulada"] = 1
        return linha

    cena = dados.get("cena")
    if cena not in CENAS:
        raise ValueError("cena obrigatoria")
    leitura = dados.get("leitura") or ""
    if not isinstance(leitura, str):
        raise ValueError("leitura invalida")
    if "motivos" in dados:
        raise ValueError("esquema antigo: o motivo agora e um so (campo motivo)")
    motivo = dados.get("motivo") or ""
    if motivo and motivo not in MOTIVOS:
        raise ValueError("motivo invalido")
    linha["cena"] = cena

    if cena == "sem_display":
        if dados.get("legivel") == 1 or leitura or motivo:
            raise ValueError("sem display: legivel e Nao, sem leitura e sem motivo")
        linha["legivel"] = 0
        return linha

    quadro = dados.get("quadro")
    esperado = ("certo", "errado") if CAIXAS.get(arquivo) else ("sem_quadro",)
    if quadro not in esperado:
        raise ValueError("quadro deve ser " + " ou ".join(esperado))
    linha["quadro"] = quadro
    legivel = _binario(dados.get("legivel"), "legivel")
    linha["legivel"] = legivel
    if legivel == 1:
        if not re.fullmatch(r"[0-9]{1,%d}" % MAX_DIGITOS, leitura):
            raise ValueError("leitura obrigatoria quando legivel: so digitos, 1 a %d" % MAX_DIGITOS)
        if motivo:
            raise ValueError("motivo so quando a leitura nao e legivel")
        linha["leitura"] = leitura
    else:
        if leitura:
            raise ValueError("leitura so quando legivel")
        if not motivo:
            raise ValueError("escolha o motivo principal")
        linha["motivo"] = motivo
    return linha


def rotulo_para_pagina(linha):
    """Converte a linha do CSV no formato que a pagina usa para preencher o formulario."""
    if linha is None:
        return None
    return {"cena": linha["cena"] or None,
            "legivel": int(linha["legivel"]) if linha["legivel"] in ("0", "1") else None,
            "leitura": linha["leitura"],
            "motivo": linha["motivo"] or None,
            "quadro": linha["quadro"] or None,
            "pulada": linha["pulada"] == "1",
            "segundos": float(linha["segundos_na_foto"] or 0),
            "versao": linha["gravado_em"]}


class Servidor(ThreadingMixIn, HTTPServer):
    daemon_threads = True


class Handler(BaseHTTPRequestHandler):
    server_version = "Rotulador/2.2"

    def log_message(self, *args):
        pass  # sem log por requisicao; o terminal fica limpo para quem nao e tecnico

    # -- respostas ---------------------------------------------------------
    def responder(self, status, corpo, tipo):
        self.send_response(status)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(corpo)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(corpo)

    def json(self, obj, status=200):
        self.responder(status, json.dumps(obj, ensure_ascii=False).encode("utf-8"),
                       "application/json; charset=utf-8")

    def erro(self, status, msg):
        self.json({"erro": msg}, status)

    @staticmethod
    def nome_e_conjunto(fonte):
        nome = normalizar_nome(str(fonte("nome")))
        if not nome:
            raise ValueError("nome obrigatorio")
        conjunto = str(fonte("conjunto"))
        if conjunto not in ORDEM:
            raise ValueError("conjunto desconhecido")
        return nome, conjunto

    def host_permitido(self):
        """So o proprio endereco local: outro dominio apontado para 127.0.0.1 (DNS rebinding)
        chega com outro Host e nao le fotos nem rotulos."""
        porta = self.server.server_address[1]
        return self.headers.get("Host") in ("127.0.0.1:%d" % porta, "localhost:%d" % porta)

    # -- rotas -------------------------------------------------------------
    def do_GET(self):
        if not self.host_permitido():
            return self.erro(403, "host nao permitido")
        url = urlparse(self.path)
        query = parse_qs(url.query)

        def q(chave):
            return query.get(chave, [""])[0]

        try:
            if url.path in ("/", "/index.html"):
                with open(PAGINA, "rb") as f:
                    return self.responder(200, f.read(), "text/html; charset=utf-8")
            if url.path.startswith("/img/"):
                return self.servir_imagem(unquote(url.path[len("/img/"):]))
            if url.path == "/api/config":
                return self.json({"conjuntos": conjuntos_disponiveis(), "pronto": bool(ORDEM),
                                  "faixa_digitos": list(FAIXA_DIGITOS)})
            if url.path == "/api/estado":
                return self.json(estado_inicio(*self.nome_e_conjunto(q)))
            if url.path == "/api/proxima":
                nome, conjunto = self.nome_e_conjunto(q)
                arquivo = proxima(nome, conjunto)
                return self.json({"arquivo": arquivo, "caixa": CAIXAS.get(arquivo),
                                  **estado(nome, conjunto)})
            if url.path == "/api/rotulo":
                nome, conjunto = self.nome_e_conjunto(q)
                arquivo = q("arquivo")
                return self.json({"rotulo": rotulo_para_pagina(ler_rotulos(nome, conjunto).get(arquivo)),
                                  "caixa": CAIXAS.get(arquivo)})
        except ValueError as e:
            return self.erro(400, str(e))
        self.erro(404, "nao encontrado")

    def do_POST(self):
        if not self.host_permitido():
            return self.erro(403, "host nao permitido")
        url = urlparse(self.path)
        try:
            try:
                tamanho = int(self.headers.get("Content-Length"))
            except (TypeError, ValueError):
                return self.erro(411, "Content-Length obrigatorio")
            if tamanho < 0:
                return self.erro(400, "Content-Length invalido")
            if tamanho > 100000:
                return self.erro(413, "corpo grande demais")
            # Outro site aberto no navegador nao pode gravar aqui (so a propria pagina).
            origem = self.headers.get("Origin")
            porta = self.server.server_address[1]
            if origem and origem not in ("http://127.0.0.1:%d" % porta, "http://localhost:%d" % porta):
                return self.erro(403, "origem nao permitida")
            dados = json.loads(self.rfile.read(tamanho) or b"{}")
            if not isinstance(dados, dict):
                raise ValueError("corpo deve ser um objeto JSON")
            nome, conjunto = self.nome_e_conjunto(lambda k: dados.get(k, ""))
            if url.path == "/api/sessao":
                with TRAVA:
                    conferir_esquema(nome, conjunto)
                    if not os.path.exists(arquivo_csv(nome, conjunto)):
                        gravar_rotulos(nome, conjunto, {})
                return self.json(estado(nome, conjunto))
            if url.path == "/api/rotulo":
                linha = montar_linha(nome, conjunto, dados)
                with TRAVA:
                    conferir_esquema(nome, conjunto)
                    rotulos = ler_rotulos(nome, conjunto)
                    conferir_versao(rotulos.get(linha["nome_arquivo"]), dados)
                    rotulos[linha["nome_arquivo"]] = linha
                    gravar_rotulos(nome, conjunto, rotulos)
                return self.json({"ok": True, "versao": linha["gravado_em"], **estado(nome, conjunto)})
        except Conflito as e:
            return self.json({"erro": str(e), "conflito": True}, 409)
        except EsquemaAntigo as e:
            return self.json({"erro": str(e), "esquema_antigo": True}, 409)
        except ValueError as e:
            return self.erro(400, str(e))
        except OSError:
            # No Windows o os.replace falha enquanto outro programa le o CSV.
            return self.erro(409, "Nao consegui gravar o CSV de rotulos: outro programa esta com ele "
                                  "aberto (Excel, editor, antivirus, backup ou sincronizacao de nuvem). "
                                  "Feche-o ou espere alguns segundos e tente de novo.")
        self.erro(404, "nao encontrado")

    def servir_imagem(self, nome_arquivo):
        # So nomes do manifesto: nada de "../" nem caminhos arbitrarios.
        if nome_arquivo not in CONJUNTO_DE:
            return self.erro(404, "imagem nao encontrada")
        caminho = os.path.join(PASTA_IMAGENS, nome_arquivo)
        if os.path.dirname(os.path.realpath(caminho)) != os.path.realpath(PASTA_IMAGENS):
            return self.erro(404, "imagem nao encontrada")
        try:
            with open(caminho, "rb") as f:
                corpo = f.read()
        except OSError:
            return self.erro(404, "imagem nao encontrada")
        self.responder(200, corpo, "image/jpeg")


def subir(porta_inicial):
    for porta in range(porta_inicial, porta_inicial + TENTATIVAS_PORTA):
        try:
            return Servidor(("127.0.0.1", porta), Handler), porta
        except OSError:
            continue
    sys.exit("Nenhuma porta livre entre %d e %d." % (porta_inicial, porta_inicial + TENTATIVAS_PORTA - 1))


def main():
    try:
        sys.stdout.reconfigure(errors="replace")
    except AttributeError:
        pass
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    abrir = "--sem-navegador" not in sys.argv
    porta_inicial = int(args[0]) if args else PORTA_PADRAO

    if not ORDEM:
        print("ATENCAO: nao achei o manifesto.csv com as fotos. Peca a pasta completa ao Davi.")
    servidor, porta = subir(porta_inicial)
    endereco = "http://localhost:%d" % porta
    print("Rotulador rodando em %s" % endereco)
    print("Deixe esta janela aberta enquanto rotula. Para sair: feche a janela ou Ctrl+C.")
    if abrir:
        threading.Timer(0.8, webbrowser.open, args=(endereco,)).start()
    try:
        servidor.serve_forever()
    except KeyboardInterrupt:
        print("\nEncerrado. Seus rotulos ja estao salvos.")


if __name__ == "__main__":
    main()
