"""Pre-processamentos do M9c (mlinsp.ocr_pre) e adaptadores puros (mlinsp.ocr_motores).

Imagens sinteticas e leituras inventadas: nada aqui vem da base do cliente.
"""

import cv2
import numpy as np
import pytest

from mlinsp import ocr_motores as om
from mlinsp import ocr_pre as pre


def _display(claro_no_escuro: bool = False, inclinacao: float = 0.0) -> np.ndarray:
    """Recorte RGB 40x120 com tres barras verticais (segmentos) e ruido leve."""
    fundo, tinta = (40, 255) if claro_no_escuro else (210, 30)
    img = np.full((40, 120), fundo, np.uint8)
    for x in (20, 55, 90):
        img[8:32, x:x + 6] = tinta
    if inclinacao:
        img = pre.rotacionar(img, inclinacao)
    rng = np.random.default_rng(0)
    img = np.clip(img.astype(int) + rng.integers(-8, 9, img.shape), 0, 255).astype(np.uint8)
    return cv2.cvtColor(img, cv2.COLOR_GRAY2RGB)


def test_config_valida_e_ida_e_volta_pela_chave():
    c = pre.Config(canal="contraste", fator=2.0, clahe=4.0, deskew=True, binarizacao="sauvola",
                   k=0.4, morfologia="fecha_v")
    assert pre.Config.da_chave(c.chave()) == c
    with pytest.raises(ValueError):
        pre.Config(binarizacao="magica")
    with pytest.raises(ValueError):
        pre.Config(fator=20)


@pytest.mark.parametrize("bin_", pre.BINARIZACOES)
def test_aplicar_saida_um_canal_texto_escuro_em_fundo_claro(bin_):
    for claro in (False, True):
        out = pre.aplicar(_display(claro), pre.Config(fator=2.0, binarizacao=bin_))
        assert out.ndim == 2 and out.dtype == np.uint8
        assert out.shape == (80, 240)
        # fundo claro: a mediana e clara e a tinta (as barras) fica escura
        assert np.median(out) > 128
        assert out[16:64, 40:52].mean() < np.median(out)


def test_binarizacoes_devolvem_so_0_e_255():
    cinza = cv2.cvtColor(_display(), cv2.COLOR_RGB2GRAY)
    for m in pre.BINARIZACOES[1:]:
        assert set(np.unique(pre.binarizar(cinza, m))) <= {0, 255}


def test_escala_reduz_com_area_e_amplia():
    img = np.zeros((40, 120), np.uint8)
    assert pre.escalar(img, 0.5).shape == (20, 60)
    assert pre.escalar(img, 3.0, "lanczos").shape == (120, 360)
    assert pre.escalar(img, 1.0) is img


def test_canal_de_maior_contraste_escolhe_o_canal_com_o_digito():
    rgb = np.full((20, 20, 3), 128, np.uint8)
    rgb[5:15, 5:15, 0] = 250  # so o vermelho tem o digito
    rgb[:, :, 1] = 120
    assert np.array_equal(pre.canal(rgb, "contraste"), rgb[:, :, 0])


def test_deskew_recupera_o_angulo():
    linha = np.full((120, 240), 255, np.uint8)
    linha[55:65, 20:220] = 0
    girada = pre.rotacionar(linha, 6.0)
    assert abs(pre.angulo_deskew(girada) + 6.0) <= 1.0


def test_morfologia_fecha_lacuna_vertical_entre_segmentos():
    img = np.full((40, 40), 255, np.uint8)
    img[5:18, 18:22] = 0
    img[21:35, 18:22] = 0  # lacuna de 3 px entre os dois segmentos
    fechada = pre.morfologia(img, "fecha_v", 0.15)
    assert (fechada[18:21, 18:22] == 0).all()
    assert (pre.morfologia(img, "nenhuma", 0.15) == img).all()


def test_sortear_e_deterministico_distinto_e_respeita_fixos():
    a = pre.sortear(30, 7)
    b = pre.sortear(30, 7)
    assert [c.chave() for c in a] == [c.chave() for c in b]
    assert len({c.chave() for c in a}) == 30
    fixo = pre.sortear(10, 1, fixos={"binarizacao": "otsu"})
    assert {c.binarizacao for c in fixo} == {"otsu"}


def test_canonica_zera_parametros_sem_efeito():
    c = pre.canonica(pre.Config(binarizacao="nenhuma", morfologia="dilata", janela=1.0, k=0.4,
                                kernel=0.06))
    assert c == pre.Config()


def test_vizinhas_mudam_um_eixo():
    c = pre.Config(binarizacao="otsu")
    for v in pre.vizinhas(c):
        dif = [k for k in pre.ESPACO if getattr(v, k) != getattr(c, k)]
        assert 1 <= len(dif) <= 3  # um eixo, mais os que a canonica zera junto
        assert v.chave() != c.chave()


# --------------------------------------------------------------------- adaptadores puros

def test_mapear_confusoes_so_em_token_com_digito():
    assert om.mapear_confusoes("O806142 kWh") == "0806142 kWh"
    assert om.mapear_confusoes("9O7I345") == "9071345"
    assert om.mapear_confusoes("Elster") == "Elster"


def test_leitura_parte_tokens_com_codigo_de_registro():
    # '03' + leitura inventada de 6 posicoes: inteiro tem 8 digitos, o token certo tem 6
    a = [om.Achado("03 506142", 0.9, (0, 0, 100, 30))]
    assert om.leitura(a) == "506142"


def test_escolher_caixa_prefere_leitura_valida_e_cai_para_proporcao():
    serie = om.Achado("4400918273", 0.99, (0, 0, 200, 40))  # 10 digitos: serie
    leitura = om.Achado("873512", 0.5, (10, 100, 110, 130))
    assert om.escolher_caixa([serie, leitura], (480, 360)) == (10, 100, 110, 130)
    letras = om.Achado("kWh", 0.9, (0, 0, 30, 20))  # proporcao 1,5
    larga = om.Achado("abcdef", 0.4, (0, 50, 160, 80))
    assert om.escolher_caixa([letras, larga], (480, 360)) == (0, 50, 160, 80)
    assert om.escolher_caixa([], (480, 360)) is None


def test_digitos_da_resposta_do_vlm():
    assert om.digitos_da_resposta("9 0 7 3 5 1 2") == ["9073512"]
    assert om.digitos_da_resposta("<think>talvez 1</think>The reading is 0973512.5") == ["0973512.5"]
    assert om.digitos_da_resposta("X") == []


def test_votar_maioria_e_desempate_pela_ordem():
    assert om.votar(["0973512", "973512", "873512"]) == "973512"
    assert om.votar(["873512", "973512", ""]) == "873512"
    assert om.votar(["", ""]) == ""


def test_caixa_contorno_acha_retangulo_central():
    img = np.full((480, 360), 90, np.uint8)
    cv2.rectangle(img, (100, 200), (260, 250), 230, -1)
    for x in range(110, 250, 22):
        img[210:240, x:x + 12] = 20
    caixa = om.caixa_contorno(cv2.cvtColor(img, cv2.COLOR_GRAY2RGB))
    assert caixa is not None
    x0, y0, x1, y1 = caixa
    assert x0 <= 112 and x1 >= 248 and y0 <= 212 and y1 >= 238
    assert (x1 - x0) * (y1 - y0) < 0.2 * 480 * 360
