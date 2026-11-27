"""Adaptadores de motor de OCR e localizacao do display (marco M9c).

Todos devolvem `Achado`s (texto, confianca, altura e caixa na imagem de entrada) e a escolha da
leitura e sempre `ocr.escolher_leitura` (4 a 7 digitos, o texto mais alto), a mesma do M9.
O M9 ja tinha Tesseract `eng` e o EasyOCR (`ocr.LeitorEasyOCR`); aqui entram os modelos de
sete segmentos do Tesseract, o `ssocr`, o PP-OCRv4 (RapidOCR, ONNX) e VLMs locais no Ollama.

Motores sem whitelist (PP-OCRv4 e VLM) passam por `mapear_confusoes`: letras que esses
reconhecedores devolvem no lugar de digito de sete segmentos (O->0, l->1, S->5, B->8...).
"""

from __future__ import annotations

import base64
import json
import os
import re
import shlex
import subprocess
import tempfile
import urllib.request
from dataclasses import dataclass

import cv2
import numpy as np

from mlinsp import ocr

Caixa = tuple[int, int, int, int]


@dataclass(slots=True)
class Achado:
    texto: str
    confianca: float
    caixa: Caixa | None = None  # (x0, y0, x1, y1) na imagem de entrada

    @property
    def altura(self) -> float:
        return 0.0 if self.caixa is None else float(self.caixa[3] - self.caixa[1])

    def candidato(self) -> ocr.Candidato:
        return ocr.Candidato(self.texto, self.confianca, self.altura)


def expandir(achados: list[Achado]) -> list[Achado]:
    """Cada texto com espaco entra tambem partido em tokens, com a mesma caixa e confianca:
    '03 506142' (codigo do registro + leitura) tem 8 digitos e seria descartado inteiro."""
    saida = []
    for a in achados:
        saida.append(a)
        tokens = a.texto.split()
        if len(tokens) > 1:
            saida += [Achado(t, a.confianca, a.caixa) for t in tokens]
    return saida


def leitura(achados: list[Achado]) -> str:
    return ocr.escolher_leitura([a.candidato() for a in expandir(achados)])


_CONFUSOES = str.maketrans({"O": "0", "o": "0", "D": "0", "Q": "0", "U": "0",
                            "I": "1", "l": "1", "|": "1", "i": "1", "L": "1",
                            "Z": "2", "z": "2", "S": "5", "s": "5", "G": "6", "b": "6",
                            "T": "7", "B": "8", "g": "9", "q": "9"})


def mapear_confusoes(texto: str) -> str:
    """Troca letras por digito so em token que ja tem digito e nao tem palavra longa.

    'O806142' -> '0806142'; 'kWh' fica como esta (nao tem digito).
    """
    saida = []
    for token in re.split(r"(\s+)", texto):
        if any(ch.isdigit() for ch in token) and not re.search(r"[A-Za-z]{3,}", token):
            token = token.translate(_CONFUSOES)
        saida.append(token)
    return "".join(saida)


def _caixa_de_pontos(pontos) -> Caixa:
    xs = [float(p[0]) for p in pontos]
    ys = [float(p[1]) for p in pontos]
    return (int(min(xs)), int(min(ys)), round(max(xs)), round(max(ys)))


# ---------------------------------------------------------------------------
# Localizacao
# ---------------------------------------------------------------------------

def escolher_caixa(achados: list[Achado], forma: tuple[int, int],
                   proporcao: tuple[float, float] = (1.5, 12.0)) -> Caixa | None:
    """Caixa do display a partir dos textos achados na foto inteira.

    1. a caixa do texto que `escolher_leitura` escolheria (4 a 7 digitos, o mais alto);
    2. senao, a caixa mais alta com largura/altura em `proporcao` (linha de digitos sem
       leitura valida, ex. reconhecida como letras);
    3. senao, None.
    """
    achados = expandir(achados)
    validos = [a for a in achados if a.caixa is not None and
               ocr.MIN_DIGITOS <= len(ocr._digitos_inteiros(a.texto)) <= ocr.MAX_DIGITOS]
    if validos:
        return max(validos, key=lambda a: (a.altura, a.confianca)).caixa
    lo, hi = proporcao
    formas = [a for a in achados if a.caixa is not None and a.altura > 0
              and lo <= (a.caixa[2] - a.caixa[0]) / a.altura <= hi]
    if formas:
        return max(formas, key=lambda a: (a.altura, a.confianca)).caixa
    return None


def caixa_contorno(rgb: np.ndarray, proporcao: tuple[float, float] = (1.8, 7.0),
                   area: tuple[float, float] = (0.004, 0.2)) -> Caixa | None:
    """Heuristica sem OCR: o retangulo de bordas fechadas com proporcao de display, mais
    perto do centro e maior. Bordas de Canny fechadas com um kernel largo juntam os digitos
    numa mancha; a mancha com proporcao de linha de digitos ganha."""
    cinza = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    h, w = cinza.shape
    bordas = cv2.Canny(cv2.GaussianBlur(cinza, (3, 3), 0), 60, 160)
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (max(3, w // 40), max(3, h // 80)))
    fechado = cv2.morphologyEx(bordas, cv2.MORPH_CLOSE, kernel)
    contornos, _ = cv2.findContours(fechado, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    melhor, melhor_score = None, -1.0
    for c in contornos:
        x, y, cw, ch = cv2.boundingRect(c)
        frac = cw * ch / (w * h)
        if ch == 0 or not (proporcao[0] <= cw / ch <= proporcao[1]) or not (area[0] <= frac <= area[1]):
            continue
        preenchimento = cv2.contourArea(c) / (cw * ch)
        dist = np.hypot((x + cw / 2 - w / 2) / w, (y + ch / 2 - h / 2) / h)
        score = frac * (0.5 + preenchimento) * (1.0 - dist)
        if score > melhor_score:
            melhor, melhor_score = (x, y, x + cw, y + ch), score
    return melhor


# ---------------------------------------------------------------------------
# Tesseract
# ---------------------------------------------------------------------------

def tesseract_achados(img: np.ndarray, lang: str = "eng", psm: int = 7, oem: int = 1,
                      tessdata: str | None = None) -> list[Achado]:
    """Palavras e linhas inteiras do Tesseract com whitelist de digitos.

    Alem de cada palavra, cada linha (bloco, paragrafo, linha) entra concatenada: em psm 7/13 o
    Tesseract parte a leitura em dois tokens quando o espaco entre digitos de sete segmentos e
    largo.
    """
    import pytesseract

    config = f"--oem {oem} --psm {psm} -c tessedit_char_whitelist={ocr.WHITELIST}"
    if tessdata:
        config = f"--tessdata-dir {shlex.quote(tessdata)} " + config
    d = pytesseract.image_to_data(img, lang=lang, config=config,
                                  output_type=pytesseract.Output.DICT)
    achados, linhas = [], {}
    for i, texto in enumerate(d["text"]):
        texto = (texto or "").strip()
        conf = float(d["conf"][i])
        if not texto or conf < 0:
            continue
        x, y, w, h = d["left"][i], d["top"][i], d["width"][i], d["height"][i]
        achados.append(Achado(texto, conf / 100.0, (x, y, x + w, y + h)))
        chave = (d["block_num"][i], d["par_num"][i], d["line_num"][i])
        linhas.setdefault(chave, []).append(achados[-1])
    for partes in linhas.values():
        if len(partes) > 1:
            x0 = min(a.caixa[0] for a in partes)
            y0 = min(a.caixa[1] for a in partes)
            x1 = max(a.caixa[2] for a in partes)
            y1 = max(a.caixa[3] for a in partes)
            achados.append(Achado("".join(a.texto for a in partes),
                                  min(a.confianca for a in partes), (x0, y0, x1, y1)))
    return achados


# ---------------------------------------------------------------------------
# ssocr
# ---------------------------------------------------------------------------

def ssocr_achados(img: np.ndarray, opcoes: str = "-d -1 -T") -> list[Achado]:
    """`ssocr <opcoes> arquivo` sobre a imagem ja preparada (texto escuro em fundo claro).
    Saida sem digito ou erro do ssocr -> lista vazia."""
    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as f:
        caminho = f.name
    try:
        cv2.imwrite(caminho, img)
        p = subprocess.run(["ssocr", *shlex.split(opcoes), caminho], capture_output=True,
                           text=True, timeout=20, check=False)
    except subprocess.TimeoutExpired:
        return []
    finally:
        os.unlink(caminho)
    texto = p.stdout.strip().replace("_", "").replace("-", "")
    if p.returncode != 0 or not any(ch.isdigit() for ch in texto):
        return []
    return [Achado(texto, 1.0, (0, 0, img.shape[1], img.shape[0]))]


# ---------------------------------------------------------------------------
# PP-OCRv4 (RapidOCR, ONNX)
# ---------------------------------------------------------------------------

class LeitorRapid:
    """PP-OCRv4 mobile (det + rec) exportado para ONNX pelo RapidOCR, sem classificador de
    angulo. `intra_threads=1` para medir latencia em 1 nucleo."""

    def __init__(self, intra_threads: int = 1):
        from rapidocr_onnxruntime import RapidOCR

        self.engine = RapidOCR(intra_op_num_threads=intra_threads, inter_op_num_threads=1,
                               use_cls=False)

    def achados(self, img: np.ndarray, det: bool = True, pad: bool = False) -> list[Achado]:
        if not det:
            r, _ = self.engine(img, use_det=False, use_cls=False, use_rec=True)
            h, w = img.shape[:2]
            return [Achado(mapear_confusoes(t), float(s), (0, 0, w, h))
                    for t, s in (r or []) if t]
        # O detector do PP-OCRv4 perde texto encostado na borda de um recorte justo: margem
        # replicada de meia altura (as caixas voltam para as coordenadas da entrada).
        m = max(8, img.shape[0] // 2) if pad else 0
        if m:
            img = cv2.copyMakeBorder(img, m, m, m, m, cv2.BORDER_REPLICATE)
        r, _ = self.engine(img, use_det=True, use_cls=False, use_rec=True)
        saida = []
        for pts, t, s in r or []:
            if t:
                x0, y0, x1, y1 = _caixa_de_pontos(pts)
                saida.append(Achado(mapear_confusoes(t), float(s), (x0 - m, y0 - m, x1 - m, y1 - m)))
        return saida


# ---------------------------------------------------------------------------
# EasyOCR (CRAFT + CRNN), com caixa
# ---------------------------------------------------------------------------

class LeitorEasy(ocr.LeitorEasyOCR):
    """O mesmo leitor do M9, devolvendo tambem a caixa (para a localizacao)."""

    def achados(self, img: np.ndarray) -> list[Achado]:
        r = self.reader.readtext(img, allowlist=ocr.WHITELIST, detail=1)
        return [Achado(str(t), float(c), _caixa_de_pontos(pts)) for pts, t, c in r]


# ---------------------------------------------------------------------------
# VLM local (Ollama)
# ---------------------------------------------------------------------------

PROMPT_VLM = (
    "This is a photo of an electricity meter. Read the energy reading shown on its main display "
    "(the large digits of the kWh register; on mechanical meters, the number wheels). "
    "Answer with only the digits exactly as shown, including leading zeros, and nothing else. "
    "If the display cannot be read, answer X."
)


def digitos_da_resposta(texto: str) -> list[str]:
    """Sequencias numericas da resposta do VLM; digitos separados por espaco simples se juntam
    ('8 0 6 1 4 2' -> '806142'). Bloco <think> e descartado."""
    texto = re.sub(r"<think>.*?</think>", " ", texto, flags=re.DOTALL)
    texto = mapear_confusoes(texto)
    texto = re.sub(r"(?<=\d) (?=\d)", "", texto)
    return re.findall(r"\d+(?:[.,]\d+)?", texto)


class LeitorVLM:
    def __init__(self, modelo: str, url: str = "http://localhost:11434", num_predict: int = 24,
                 timeout: float = 600):
        self.modelo, self.url, self.num_predict, self.timeout = modelo, url, num_predict, timeout

    def responder(self, img: np.ndarray) -> str:
        bgr = img if img.ndim == 2 else cv2.cvtColor(img, cv2.COLOR_RGB2BGR)
        ok, buf = cv2.imencode(".png", bgr)
        if not ok:
            raise ValueError("falha ao codificar a imagem")
        corpo = {"model": self.modelo, "stream": False, "think": False,
                 "messages": [{"role": "user", "content": PROMPT_VLM,
                               "images": [base64.b64encode(buf.tobytes()).decode()]}],
                 "options": {"temperature": 0, "seed": 0, "num_predict": self.num_predict}}
        req = urllib.request.Request(f"{self.url}/api/chat", data=json.dumps(corpo).encode(),
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=self.timeout) as r:
            return json.loads(r.read())["message"].get("content", "")

    def achados(self, img: np.ndarray) -> list[Achado]:
        return [Achado(d, 1.0, None) for d in digitos_da_resposta(self.responder(img))]


# ---------------------------------------------------------------------------
# Votacao
# ---------------------------------------------------------------------------

def votar(leituras: list[str]) -> str:
    """Maioria entre as leituras normalizadas nao vazias; empate vai para a que aparece primeiro
    na lista (a ordem e a prioridade: melhor pipeline individual primeiro). Todas vazias -> ''."""
    normas = [ocr.normalizar_leitura(t) for t in leituras]
    validas = [n for n in normas if n]
    if not validas:
        return ""
    contagem = {n: validas.count(n) for n in validas}
    topo = max(contagem.values())
    return next(n for n in normas if n and contagem[n] == topo)
