"""Pre-processamentos do recorte do display para OCR (marco M9c).

Funcoes puras sobre numpy (uint8), sem motor de OCR. `aplicar(rgb, Config)` encadeia:

    canal -> escala -> CLAHE -> denoise -> unsharp -> deskew -> cisalhamento
          -> inversao automatica -> binarizacao -> inversao automatica -> morfologia

A saida e sempre um uint8 de um canal com texto escuro em fundo claro (o que Tesseract e ssocr
esperam). Sem binarizacao, a inversao usa a mediana do recorte: digito claro do ciclometro em
fundo escuro vira digito escuro em fundo claro, como o LCD.

O `ocr.preparar_tesseract` do M9 e a receita (cinza, ampliar, CLAHE 2, blur 3x3, Otsu) que aqui
corresponde a `Config(clahe=2.0, denoise="gauss", binarizacao="otsu")` com a escala do M9.
"""

from __future__ import annotations

import random
from dataclasses import asdict, dataclass, fields, replace

import cv2
import numpy as np

CANAIS = ("cinza", "contraste")
INTERPOLACOES = {"area": cv2.INTER_AREA, "cubic": cv2.INTER_CUBIC, "lanczos": cv2.INTER_LANCZOS4}
DENOISES = ("nenhum", "gauss", "bilateral", "nlmeans")
BINARIZACOES = ("nenhuma", "otsu", "adapt_gauss", "adapt_media", "sauvola", "niblack")
MORFOLOGIAS = ("nenhuma", "fecha_v", "fecha_h", "fecha_vh", "dilata")


@dataclass(frozen=True, slots=True)
class Config:
    canal: str = "cinza"
    fator: float = 1.0          # escala do recorte (0,5 a 4)
    interp: str = "cubic"       # INTER_AREA vale sempre que fator < 1
    clahe: float = 0.0          # clipLimit; 0 desliga
    denoise: str = "nenhum"
    nitidez: float = 0.0        # peso do unsharp mask; 0 desliga
    deskew: bool = False
    cisalhamento: float = 0.0   # correcao do italico do sete segmentos (dx/dy)
    binarizacao: str = "nenhuma"
    janela: float = 0.5         # janela da binarizacao local, fracao da altura do recorte
    k: float = 0.2              # parametro do Sauvola/Niblack
    morfologia: str = "nenhuma"
    kernel: float = 0.04        # tamanho do elemento estruturante, fracao da altura

    def __post_init__(self):
        for nome, valor, validos in (("canal", self.canal, CANAIS),
                                     ("interp", self.interp, tuple(INTERPOLACOES)),
                                     ("denoise", self.denoise, DENOISES),
                                     ("binarizacao", self.binarizacao, BINARIZACOES),
                                     ("morfologia", self.morfologia, MORFOLOGIAS)):
            if valor not in validos:
                raise ValueError(f"{nome} deve ser um de {validos}: {valor!r}")
        if not 0.1 <= self.fator <= 8:
            raise ValueError(f"fator fora de [0.1, 8]: {self.fator}")

    def chave(self) -> str:
        """Identificador estavel e legivel (vai para cache e CSV)."""
        return "|".join(f"{k}={v}" for k, v in asdict(self).items())

    @classmethod
    def da_chave(cls, chave: str) -> Config:
        tipos = {f.name: f.type for f in fields(cls)}
        valores = {}
        for par in chave.split("|"):
            k, v = par.split("=", 1)
            t = tipos[k]
            valores[k] = (v == "True") if t in ("bool", bool) else (
                float(v) if t in ("float", float) else v)
        return cls(**valores)


# ---------------------------------------------------------------------------
# Passos
# ---------------------------------------------------------------------------

def canal(rgb: np.ndarray, modo: str = "cinza") -> np.ndarray:
    """Cinza, ou o canal (R, G, B ou cinza) de maior contraste (diferenca entre os percentis
    95 e 5). Imagem ja em um canal passa direto."""
    if rgb.ndim == 2:
        return rgb
    cinza = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    if modo == "cinza":
        return cinza
    opcoes = [cinza] + [rgb[:, :, i] for i in range(3)]
    amplitude = [float(np.percentile(c, 95) - np.percentile(c, 5)) for c in opcoes]
    return np.ascontiguousarray(opcoes[int(np.argmax(amplitude))])


def escalar(img: np.ndarray, fator: float, interp: str = "cubic") -> np.ndarray:
    if fator == 1.0:
        return img
    modo = cv2.INTER_AREA if fator < 1.0 else INTERPOLACOES[interp]
    h, w = img.shape[:2]
    novo = (max(1, round(w * fator)), max(1, round(h * fator)))
    return cv2.resize(img, novo, interpolation=modo)


def _impar(n: float, minimo: int = 3) -> int:
    n = max(minimo, round(n))
    return n if n % 2 else n + 1


def denoise(cinza: np.ndarray, modo: str) -> np.ndarray:
    if modo == "nenhum":
        return cinza
    if modo == "gauss":
        return cv2.GaussianBlur(cinza, (3, 3), 0)
    if modo == "bilateral":
        return cv2.bilateralFilter(cinza, 5, 40, 5)
    return cv2.fastNlMeansDenoising(cinza, None, h=10, templateWindowSize=7, searchWindowSize=21)


def unsharp(cinza: np.ndarray, peso: float, sigma: float = 2.0) -> np.ndarray:
    if peso <= 0:
        return cinza
    borrado = cv2.GaussianBlur(cinza, (0, 0), sigma)
    return cv2.addWeighted(cinza, 1 + peso, borrado, -peso, 0)


def angulo_deskew(cinza: np.ndarray, limite: float = 15.0, passo: float = 1.0) -> float:
    """Angulo (graus) que maximiza a variancia do perfil horizontal da imagem binarizada:
    linhas de texto alinhadas concentram a tinta em poucas linhas da imagem."""
    _, b = cv2.threshold(cinza, 0, 1, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    if b.mean() > 0.5:
        b = 1 - b
    h, w = b.shape
    centro = (w / 2, h / 2)
    melhor, melhor_var = 0.0, -1.0
    for ang in np.arange(-limite, limite + 1e-9, passo):
        m = cv2.getRotationMatrix2D(centro, float(ang), 1.0)
        rot = cv2.warpAffine(b, m, (w, h), flags=cv2.INTER_NEAREST, borderValue=0)
        v = float(rot.sum(axis=1).var())
        if v > melhor_var + 1e-9:
            melhor, melhor_var = float(ang), v
    return melhor


def rotacionar(cinza: np.ndarray, angulo: float) -> np.ndarray:
    if angulo == 0:
        return cinza
    h, w = cinza.shape
    m = cv2.getRotationMatrix2D((w / 2, h / 2), angulo, 1.0)
    return cv2.warpAffine(cinza, m, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)


def cisalhar(cinza: np.ndarray, s: float) -> np.ndarray:
    """x' = x + s * (y - h/2). s > 0 endireita digito inclinado para a direita."""
    if s == 0:
        return cinza
    h, w = cinza.shape
    m = np.float32([[1, s, -s * h / 2], [0, 1, 0]])
    return cv2.warpAffine(cinza, m, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)


def binarizar_local(cinza: np.ndarray, metodo: str, janela: int, k: float) -> np.ndarray:
    """Sauvola (T = m * (1 + k * (s / 128 - 1))) ou Niblack (T = m - k * s), com media e
    desvio na janela por filtro de caixa. Saida 0/255 (255 = acima do limiar)."""
    f = cinza.astype(np.float64)
    m = cv2.boxFilter(f, -1, (janela, janela), borderType=cv2.BORDER_REPLICATE)
    m2 = cv2.boxFilter(f * f, -1, (janela, janela), borderType=cv2.BORDER_REPLICATE)
    s = np.sqrt(np.maximum(m2 - m * m, 0))
    t = m * (1 + k * (s / 128.0 - 1)) if metodo == "sauvola" else m - k * s
    return np.where(f > t, 255, 0).astype(np.uint8)


def binarizar(cinza: np.ndarray, metodo: str, janela_frac: float = 0.5, k: float = 0.2) -> np.ndarray:
    if metodo == "nenhuma":
        return cinza
    if metodo == "otsu":
        _, b = cv2.threshold(cinza, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        return b
    janela = _impar(cinza.shape[0] * janela_frac)
    if metodo in ("adapt_gauss", "adapt_media"):
        tipo = (cv2.ADAPTIVE_THRESH_GAUSSIAN_C if metodo == "adapt_gauss"
                else cv2.ADAPTIVE_THRESH_MEAN_C)
        return cv2.adaptiveThreshold(cinza, 255, tipo, cv2.THRESH_BINARY, janela, 5)
    return binarizar_local(cinza, metodo, janela, k)


def texto_escuro(img: np.ndarray) -> np.ndarray:
    """Garante fundo claro: se a maior parte (binaria) ou a mediana (cinza) e escura, inverte."""
    if set(np.unique(img)) <= {0, 255}:
        escuro = (img == 0).mean() > 0.5
    else:
        escuro = float(np.median(img)) < 128
    return 255 - img if escuro else img


def morfologia(bin_escuro: np.ndarray, modo: str, kernel_frac: float) -> np.ndarray:
    """Une os segmentos do digito (texto escuro): opera sobre a tinta, nao sobre o fundo."""
    if modo == "nenhuma":
        return bin_escuro
    n = max(2, round(bin_escuro.shape[0] * kernel_frac))
    tinta = 255 - bin_escuro
    if modo == "fecha_v":
        tinta = cv2.morphologyEx(tinta, cv2.MORPH_CLOSE, np.ones((n, 1), np.uint8))
    elif modo == "fecha_h":
        tinta = cv2.morphologyEx(tinta, cv2.MORPH_CLOSE, np.ones((1, n), np.uint8))
    elif modo == "fecha_vh":
        tinta = cv2.morphologyEx(tinta, cv2.MORPH_CLOSE, np.ones((n, 1), np.uint8))
        tinta = cv2.morphologyEx(tinta, cv2.MORPH_CLOSE, np.ones((1, n), np.uint8))
    else:
        tinta = cv2.dilate(tinta, np.ones((n, n), np.uint8))
    return 255 - tinta


def aplicar(img: np.ndarray, cfg: Config) -> np.ndarray:
    """Encadeia os passos de `cfg`. Entrada RGB ou cinza uint8; saida cinza uint8."""
    x = canal(img, cfg.canal)
    x = escalar(x, cfg.fator, cfg.interp)
    if cfg.clahe > 0:
        x = cv2.createCLAHE(clipLimit=cfg.clahe, tileGridSize=(8, 8)).apply(x)
    x = denoise(x, cfg.denoise)
    x = unsharp(x, cfg.nitidez)
    if cfg.deskew:
        x = rotacionar(x, angulo_deskew(x))
    x = cisalhar(x, cfg.cisalhamento)
    # Polaridade antes de binarizar: o limiar local poe regiao uniforme do lado claro, entao
    # digito claro em fundo escuro (ciclometro) sumiria junto com o fundo.
    x = texto_escuro(x)
    x = binarizar(x, cfg.binarizacao, cfg.janela, cfg.k)
    x = texto_escuro(x)
    if cfg.binarizacao != "nenhuma":
        x = morfologia(x, cfg.morfologia, cfg.kernel)
    return x


# ---------------------------------------------------------------------------
# Espaco de busca
# ---------------------------------------------------------------------------

ESPACO = {
    "canal": list(CANAIS),
    "fator": [0.5, 0.75, 1.0, 1.5, 2.0, 3.0, 4.0],
    "interp": ["cubic", "lanczos"],
    "clahe": [0.0, 2.0, 4.0],
    "denoise": list(DENOISES),
    "nitidez": [0.0, 0.5, 1.0],
    "deskew": [False, True],
    "cisalhamento": [0.0, 0.1, 0.2],
    "binarizacao": list(BINARIZACOES),
    "janela": [0.3, 0.6, 1.0],
    "k": [0.1, 0.2, 0.4],
    "morfologia": list(MORFOLOGIAS),
    "kernel": [0.03, 0.06],
}


def sortear(n: int, semente: int, espaco: dict | None = None,
            fixos: dict | None = None) -> list[Config]:
    """`n` configuracoes distintas sorteadas uniformemente em cada eixo do `espaco`.

    `fixos` prende eixos (ex.: binarizacao='otsu' para o ssocr). Parametros que nao fazem efeito
    (janela/k sem binarizacao local, morfologia sem binarizacao) sao normalizados para o padrao,
    entao duas configuracoes equivalentes nao contam duas vezes.
    """
    espaco = {**(espaco or ESPACO), **{k: [v] for k, v in (fixos or {}).items()}}
    rng = random.Random(semente)
    vistas: dict[str, Config] = {}
    tentativas = 0
    while len(vistas) < n and tentativas < 50 * n:
        tentativas += 1
        c = canonica(Config(**{k: rng.choice(v) for k, v in espaco.items()}))
        vistas.setdefault(c.chave(), c)
    return list(vistas.values())


def canonica(c: Config) -> Config:
    padrao = Config()
    if c.binarizacao not in ("adapt_gauss", "adapt_media", "sauvola", "niblack"):
        c = replace(c, janela=padrao.janela)
    if c.binarizacao not in ("sauvola", "niblack"):
        c = replace(c, k=padrao.k)
    if c.binarizacao == "nenhuma":
        c = replace(c, morfologia=padrao.morfologia)
    if c.morfologia == "nenhuma":
        c = replace(c, kernel=padrao.kernel)
    if c.fator < 1.0:
        c = replace(c, interp=padrao.interp)
    return c


def vizinhas(c: Config, espaco: dict | None = None) -> list[Config]:
    """Passo guloso: todas as configuracoes que mudam um unico eixo de `c` (canonicas, sem
    repetir `c`)."""
    espaco = espaco or ESPACO
    saida: dict[str, Config] = {}
    for eixo, valores in espaco.items():
        for v in valores:
            if getattr(c, eixo) == v:
                continue
            n = canonica(replace(c, **{eixo: v}))
            if n.chave() != canonica(c).chave():
                saida.setdefault(n.chave(), n)
    return list(saida.values())
