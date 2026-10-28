"""Verificacao da leitura declarada contra o display (marco M9b).

O M9 perguntou "qual e a leitura?" (leitura cega) e deu 12% de acerto. Aqui a pergunta e
"o display confirma a leitura declarada pelo leiturista (`posicao_lida`)?". A saida e
`confirma`, `contradiz` ou `inconclusivo`, mais um score.

O score usa as probabilidades por quadro do reconhecedor CTC do EasyOCR (a mesma rede do M9)
em cada linha de texto achada na imagem:

    s_linha = (log P(melhor forma do declarado) - log P(leitura gulosa)) / n_caracteres

`log P(texto)` e a verossimilhanca CTC, somada sobre os alinhamentos (decodificacao restrita ao
declarado). As "formas" do declarado sao as que o display pode mostrar: zeros a esquerda ate 6
posicoes e o codigo de registro `03` colado na frente (LCD). Se o reconhecedor hesita entre 1 e
7 no digito certo, o declarado fica quase tao provavel quanto a leitura gulosa e s fica perto de
0; se o display mostra outro numero, s cai. O score da imagem e o maior s entre as linhas (o
display de duas linhas da Elster tem a leitura na de cima, e o resto da foto tem serie, tensao).

A regra discreta de sete segmentos (`compativel`) entra no `contradiz`: so se contradiz quando
nenhuma linha lida e compativel com o declarado, digito a digito, trocando apenas digitos que o
display confunde (1/7, 0/8, ...). Sem treino de modelo.
"""

from __future__ import annotations

import math
import random
import re
import sys
from dataclasses import dataclass, field

import numpy as np

# ---------------------------------------------------------------------------
# Sete segmentos e formato do display
# ---------------------------------------------------------------------------

#   aaa
#  f   b
#   ggg
#  e   c
#   ddd
SEGMENTOS = {
    "0": "abcdef", "1": "bc", "2": "abdeg", "3": "abcdg", "4": "bcfg",
    "5": "acdfg", "6": "acdefg", "7": "abc", "8": "abcdefg", "9": "abcdfg",
}
# Pares que diferem em 1 segmento (0/8, 1/7, 3/9, 5/6, 5/9, 6/8, 8/9) mais os dois que a
# conferencia do M9 viu confundidos na foto mesmo diferindo em 2 ou 3 segmentos (3/8, 0/3).
PARES_OBSERVADOS_M9 = {frozenset("38"), frozenset("03")}


def _distancia_segmentos(a: str, b: str) -> int:
    return len(set(SEGMENTOS[a]) ^ set(SEGMENTOS[b]))


COMPATIVEIS: frozenset[frozenset[str]] = frozenset(
    {frozenset((a, b)) for a in SEGMENTOS for b in SEGMENTOS
     if a < b and _distancia_segmentos(a, b) == 1} | PARES_OBSERVADOS_M9
)

CODIGO_REGISTRO = "03"  # codigo do registro de kWh no LCD, a esquerda da leitura
LARGURA_DISPLAY = 6     # posicoes da leitura no display (zeros a esquerda ate aqui)


def digito_compativel(a: str, b: str) -> bool:
    """Mesmo digito ou par que o display de sete segmentos confunde."""
    return a == b or frozenset((a, b)) in COMPATIVEIS


def normalizar(declarado: str | None) -> str:
    """Parte inteira so com digitos e sem zeros a esquerda ('' se nao houver digito)."""
    if declarado is None:
        return ""
    inteiro = re.split(r"[.,]", str(declarado).strip(), maxsplit=1)[0]
    digitos = re.sub(r"\D", "", inteiro)
    return (digitos.lstrip("0") or "0") if digitos else ""


def formas_display(declarado: str, min_posicoes: int = 1) -> list[str]:
    """Strings que o display pode mostrar para a leitura declarada (ja normalizada).

    Zeros a esquerda ate LARGURA_DISPLAY posicoes (o leiturista registra '1162' para '01162')
    e o codigo de registro '03' colado na frente (o OCR nao separa '03' de '001162').

    `min_posicoes`: a leitura no display ocupa pelo menos essas posicoes (com os zeros a
    esquerda). Com 1 (regra declarada antes da medida), o declarado '6' casa com uma linha '6'
    solta na foto; com 4 (variante a posteriori, ver o relatorio), so com '0006' ou mais longo.
    """
    d = normalizar(declarado)
    if not d:
        return []
    base = ["0" * k + d for k in range(max(0, LARGURA_DISPLAY - len(d)) + 1)
            if k + len(d) >= min_posicoes]
    return base + [CODIGO_REGISTRO + b for b in base]


def compativel(lido: str, declarado: str, min_posicoes: int = 1) -> bool:
    """O texto lido numa linha e compativel com o declarado, digito a digito?

    Compara so os digitos do lido (o '.' sai) com cada forma do display de mesmo comprimento;
    toda diferenca precisa ser um par de sete segmentos. Lido sem digito nunca e compativel.
    """
    digitos = re.sub(r"\D", "", lido or "")
    if not digitos:
        return False
    return any(len(f) == len(digitos) and all(map(digito_compativel, f, digitos))
               for f in formas_display(declarado, min_posicoes))


def formato_decimal_colado(lido: str, declarado: str, min_posicoes: int = 1) -> bool:
    """O declarado e o display com a casa decimal colada no fim ('23046' -> '230462')?"""
    d = normalizar(declarado)
    return (len(d) >= 2 and not compativel(lido, d, min_posicoes)
            and compativel(lido, d[:-1], min_posicoes))


# ---------------------------------------------------------------------------
# Divergencias sinteticas
# ---------------------------------------------------------------------------

TIPOS_PERTURBACAO = ("troca_incompativel", "troca_compativel", "digito_a_mais",
                     "digito_a_menos", "transposicao")
# Tipos que o verificador nunca deveria confirmar: a regra do limiar e zero "confirma" neles.
# O tipo sozinho nao basta: transpor '17' para '71' ou inserir um 8 antes de um zero a esquerda
# do display da um numero compativel por sete segmentos. Use `nao_compativel` por caso.
NAO_COMPATIVEIS = ("troca_incompativel", "digito_a_mais", "digito_a_menos", "transposicao")


def nao_compativel(tipo: str, perturbado: str, display: str) -> bool:
    """A divergencia sintetica e nao-compativel: tipo nao-compativel e o numero perturbado nao
    e compativel, por sete segmentos, com o que o display realmente mostra."""
    return tipo in NAO_COMPATIVEIS and not compativel(display, perturbado)


def perturbar(declarado: str, tipo: str, rng: random.Random) -> str | None:
    """Leitura declarada com um erro do `tipo`, normalizada. None se o tipo nao se aplica.

    troca_incompativel  um digito trocado por outro que nao e par de sete segmentos
    troca_compativel    um digito trocado por um par de sete segmentos (1->7, 0->8, ...)
    digito_a_mais       um digito inserido
    digito_a_menos      um digito removido (precisa de 2 ou mais)
    transposicao        dois digitos vizinhos diferentes trocados de lugar

    O primeiro digito nunca vira 0 (sumiria na normalizacao). O resultado sempre difere do
    declarado depois de normalizado.
    """
    d = normalizar(declarado)
    if not d:
        return None
    if tipo in ("troca_incompativel", "troca_compativel"):
        opcoes = []
        for i, c in enumerate(d):
            for n in "0123456789":
                if n == c or (i == 0 and n == "0"):
                    continue
                if digito_compativel(c, n) == (tipo == "troca_compativel"):
                    opcoes.append((i, n))
        if not opcoes:
            return None
        i, n = rng.choice(opcoes)
        novo = d[:i] + n + d[i + 1:]
    elif tipo == "digito_a_mais":
        i = rng.randrange(len(d) + 1)
        n = rng.choice("123456789" if i == 0 else "0123456789")
        novo = d[:i] + n + d[i:]
    elif tipo == "digito_a_menos":
        if len(d) < 2:
            return None
        i = rng.randrange(len(d))
        novo = d[:i] + d[i + 1:]
    elif tipo == "transposicao":
        opcoes = [i for i in range(len(d) - 1)
                  if d[i] != d[i + 1] and not (i == 0 and d[1] == "0")]
        if not opcoes:
            return None
        i = rng.choice(opcoes)
        novo = d[:i] + d[i + 1] + d[i] + d[i + 2:]
    else:
        raise ValueError(f"tipo deve ser um de {TIPOS_PERTURBACAO}: {tipo!r}")
    novo = normalizar(novo)
    return novo if novo and novo != d else None


# ---------------------------------------------------------------------------
# CTC: verossimilhanca de um texto dado o reconhecedor
# ---------------------------------------------------------------------------

ALFABETO = "0123456789."  # classe 0 e o branco do CTC; ALFABETO[i] e a classe i + 1


@dataclass(slots=True)
class Linha:
    """Uma linha de texto da imagem: log-probabilidades por quadro (T x 12) e a leitura gulosa."""
    logp: np.ndarray       # (T, 1 + len(ALFABETO)), log-probabilidades normalizadas
    texto: str = ""        # decodificacao gulosa (igual a do EasyOCR com allowlist)
    confianca: float = 0.0
    altura: float = 0.0
    caixa: list = field(default_factory=list)


def decodificar_guloso(logp: np.ndarray) -> str:
    """Melhor classe por quadro, colapsa repeticoes e tira o branco."""
    idx = logp.argmax(axis=1)
    saida, anterior = [], -1
    for k in idx:
        if k != anterior and k != 0:
            saida.append(ALFABETO[k - 1])
        anterior = k
    return "".join(saida)


def log_prob_ctc(logp: np.ndarray, textos: list[str]) -> np.ndarray:
    """log P(texto | quadros) pelo CTC (soma sobre alinhamentos). -inf se nao cabe nos quadros."""
    import torch
    import torch.nn.functional as F

    if not textos:
        return np.array([])
    t = logp.shape[0]
    lp = torch.from_numpy(np.ascontiguousarray(logp, dtype=np.float32))
    lp = lp.unsqueeze(1).expand(t, len(textos), lp.shape[1])
    alvos = [[ALFABETO.index(c) + 1 for c in s] for s in textos]
    comprimentos = torch.tensor([len(a) for a in alvos], dtype=torch.long)
    planos = torch.tensor([c for a in alvos for c in a], dtype=torch.long)
    perda = F.ctc_loss(lp, planos, torch.full((len(textos),), t, dtype=torch.long),
                       comprimentos, blank=0, reduction="none", zero_infinity=False)
    return -perda.double().numpy()


def score_linha(linha: Linha, declarado: str, min_posicoes: int = 1) -> float:
    """(log P(melhor forma do declarado) - log P(leitura gulosa)) / n_caracteres da forma."""
    formas = formas_display(declarado, min_posicoes)
    if not formas:
        return -math.inf
    guloso = decodificar_guloso(linha.logp)
    lps = log_prob_ctc(linha.logp, formas + [guloso])
    melhor = int(np.argmax(lps[:-1]))
    if not math.isfinite(lps[melhor]):
        return -math.inf
    return float((lps[melhor] - lps[-1]) / len(formas[melhor]))


# ---------------------------------------------------------------------------
# Decisao
# ---------------------------------------------------------------------------

DECISOES = ("confirma", "contradiz", "inconclusivo")
MIN_DIGITOS_LEITURA = 4  # linha com cara de leitura (mesma regra do M9)


@dataclass(slots=True)
class Evidencia:
    """O que a imagem diz sobre um declarado: score, compatibilidade e se ha leitura."""
    score: float                 # maior s_linha; -inf sem linha
    alguma_compativel: bool      # alguma linha lida e compativel (sete segmentos) com o declarado
    ha_leitura: bool             # alguma linha com >= MIN_DIGITOS_LEITURA digitos
    decimal_colado: bool = False  # o declarado parece o display com a casa decimal colada


def evidencia(linhas: list[Linha], declarado: str, min_posicoes: int = 1) -> Evidencia:
    if not linhas:
        return Evidencia(-math.inf, False, False)
    scores = [score_linha(lin, declarado, min_posicoes) for lin in linhas]
    return Evidencia(
        score=max(scores),
        alguma_compativel=any(compativel(lin.texto, declarado, min_posicoes) for lin in linhas),
        ha_leitura=any(len(re.sub(r"\D", "", lin.texto)) >= MIN_DIGITOS_LEITURA for lin in linhas),
        decimal_colado=any(formato_decimal_colado(lin.texto, declarado, min_posicoes)
                           for lin in linhas),
    )


def decidir(ev: Evidencia, limiar_confirma: float, limiar_contradiz: float | None) -> str:
    """confirma se score >= limiar_confirma; contradiz se score <= limiar_contradiz, ha uma
    linha com cara de leitura e nenhuma linha e compativel com o declarado; senao inconclusivo.

    `limiar_contradiz=None` desliga o contradiz (nao houve limiar valido na selecao).
    """
    if limiar_contradiz is not None and limiar_contradiz > limiar_confirma:
        raise ValueError("limiar_contradiz precisa ser <= limiar_confirma")
    if ev.score >= limiar_confirma:
        return "confirma"
    if (limiar_contradiz is not None and ev.score <= limiar_contradiz and ev.ha_leitura
            and not ev.alguma_compativel):
        return "contradiz"
    return "inconclusivo"


def decidir_discreto(linhas: list[Linha], declarado: str, min_posicoes: int = 1) -> str:
    """Linha de base sem score: confirma se alguma linha lida e exatamente uma forma do display;
    contradiz se ha leitura e nenhuma linha e compativel; senao inconclusivo."""
    formas = set(formas_display(declarado, min_posicoes))
    textos = [re.sub(r"\D", "", lin.texto) for lin in linhas]
    if any(t in formas for t in textos):
        return "confirma"
    ev = Evidencia(-math.inf, any(compativel(lin.texto, declarado, min_posicoes) for lin in linhas),
                   any(len(t) >= MIN_DIGITOS_LEITURA for t in textos))
    return "contradiz" if ev.ha_leitura and not ev.alguma_compativel else "inconclusivo"


def limiar_confirma(scores_negativos: list[float], tolerancia: float = 0.0) -> float:
    """Menor limiar que deixa no maximo floor(tolerancia * n) negativos com score >= limiar.

    Regra declarada antes de medir: tolerancia 0, zero falso "confirma" em divergencia sintetica
    nao-compativel (logo acima do maior score negativo). Sem negativo finito nao ha como
    calibrar: devolve +inf e nada e confirmado. Score -inf nunca passa no limiar devolvido.
    """
    finitos = sorted((s for s in scores_negativos if math.isfinite(s)), reverse=True)
    if not finitos:
        return math.inf
    k = math.floor(tolerancia * len(scores_negativos))
    if k >= len(finitos):  # todos os finitos podem passar; os -inf continuam barrados
        return -sys.float_info.max
    return float(np.nextafter(finitos[k], math.inf))


def limiar_contradiz(scores_positivos: list[float], frac: float = 0.05) -> float | None:
    """Maior limiar que deixa no maximo floor(frac * n) positivos com score <= limiar.

    Regra declarada antes de medir: no maximo 5% de falso "contradiz" nas leituras que batem
    (so pelo score; a regra de sete segmentos ainda pode barrar o contradiz).

    Devolve None (contradiz desligado) quando nao ha positivo ou quando ja ha mais de k
    positivos com score -inf: nenhum limiar respeita o teto nesse caso.
    """
    s = sorted(scores_positivos)
    if not s:
        return None
    k = math.floor(frac * len(s))
    if k >= len(s):
        return math.inf
    if not math.isfinite(s[k]):  # s[k] == -inf: k + 1 positivos ou mais em -inf
        return None
    return float(np.nextafter(s[k], -math.inf))


# ---------------------------------------------------------------------------
# Extracao das linhas com o EasyOCR
# ---------------------------------------------------------------------------

class LeitorLinhas:
    """Detecta linhas com o EasyOCR e devolve, por linha, as probabilidades do reconhecedor.

    Reproduz o `readtext` do EasyOCR 1.7 (lote 1, CPU, allowlist de digitos): deteccao CRAFT,
    recorte de cada caixa com `get_image_list`, reconhecimento e a segunda passada com contraste
    ajustado quando a confianca fica abaixo de 0,1. A diferenca e que guarda a matriz de
    probabilidades em vez de so a string.
    """

    def __init__(self, gpu: bool = False):
        import easyocr

        self.reader = easyocr.Reader(["en"], gpu=gpu, verbose=False)
        caracteres = self.reader.character
        self._colunas = [0] + [caracteres.index(c) + 1 for c in ALFABETO]
        self._ignorar = [i + 1 for i, c in enumerate(caracteres) if c not in ALFABETO]
        from easyocr import easyocr as _mod

        self._img_h = _mod.imgH

    def _reconhecer(self, cinza: np.ndarray, largura: int, contraste: float) -> tuple[np.ndarray, float]:
        import torch
        import torch.nn.functional as F
        from easyocr.recognition import AlignCollate, custom_mean
        from PIL import Image

        lote = AlignCollate(imgH=self._img_h, imgW=largura, keep_ratio_with_pad=True,
                            adjust_contrast=contraste)([Image.fromarray(cinza, "L")])
        with torch.no_grad():
            preds = self.reader.recognizer(lote, torch.zeros(1, largura // 10 + 1, dtype=torch.long))
        prob = F.softmax(preds, dim=2)[0].numpy().astype(np.float64)
        prob[:, self._ignorar] = 0.0
        prob = prob / prob.sum(axis=1, keepdims=True)
        maximos = prob.max(axis=1)[prob.argmax(axis=1) != 0]
        conf = float(custom_mean(maximos)) if len(maximos) else 0.0
        prob = prob[:, self._colunas]
        prob = prob / prob.sum(axis=1, keepdims=True)
        return np.log(np.clip(prob, 1e-12, None)), conf

    def _linha(self, cinza_img: np.ndarray, caixa: list) -> Linha | None:
        from easyocr.utils import get_image_list

        lista, largura = get_image_list([caixa], [], cinza_img, model_height=self._img_h)
        if not lista:
            return None
        recorte = lista[0][1]
        logp, conf = self._reconhecer(recorte, int(largura), 0.0)
        if conf < 0.1:  # segunda passada do EasyOCR (contrast_ths=0.1, adjust_contrast=0.5)
            logp2, conf2 = self._reconhecer(recorte, int(largura), 0.5)
            if conf2 >= conf:
                logp, conf = logp2, conf2
        return Linha(logp, decodificar_guloso(logp), conf, float(caixa[3] - caixa[2]), list(caixa))

    def linhas(self, rgb: np.ndarray, imagem_toda: bool = False) -> list[Linha]:
        """Linhas detectadas; com `imagem_toda`, a imagem inteira entra tambem como uma linha."""
        from easyocr.utils import reformat_input

        img, cinza = reformat_input(rgb)
        horizontais, _livres = self.reader.detect(img)
        caixas = [list(map(int, c)) for c in horizontais[0]]
        h, w = cinza.shape
        if imagem_toda:
            caixas.append([0, w, 0, h])
        saida = [self._linha(cinza, c) for c in caixas]
        # caixas inclinadas (free_list) ficam de fora: o display e fotografado de frente
        return [lin for lin in saida if lin is not None]
