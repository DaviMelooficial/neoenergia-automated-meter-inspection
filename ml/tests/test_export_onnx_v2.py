"""qualidade@v2: exportacao ONNX, paridade, contrato do worker e semente de producao (sem fotos)."""

import json
from pathlib import Path

import numpy as np
import onnxruntime as ort
import pandas as pd
import pytest
import torch

from mlinsp import export_onnx_v2, modelo, qualidade
from mlinsp import qualidade_v2 as q2
from mlinsp.export_onnx import gravar_contrato, publicar
from mlinsp.export_onnx_v2 import (
    FORMULA,
    SAIDAS,
    conferir_resumo,
    exportar,
    exportar_verificado,
    limiares_semente,
    metricas_teste,
    modelo_v2,
    montar_contrato,
    p_reprovar,
    paridade,
)
from mlinsp.treino_qualidade_v2 import (
    TOL_REPRODUCAO,
    arquivo_modelo,
    conferir_reproducao,
    gravar_pesos,
    semente_producao,
)

RAIZ = Path(__file__).resolve().parents[2]


def _modelo(seed: int) -> modelo.ModeloTriagem:
    modelo.semear(seed)
    return q2.adaptar_cabecas(modelo.ModeloTriagem(pretreinado=False)).eval()


def _imagens(n: int, seed: int = 1) -> torch.Tensor:
    return torch.from_numpy(
        np.random.default_rng(seed).integers(0, 256, (n, 3, 224, 224), dtype=np.uint8))


def test_exportacao_v2_saidas_nomeadas_lote_dinamico_e_paridade(tmp_path):
    m = _modelo(0)
    destino = tmp_path / "q.onnx"
    exportar(m, destino)
    assert not m.training  # o export nao religa o dropout do modelo
    sess = ort.InferenceSession(str(destino), providers=["CPUExecutionProvider"])
    assert [o.name for o in sess.get_outputs()] == ["cena", "legivel", "motivo", "defeitos"]
    for n in (1, 3):  # lote dinamico
        saida = sess.run(None, {"entrada": qualidade.normalizar(_imagens(n)).numpy()})
        assert [s.shape for s in saida] == [(n, 3), (n, 1), (n, 4), (n, 5)]
    par = paridade(m, destino, _imagens(3))
    assert par["criterio"] < 1e-4 and par["max_dif_p_reprovar"] < 1e-4
    assert par["formas"] == {"cena": [3, 3], "legivel": [3, 1], "motivo": [3, 4],
                             "defeitos": [3, 5]}
    assert set(par["max_dif_logit"]) == set(SAIDAS)


def test_p_reprovar_do_onnx_e_a_formula_do_treino(tmp_path):
    m = _modelo(0)
    destino = tmp_path / "q.onnx"
    exportar(m, destino)
    x = qualidade.normalizar(_imagens(4))
    sess = ort.InferenceSession(str(destino), providers=["CPUExecutionProvider"])
    out = dict(zip(SAIDAS, sess.run(None, {"entrada": x.numpy()}), strict=True))
    with torch.inference_mode():
        ref = {k: v.numpy() for k, v in m(x).items()}
    np.testing.assert_allclose(p_reprovar(out), q2.scores_v2(ref)["p_reprovar"], atol=1e-5)


def test_modelo_v2_carrega_o_state_dict_salvo():
    m = _modelo(3)
    copia = modelo_v2({k: v.clone() for k, v in m.state_dict().items()})
    x = qualidade.normalizar(_imagens(2))
    with torch.inference_mode():
        a, b = m(x), copia(x)
    assert set(a) == {"cena", "defeitos", "legivel", "motivo"}
    assert all(torch.equal(a[k], b[k]) for k in a)


def test_reexportar_v2_com_outros_pesos_e_recusado(tmp_path):
    destino = tmp_path / "qualidade@v2.onnx"
    tmp = tmp_path / "a.tmp"
    exportar(_modelo(0), tmp)
    publicar(tmp, destino)
    original = destino.read_bytes()
    exportar(_modelo(0), tmp)  # mesmos pesos: mesmo arquivo, idempotente
    publicar(tmp, destino)
    assert destino.read_bytes() == original
    exportar(_modelo(1), tmp)
    with pytest.raises(SystemExit, match="outro sha256"):
        publicar(tmp, destino)
    assert destino.read_bytes() == original and not tmp.exists()


def _rotulos(n: int, seed: int) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    cena = rng.choice(list(q2.CENAS_V2), n)
    legivel = np.where(cena == "sem_display", 0.0, rng.integers(0, 2, n).astype(float))
    motivo = np.where((cena != "sem_display") & (legivel == 0),
                      rng.choice(list(q2.MOTIVOS), n), "")
    return pd.DataFrame({"cena": cena, "legivel": legivel, "motivo": motivo,
                         "peso": rng.uniform(0.5, 3.0, n),
                         "categoria": rng.choice(["a", "b"], n)},
                        index=[f"f{seed}_{i}" for i in range(n)])


def _logits(rot: pd.DataFrame, seed: int) -> dict:
    """Logits ruidosos que acompanham os rotulos (o score separa, mas nao perfeitamente)."""
    rng = np.random.default_rng(seed)
    n = len(rot)
    cena = rng.normal(0, 1, (n, 3))
    cena[np.arange(n), rot["cena"].map(q2.CENAS_V2.index).to_numpy()] += 1.5
    legivel = np.where(rot["legivel"] == 1, 1.0, -1.0) + rng.normal(0, 1.2, n)
    return {"cena": cena.astype(np.float32), "legivel": legivel.astype(np.float32),
            "motivo": rng.normal(0, 1, (n, 4)).astype(np.float32),
            "defeitos": rng.normal(0, 1, (n, 5)).astype(np.float32)}


def test_limiares_e_metricas_de_teste_do_modo_rigoroso():
    rot_va, rot_te = _rotulos(300, 0), _rotulos(300, 1)
    lim = limiares_semente(_logits(rot_va, 10), rot_va)
    assert lim["precisao95"] is not None and lim["youden"] < lim["precisao95"]
    t = metricas_teste(_logits(rot_te, 11), rot_te, lim)
    assert t["fotos"] == 300 and 0.5 < t["auroc_rota"] <= 1
    cob = t["cobertura_sugere_reprovar"] + t["cobertura_atencao"] + t["cobertura_confirmar_leitura"]
    assert cob == pytest.approx(1.0)
    assert t["cobertura_atencao"] > 0
    assert 0 <= t["motivo_top1"] <= t["motivo_top2"] <= 1
    # a fila sugere reprovar, ponderada, confere com a conta direta
    te = q2.scores_v2(_logits(rot_te, 11))["p_reprovar"]
    w, y = rot_te["peso"].to_numpy(), q2.y_reprovar(rot_te)
    sel = te >= lim["precisao95"]
    assert t["sugere_reprovar_precisao"] == pytest.approx(w[sel & (y == 1)].sum() / w[sel].sum())
    assert t["cobertura_sugere_reprovar"] == pytest.approx(w[sel].sum() / w.sum())


def test_conferir_resumo_recusa_limiar_ou_metrica_divergente():
    lim = {"precisao95": 0.8, "youden": 0.7}
    teste = {"auroc_rota": 0.9, "sugere_reprovar_precisao": 0.91, "sugere_reprovar_recall": 0.6,
             "cobertura_sugere_reprovar": 0.3, "motivo_top1": 0.6, "motivo_top2": 0.8}
    m = {"auroc_rota": 0.9, "precisao95_reprovar_precisao": 0.91,
         "precisao95_reprovar_recall": 0.6, "precisao95_cobertura_reprovar": 0.3,
         "motivo_top1": 0.6, "motivo_top2": 0.8}
    resumo = {"limiares": {"v2": [{"precisao95": 0.1, "youden": 0.1}, dict(lim)]},
              "sementes": {"v2": [{}, m]}}
    # o resumo guarda as sementes em ordem crescente: a semente 2 e a segunda posicao mesmo
    # quando a lista chega fora de ordem
    conferir_resumo(resumo, [2, 0], 2, lim, teste)
    with pytest.raises(SystemExit, match="limiar precisao95"):
        conferir_resumo(resumo, [2, 0], 2, lim | {"precisao95": 0.81}, teste)
    with pytest.raises(SystemExit, match="auroc_rota"):
        conferir_resumo(resumo, [2, 0], 2, lim, teste | {"auroc_rota": 0.95})


def test_contrato_v2_tem_o_formato_do_v1_mais_os_campos_da_v2(tmp_path):
    onnx = tmp_path / "qualidade@v2.onnx"
    onnx.write_bytes(b"modelo")
    lim = {"precisao95": 0.81, "youden": 0.73}
    c = montar_contrato(chave="abc", semente=2, origem={"commit": "c1", "arvore_suja": False},
                        onnx=onnx, lim=lim, par={"fotos": 100, "criterio": 1e-6},
                        teste={"auroc_rota": 0.9})
    v1 = json.loads((RAIZ / "ml/reports/20261016-213656/qualidade.json").read_text())
    faltam = set(v1) - set(c)
    assert faltam == set(), faltam
    assert c["entrada"] == v1["entrada"]  # mesmo pre-processamento do backend
    assert c["versao"] == "qualidade@v2" and c["rodada"] == "qv2-abc-s2" and c["semente"] == 2
    assert c["saidas"]["cena"] == ["digital", "eletromecanico", "sem_display"]
    assert c["saidas"]["motivo"] == ["reflexo", "foco", "obstrucao", "distancia"]
    assert c["saidas"]["defeitos"] == v1["saidas"]["defeitos"]
    assert c["temperatura_legivel"] == c["temperatura_cena"] == 1.0
    assert (c["limiar_rejeita"], c["limiar_atencao"], c["limiar_aprova"]) == (0.81, 0.73, None)
    assert c["decisao"] == {"score": "p_reprovar", "formula": FORMULA, "modo": "rigoroso"}
    assert c["onnx_sha256"] == qualidade.sha256(onnx) and c["onnx_bytes"] == 6
    assert c["paridade"]["tolerancia"] == 1e-4
    # o mesmo .onnx nao passa a ser descrito por outro contrato
    jsons = [tmp_path / "qualidade@v2.json", tmp_path / "rep" / "contrato_qualidade@v2.json"]
    assert gravar_contrato(c, jsons) == jsons
    with pytest.raises(SystemExit, match="limiar_rejeita"):
        gravar_contrato(c | {"limiar_rejeita": 0.9}, jsons)


def test_semente_de_producao_e_a_de_menor_perda_do_principal():
    ex = pd.DataFrame({
        "variante": ["v2", "v2", "v2", "v2", "v2+lab2", "v2"],
        "n": [613, 613, 613, 613, 776, 153],
        "sorteio": [0, 0, 0, 0, 0, 0],
        "semente": [0, 1, 2, 0, 1, 0],
        "repeticao": [False, False, False, True, False, False],
        "val_perda": [1.00, 1.02, 0.95, 0.90, 0.80, 0.50],
    })
    assert semente_producao(ex) == 2  # repeticao, lab2 e curva nao entram
    ex.loc[1, "val_perda"] = 0.95
    assert semente_producao(ex) == 1  # empate: menor semente
    with pytest.raises(SystemExit):
        semente_producao(ex[ex["variante"] != "v2"])


def test_nome_do_arquivo_de_pesos():
    assert arquivo_modelo(Path("a"), "b9aecaf9856b", 613, 2) == Path(
        "a/modelo_b9aecaf9856b_v2_n613_s2.pt")


def test_exportar_verificado_publica_so_com_paridade_e_nao_deixa_temporario(tmp_path):
    m, imgs = _modelo(0), _imagens(2)
    tmp, destino = tmp_path / "qualidade@v2.onnx.tmp", tmp_path / "qualidade@v2.onnx"
    with pytest.raises(SystemExit, match="paridade torch x onnxruntime falhou"):
        exportar_verificado(m, imgs, tmp, destino, tolerancia=0.0)
    assert not tmp.exists() and not destino.exists()
    par = exportar_verificado(m, imgs, tmp, destino)
    assert par["criterio"] < 1e-4 and destino.exists() and not tmp.exists()
    original = destino.read_bytes()
    with pytest.raises(SystemExit, match="outro sha256"):  # outros pesos sobre o publicado
        exportar_verificado(_modelo(1), imgs, tmp, destino)
    assert destino.read_bytes() == original and not tmp.exists()


def test_exportar_verificado_apaga_o_temporario_se_a_paridade_quebra(tmp_path, monkeypatch):
    def falha(*_):
        raise RuntimeError("onnxruntime caiu")

    monkeypatch.setattr(export_onnx_v2, "paridade", falha)
    tmp, destino = tmp_path / "qualidade@v2.onnx.tmp", tmp_path / "qualidade@v2.onnx"
    with pytest.raises(RuntimeError, match="onnxruntime caiu"):
        exportar_verificado(_modelo(0), _imagens(2), tmp, destino)
    assert not tmp.exists() and not destino.exists()


def test_retreino_so_passa_se_reproduz_os_logits():
    conferir_reproducao(0.0)
    conferir_reproducao(TOL_REPRODUCAO)
    for dif in (TOL_REPRODUCAO * 2, 1e-3, float("nan")):
        with pytest.raises(SystemExit, match="pesos NAO gravados"):
            conferir_reproducao(dif)


def test_gravar_pesos_nao_sobrescreve_outros_pesos(tmp_path):
    destino = tmp_path / "modelo.pt"
    estado = {k: v.clone() for k, v in _modelo(0).state_dict().items()}
    assert gravar_pesos(estado, destino) is True
    antes = destino.read_bytes()
    assert gravar_pesos({k: v.clone() for k, v in estado.items()}, destino) is False  # identico
    outro = {k: v.clone() for k, v in _modelo(1).state_dict().items()}
    with pytest.raises(SystemExit, match="outros pesos"):
        gravar_pesos(outro, destino)
    faltando = {k: v for k, v in estado.items() if not k.startswith("cabecas.cabecas.motivo")}
    with pytest.raises(SystemExit, match="outros pesos"):
        gravar_pesos(faltando, destino)
    assert destino.read_bytes() == antes
