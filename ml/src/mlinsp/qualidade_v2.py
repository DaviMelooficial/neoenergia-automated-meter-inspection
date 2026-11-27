"""Modelo de qualidade v2: o pipeline do M7 com os rotulos do esquema v2.2 (rotulador_v2).

Usado por `treino_qualidade_v2` (treino e curva de aprendizado) e `relatorio_qualidade_v2`
(metricas de produto e relatorio). O que muda em relacao ao `qualidade` do M7, e so isso:

- Cabecas: `cena` com 3 classes (digital, eletromecanico, sem_display); `legivel` binaria
  com alvo SO onde ha display (em sem_display o "nao" e regra do esquema, nao rotulo); `motivo`
  multiclasse (reflexo, foco, obstrucao, distancia) so em foto com display e ilegivel. A
  cabeca de defeitos sinteticos do estagio 1 continua igual e continua informativa.
- `display_apagado` (9 fotos nos 700 rotulos: 4 no treino) e `outro` (1) ficam FORA da cabeca
  de motivo: com 4 e 1 exemplos de treino nao ha o que aprender, e fundi-las numa classe
  "outro" de 5 exemplos so poe ruido na perda. Essas fotos treinam cena e legivel normalmente.
- Parada pela perda de validacao (`perda_validacao`: CE de cena + BCE de legivel onde ha
  display, sem pesos e sem motivo), no lugar da macro-F1 do M7: na curva de aprendizado do M7
  a parada por perda empatou com a por AUROC e superou a macro-F1 (relatorio em
  `reports/curva_aprendizado/`). Paciencia, minimo e teto de epocas sao os da `Config` do M7.
- Estagio 1 identico ao do M7 (mesma Config, mesmas fontes sinteticas): o checkpoint do fim
  do estagio 1 de `curva_aprendizado` e reaproveitado e as cabecas novas nascem no estagio 2.

Rota de produto (o modelo so sugere fila; o analista decide):
    p_reprovar = p(sem_display) + (1 - p(sem_display)) * (1 - p(legivel | display))
A fila "sugere reprovar" e p_reprovar >= limiar; o resto vai para "confirmar leitura". O
rotulo da rota e sem_display OU legivel = 0.

Amostra estratificada: o sorteio reforcou sem_display e eletromecanico (previstos pelo
qualidade@v1). `pesos_amostrais` devolve o peso N/n da celula lote x categoria, para que as
metricas estimem o pool e nao a amostra.

Nenhuma funcao daqui le a coluna `leitura` dos CSVs.
"""

from __future__ import annotations

import copy
from pathlib import Path

import numpy as np
import pandas as pd
import torch
import torch.nn.functional as F
from scipy.special import expit, softmax
from sklearn.metrics import roc_auc_score
from torch import nn

from mlinsp import modelo, qualidade

CENAS_V2 = ("digital", "eletromecanico", "sem_display")
SEM_DISPLAY = CENAS_V2.index("sem_display")
MOTIVOS = ("reflexo", "foco", "obstrucao", "distancia")
MOTIVOS_FORA = ("display_apagado", "outro")
MOTIVOS_VALIDOS = MOTIVOS + MOTIVOS_FORA
# qualidade@v1 (4 cenas do Lab 2) -> 3 cenas da v2.2. Ocorrencia ("o medidor nao esta
# visivel") e nao_medidor sao, as duas, "nao da para identificar o tipo do medidor".
CENA_V1_PARA_V2 = {"digital": "digital", "eletromecanico": "eletromecanico",
                   "ocorrencia": "sem_display", "nao_medidor": "sem_display"}
# Defeito sintetico do qualidade@v1 -> motivo (so referencia para a cabeca de motivo).
DEFEITO_V1_PARA_MOTIVO = {"reflexo": "reflexo", "fora_de_foco": "foco",
                          "tampa_suja": "obstrucao", "enquadramento": "distancia"}
COLUNAS_ROTULO = ["nome_arquivo", "lote", "conjunto", "cena", "legivel", "motivo"]


# ---------------------------------------------------------------- rotulos


def ler_rotulos_v2(consolidados: list[Path]) -> pd.DataFrame:
    """Um `<conjunto>_consolidado.csv` (rotulador_v2/consolidar.py) por arquivo, empilhados.

    So as colunas de COLUNAS_ROTULO sao lidas (a `leitura` nunca entra em memoria). Valida o
    esquema: cena em CENAS_V2, legivel 0/1, sem_display sempre ilegivel e sem motivo, motivo
    no vocabulario v2.2 ou vazio. Foto em mais de um arquivo e erro."""
    partes = [pd.read_csv(c, dtype=str, keep_default_na=False, usecols=COLUNAS_ROTULO)
              for c in consolidados]
    r = pd.concat(partes, ignore_index=True)
    dup = r["nome_arquivo"][r["nome_arquivo"].duplicated()]
    if len(dup):
        raise ValueError(f"{len(dup)} fotos em mais de um consolidado")
    ruins = ~r["cena"].isin(CENAS_V2) | ~r["legivel"].isin(("0", "1"))
    if ruins.any():
        raise ValueError(f"{int(ruins.sum())} fotos com cena ou legivel fora do esquema v2.2 "
                         "(empate sem adjudicacao?)")
    sem = r["cena"] == "sem_display"
    if (r.loc[sem, "legivel"] != "0").any() or (r.loc[sem, "motivo"] != "").any():
        raise ValueError("sem_display com legivel = 1 ou com motivo")
    if (~r["motivo"].isin(MOTIVOS_VALIDOS + ("",))).any():
        raise ValueError("motivo fora do vocabulario v2.2")
    r["legivel"] = r["legivel"].astype(float)
    return r.rename(columns={"nome_arquivo": "arquivo"}).set_index("arquivo")


def rotulos_lab2_mapeados(rot_lab2: pd.DataFrame) -> pd.DataFrame:
    """Rotulos do Lab 2 (`qualidade.rotulos_humanos`) no esquema v2.2, so onde o mapeamento
    e limpo:
    - ocorrencia / nao_medidor -> sem_display (nas duas o tipo do medidor nao e identificavel);
    - digital / eletromecanico legivel -> a mesma cena (quem le os digitos identifica o tipo);
    - digital / eletromecanico ilegivel -> cena SEM alvo (na v2.2 pode ser sem_display: medidor
      longe ou escuro demais para dizer o tipo) e legivel = 0 (ilegivel nos dois esquemas);
    - legivel empatado -> sem alvo de legivel; motivo nunca (defeito multirotulo, kappa baixo)."""
    cena_v1 = rot_lab2["cena"]
    cena = cena_v1.map(CENA_V1_PARA_V2)
    com_display = cena_v1.isin(("digital", "eletromecanico"))
    cena = cena.where(~(com_display & (rot_lab2["legivel"] != 1)), None)
    leg = rot_lab2["legivel"].where(com_display | cena_v1.isna(), 0.0)
    return pd.DataFrame({"cena": cena, "legivel": leg, "motivo": ""}, index=rot_lab2.index)


def alvos_v2(rot: pd.DataFrame) -> dict[str, np.ndarray]:
    """Alvos do estagio 2. cena e motivo: indice, -1 = sem alvo. legivel: NaN = sem alvo
    (sem_display ou empate; foto do Lab 2 com cena sem alvo e legivel conhecido treina so
    legivel). motivo so em foto com display e ilegivel, e so as classes de MOTIVOS.
    defeitos: sempre NaN (rotulo humano de defeito nao treina, como no M7)."""
    cena = rot["cena"].map({c: i for i, c in enumerate(CENAS_V2)}).fillna(-1).astype(int)
    leg = rot["legivel"].astype(float).where(rot["cena"] != "sem_display", np.nan)
    mot = rot["motivo"].map({m: i for i, m in enumerate(MOTIVOS)}).fillna(-1).astype(int)
    mot = mot.where((rot["cena"] != "sem_display") & (rot["legivel"] == 0), -1)
    return {
        "cena": cena.to_numpy(),
        "legivel": leg.to_numpy(np.float32),
        "motivo": mot.to_numpy(),
        "defeitos": np.full((len(rot), len(qualidade.DEFEITOS)), np.nan, np.float32),
    }


def y_reprovar(rot: pd.DataFrame) -> np.ndarray:
    """1 = a foto deveria ir para "sugere reprovar" (sem display ou ilegivel)."""
    return ((rot["cena"] == "sem_display") | (rot["legivel"] == 0)).astype(int).to_numpy()


def pesos_amostrais(rot: pd.DataFrame, amostra: pd.DataFrame) -> np.ndarray:
    """Peso de cada foto = N do pool na celula (lote, categoria) / fotos rotuladas de `rot`
    na mesma celula. `amostra` e a amostra.csv do sorteio (indice arquivo; colunas lote,
    categoria, n_categoria_pool). Chame com UM conjunto (validacao ou teste) por vez."""
    a = amostra.loc[rot.index, ["lote", "categoria", "n_categoria_pool"]]
    n = a.groupby(["lote", "categoria"])["categoria"].transform("size")
    return (a["n_categoria_pool"].astype(float) / n).to_numpy()


def ordem_estratificada(estrato: pd.Series, sorteio: int, semente: int) -> list:
    """Ordem em que todo prefixo e estratificado por `estrato` (cotas proporcionais), como a
    `curva_aprendizado.ordem_estratificada`, com estrato categorico. Cortes da mesma ordem dao
    subconjuntos aninhados."""
    rng = np.random.default_rng([semente, sorteio])
    grupos = {v: list(rng.permutation(estrato.index[estrato == v].to_numpy()))
              for v in sorted(estrato.unique())}
    total = len(estrato)
    cota = {v: len(g) / total for v, g in grupos.items()}
    tirados = dict.fromkeys(grupos, 0)
    ordem = []
    for k in range(1, total + 1):
        v = max((v for v in grupos if tirados[v] < len(grupos[v])),
                key=lambda v: (cota[v] * k - tirados[v], v))
        ordem.append(grupos[v][tirados[v]])
        tirados[v] += 1
    return ordem


def estrato_treino(rot: pd.DataFrame) -> pd.Series:
    """cena x legivel: 5 estratos (sem_display e sempre ilegivel)."""
    return rot["cena"].fillna("?") + "/" + rot["legivel"].map(
        lambda v: "?" if pd.isna(v) else str(int(v)))


def subconjunto(rot_tr: pd.DataFrame, n: int, sorteio: int, semente: int) -> np.ndarray:
    """Posicoes (na ordem original) das n fotos do sorteio; n >= total = todas."""
    if n >= len(rot_tr):
        return np.arange(len(rot_tr))
    escolhidas = set(ordem_estratificada(estrato_treino(rot_tr), sorteio, semente)[:n])
    return np.flatnonzero(rot_tr.index.isin(escolhidas))


# ---------------------------------------------------------------- modelo e perda


def adaptar_cabecas(m: modelo.ModeloTriagem) -> modelo.ModeloTriagem:
    """Troca a cabeca de cena (4 -> 3 classes) e acrescenta a de motivo, com a mesma
    inicializacao do `modelo.Cabecas`. Extrator, defeitos e legivel ficam como estao."""
    velha = m.cabecas.cabecas["cena"]
    dim, p = velha[1].in_features, velha[0].p
    dev = velha[1].weight.device
    for tarefa, k in (("cena", len(CENAS_V2)), ("motivo", len(MOTIVOS))):
        cab = nn.Sequential(nn.Dropout(p), nn.Linear(dim, k))
        nn.init.normal_(cab[1].weight, 0.0, 0.01)
        nn.init.zeros_(cab[1].bias)
        m.cabecas.cabecas[tarefa] = cab.to(dev)
    m.cabecas.tarefas = tuple(m.cabecas.cabecas)
    return m


def _peso_inverso(y: np.ndarray, k: int) -> torch.Tensor:
    """~ 1/frequencia, a mesma formula do `modelo.pesos_desbalanceamento`; classe ausente = 0."""
    cont = np.bincount(y[y >= 0], minlength=k).astype(np.float32)
    peso = np.where(cont > 0, cont.sum() / np.maximum(cont, 1) / max((cont > 0).sum(), 1), 0)
    return torch.tensor(peso, dtype=torch.float32)


def pesos_v2(alvos: dict[str, np.ndarray]) -> dict[str, torch.Tensor]:
    leg = alvos["legivel"][~np.isnan(alvos["legivel"])]
    pw = np.clip((leg == 0).sum() / max((leg == 1).sum(), 1), 0.05, 20.0) if len(leg) else 1.0
    return {"cena": _peso_inverso(alvos["cena"], len(CENAS_V2)),
            "motivo": _peso_inverso(alvos["motivo"], len(MOTIVOS)),
            "legivel": torch.tensor(float(pw))}


def perda_v2(saida: dict, alvos: dict, pesos: dict) -> torch.Tensor:
    """CE(cena) + BCE(legivel onde ha alvo) + CE(motivo), ignorando ausentes."""
    total = modelo.perda_triagem({"legivel": saida["legivel"]}, {"legivel": alvos["legivel"]},
                                 pos_weight_leg=pesos["legivel"])
    for t in ("cena", "motivo"):
        y = alvos[t]
        if (y >= 0).any():
            total = total + F.cross_entropy(saida[t], y, weight=pesos[t], ignore_index=-1)
    return total


def perda_validacao(logits: dict[str, np.ndarray], alvos: dict[str, np.ndarray]) -> float:
    """Criterio de parada (maior e melhor): -(CE media de cena + BCE media de legivel onde ha
    display), sem pesos de classe e sem motivo."""
    ok = alvos["cena"] >= 0
    z = logits["cena"][ok].astype(np.float64)
    lse = np.log(np.exp(z - z.max(1, keepdims=True)).sum(1)) + z.max(1)
    ce = float(np.mean(lse - z[np.arange(ok.sum()), alvos["cena"][ok]]))
    okl = ~np.isnan(alvos["legivel"])
    zl, yl = logits["legivel"][okl].astype(np.float64), alvos["legivel"][okl].astype(np.float64)
    bce = float(np.mean(np.logaddexp(0.0, zl) - yl * zl))
    return -(ce + bce)


def estagio2_v2(m: modelo.ModeloTriagem, g: torch.Generator, hist: dict,
                cfg: qualidade.Config, sint: qualidade.Sintetico, img_tr: torch.Tensor,
                alvos_tr: dict, img_va: torch.Tensor, alvos_va: dict, y_rep_va: np.ndarray,
                device) -> tuple:
    """Ajuste fino com os rotulos v2 a partir do fim do estagio 1 (modelo ja com
    `adaptar_cabecas`). Mesmo laco do `qualidade.estagio2` (lotes sinteticos intercalados com
    peso cfg.peso_sintetico_2, paciencia/minimo/teto da Config), com a `perda_v2` e parada
    pela `perda_validacao`. Devolve (modelo na melhor epoca, historico)."""
    a_sint, pw_sint = qualidade._pesos_sinteticos(sint, device)
    pesos = {k: v.to(device) for k, v in pesos_v2(alvos_tr).items()}
    a_tr = {k: torch.tensor(v) for k, v in alvos_tr.items()}
    opt = torch.optim.AdamW([
        {"params": m.extrator.parameters(), "lr": cfg.lr_2_extrator},
        {"params": m.cabecas.parameters(), "lr": cfg.lr_2_cabecas},
    ], weight_decay=cfg.weight_decay)
    for k in ("estagio2_perda", "estagio2_val_perda", "estagio2_val_auroc_rota",
              "estagio2_val_auroc_legivel"):
        hist[k] = []
    melhor, melhor_nota, sem_melhora = copy.deepcopy(m.state_dict()), -np.inf, 0
    for _ in range(cfg.epocas_2):
        m.train()
        soma, n = 0.0, 0
        ordem_sint = torch.randperm(len(sint.imagens), generator=g).split(cfg.lote)
        for j, idx in enumerate(torch.randperm(len(img_tr), generator=g).split(cfg.lote)):
            opt.zero_grad()
            saida = m(qualidade._entrada(img_tr[idx], device, cfg, g))
            perda = perda_v2(saida, {k: v[idx].to(device) for k, v in a_tr.items()}, pesos)
            js = ordem_sint[j % len(ordem_sint)]
            s_sint = m(qualidade._entrada(sint.imagens[js], device, cfg, g))
            perda = perda + cfg.peso_sintetico_2 * modelo.perda_triagem(
                {"defeitos": s_sint["defeitos"]}, {"defeitos": a_sint["defeitos"][js].to(device)},
                pos_weight=pw_sint)
            perda.backward()
            opt.step()
            soma += perda.item() * len(idx)
            n += len(idx)
        hist["estagio2_perda"].append(soma / n)
        lg = qualidade.prever(m, img_va, device)
        nota = perda_validacao(lg, alvos_va)
        sc = scores_v2(lg)
        hist["estagio2_val_perda"].append(-nota)
        hist["estagio2_val_auroc_rota"].append(float(roc_auc_score(y_rep_va, sc["p_reprovar"])))
        okl = ~np.isnan(alvos_va["legivel"])
        hist["estagio2_val_auroc_legivel"].append(
            float(roc_auc_score(alvos_va["legivel"][okl].astype(int), sc["p_legivel"][okl])))
        if nota > melhor_nota:
            melhor, melhor_nota, sem_melhora = copy.deepcopy(m.state_dict()), nota, 0
        else:
            sem_melhora += 1
            if sem_melhora >= cfg.paciencia and len(hist["estagio2_perda"]) >= cfg.min_epocas_2:
                break
    m.load_state_dict(melhor)
    hist["melhor_epoca_2"] = int(np.argmin(hist["estagio2_val_perda"])) + 1
    hist["melhor_val_perda"] = -melhor_nota
    return m.eval(), hist


# ---------------------------------------------------------------- scores


def scores_v2(logits: dict[str, np.ndarray]) -> dict[str, np.ndarray]:
    p_cena = softmax(logits["cena"].astype(np.float64), axis=1)
    p_sem = p_cena[:, SEM_DISPLAY]
    p_leg = expit(logits["legivel"].astype(np.float64))
    out = {"p_cena": p_cena, "p_legivel": p_leg,
           "p_reprovar": p_sem + (1 - p_sem) * (1 - p_leg)}
    if "motivo" in logits:
        out["p_motivo"] = softmax(logits["motivo"].astype(np.float64), axis=1)
    return out


def scores_v1(logits: dict[str, np.ndarray], t_legivel: float, t_cena: float) -> dict:
    """qualidade@v1 nas classes novas. Rota = p_ilegivel = 1 - sigmoid(z / T), o score que a
    politica do v1 usa (no Lab 2 sem_display ja era legivel = 0, entao p_ilegivel cobre as duas
    causas). `p_reprovar_composto` aplica a formula da v2 as saidas do v1 (sensibilidade).
    Cena: p(sem_display) = p(ocorrencia) + p(nao_medidor). Motivo: os 4 defeitos sinteticos
    mapeados (DEFEITO_V1_PARA_MOTIVO), na ordem de MOTIVOS."""
    p4 = softmax(logits["cena"].astype(np.float64) / t_cena, axis=1)
    p_cena = np.zeros((len(p4), len(CENAS_V2)))
    for i, c in enumerate(qualidade.CENAS):
        p_cena[:, CENAS_V2.index(CENA_V1_PARA_V2[c])] += p4[:, i]
    p_leg = expit(logits["legivel"].astype(np.float64) / t_legivel)
    p_sem = p_cena[:, SEM_DISPLAY]
    inv = {v: k for k, v in DEFEITO_V1_PARA_MOTIVO.items()}
    d = logits["defeitos"][:, [qualidade.DEFEITOS.index(inv[m]) for m in MOTIVOS]]
    return {"p_cena": p_cena, "p_legivel": p_leg, "p_reprovar": 1 - p_leg,
            "p_reprovar_composto": p_sem + (1 - p_sem) * (1 - p_leg),
            "p_motivo": expit(d.astype(np.float64))}


# ---------------------------------------------------------------- metricas ponderadas


def auroc_ponderado(y: np.ndarray, s: np.ndarray, w: np.ndarray | None = None) -> float:
    y = np.asarray(y).astype(int)
    if y.min() == y.max():
        return float("nan")
    return float(roc_auc_score(y, s, sample_weight=w))


def filas(y: np.ndarray, pred: np.ndarray, w: np.ndarray) -> dict[str, float]:
    """Precisao e recall das duas filas (1 = sugere reprovar, 0 = confirmar leitura) e a
    cobertura da fila de reprovar, ponderadas por w."""
    y, pred = np.asarray(y).astype(bool), np.asarray(pred).astype(bool)

    def razao(a, b):
        return float(a / b) if b > 0 else float("nan")

    return {
        "reprovar_precisao": razao(w[y & pred].sum(), w[pred].sum()),
        "reprovar_recall": razao(w[y & pred].sum(), w[y].sum()),
        "confirmar_precisao": razao(w[~y & ~pred].sum(), w[~pred].sum()),
        "confirmar_recall": razao(w[~y & ~pred].sum(), w[~y].sum()),
        "cobertura_reprovar": razao(w[pred].sum(), w.sum()),
    }


def limiar_precisao(s: np.ndarray, y: np.ndarray, w: np.ndarray, alvo: float) -> float | None:
    """Maior recall da fila de reprovar com precisao ponderada >= alvo (s >= limiar). O limiar
    e um score observado; None se nenhum corte atinge o alvo."""
    ordem = np.argsort(-s, kind="stable")
    s_o, y_o, w_o = s[ordem], y[ordem].astype(bool), w[ordem]
    acum_tp, acum = np.cumsum(w_o * y_o), np.cumsum(w_o)
    # so cortes entre scores distintos (empates entram juntos)
    fim = np.r_[np.flatnonzero(np.diff(s_o) != 0), len(s_o) - 1]
    ok = fim[acum_tp[fim] / acum[fim] >= alvo]
    return None if len(ok) == 0 else float(s_o[ok.max()])


def limiar_youden(s: np.ndarray, y: np.ndarray, w: np.ndarray) -> float:
    """Corte que maximiza TPR - FPR ponderados (acuracia balanceada) da fila de reprovar."""
    ordem = np.argsort(-s, kind="stable")
    s_o, y_o, w_o = s[ordem], y[ordem].astype(bool), w[ordem]
    tpr = np.cumsum(w_o * y_o) / (w_o * y_o).sum()
    fpr = np.cumsum(w_o * ~y_o) / (w_o * ~y_o).sum()
    fim = np.r_[np.flatnonzero(np.diff(s_o) != 0), len(s_o) - 1]
    return float(s_o[fim[np.argmax(tpr[fim] - fpr[fim])]])


def precisao_por_cobertura(s: np.ndarray, y: np.ndarray, w: np.ndarray,
                           coberturas: np.ndarray) -> np.ndarray:
    """Precisao ponderada da fila de reprovar quando ela leva a fracao `c` (do peso) de maior
    score; cada ponto inclui a primeira foto que alcanca c."""
    ordem = np.argsort(-s, kind="stable")
    y_o, w_o = y[ordem].astype(bool), w[ordem]
    frac = np.cumsum(w_o) / w_o.sum()
    prec = np.cumsum(w_o * y_o) / np.cumsum(w_o)
    i = np.minimum(np.searchsorted(frac, coberturas - 1e-12), len(frac) - 1)
    return prec[i]


def acuracia_topk(p: np.ndarray, y: np.ndarray, w: np.ndarray, k: int) -> float:
    topk = np.argsort(-p, axis=1)[:, :k]
    acerto = (topk == y[:, None]).any(1)
    return float((w * acerto).sum() / w.sum())


def reamostras_estratificadas(estrato: np.ndarray, n: int, semente: int):
    """Gerador de indices de bootstrap por foto, reamostrando dentro de cada estrato (as
    celulas do peso amostral: o peso de cada foto continua valido na reamostra)."""
    rng = np.random.default_rng(semente)
    grupos = [np.flatnonzero(estrato == v) for v in np.unique(estrato)]
    for _ in range(n):
        yield np.concatenate([g[rng.integers(0, len(g), len(g))] for g in grupos])


def ic95(xs) -> list[float]:
    xs = np.asarray([x for x in xs if not np.isnan(x)])
    return [float(np.percentile(xs, 2.5)), float(np.percentile(xs, 97.5))]
