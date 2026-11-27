"""qualidade@v2 + politica@v3 (solucao v2): detector com o contrato v2, sugestao de fila e
limiares lidos do contrato. Modelo ONNX minusculo gerado aqui (sem foto real nem torch).

O modelo tira a media de cada canal da entrada normalizada (R, G, B) e aplica pesos fixos:
- `legivel` (N,1) = 100 x media de R: quadro claro sai legivel, quadro preto ilegivel;
- `cena` (N,3), `motivo` (N,4), `defeitos` (N,5) = combinacoes lineares das medias.
"""

import hashlib
import json
import math
import os
from datetime import date
from pathlib import Path

import numpy as np
import onnx
import pytest
from onnx import TensorProto, helper, numpy_helper
from sqlalchemy import select

from inspecao.config import Settings, get_settings
from inspecao.enums import FilaSugerida, StatusLeitura
from inspecao.inference import politica as politica_mod
from inspecao.inference.detector import carregar_detector, nome_do_detector
from inspecao.inference.politica import (
    CENAS_V2,
    DECISAO_V2,
    MOTIVOS_V2,
    POLITICA_V0,
    POLITICA_V1,
    POLITICA_V3,
    Decisao,
    Politica,
    motivo_e_cena,
    politica_para,
    vincular_contrato,
)
from inspecao.inference.qualidade_onnx import DetectorOnnx, preprocessar
from inspecao.jobs import fila
from inspecao.jobs.handlers import Contexto
from inspecao.jobs.worker import processar_um
from inspecao.models import Foto, HistoricoStatus, Leitura, ResultadoInferencia
from tests import lote_sintetico as ls

ENTRADA = {
    "nome": "entrada",
    "layout": "NCHW",
    "dtype": "float32",
    "cores": "RGB",
    "lado": 224,
    "preenchimento_rgb": [124, 116, 104],
    "escala": 1 / 255,
    "media": [0.485, 0.456, 0.406],
    "desvio": [0.229, 0.224, 0.225],
}
DEFEITOS = ["reflexo", "fora_de_foco", "tampa_suja", "enquadramento", "display_apagado"]
# Limiares ficticios do teste (os do artefato real vem do contrato dele).
REJEITA, ATENCAO = 0.80, 0.70
W_CENA = np.array([[1, 0, -1], [0, 1, 0], [0, 0, 1]], np.float32)
W_MOTIVO = np.array([[2, 0, 0, -1], [0, 1, 0, 0], [0, 0, 3, 0]], np.float32)


@pytest.fixture(autouse=True)
def _sem_vinculo(monkeypatch):
    """Cada teste vincula a v3 ao seu proprio contrato."""
    monkeypatch.setattr(politica_mod, "_VINCULADAS", {})


def modelo_v2() -> onnx.ModelProto:
    w_def = np.array([[-1, 0, 0, 0, 0], [0, 1, 0, 0, 0], [0, 0, 1, 0, 0]], np.float32)
    w_leg = np.array([[100], [0], [0]], np.float32)
    nos = [
        helper.make_node("ReduceMean", ["entrada"], ["media"], axes=[2, 3], keepdims=0),
        helper.make_node("MatMul", ["media", "w_cena"], ["cena"]),
        helper.make_node("MatMul", ["media", "w_leg"], ["legivel"]),
        helper.make_node("MatMul", ["media", "w_motivo"], ["motivo"]),
        helper.make_node("MatMul", ["media", "w_def"], ["defeitos"]),
    ]
    grafo = helper.make_graph(
        nos,
        "qualidade_v2_teste",
        [helper.make_tensor_value_info("entrada", TensorProto.FLOAT, ["lote", 3, 224, 224])],
        [
            helper.make_tensor_value_info("cena", TensorProto.FLOAT, ["lote", 3]),
            helper.make_tensor_value_info("legivel", TensorProto.FLOAT, ["lote", 1]),
            helper.make_tensor_value_info("motivo", TensorProto.FLOAT, ["lote", 4]),
            helper.make_tensor_value_info("defeitos", TensorProto.FLOAT, ["lote", 5]),
        ],
        initializer=[
            numpy_helper.from_array(W_CENA, "w_cena"),
            numpy_helper.from_array(w_leg, "w_leg"),
            numpy_helper.from_array(W_MOTIVO, "w_motivo"),
            numpy_helper.from_array(w_def, "w_def"),
        ],
    )
    m = helper.make_model(grafo, opset_imports=[helper.make_opsetid("", 17)])
    m.ir_version = 8
    onnx.checker.check_model(m)
    return m


def contrato_v2(sha: str) -> dict:
    return {
        "versao": "qualidade@v2",
        "rodada": "teste-v2-s0",
        "semente": 0,
        "onnx_sha256": sha,
        "entrada": ENTRADA,
        "saidas": {
            "cena": list(CENAS_V2),
            "legivel": ["legivel"],
            "motivo": list(MOTIVOS_V2),
            "defeitos": DEFEITOS,
        },
        "defeito_para_classe": {
            "reflexo": "glare",
            "fora_de_foco": "fora_de_foco",
            "tampa_suja": "tampa_suja",
            "enquadramento": "enquadramento_incorreto",
            "display_apagado": "display_apagado",
        },
        "temperatura_legivel": 1.0,
        "temperatura_cena": 1.0,
        "limiar_rejeita": REJEITA,
        "limiar_atencao": ATENCAO,
        "limiar_aprova": None,
        "decisao": dict(DECISAO_V2),
    }


@pytest.fixture
def modelo(tmp_path) -> Path:
    caminho = tmp_path / "qualidade@v2.onnx"
    caminho.write_bytes(modelo_v2().SerializeToString())
    sha = hashlib.sha256(caminho.read_bytes()).hexdigest()
    caminho.with_suffix(".json").write_text(json.dumps(contrato_v2(sha)))
    return caminho


def _sig(z: float) -> float:
    return 1 / (1 + math.exp(-z))


def _softmax(z: np.ndarray) -> np.ndarray:
    e = np.exp(z - z.max())
    return e / e.sum()


# ------------------------------------------------------------------- detector


def test_saida_v2_calcula_p_reprovar_pela_formula(modelo):
    det = DetectorOnnx(modelo)
    assert det.nome == "qualidade@v2"
    cinza = np.full((480, 360, 3), 140, np.uint8)
    # media em float64 aqui, float32 no onnxruntime: tolerancia relativa de 1e-4
    media = preprocessar(cinza, ENTRADA)[0].mean(axis=(1, 2)).astype(np.float64)
    p_cena = _softmax(media @ W_CENA)
    p_leg = _sig(100 * media[0])
    p_sd = p_cena[2]

    saida = det.avaliar(cinza)
    assert saida["p_sem_display"] == pytest.approx(p_sd, rel=1e-4)
    assert saida["p_legivel"] == pytest.approx(p_leg, rel=1e-4)
    assert saida["ilegivel"] == pytest.approx(1 - p_leg, rel=1e-4, abs=1e-9)
    assert saida["p_reprovar"] == pytest.approx(p_sd + (1 - p_sd) * (1 - p_leg), rel=1e-4)
    assert list(saida["cena"]) == list(CENAS_V2)
    assert sum(saida["cena"].values()) == pytest.approx(1.0)
    p_mot = _softmax(media @ W_MOTIVO)
    assert [saida["motivo"][m] for m in MOTIVOS_V2] == pytest.approx(list(p_mot), rel=1e-4)
    assert sum(saida["motivo"].values()) == pytest.approx(1.0)
    ordem = sorted(zip(MOTIVOS_V2, p_mot, strict=True), key=lambda kv: -kv[1])[:2]
    assert [t["motivo"] for t in saida["motivo_top2"]] == [m for m, _ in ordem]
    assert saida["motivo_top2"][0]["p"] >= saida["motivo_top2"][1]["p"]
    # as 5 classes de defeito continuam, informativas, como no v1
    assert {"glare", "fora_de_foco", "tampa_suja", "enquadramento_incorreto"} <= set(saida)


def test_quadro_preto_e_branco(modelo):
    det = DetectorOnnx(modelo)
    preto = det.avaliar(np.zeros((480, 360, 3), np.uint8))
    branco = det.avaliar(np.full((480, 360, 3), 255, np.uint8))
    assert preto["p_reprovar"] > 0.99 and preto["p_legivel"] < 0.01
    assert branco["p_legivel"] > 0.99
    assert branco["p_reprovar"] == pytest.approx(branco["p_sem_display"], abs=1e-6)


def test_carregar_v2_vincula_a_politica_v3_aos_limiares_do_contrato(modelo):
    with pytest.raises(LookupError, match="nao foi carregado"):
        politica_para("qualidade@v2")
    s = Settings(detector_qualidade="onnx", modelo_qualidade_path=modelo)
    assert nome_do_detector(s) == "qualidade@v2"  # a API (sem onnxruntime) tambem vincula
    assert isinstance(carregar_detector(s), DetectorOnnx)
    p = politica_para("qualidade@v2")
    assert p.versao == "politica@v3" and p.do_contrato
    assert (p.limiar_rejeita, p.limiar_atencao, p.limiar_aprova) == (REJEITA, ATENCAO, None)
    assert (
        p.rodada == "teste-v2-s0"
        and p.onnx_sha256 == json.loads(modelo.with_suffix(".json").read_text())["onnx_sha256"]
    )
    assert politica_mod.obter("politica@v3") is p
    # o molde registrado nao tem nenhum valor do artefato
    assert (POLITICA_V3.limiar_rejeita, POLITICA_V3.rodada, POLITICA_V3.onnx_sha256) == (
        None,
        None,
        None,
    )


def _reescrever(caminho: Path, **campos) -> None:
    contrato = json.loads(caminho.with_suffix(".json").read_text())
    caminho.with_suffix(".json").write_text(json.dumps(contrato | campos))


@pytest.mark.parametrize(
    ("campos", "mensagem"),
    [
        ({"saidas": {"cena": ["sem_display", "digital", "eletromecanico"]}}, "saidas.cena"),
        ({"decisao": DECISAO_V2 | {"formula": "1 - sigmoid(legivel)"}}, "decisao"),
        ({"decisao": DECISAO_V2 | {"modo": "equilibrado"}}, "decisao"),
        ({"limiar_aprova": 0.1}, "limiar_aprova"),
        ({"limiar_atencao": REJEITA}, "limiares"),
        ({"limiar_atencao": 0.9}, "limiares"),
        ({"limiar_rejeita": 1.2}, "limiares"),
        ({"limiar_atencao": None}, "limiares"),
        ({"temperatura_legivel": 0}, "temperatura_legivel"),
        ({"rodada": ""}, "rodada"),
        ({"onnx_sha256": "abc"}, "sha256"),
    ],
)
def test_recusa_contrato_v2_incoerente(modelo, campos, mensagem):
    _reescrever(modelo, **campos)
    s = Settings(detector_qualidade="onnx", modelo_qualidade_path=modelo)
    with pytest.raises(RuntimeError, match=mensagem):
        nome_do_detector(s)
    with pytest.raises(RuntimeError):
        DetectorOnnx(modelo)


def test_outro_contrato_da_mesma_versao_no_mesmo_processo_e_recusado(modelo):
    contrato = json.loads(modelo.with_suffix(".json").read_text())
    vincular_contrato(POLITICA_V3, contrato)
    vincular_contrato(POLITICA_V3, contrato)  # o mesmo: ok
    with pytest.raises(RuntimeError, match="ja foi vinculada"):
        vincular_contrato(POLITICA_V3, contrato | {"limiar_rejeita": 0.9})


# ------------------------------------------------------------------- politica


def _v3() -> Politica:
    return Politica(
        versao="politica@v3",
        modelo="qualidade@v2",
        chaves=("p_reprovar",),
        limiar_rejeita=REJEITA,
        limiar_atencao=ATENCAO,
        do_contrato=True,
    )


@pytest.mark.parametrize(
    ("p", "fila"),
    [
        (1.0, FilaSugerida.SUGERE_REPROVAR),
        (REJEITA, FilaSugerida.SUGERE_REPROVAR),  # fronteira: >= rejeita
        (REJEITA - 1e-9, FilaSugerida.ATENCAO),
        (ATENCAO, FilaSugerida.ATENCAO),  # fronteira: >= atencao
        (ATENCAO - 1e-9, FilaSugerida.CONFIRMAR_LEITURA),
        (0.0, FilaSugerida.CONFIRMAR_LEITURA),
    ],
)
def test_v3_fronteiras_dos_limiares(p, fila):
    s = _v3().sugerir({"p_reprovar": p, "ilegivel": 1.0})
    assert (s.fila, s.p_reprovar) == (fila, p)


def test_v3_sem_score_vai_para_atencao_e_traz_motivo_e_cena():
    s = _v3().sugerir({"ilegivel": 0.9})
    assert (s.fila, s.p_reprovar) == (FilaSugerida.ATENCAO, None)
    saida = {
        "p_reprovar": 0.95,
        "motivo": {"reflexo": 0.1, "foco": 0.6, "obstrucao": 0.25, "distancia": 0.05},
        "cena": {"digital": 0.2, "eletromecanico": 0.7, "sem_display": 0.1},
    }
    s = _v3().sugerir(saida)
    assert s.fila is FilaSugerida.SUGERE_REPROVAR
    assert [m["motivo"] for m in s.motivo] == ["foco", "obstrucao"]
    assert s.cena == "eletromecanico"


def test_politicas_antigas_so_sugerem():
    """REJEITAR -> sugere_reprovar, HUMANO -> atencao, SEGUIR -> confirmar_leitura."""
    assert POLITICA_V0.sugerir({}).fila is FilaSugerida.ATENCAO
    preto = dict.fromkeys(politica_mod.CLASSES, 0.0) | {"glare": 0.95, "fora_de_foco": 0.9}
    s = POLITICA_V1.sugerir(preto)
    assert s.fila is FilaSugerida.SUGERE_REPROVAR and s.p_reprovar == 0.95
    assert [m["motivo"] for m in s.motivo] == ["reflexo", "foco"]  # classes -> v2.2
    assert POLITICA_V1.sugerir(dict.fromkeys(politica_mod.CLASSES, 0.1)).fila is (
        FilaSugerida.ATENCAO
    )
    com_aprova = Politica(versao="x", limiar_rejeita=0.9, limiar_aprova=0.2)
    assert com_aprova.decidir({"glare": 0.1})[0] is Decisao.SEGUIR
    assert com_aprova.sugerir({"glare": 0.1}).fila is FilaSugerida.CONFIRMAR_LEITURA


def test_motivo_e_cena_sem_dados():
    assert motivo_e_cena({}) == ((), None)


# ------------------------------------------------------------------- triagem


def test_triagem_com_v2_sugere_e_manda_tudo_para_a_fila(db_session, tmp_path, modelo):
    staging = ls.criar_staging(tmp_path / "staging")  # fotos pretas: p_reprovar ~ 1
    _, lote, storage = ls.ingerir_sintetico(db_session, staging, tmp_path / "storage")
    det = DetectorOnnx(modelo)
    ctx = Contexto(
        settings=get_settings(), detector=det, storage=storage, politica=politica_para(det.nome)
    )
    while jobs := fila.reivindicar(db_session, "teste", lote=10):
        for job in jobs:
            assert processar_um(ctx, db_session, job), job.erro

    db_session.expire_all()
    leituras = db_session.scalars(select(Leitura).where(Leitura.lote_id == lote.id)).all()
    assert {x.status_atual for x in leituras} == {StatusLeitura.FILA_HUMANA.value}
    com_foto = [x for x in leituras if x.linha_csv in ls.LINHAS_COM_FOTO]
    assert {x.fila_sugerida for x in com_foto} == {"sugere_reprovar"}
    leitura = com_foto[0]
    assert leitura.p_reprovar > 0.99
    assert [m["motivo"] for m in leitura.motivo_sugerido] == [
        t["motivo"]
        for t in db_session.scalar(
            select(ResultadoInferencia.saida).join(Foto).where(Foto.leitura_id == leitura.id)
        )["motivo_top2"]
    ]
    assert leitura.cena_prevista in CENAS_V2
    assert leitura.historico[-1].detalhe == {
        "politica": "politica@v3",
        "fila_sugerida": "sugere_reprovar",
        "rodada": "teste-v2-s0",
        "limiar_rejeita": REJEITA,
        "limiar_atencao": ATENCAO,
    }
    assert leitura.historico[-1].confianca == pytest.approx(leitura.p_reprovar)
    assert (leitura.politica_sugestao, leitura.rodada_sugestao) == ("politica@v3", "teste-v2-s0")


# ------------------------------------------------- artefato real (fora do git)


def _artefato_real() -> Path | None:
    from inspecao.config import RAIZ_REPO

    candidatos = [os.getenv("QUALIDADE_V2_ONNX"), RAIZ_REPO / "ml/artifacts/qualidade@v2.onnx"]
    return next((Path(c) for c in candidatos if c and Path(c).is_file()), None)


@pytest.mark.skipif(_artefato_real() is None, reason="ml/artifacts/qualidade@v2.onnx ausente")
def test_artefato_real_carrega_e_avalia_imagem_sintetica():
    """O .onnx exportado de verdade (ml/artifacts, fora do git; QUALIDADE_V2_ONNX aponta
    outro caminho) sobe com o contrato dele e avalia 1 imagem sintetica, sem foto real."""
    caminho = _artefato_real()
    contrato = json.loads(caminho.with_suffix(".json").read_text())
    det = DetectorOnnx(caminho)
    p = politica_para(det.nome)
    assert (p.limiar_rejeita, p.limiar_atencao) == (
        contrato["limiar_rejeita"],
        contrato["limiar_atencao"],
    )
    assert p.rodada == contrato["rodada"] and p.onnx_sha256 == contrato["onnx_sha256"]
    y, x = np.mgrid[0:480, 0:360]
    sintetica = np.dstack([(x * 255 // 359), (y * 255 // 479), np.full_like(x, 90)]).astype(
        np.uint8
    )
    saida = det.avaliar(sintetica)
    assert 0.0 <= saida["p_reprovar"] <= 1.0
    p_sd, p_leg = saida["p_sem_display"], saida["p_legivel"]
    assert saida["p_reprovar"] == pytest.approx(p_sd + (1 - p_sd) * (1 - p_leg), abs=1e-9)
    assert sum(saida["motivo"].values()) == pytest.approx(1.0, abs=1e-5)
    assert len(saida["motivo_top2"]) == 2
    sugestao = p.sugerir(saida)
    assert sugestao.fila in set(FilaSugerida) - {FilaSugerida.SEM_FOTO}


# ------------------------------------------------------------- gate de dados


def test_sigmoide_e_softmax_estaveis_sem_aviso():
    import warnings

    from inspecao.inference.qualidade_onnx import _sigmoide, _softmax

    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert float(_sigmoide(np.float32(-1e4))) == 0.0
        assert float(_sigmoide(np.float32(1e4))) == 1.0
        assert float(_sigmoide(np.float32(0.0))) == 0.5
        p = _softmax(np.array([1e4, -1e4, 0.0], np.float32))
        assert p[0] == pytest.approx(1.0) and np.isfinite(p).all()
    assert float(_sigmoide(np.float32(2.0))) == pytest.approx(1 / (1 + math.exp(-2.0)))


def test_cli_recalcular_v3_orienta_sem_o_contrato(modelo, monkeypatch):
    from inspecao.jobs.cli import payload_recalcular

    monkeypatch.setattr(
        "inspecao.config.get_settings", lambda: Settings(detector_qualidade="heuristica")
    )
    with pytest.raises(LookupError, match="MODELO_QUALIDADE_PATH"):
        payload_recalcular("politica@v3")
    monkeypatch.setattr(
        "inspecao.config.get_settings",
        lambda: Settings(detector_qualidade="onnx", modelo_qualidade_path=modelo),
    )
    assert payload_recalcular("politica@v3") == {"politica": "politica@v3"}


@pytest.mark.parametrize(
    "rota", ["/metricas/qualidade", "/metricas/drift", "/metricas/auto-aprovacao"]
)
def test_metricas_com_v3_sem_contrato_carregado_e_4xx(client, contas, rota):
    from tests.usuarios_fixture import login

    r = client.get(rota, params={"politica": "politica@v3"}, headers=login(client, contas["admin"]))
    assert 400 <= r.status_code < 500, r.text
    assert "nao foi carregado" in r.json()["detail"]


def test_metricas_com_v3_vinculada_respondem(client, contas, modelo):
    from tests.usuarios_fixture import login

    DetectorOnnx(modelo)  # vincula a v3 neste processo
    cab = login(client, contas["admin"])
    for rota in ("/metricas/qualidade", "/metricas/drift", "/metricas/auto-aprovacao"):
        r = client.get(rota, params={"politica": "politica@v3"}, headers=cab)
        assert r.status_code == 200, (rota, r.text)


def test_validacao_legada_grava_p_reprovar_da_triagem(db_session, tmp_path):
    """Job de validacao enfileirado antes da solucao v2: a leitura vai para a fila com o
    score e a politica da saida da triagem (era a decisao `seguir`)."""
    from inspecao.inference.detector import DetectorNulo
    from inspecao.jobs.handlers import validacao_leitura
    from tests import m8_fixture as fx

    lote = fx.lote(db_session, "0126_0041", date(2026, 1, 11))
    lei, _ = fx.leitura(db_session, lote, StatusLeitura.VALIDACAO_LEITURA, fx.scores(0.02))
    db_session.add(
        HistoricoStatus(
            leitura_id=lei.id,
            status=StatusLeitura.VALIDACAO_LEITURA.value,
            ator="modelo:heuristica@v1",
            confianca=0.02,
            detalhe={"politica": "politica@v1", "decisao": "seguir"},
        )
    )
    db_session.flush()
    ctx = Contexto(settings=get_settings(), detector=DetectorNulo(), storage=None)
    validacao_leitura(ctx, db_session, {"leitura_id": lei.id})
    db_session.flush()
    assert (lei.status_atual, lei.fila_sugerida) == ("fila_humana", "confirmar_leitura")
    assert (lei.p_reprovar, lei.politica_sugestao) == (0.02, "politica@v1")


def test_politica_ativa_em_cache_por_processo(modelo, monkeypatch):
    """O contrato nao muda sem reiniciar: a API nao rele o json a cada request."""
    from inspecao.inference import detector
    from inspecao.monitoramento import sinais

    s = Settings(detector_qualidade="onnx", modelo_qualidade_path=modelo)
    monkeypatch.setattr("inspecao.config.get_settings", lambda: s)
    leituras = []
    original = detector.nome_do_detector
    monkeypatch.setattr(detector, "nome_do_detector", lambda st: leituras.append(1) or original(st))
    assert sinais.politica_ativa().versao == "politica@v3"
    assert sinais.politica_ativa().versao == "politica@v3"
    assert len(leituras) == 1
