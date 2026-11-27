"""Exportacao do qualidade@v2 para ONNX, com paridade e o contrato que o worker carrega.

    uv run python -m mlinsp.export_onnx_v2 --base "../Base cliente" [--artefatos artifacts]

Le os pesos que `treino_qualidade_v2 --modelo-producao` gravou para a semente de producao (a
de menor perda de validacao) e grava `artifacts/qualidade@v2.onnx`, `artifacts/qualidade@v2.json`
e a copia versionada `reports/qualidade_v2/contrato_qualidade@v2.json`.

- opset 17, eixo de lote dinamico, entrada `float32[N, 3, 224, 224]` com o MESMO
  pre-processamento do qualidade@v1 (letterbox 224 + ImageNet; `entrada` identica no json).
  Saidas = LOGITS, nesta ordem: `cena` (N, 3), `legivel` (N, 1), `motivo` (N, 4) e
  `defeitos` (N, 5). Softmax e sigmoide ficam com o backend.
- Decisao (modo rigoroso, escolhido pelo cliente): p_reprovar = p_sem_display +
  (1 - p_sem_display) * (1 - sigmoid(legivel)), sem temperatura (T = 1: os limiares foram
  escolhidos na validacao sobre esse score; temperatura mudaria a ordenacao de p_reprovar).
  p_reprovar >= limiar_rejeita (precisao95 da semente) = "sugere reprovar"; entre o limiar
  youden e o precisao95 = "atencao"; abaixo = "confirmar leitura". O modelo so sugere fila.
- Os limiares sao recalculados da validacao com os logits gravados pelo treino e conferidos
  contra `reports/qualidade_v2/resumo.json`; as metricas do teste (03/07, ponderadas pelo peso
  amostral, como no relatorio) saem dos mesmos logits e sao conferidas contra o resumo.
- Paridade obrigatoria nas fotos de validacao e teste (torch CPU x onnxruntime), criterio do
  `export_onnx`: logits de cena, legivel e motivo e probabilidade de todas < 1e-4.
- `publicar` recusa um .onnx diferente sobre um existente; `gravar_contrato` recusa outro
  contrato para o mesmo sha256 (as duas regras do `export_onnx`).

O .onnx e o .pt NAO vao para o git (ml/artifacts/ e ignorado); o json versionado guarda o sha256.
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

import numpy as np
import onnxruntime as ort
import pandas as pd
import torch
from scipy.special import expit, softmax

from mlinsp import curva_aprendizado as curva
from mlinsp import modelo, qualidade
from mlinsp import qualidade_v2 as q2
from mlinsp import relatorio_qualidade_v2 as rel
from mlinsp.export_onnx import TOLERANCIA, gravar_contrato, origem_do_codigo, publicar
from mlinsp.treino_qualidade_v2 import arquivo_modelo, nome_execucao, semente_producao

VERSAO = "qualidade@v2"
SAIDAS = ("cena", "legivel", "motivo", "defeitos")
MIN_FOTOS_PARIDADE = 100
FORMULA = "p_sem_display + (1 - p_sem_display) * (1 - sigmoid(legivel))"
CONJUNTOS = ("validacao", "teste")


class _SaidasV2(torch.nn.Module):
    """Dict de logits -> tupla na ordem de SAIDAS; legivel volta a (N, 1)."""

    def __init__(self, m: modelo.ModeloTriagem):
        super().__init__()
        self.m = m

    def forward(self, x):
        out = self.m(x)
        return out["cena"], out["legivel"].unsqueeze(-1), out["motivo"], out["defeitos"]


def modelo_v2(estado: dict) -> modelo.ModeloTriagem:
    """ModeloTriagem com as cabecas do v2 (cena 3, motivo 4) e os pesos `estado`, em CPU."""
    m = q2.adaptar_cabecas(modelo.ModeloTriagem(pretreinado=False))
    m.load_state_dict(estado)
    return m.cpu().eval()


def exportar(m: modelo.ModeloTriagem, destino: Path) -> None:
    exemplo = torch.zeros(1, 3, qualidade.LADO, qualidade.LADO)
    # O envoltorio em eval: o export devolve o modulo ao modo em que o recebeu, e um envoltorio
    # recem-criado (train) deixaria `m` com dropout ligado depois de exportar.
    torch.onnx.export(
        _SaidasV2(m.cpu()).eval(), (exemplo,), str(destino), opset_version=17, dynamo=False,
        input_names=["entrada"], output_names=list(SAIDAS),
        dynamic_axes={n: {0: "lote"} for n in ("entrada", *SAIDAS)},
    )


def _rodar(m: modelo.ModeloTriagem, sess: ort.InferenceSession, imagens: torch.Tensor,
           lote: int = 64) -> tuple[dict, dict]:
    """Logits {saida: array} do torch (CPU) e do onnxruntime nas mesmas entradas."""
    ref, out = {n: [] for n in SAIDAS}, {n: [] for n in SAIDAS}
    envolto = _SaidasV2(m.cpu().eval())
    for i in range(0, len(imagens), lote):
        x = qualidade.normalizar(imagens[i : i + lote])
        with torch.inference_mode():
            for n, r in zip(SAIDAS, envolto(x), strict=True):
                ref[n].append(r.numpy())
        for n, o in zip(SAIDAS, sess.run(None, {"entrada": x.numpy()}), strict=True):
            out[n].append(o)
    return ({n: np.concatenate(v) for n, v in ref.items()},
            {n: np.concatenate(v) for n, v in out.items()})


def p_reprovar(logits: dict) -> np.ndarray:
    """O score da decisao (FORMULA) a partir dos logits do onnx (legivel em (N, 1))."""
    return q2.scores_v2({"cena": logits["cena"], "legivel": logits["legivel"][:, 0]})["p_reprovar"]


def paridade(m: modelo.ModeloTriagem, onnx: Path, imagens: torch.Tensor) -> dict:
    """Diferenca maxima absoluta torch x onnxruntime por saida, em logit e em probabilidade, e
    no p_reprovar. Criterio (o do `export_onnx`): logits de cena, legivel e motivo e a
    probabilidade de todas as saidas; os logits de defeitos (ate |12|) ficam so no json."""
    sess = ort.InferenceSession(str(onnx), providers=["CPUExecutionProvider"])
    ref, out = _rodar(m, sess, imagens)
    prob = {"cena": lambda z: softmax(z, axis=-1), "legivel": expit,
            "motivo": lambda z: softmax(z, axis=-1), "defeitos": expit}
    logit = {n: float(np.abs(ref[n] - out[n]).max()) for n in SAIDAS}
    probab = {n: float(np.abs(prob[n](ref[n]) - prob[n](out[n])).max()) for n in SAIDAS}
    criterio = max(logit["cena"], logit["legivel"], logit["motivo"], *probab.values())
    return {"fotos": len(imagens), "max_dif_logit": logit, "max_dif_probabilidade": probab,
            "max_dif_p_reprovar": float(np.abs(p_reprovar(ref) - p_reprovar(out)).max()),
            "criterio": criterio, "formas": {n: list(out[n].shape) for n in SAIDAS}}


def exportar_verificado(m: modelo.ModeloTriagem, imagens: torch.Tensor, temporario: Path,
                        destino: Path, tolerancia: float = TOLERANCIA) -> dict:
    """Exporta para `temporario`, mede a paridade e so publica em `destino` se o criterio
    ficar abaixo de `tolerancia`. O temporario nunca sobra: nem com paridade reprovada, nem
    com erro no meio, nem com o `publicar` recusando outro sha."""
    try:
        exportar(m, temporario)
        par = paridade(m, temporario, imagens)
        if not par["criterio"] < tolerancia:
            raise SystemExit(f"paridade torch x onnxruntime falhou: {par} (tolerancia "
                             f"{tolerancia})")
        publicar(temporario, destino)
    finally:
        temporario.unlink(missing_ok=True)
    return par


def ler_rotulos(dir_art: Path, chave: str, conjunto: str) -> pd.DataFrame:
    """rotulos_<conjunto>_<chave>.csv gravado pelo treino (sem leitura), como o relatorio le."""
    r = pd.read_csv(dir_art / f"rotulos_{conjunto}_{chave}.csv",
                    dtype={"lote": str, "motivo": str}, keep_default_na=False,
                    na_values=[""]).set_index("arquivo")
    r["motivo"] = r["motivo"].fillna("")
    r["legivel"] = r["legivel"].astype(float)
    return r


def limiares_semente(lg_va: dict, rot_va: pd.DataFrame) -> dict:
    """{precisao95, youden} da validacao, pela regra do relatorio."""
    return rel.limiares({"v2": [q2.scores_v2(lg_va)]}, rel._vetores(rot_va))["v2"][0]


def metricas_teste(lg_te: dict, rot_te: pd.DataFrame, lim: dict) -> dict:
    """Metricas da semente no teste, ponderadas pelo peso amostral (as do relatorio) e as
    coberturas das tres filas do modo rigoroso."""
    te = rel._vetores(rot_te)
    tudo = np.arange(len(te["y"]))
    m = rel.metricas({"v2": [q2.scores_v2(lg_te)]}, te, {"v2": [lim]}, tudo)["v2"]
    p = q2.scores_v2(lg_te)["p_reprovar"]
    w = te["w"]
    atencao = (p >= lim["youden"]) & (p < lim["precisao95"])
    return {
        "conjunto": "teste (lote 030726), metricas ponderadas pelo peso amostral",
        "fotos": len(tudo),
        "fotos_motivo": int((te["motivo"] >= 0).sum()),
        "auroc_rota": m["auroc_rota"],
        "auroc_legivel": m["auroc_legivel"],
        "sugere_reprovar_precisao": m["precisao95_reprovar_precisao"],
        "sugere_reprovar_recall": m["precisao95_reprovar_recall"],
        "cobertura_sugere_reprovar": m["precisao95_cobertura_reprovar"],
        "cobertura_atencao": float(w[atencao].sum() / w.sum()),
        "cobertura_confirmar_leitura": float(w[p < min(lim["youden"], lim["precisao95"])].sum()
                                             / w.sum()),
        "motivo_top1": m["motivo_top1"],
        "motivo_top2": m["motivo_top2"],
    }


def conferir_resumo(resumo: dict, sementes: list[int], semente: int, lim: dict,
                    teste: dict) -> None:
    """Recusa se os limiares ou as metricas recalculados divergem do resumo.json do relatorio
    (outro desenho, outros logits ou outra regra)."""
    i = sorted(sementes).index(semente)
    ref_lim, ref_m = resumo["limiares"]["v2"][i], resumo["sementes"]["v2"][i]
    pares = [(f"limiar {k}", lim[k], ref_lim[k]) for k in ("precisao95", "youden")]
    pares += [(k, teste[k], ref_m[c]) for k, c in (
        ("auroc_rota", "auroc_rota"), ("sugere_reprovar_precisao", "precisao95_reprovar_precisao"),
        ("sugere_reprovar_recall", "precisao95_reprovar_recall"),
        ("cobertura_sugere_reprovar", "precisao95_cobertura_reprovar"),
        ("motivo_top1", "motivo_top1"), ("motivo_top2", "motivo_top2"))]
    ruins = [f"{n}: {a!r} != {b!r}" for n, a, b in pares if not math.isclose(a, b, abs_tol=1e-9)]
    if ruins:
        raise SystemExit("recalculo diverge do reports/qualidade_v2/resumo.json: " + "; ".join(ruins))


def entrada() -> dict:
    """Bloco `entrada` do contrato: o mesmo do qualidade@v1 (o backend nao muda o
    pre-processamento)."""
    return {
        "nome": "entrada", "layout": "NCHW", "dtype": "float32", "cores": "RGB",
        "lado": qualidade.LADO, "letterbox": "lado maior a 224 com INTER_AREA, centralizado",
        "preenchimento_rgb": list(qualidade.PREENCHIMENTO),
        "escala": 1 / 255, "media": list(qualidade.MEDIA), "desvio": list(qualidade.DESVIO),
    }


def montar_contrato(*, chave: str, semente: int, origem: dict, onnx: Path, lim: dict,
                    par: dict, teste: dict, tolerancia: float = TOLERANCIA) -> dict:
    return {
        "versao": VERSAO,
        "rodada": f"qv2-{chave}-s{semente}",
        "semente": semente,
        **origem,
        "onnx_sha256": qualidade.sha256(onnx),
        "onnx_bytes": onnx.stat().st_size,
        "entrada": entrada(),
        "saidas": {"cena": list(q2.CENAS_V2), "legivel": ["legivel"],
                   "motivo": list(q2.MOTIVOS), "defeitos": list(qualidade.DEFEITOS)},
        "defeito_para_classe": qualidade.DEFEITO_PARA_CLASSE,
        "temperatura_legivel": 1.0,
        "temperatura_cena": 1.0,
        "limiar_rejeita": lim["precisao95"],
        "limiar_atencao": lim["youden"],
        "limiar_aprova": None,
        "decisao": {"score": "p_reprovar", "formula": FORMULA, "modo": "rigoroso"},
        "filas": {
            "sugere_reprovar": "p_reprovar >= limiar_rejeita",
            "atencao": "limiar_atencao <= p_reprovar < limiar_rejeita",
            "confirmar_leitura": "p_reprovar < limiar_atencao",
            "motivo": "argmax de softmax(motivo), so informativo quando a foto tem display e "
                      "e ilegivel; defeitos so informativos (treinados com degradacao sintetica)",
        },
        "limiares_origem": "validacao (lote 220526), regra do relatorio: precisao95 = maior "
                           "recall com precisao ponderada >= 0,95; youden = max TPR - FPR",
        "paridade": {"tolerancia": tolerancia, **par},
        "teste": teste,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--base", type=Path, required=True)
    ap.add_argument("--repo", type=Path, default=Path(".."))
    ap.add_argument("--saida", type=Path, default=Path("reports/qualidade_v2"))
    ap.add_argument("--artefatos", type=Path, default=Path("artifacts"))
    args = ap.parse_args(argv)
    desenho = json.loads((args.saida / "desenho.json").read_text())
    resumo = json.loads((args.saida / "resumo.json").read_text())
    chave, dir_art = desenho["chave"], args.artefatos / "qualidade_v2"
    ex = curva.ler_execucoes(args.saida / "execucoes.csv", chave)
    semente = semente_producao(ex)
    n = desenho["particao"]["treino"]["fotos"]
    sementes = sorted(map(int, ex.loc[(ex["variante"] == "v2") & (ex["n"] == n)
                                      & ~ex["repeticao"].astype(bool), "semente"]))
    arq_pt = arquivo_modelo(dir_art, chave, n, semente)
    if not arq_pt.exists():
        raise SystemExit(f"{arq_pt} nao existe: rode `make qualidade-v2-modelo` antes")
    m = modelo_v2(torch.load(arq_pt, map_location="cpu", weights_only=True))

    rot = {s: ler_rotulos(dir_art, chave, s) for s in CONJUNTOS}
    with np.load(dir_art / f"logits_{chave}_{nome_execucao('v2', n, 0, semente, False)}.npz") as z:
        lg = {s: {k: z[f"{s}_{k}"] for k in SAIDAS} for s in CONJUNTOS}
    lim = limiares_semente(lg["validacao"], rot["validacao"])
    teste = metricas_teste(lg["teste"], rot["teste"], lim)
    conferir_resumo(resumo, sementes, semente, lim, teste)

    part = qualidade.base_particionada(args.base)
    imagens = qualidade.carregar_lote(
        list(part.loc[pd.concat([rot[s] for s in CONJUNTOS]).index, "caminho"]))
    if len(imagens) < MIN_FOTOS_PARIDADE:
        raise SystemExit(f"so {len(imagens)} fotos para a paridade (minimo {MIN_FOTOS_PARIDADE})")

    # informativo: torch em CPU contra os logits do treino (MPS), nas mesmas fotos
    ref_cpu = qualidade.prever(m, imagens, torch.device("cpu"))
    dif_cpu = max(float(np.abs(ref_cpu[k] - np.concatenate([lg[s][k] for s in CONJUNTOS])).max())
                  for k in SAIDAS)
    destino = args.artefatos / f"{VERSAO}.onnx"
    par = exportar_verificado(m, imagens, args.artefatos / f"{VERSAO}.onnx.tmp", destino)
    par["max_dif_logits_cpu_vs_treino"] = dif_cpu

    contrato = montar_contrato(chave=chave, semente=semente, origem=origem_do_codigo(args.repo),
                               onnx=destino, lim=lim, par=par, teste=teste)
    jsons = [args.artefatos / f"{VERSAO}.json", args.saida / f"contrato_{VERSAO}.json"]
    gravados = gravar_contrato(contrato, jsons)
    print(f"{destino.name} ({contrato['onnx_bytes'] / 1e6:.1f} MB, sha256 "
          f"{contrato['onnx_sha256']}), semente {semente}, limiares rejeita "
          f"{lim['precisao95']:.6f} atencao {lim['youden']:.6f}")
    print(f"paridade em {par['fotos']} fotos: criterio {par['criterio']:.3g}, logit "
          f"{par['max_dif_logit']}, p_reprovar {par['max_dif_p_reprovar']:.3g}; cpu x treino "
          f"{par['max_dif_logits_cpu_vs_treino']:.3g}")
    print(f"teste: {json.dumps(teste, ensure_ascii=False)}")
    for caminho in jsons:
        print(f"  {caminho}: {'gravado' if caminho in gravados else 'mesmo sha256, mantido'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
