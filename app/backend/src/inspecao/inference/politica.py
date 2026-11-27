"""Politica de decisao a partir dos scores do detector. Versionada.

v0 (marco M3): nao existe sinal calibrado. Tudo vai para a fila humana.

v1 (marco M5): calibrada sobre `heuristica@v1`. So auto-rejeita; `limiar_aprova`
continua desativado ate haver rotulos suficientes para medir o erro de
auto-aprovacao (plano 04, secao 5.1: cerca de 600 auto-aprovadas rotuladas com
zero erro). A escolha do limiar esta em ml/reports/heuristicas.md.

v2 (marco M7): calibrada sobre `qualidade@v1` (modelo ONNX). Decide so pela chave
`ilegivel` (1 - P(legivel) calibrada); as 5 classes de defeito do modelo sao so
informativas (rotulo humano de defeito com kappa baixo). Limiar escolhido na validacao
por predicao seletiva com zero falso positivo: ml/reports/<rodada>/ do M7.

v3 (solucao v2): para `qualidade@v2`. Ninguem e aprovado nem reprovado pela maquina: a
politica so SUGERE a fila da leitura na fila humana (`sugerir`), pelo score
`p_reprovar = p_sem_display + (1 - p_sem_display) * (1 - p_legivel)`, modo rigoroso:
`sugere_reprovar` (>= limiar_rejeita), `atencao` (>= limiar_atencao) e `confirmar_leitura`.
Os limiares, a rodada e o sha256 do .onnx vem do contrato `qualidade@v2.json`
(`do_contrato`): o artefato novo nao exige mudanca de codigo, e cada sugestao grava no
historico a rodada e os limiares que a produziram. As versoes anteriores tambem passam a so
sugerir: REJEITAR -> sugere_reprovar, HUMANO -> atencao, SEGUIR -> confirmar_leitura.

Toda versao fica registrada em POLITICAS: `recalcular_decisao` recebe a versao
pelo nome, e o historico de status guarda qual versao decidiu cada leitura.
"""

import dataclasses
import math
import re
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from inspecao.enums import FilaSugerida

# As 5 classes de qualidade (plano 04, secao 1.1). p_ruim e o maior score entre
# elas; outras chaves da saida do detector (ex.: `sinais`) nao entram na decisao.
CLASSES: tuple[str, ...] = (
    "fora_de_foco",
    "glare",
    "tampa_suja",
    "enquadramento_incorreto",
    "display_apagado",
)


class Decisao(StrEnum):
    """Saida antiga das politicas v0-v2. Nao decide mais nada: vira fila sugerida
    (`FILA_DA_DECISAO`) e toda leitura vai para a fila humana."""

    REJEITAR = "rejeitar"
    SEGUIR = "seguir"
    HUMANO = "humano"


FILA_DA_DECISAO: dict[Decisao, FilaSugerida] = {
    Decisao.REJEITAR: FilaSugerida.SUGERE_REPROVAR,
    Decisao.HUMANO: FilaSugerida.ATENCAO,
    Decisao.SEGUIR: FilaSugerida.CONFIRMAR_LEITURA,
}

# Classes de defeito da heuristica e do qualidade@v1 -> motivo v2.2 (o mesmo mapeamento de
# `enums.MOTIVO_REPROVACAO_PARA_ANALISTA`), para sugerir motivo tambem sem o qualidade@v2.
MOTIVO_DA_CLASSE: dict[str, str] = {
    "glare": "reflexo",
    "fora_de_foco": "foco",
    "tampa_suja": "obstrucao",
    "enquadramento_incorreto": "distancia",
    "display_apagado": "display_apagado",
}


@dataclass(frozen=True, slots=True)
class Sugestao:
    """O que a politica sugere para uma leitura triada. `motivo`: ate 2 motivos v2.2 com a
    probabilidade, do mais provavel para o menos; `cena`: a cena mais provavel."""

    fila: FilaSugerida
    p_reprovar: float | None
    motivo: tuple[dict[str, Any], ...] = ()
    # Vocabulario da cena e o do detector da politica (v1: 4 cenas; v2: 3).
    cena: str | None = None
    # Quem sugeriu: a escala de p_reprovar e o vocabulario de cena sao os desta politica.
    politica: str | None = None
    rodada: str | None = None


def _top2(scores: Mapping[str, float]) -> tuple[dict[str, Any], ...]:
    ordem = sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))[:2]
    return tuple({"motivo": m, "p": float(p)} for m, p in ordem)


def motivo_e_cena(saida: Mapping[str, Any]) -> tuple[tuple[dict[str, Any], ...], str | None]:
    """Top-2 de motivo (v2.2) e a cena mais provavel a partir da saida do detector.

    qualidade@v2: `motivo` (4 probabilidades, softmax). Heuristica e qualidade@v1: as 5
    classes de defeito, traduzidas por `MOTIVO_DA_CLASSE` (scores independentes, servem so
    de ordem). Sem nada disso (detector nulo): sem motivo."""
    motivo = saida.get("motivo")
    if isinstance(motivo, Mapping) and motivo:
        top = _top2({str(k): float(v) for k, v in motivo.items()})
    else:
        classes = {
            MOTIVO_DA_CLASSE[c]: float(saida[c])
            for c in MOTIVO_DA_CLASSE
            if isinstance(saida.get(c), int | float)
        }
        top = _top2(classes) if classes else ()
    cena = saida.get("cena")
    prevista = (
        max(cena.items(), key=lambda kv: (float(kv[1]), kv[0]))[0]
        if isinstance(cena, Mapping) and cena
        else None
    )
    return top, prevista


@dataclass(frozen=True, slots=True)
class Politica:
    versao: str
    # Detector cujos scores os limiares interpretam. None = qualquer um (so faz
    # sentido sem limiar). Limiar de um detector aplicado a outro e erro silencioso.
    modelo: str | None = None
    limiar_rejeita: float | None = None  # None = nunca auto-rejeita
    limiar_aprova: float | None = None  # None = nunca auto-aprova (padrao ate M8)
    # Chaves da saida do detector que entram em p_ruim (o maior score entre elas).
    chaves: tuple[str, ...] = CLASSES
    # Rodada de treino (ml/reports/<rodada>/) e sha256 do .onnx exportado que esta politica
    # calibrou. So para detector treinado: o DetectorOnnx recusa contrato de outra rodada ou
    # outro arquivo (outra semente da mesma rodada muda o sha).
    rodada: str | None = None
    onnx_sha256: str | None = None
    # Lotes que treinaram, validaram ou calibraram a politica (e o detector dela). Entram em
    # `ativacoes_politica.lotes_anteriores` mesmo que nao estejam no banco na ativacao: o
    # falso positivo da politica nunca e medido neles (`auditoria.registrar_ativacao`).
    lotes_de_calibracao: tuple[str, ...] = ()
    # Entre limiar_atencao e limiar_rejeita: fila `atencao`; abaixo: `confirmar_leitura`.
    # None (v0-v2): a fila sai do mapeamento da decisao antiga (FILA_DA_DECISAO).
    limiar_atencao: float | None = None
    # Limiares, rodada e sha256 lidos do contrato do .onnx (`vincular_contrato`), e nao
    # escritos aqui. A politica registrada e so o molde: sem contrato carregado no processo,
    # `politica_para`/`obter` recusam.
    do_contrato: bool = False

    def decidir(self, saida: Mapping[str, Any]) -> tuple[Decisao, float | None]:
        """Devolve (decisao, p_ruim). p_ruim = maior score entre as `chaves` presentes."""
        valores = [float(saida[c]) for c in self.chaves if c in saida]
        if not valores:
            return Decisao.HUMANO, None
        p_ruim = max(valores)
        if self.limiar_rejeita is not None and p_ruim >= self.limiar_rejeita:
            return Decisao.REJEITAR, p_ruim
        if self.limiar_aprova is not None and p_ruim <= self.limiar_aprova:
            return Decisao.SEGUIR, p_ruim
        return Decisao.HUMANO, p_ruim

    def sugerir(self, saida: Mapping[str, Any]) -> Sugestao:
        """A fila sugerida para a leitura (nunca uma decisao), com motivo e cena.

        p_reprovar e o score que a politica le (`chaves`): `p_reprovar` na v3, o p_ruim das
        anteriores. Sem score: `atencao`."""
        decisao, p = self.decidir(saida)
        motivo, cena = motivo_e_cena(saida)
        if p is None or decisao is Decisao.REJEITAR or self.limiar_atencao is None:
            fila = FILA_DA_DECISAO[decisao]
        elif p >= self.limiar_atencao:
            fila = FilaSugerida.ATENCAO
        else:
            fila = FilaSugerida.CONFIRMAR_LEITURA
        return Sugestao(
            fila=fila,
            p_reprovar=p,
            motivo=motivo,
            cena=cena,
            politica=self.versao,
            rodada=self.rodada,
        )

    def aceita(self, modelo: str) -> bool:
        return self.modelo is None or self.modelo == modelo


# Versao publicada e imutavel: o historico de status grava o nome da versao que
# decidiu. Limiar novo = Politica nova (proximo numero livre), nunca edicao destas.
# Os 4 lotes da "Base cliente". A v1 foi calibrada neles (Lab 2 e a inspecao das 200 do M5
# sorteiam nos 4); a v2 usa o split temporal do M7 (`ml/src/mlinsp/particao.py`,
# SPLIT_POR_LOTE): treino 200526 e 210526, validacao 220526, teste 030726, e a inspecao das
# 355 (calibracao da ativacao) cai nos 4.
LOTES_DA_BASE = (
    "PSP_EXTRATLEITIMPL_200526_0352",
    "PSP_EXTRATLEITIMPL_210526_0335",
    "PSP_EXTRATLEITIMPL_220526_0408",
    "PSP_EXTRATLEITIMPL_030726_0121",
)
POLITICA_V0 = Politica(versao="politica@v0")
POLITICA_V1 = Politica(
    versao="politica@v1",
    modelo="heuristica@v1",
    limiar_rejeita=0.85,
    lotes_de_calibracao=LOTES_DA_BASE,
)
# Rodada 20261016-213656, semente 0: menor p_ilegivel rejeitado corretamente acima da foto
# lida mais alta da validacao (0,9613), 0,97527, arredondado para cima em 3 casas. Os mesmos
# valores estao em ml/artifacts/qualidade@v1.json (e na copia em ml/reports/<rodada>/).
POLITICA_V2 = Politica(
    versao="politica@v2",
    modelo="qualidade@v1",
    limiar_rejeita=0.976,
    chaves=("ilegivel",),
    rodada="20261016-213656",
    onnx_sha256="ab653b59e90e5e8e16637bc5ead99f1beac988df693291f724459b8e53304b72",
    lotes_de_calibracao=LOTES_DA_BASE,
)

# Molde da v3: os limiares, a rodada e o sha256 chegam com o artefato
# (ml/artifacts/qualidade@v2.json) e sao lidos de la por `vincular_contrato`. Nenhum valor
# do artefato e escrito aqui.
POLITICA_V3 = Politica(
    versao="politica@v3",
    modelo="qualidade@v2",
    chaves=("p_reprovar",),
    lotes_de_calibracao=LOTES_DA_BASE,
    do_contrato=True,
)

POLITICAS: dict[str, Politica] = {
    p.versao: p for p in (POLITICA_V0, POLITICA_V1, POLITICA_V2, POLITICA_V3)
}
POLITICA_ATUAL = POLITICA_V1
# Politica que o worker usa para cada detector. Unica fonte: o worker resolve por aqui, e
# detector fora da tabela e erro (cair em v0 em silencio mandaria tudo para `atencao`).
POLITICA_DO_DETECTOR: dict[str, Politica] = {
    "nulo@v0": POLITICA_V0,
    "heuristica@v1": POLITICA_V1,
    "qualidade@v1": POLITICA_V2,
    "qualidade@v2": POLITICA_V3,
}
TOLERANCIA_LIMIAR = 1e-9

# Politicas `do_contrato` ja vinculadas ao contrato carregado neste processo (versao ->
# politica com limiares). Preenchido por `vincular_contrato`, no carregamento do detector.
_VINCULADAS: dict[str, Politica] = {}

# O que a v3 sabe calcular: o DetectorOnnx so implementa esta formula, nesta ordem de saidas.
CENAS_V2: tuple[str, ...] = ("digital", "eletromecanico", "sem_display")
MOTIVOS_V2: tuple[str, ...] = ("reflexo", "foco", "obstrucao", "distancia")
DECISAO_V2: dict[str, str] = {
    "score": "p_reprovar",
    "formula": "p_sem_display + (1 - p_sem_display) * (1 - sigmoid(legivel))",
    "modo": "rigoroso",
}


def _vinculada(politica: Politica) -> Politica:
    if not politica.do_contrato:
        return politica
    try:
        return _VINCULADAS[politica.versao]
    except KeyError:
        raise LookupError(
            f"{politica.versao} le limiares do contrato de {politica.modelo} "
            f"({politica.modelo}.json), que nao foi carregado neste processo "
            "(DETECTOR_QUALIDADE=onnx e MODELO_QUALIDADE_PATH apontando o .onnx dele)"
        ) from None


def politica_para(modelo: str) -> Politica:
    try:
        politica = POLITICA_DO_DETECTOR[modelo]
    except KeyError:
        raise LookupError(
            f"detector {modelo!r} sem politica registrada em POLITICA_DO_DETECTOR"
        ) from None
    return _vinculada(politica)


def _numero(valor: Any) -> bool:
    return isinstance(valor, int | float) and not isinstance(valor, bool) and math.isfinite(valor)


def vincular_contrato(politica: Politica, contrato: Mapping[str, Any]) -> Politica:
    """Confere a coerencia do contrato de um detector `do_contrato` e devolve a politica com
    os limiares, a rodada e o sha256 dele (registrada em `_VINCULADAS`).

    Recusa (RuntimeError) o contrato que o codigo nao sabe aplicar: saidas fora da ordem de
    `CENAS_V2`/`MOTIVOS_V2`, formula ou modo diferentes de `DECISAO_V2`, `limiar_aprova`
    preenchido (a maquina nunca aprova), limiares fora de 0 < atencao < rejeita <= 1,
    temperatura nao positiva, rodada vazia ou sha256 malformado. Outro contrato da mesma
    versao no mesmo processo tambem e recusado: o historico grava a versao da politica, e
    duas calibracoes sob o mesmo nome no mesmo worker nao se separariam."""
    erros: list[str] = []
    saidas = contrato.get("saidas") or {}
    if tuple(saidas.get("cena") or ()) != CENAS_V2:
        erros.append(f"saidas.cena {saidas.get('cena')!r} != {list(CENAS_V2)!r}")
    if tuple(saidas.get("motivo") or ()) != MOTIVOS_V2:
        erros.append(f"saidas.motivo {saidas.get('motivo')!r} != {list(MOTIVOS_V2)!r}")
    if contrato.get("decisao") != DECISAO_V2:
        erros.append(f"decisao {contrato.get('decisao')!r} != {DECISAO_V2!r}")
    if contrato.get("limiar_aprova") is not None:
        erros.append("limiar_aprova preenchido: a maquina nao aprova (solucao v2)")
    rejeita, atencao = contrato.get("limiar_rejeita"), contrato.get("limiar_atencao")
    if not (_numero(rejeita) and _numero(atencao) and 0 < atencao < rejeita <= 1):
        erros.append(
            f"limiares fora de 0 < limiar_atencao < limiar_rejeita <= 1 "
            f"(atencao {atencao!r}, rejeita {rejeita!r})"
        )
    for campo in ("temperatura_legivel", "temperatura_cena"):
        if not (_numero(contrato.get(campo)) and contrato[campo] > 0):
            erros.append(f"{campo} {contrato.get(campo)!r} nao e um numero positivo")
    rodada = contrato.get("rodada")
    if not (isinstance(rodada, str) and rodada.strip()):
        erros.append(f"rodada {rodada!r} vazia")
    sha = contrato.get("onnx_sha256")
    if not (isinstance(sha, str) and re.fullmatch(r"[0-9a-f]{64}", sha)):
        erros.append(f"onnx_sha256 {sha!r} nao e um sha256 hexadecimal")
    if erros:
        raise RuntimeError(
            f"contrato de {contrato.get('versao')} incoerente para {politica.versao}: "
            + "; ".join(erros)
        )
    vinculada = dataclasses.replace(
        politica,
        limiar_rejeita=float(rejeita),
        limiar_atencao=float(atencao),
        rodada=rodada,
        onnx_sha256=sha,
    )
    anterior = _VINCULADAS.get(politica.versao)
    if anterior is not None and anterior != vinculada:
        raise RuntimeError(
            f"{politica.versao} ja foi vinculada neste processo a outro contrato "
            f"(rodada {anterior.rodada}, sha {anterior.onnx_sha256[:12]}); reinicie o processo"
        )
    _VINCULADAS[politica.versao] = vinculada
    return vinculada


def validar_contrato_onnx(contrato: Mapping[str, Any]) -> Politica:
    """Confere o json de um modelo exportado (`<versao>.json`) contra a politica registrada
    para a versao que ele declara. Devolve a politica; levanta RuntimeError na divergencia.

    Sem isso, exportar outra rodada (ou outra semente) com o mesmo nome faria o worker
    aplicar o limiar de um modelo a outro e gravar os dois sob o mesmo nome em
    `resultados_inferencia.modelo`. Rodada nova = versao nova do detector com a politica
    nova dela registrada aqui. Politica `do_contrato` (a v3, do qualidade@v2): os limiares,
    a rodada e o sha256 vem do proprio contrato, conferidos por `vincular_contrato`.
    """
    versao = contrato.get("versao")
    politica = POLITICA_DO_DETECTOR.get(versao)
    if politica is not None and politica.do_contrato:
        return vincular_contrato(politica, contrato)
    if politica is None or politica.rodada is None:
        raise RuntimeError(
            f"contrato do modelo declara versao {versao!r}, sem politica calibrada para modelo "
            "treinado em POLITICA_DO_DETECTOR"
        )
    limiar = contrato.get("limiar_rejeita")
    divergencias = [
        f"{campo}: contrato {contrato.get(campo)!r} != politica {esperado!r}"
        for campo, esperado in (
            ("rodada", politica.rodada),
            ("onnx_sha256", politica.onnx_sha256),
        )
        if contrato.get(campo) != esperado
    ]
    if not (
        isinstance(limiar, int | float)
        and politica.limiar_rejeita is not None
        and math.isclose(limiar, politica.limiar_rejeita, rel_tol=0, abs_tol=TOLERANCIA_LIMIAR)
    ):
        divergencias.append(
            f"limiar_rejeita: contrato {limiar!r} != politica {politica.limiar_rejeita!r}"
        )
    if divergencias:
        raise RuntimeError(
            f"contrato de {versao} nao e o modelo que {politica.versao} calibrou ("
            + "; ".join(divergencias)
            + "). Rodada nova exige versao nova do detector e politica nova."
        )
    return politica


def numero_da_versao(versao: str | None) -> int | None:
    """`politica@v10` -> 10 (a ordem das versoes e numerica: v10 vem depois de v9)."""
    achado = re.fullmatch(r".*@v(\d+)", versao or "")
    return int(achado.group(1)) if achado else None


def ordem_da_versao(versao: str | None) -> tuple:
    """Chave de ordenacao: da versao mais nova para a mais antiga, sem versao no fim."""
    n = numero_da_versao(versao)
    return (n is None, -(n or 0), versao or "")


def obter(versao: str) -> Politica:
    try:
        politica = POLITICAS[versao]
    except KeyError:
        raise LookupError(f"politica {versao!r} nao existe; versoes: {sorted(POLITICAS)}") from None
    return _vinculada(politica)
