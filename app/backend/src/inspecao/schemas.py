"""Modelos Pydantic da API. Os tipos do frontend sao gerados a partir do OpenAPI."""

from datetime import date, datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, model_validator

from inspecao.enums import (
    MOTIVO_ANALISTA_PARA_REPROVACAO,
    MOTIVO_REPROVACAO_PARA_ANALISTA,
    Cena,
    CenaPrevista,
    DecisaoHumana,
    Defeito,
    FilaSugerida,
    MotivoAnalista,
    MotivoReprovacao,
    Papel,
    RodadaRotulagem,
    Severidade,
    StatusLote,
    TipoInconsistencia,
)


class _ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ------------------------------------------------------------------- auth


class LoginIn(BaseModel):
    email: EmailStr
    senha: str = Field(min_length=1, max_length=200)


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int


class UsuarioOut(_ORM):
    id: int
    nome: str
    email: str
    papel: Papel
    ativo: bool
    precisa_trocar_senha: bool = False
    criado_em: datetime
    ultimo_acesso: datetime | None = Field(
        default=None, description="ultimo login (so na lista de usuarios do admin)"
    )


class UsuarioNomeOut(BaseModel):
    id: int
    nome: str
    papel: Papel | None = Field(default=None, description="so para o admin")
    ativo: bool | None = Field(default=None, description="so para o admin")


class TrocarSenhaIn(BaseModel):
    senha_atual: str
    senha_nova: str = Field(min_length=10, max_length=200)


class UsuarioIn(BaseModel):
    nome: str = Field(min_length=1, max_length=120)
    email: EmailStr
    senha_inicial: str = Field(min_length=10, max_length=200)
    papel: Papel = Papel.AUDITOR


class UsuarioPatch(BaseModel):
    nome: str | None = Field(default=None, min_length=1, max_length=120)
    papel: Papel | None = None
    ativo: bool | None = None
    resetar_senha: str | None = Field(default=None, min_length=10, max_length=200)


# ---------------------------------------------------------------- dominio


class PrazoLoteOut(BaseModel):
    """Prazo D+1 do lote, a mesma regra do painel de operacao (hipotese a confirmar)."""

    status: Literal["ok", "atencao", "atrasado", "sem_pendencia", "sem_data"]
    prazo_em: datetime | None


class LoteOut(_ORM):
    id: int
    nome: str
    data_extracao: datetime | None
    hora_extracao: str | None = None
    csv_nome: str
    total_linhas: int
    total_fotos_disco: int
    ingerido_em: datetime
    por_status: dict[str, int] = Field(default_factory=dict)
    status_processamento: StatusLote = StatusLote.CONCLUIDO
    erro_resumido: str | None = None
    contagens: dict[str, Any] | None = Field(
        default=None,
        description="resultado da ingestao: leituras, medidores, fotos, fotos_orfas, "
        "fotos_ausentes (nomes distintos de foto citados no CSV sem arquivo no lote), sem_foto, "
        "para_triagem, quarentena_por_severidade, quarentena_por_tipo",
    )
    importado_por_nome: str | None = None
    importado_em: datetime | None = None
    total_leituras: int = 0
    pendentes: int = Field(0, description="leituras na fila humana")
    pendentes_por_fila: dict[str, int] = Field(
        default_factory=dict, description="fila sugerida -> pendentes; `outras` = sem sugestao"
    )
    em_processamento: int = Field(0, description="leituras ainda na ingestao ou na triagem")
    decididas: int = 0
    pct_concluido: float | None = Field(None, description="decididas / total de leituras")
    prazo: PrazoLoteOut | None = None


class ProgressoLoteOut(BaseModel):
    """Triagem do lote: leituras ainda com a maquina (pendentes) e as que ja sairam dela."""

    total: int
    triagem_pendente: int
    triagem_concluida: int


class JobDetalheOut(_ORM):
    id: int
    tipo: str
    status: str
    payload: dict[str, Any]
    tentativas: int
    max_tentativas: int
    agendado_para: datetime
    criado_em: datetime
    iniciado_em: datetime | None
    concluido_em: datetime | None
    erro_resumido: str | None = None
    lote: str | None = None
    progresso: ProgressoLoteOut | None = None


class QuarentenaTipoLoteOut(BaseModel):
    tipo: str
    severidade: Severidade
    pendentes: int
    resolvidos: int


class PerdasReprocessamentoOut(BaseModel):
    """Trabalho humano que o reprocessamento apagaria. Qualquer um > 0: recusado."""

    revisoes: int
    auditorias: int
    rotulos: int
    quarentena_resolvida: int


class LoteDetalheOut(LoteOut):
    quarentena: list[QuarentenaTipoLoteOut] = Field(default_factory=list)
    perdas_reprocessamento: PerdasReprocessamentoOut
    pode_reprocessar: bool
    arquivos_no_servidor: bool
    ultimo_job: JobDetalheOut | None = None


class UploadLoteOut(BaseModel):
    lote: str
    lote_id: int
    job_id: int
    leituras: int
    fotos: int


class NotaPlanilhaOut(BaseModel):
    codigo: str
    descricao: str
    exige_foto: bool


class NotaAlteradaOut(BaseModel):
    codigo: str
    descricao_antes: str
    descricao: str
    exige_foto_antes: bool
    exige_foto: bool


class PreviaPlanilhaNotasOut(BaseModel):
    """Diferenca entre a planilha enviada e o banco. Codigo do banco ausente da planilha NAO
    e apagado (leituras antigas o citam)."""

    total_planilha: int
    novos: list[NotaPlanilhaOut]
    alterados: list[NotaAlteradaOut]
    sem_mudanca: int
    ausentes_na_planilha: list[str]
    aplicado: bool


class NotaOut(_ORM):
    codigo: str
    descricao: str
    exige_foto: bool
    cena_esperada: str | None


class FotoOut(_ORM):
    id: int
    nome_arquivo: str
    sequencia: int
    principal: bool
    largura: int | None
    altura: int | None
    bytes: int
    url: str


class HistoricoOut(_ORM):
    status: str
    ator: str
    confianca: float | None
    detalhe: dict[str, Any] | None
    criado_em: datetime


class InferenciaOut(_ORM):
    modelo: str
    saida: dict[str, Any]
    latencia_ms: int | None
    criado_em: datetime


class QuarentenaOut(_ORM):
    id: int
    lote_id: int
    leitura_id: int | None
    foto_id: int | None
    tipo: str
    severidade: str
    detalhe: dict[str, Any] | None
    resolvido: bool
    resolvido_por: str | None
    resolvido_em: datetime | None
    criado_em: datetime
    # Leva B, so na listagem da quarentena (a API preenche; nulo/vazio nos demais usos).
    resolvido_por_nome: str | None = Field(default=None, description="nome de quem resolveu")
    lote: str | None = None
    medidores: list[str] = Field(default_factory=list)


class RevisaoOut(_ORM):
    id: int
    usuario_id: int
    decisao: DecisaoHumana
    motivo: MotivoReprovacao | None
    observacao: str | None
    criado_em: datetime
    # Solucao v2. Opcionais no esquema para o front atual (que monta RevisaoOut nos testes)
    # continuar compilando; a API sempre preenche.
    em_lote: bool | None = None
    fila_sugerida: FilaSugerida | None = None
    motivo_analista: MotivoAnalista | None = Field(
        default=None, description="o motivo gravado no vocabulario v2.2"
    )
    politica_sugestao: str | None = Field(
        default=None, description="politica que sugeria a fila quando o analista decidiu"
    )
    rodada_sugestao: str | None = None
    tempo_decisao_ms: int | None = Field(default=None, description="tempo medido na tela, ms")

    @model_validator(mode="after")
    def _motivo_v22(self) -> "RevisaoOut":
        if self.motivo is not None:
            self.motivo_analista = MOTIVO_REPROVACAO_PARA_ANALISTA[self.motivo]
        return self


class MotivoSugeridoOut(BaseModel):
    """Um dos 2 motivos (v2.2) mais provaveis segundo a maquina, com a probabilidade."""

    motivo: MotivoAnalista
    p: float


class LeituraResumoOut(BaseModel):
    id: int
    lote: str
    linha_csv: int
    medidores: list[str]
    posicao_lida: int | None
    nota_codigo: str | None
    status_atual: str
    foto_principal: FotoOut | None
    reservado_por: int | None
    reservado_ate: datetime | None
    criado_em: datetime
    # Sugestao da maquina (solucao v2). So sugere: quem decide e o analista.
    fila_sugerida: FilaSugerida | None = None
    p_reprovar: float | None = None
    motivo_sugerido: list[MotivoSugeridoOut] | None = None
    cena_prevista: str | None = Field(
        default=None,
        description="no vocabulario do detector de `politica_sugestao` (v1: 4 cenas; v3: "
        "digital, eletromecanico, sem_display)",
    )
    politica_sugestao: str | None = Field(
        default=None,
        description="politica da sugestao vigente: p_reprovar so se compara dentro dela",
    )
    rodada_sugestao: str | None = None
    motivo_com_significado: bool | None = Field(
        default=None,
        description="se `motivo_sugerido` tem significado (inspecao.motivo_sugerido): na v3, "
        "so foto com display em sugere_reprovar ou atencao; nas legadas, sempre. Nulo sem "
        "sugestao ou com a sugestao oculta",
    )


class LeituraOut(LeituraResumoOut):
    nota: NotaOut | None
    fotos: list[FotoOut]
    historico: list[HistoricoOut]
    inferencias: list[InferenciaOut]
    quarentena: list[QuarentenaOut]
    revisoes: list[RevisaoOut]


class Pagina[T](BaseModel):
    itens: list[T]
    total: int
    pagina: int
    por_pagina: int


class _MotivoIn(BaseModel):
    """Motivo de reprovacao na entrada: `motivo` no enum gravado (o que o front atual envia)
    ou `motivo_analista` no vocabulario v2.2 (`reflexo`, `foco`, `obstrucao`, `distancia`,
    `display_apagado`, `outro`). O v2.2 e traduzido para `motivo` aqui
    (`enums.MOTIVO_ANALISTA_PARA_REPROVACAO`): depois da validacao, `motivo` vale sempre."""

    motivo: MotivoReprovacao | None = None
    motivo_analista: MotivoAnalista | None = None

    @model_validator(mode="after")
    def _traduzir_motivo(self):
        if self.motivo_analista is None:
            return self
        traduzido = MOTIVO_ANALISTA_PARA_REPROVACAO[self.motivo_analista]
        if self.motivo is not None and self.motivo is not traduzido:
            raise ValueError("motivo e motivo_analista divergentes")
        self.motivo = traduzido
        return self


class DecisaoIn(_MotivoIn):
    decisao: DecisaoHumana
    observacao: str | None = Field(default=None, max_length=2000)


# Limites do tempo de decisao (painel de operacao). Fora deles o tempo grava NULO ("nao
# medido"): nunca e cortado para um valor, so deixa de contar. A decisao entra sempre.
MIN_UNITARIA_MS = 1_000  # abaixo de 1 s uma a uma nao e conferencia (tecla repetida)
MAX_POR_FOTO_MS = 120_000  # acima de 2 min por foto, ausencia e nao decisao
MIN_LOTE_POR_FOTO_MS = 200  # abaixo de 0,2 s por foto o lote nao foi olhado
MAX_LOTE_TOTAL_MS = 30 * 60 * 1000  # lote inteiro acima de 30 min: grade esquecida aberta


def tempo_unitario(ms: int | None) -> int | None:
    """O tempo unitario que vale gravar, ou nulo fora de [1 s, 120 s]."""
    if ms is None or ms < MIN_UNITARIA_MS or ms > MAX_POR_FOTO_MS:
        return None
    return ms


def tempo_lote_por_foto(total_ms: int | None, aceitos: int) -> int | None:
    """Tempo do lote dividido pelos itens ACEITOS, ou nulo: lote acima de 30 min, ou por foto
    fora de [0,2 s, 120 s]."""
    if total_ms is None or aceitos <= 0 or total_ms > MAX_LOTE_TOTAL_MS:
        return None
    por_foto = round(total_ms / aceitos)
    if por_foto < MIN_LOTE_POR_FOTO_MS or por_foto > MAX_POR_FOTO_MS:
        return None
    return por_foto


class DecisaoFilaIn(DecisaoIn):
    """Decisao unitaria da fila humana, com o tempo medido na tela."""

    tempo_decisao_ms: int | None = Field(
        default=None,
        ge=0,
        description="ms de tela ativa da foto carregada ate o clique; fora de [1 s, 120 s] "
        "grava nulo",
    )


LIMITE_DECISAO_LOTE = 200


class DecisaoLoteIn(_MotivoIn):
    """A mesma decisao para varias leituras da fila humana, num clique do analista."""

    ids: list[int] = Field(min_length=1, max_length=LIMITE_DECISAO_LOTE)
    decisao: DecisaoHumana
    observacao: str | None = Field(default=None, max_length=2000)
    fila: FilaSugerida | None = Field(
        default=None,
        description="fila que o analista via; item com outra fila sugerida agora e recusado "
        "(`fila_mudou`)",
    )
    chave_idempotencia: str | None = Field(
        default=None,
        min_length=1,
        max_length=64,
        description="reenvio com a mesma chave devolve as revisoes ja gravadas (ok=true)",
    )
    tempo_lote_ms: int | None = Field(
        default=None,
        ge=0,
        description="ms de tela ativa desde a grade carregada e visivel ate a confirmacao (so "
        "recomeca depois de um lote enviado ou ao trocar pagina, filtro ou tamanho); cada item "
        "aceito grava este tempo dividido pelos aceitos (nulo acima de 30 min no total ou fora "
        "de [0,2 s, 120 s] por foto)",
    )

    @model_validator(mode="after")
    def _ids_unicos(self) -> "DecisaoLoteIn":
        if len(set(self.ids)) != len(self.ids):
            raise ValueError("ids repetidos no lote")
        return self


RecusaLote = Literal[
    "nao_encontrada",
    "indisponivel",
    "fila_mudou",
    "ja_decidida_por_voce",
    "chave_com_outra_decisao",
]


class DecisaoLoteItemOut(BaseModel):
    id: int
    ok: bool
    revisao_id: int | None = None
    erro: str | None = None
    recusa: RecusaLote | None = Field(default=None, description="codigo da recusa")
    # Aditivos: em `ja_decidida_por_voce` e `chave_com_outra_decisao`, o que este analista
    # gravou no item, e se difere do pedido neste lote (decisao ou motivo).
    decisao_gravada: DecisaoHumana | None = Field(
        default=None, description="a decisao que voce ja gravou no item (so nessas recusas)"
    )
    motivo_gravado: MotivoAnalista | None = Field(
        default=None, description="o motivo dessa decisao, no vocabulario v2.2"
    )
    difere_do_pedido: bool | None = Field(
        default=None,
        description="true se a decisao ou o motivo gravados diferem dos pedidos neste lote",
    )


class DecisaoLoteOut(BaseModel):
    decisao: DecisaoHumana
    aceitas: int
    recusadas: int
    itens: list[DecisaoLoteItemOut]


class ResumoMotivoOut(BaseModel):
    """Leituras da fila cujo motivo sugerido mais provavel (top-1) e `motivo`."""

    motivo: MotivoAnalista
    total: int
    livres: int


class ResumoCenaOut(BaseModel):
    """Leituras da fila com esta cena prevista, so de politica com cena (a v3: digital,
    eletromecanico, sem_display). A v1 grava cena em outro vocabulario e fica de fora."""

    cena: CenaPrevista
    total: int
    livres: int


class ResumoFilaOut(BaseModel):
    """`fila` nula: leitura na fila humana sem sugestao (so dado anterior a solucao v2)."""

    fila: FilaSugerida | None
    total: int
    livres: int = Field(description="sem reserva ativa de outro analista")
    motivos: list[ResumoMotivoOut] | None = Field(
        default=None,
        description="contagem por motivo top-1 sugerido, so os motivos presentes na fila e so "
        "onde o motivo tem significado: na v3, foto com display em sugere_reprovar ou atencao "
        "(confirmar_leitura fica vazia; sem_display conta em `cenas`); nas legadas, todas",
    )
    cenas: list[ResumoCenaOut] | None = Field(
        default=None,
        description="contagem por cena prevista, so as cenas presentes e so de politica com "
        "cena (a v3); as politicas legadas nao entram",
    )


class PoliticaVigenteOut(BaseModel):
    versao: str
    rodada: str | None = None


class ResumoFilaHumanaOut(BaseModel):
    total: int
    livres: int
    filas: list[ResumoFilaOut]
    politica_vigente: PoliticaVigenteOut | None = Field(
        default=None,
        description="politica do detector configurado (a que sugere agora); nula se a API "
        "nao consegue resolve-la",
    )


class ResolverQuarentenaIn(BaseModel):
    observacao: str | None = Field(default=None, max_length=2000)


# Resolver em lote (`/quarentena/resolver-lote`): por ids, ate 500 (uma selecao de tela);
# por filtro, ate 20 mil (todos os pendentes de um tipo num periodo de lotes reais cabem; acima
# disso o supervisor refina o filtro, e o UPDATE de uma vez segue curto).
LIMITE_QUARENTENA_IDS = 500
LIMITE_QUARENTENA_FILTRO = 20_000


class FiltroQuarentenaIn(BaseModel):
    """Os mesmos filtros da listagem, aplicados so aos pendentes."""

    tipo: TipoInconsistencia | None = None
    severidade: Severidade | None = None
    lote: str | None = Field(default=None, max_length=120)


class ResolverLoteQuarentenaIn(BaseModel):
    """Um de dois modos: `ids` (ate 500, sem repeticao) ou `filtro` + `ate_id` + `esperado`
    (o recorte que o supervisor viu: os pendentes do filtro com id <= `ate_id`, que eram
    `esperado`; se a contagem do recorte mudou, 409 com a contagem atual)."""

    ids: list[int] | None = Field(default=None, min_length=1, max_length=LIMITE_QUARENTENA_IDS)
    filtro: FiltroQuarentenaIn | None = None
    ate_id: int | None = Field(
        default=None, ge=1, description="maior id da consulta vista (`ate_id` da listagem)"
    )
    esperado: int | None = Field(default=None, ge=1, le=LIMITE_QUARENTENA_FILTRO)
    observacao: str | None = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def _um_modo(self) -> "ResolverLoteQuarentenaIn":
        if (self.ids is None) == (self.filtro is None):
            raise ValueError("informe `ids` ou `filtro`, nao os dois")
        if self.ids is not None:
            if self.esperado is not None or self.ate_id is not None:
                raise ValueError("`esperado` e `ate_id` so valem com `filtro`")
            if len(set(self.ids)) != len(self.ids):
                raise ValueError("ids repetidos no lote")
        elif self.esperado is None or self.ate_id is None:
            raise ValueError("`filtro` exige `esperado` e `ate_id`")
        return self


class PaginaQuarentenaOut(Pagina[QuarentenaOut]):
    ate_id: int | None = Field(
        default=None,
        description="maior id do conjunto filtrado inteiro (nao so da pagina): o recorte que o "
        "supervisor ve, enviado em `/quarentena/resolver-lote` por filtro",
    )


class ResolverLoteItemOut(BaseModel):
    id: int
    ok: bool
    recusa: Literal["nao_encontrado", "ja_resolvido"] | None = None


class ResolverLoteQuarentenaOut(BaseModel):
    resolvidos: int
    recusados: int
    itens: list[ResolverLoteItemOut] = Field(
        description="um por id, na ordem pedida (modo `ids`); vazio no modo `filtro`"
    )


class IngestBatchIn(BaseModel):
    lote: str = Field(pattern=r"^PSP_EXTRATLEITIMPL_[0-9]{6}_[0-9]{4}$")
    reprocessar: bool = False


class JobOut(_ORM):
    id: int
    tipo: str
    status: str
    payload: dict[str, Any]
    tentativas: int
    agendado_para: datetime
    criado_em: datetime


# ---------------------------------------------------------------- rotulagem

# Rodadas feitas na tela. `lab02` so entra pelo importador e `producao` pela fila (M8).
RodadaTela = Literal["a", "b", "desempate"]


class FotoRotulagemOut(BaseModel):
    """O que o rotulador recebe. Lista fechada (extra="forbid"): nada de leitura,
    nota, medidor, score, decisao da maquina nem rotulo de outra pessoa. Cegueira
    e regra de servidor; o teste de vazamento confere exatamente estes campos."""

    model_config = ConfigDict(extra="forbid")

    foto_id: int
    url: str
    largura: int | None
    altura: int | None
    rodada: RodadaTela
    restantes: int


class RotuloIn(BaseModel):
    """Esquema v2. As regras de consistencia sao recusadas (422), nao corrigidas."""

    rodada: RodadaTela
    cena: Cena
    defeitos: list[Defeito] = Field(default_factory=list, max_length=len(Defeito))
    legivel: bool
    segundos_na_foto: float | None = Field(default=None, ge=0, le=3600)

    @model_validator(mode="after")
    def _consistencia_v2(self) -> "RotuloIn":
        if len(set(self.defeitos)) != len(self.defeitos):
            raise ValueError("defeito repetido")
        if self.cena is Cena.NAO_MEDIDOR and self.defeitos:
            raise ValueError("nao_medidor nao tem defeito")
        if self.cena in (Cena.NAO_MEDIDOR, Cena.OCORRENCIA) and self.legivel:
            raise ValueError(f"{self.cena.value} implica legivel = nao")
        if Defeito.DISPLAY_APAGADO in self.defeitos and self.legivel:
            raise ValueError("display_apagado implica legivel = nao")
        return self


class RotuloOut(BaseModel):
    """Devolve so o rotulo do proprio usuario, que ele acabou de gravar."""

    id: int
    foto_id: int
    rodada: RodadaRotulagem
    cena: Cena
    defeitos: list[Defeito]
    legivel: bool
    gravado_em: datetime


class KappaClasseOut(BaseModel):
    classe: str
    kappa: float | None
    n: int = Field(description="pares-foto na media ponderada")
    passa: bool


class KappaParOut(BaseModel):
    a: str
    b: str
    n: int
    kappa: dict[str, float | None]


class ConsolidacaoOut(BaseModel):
    rodadas: list[RodadaRotulagem]
    limiar: float
    rotuladores: list[str]
    rotulos: int
    fotos: int
    fotos_dupla_rotulagem: int
    fotos_com_empate: int
    por_classe: list[KappaClasseOut]
    pares: list[KappaParOut]


# ---------------------------------------------------------------- metricas (M8)

BucketDecisao = Literal[
    "decidida_conta_teste",
    "auto_rejeitada",
    "auto_aprovada",
    "fila_humana",
    "aprovada_humano",
    "reprovada_humano",
    "em_processamento",
]


class DecisoesOut(BaseModel):
    """Contagem por bucket de decisao e taxa sobre as leituras com foto."""

    com_foto: int
    contagens: dict[BucketDecisao, int]
    taxas: dict[BucketDecisao, float | None]


class BaselineQualidadeOut(DecisoesOut):
    lotes: list[str]


class DecisoesLoteOut(DecisoesOut):
    lote: str
    data_extracao: date | None


class DecisoesDetectorOut(DecisoesOut):
    detector: str
    politica: str


class MatrizConcordanciaOut(BaseModel):
    """maquina_humano: `rejeita` = p_ruim >= limiar_rejeita; `ilegivel` = humano."""

    rejeita_ilegivel: int
    rejeita_legivel: int
    passa_ilegivel: int
    passa_legivel: int


class ConcordanciaMaquinaOut(BaseModel):
    fonte: Literal["producao", "lab02"]
    escopo: str
    politica: str
    n: int
    matriz: MatrizConcordanciaOut
    concordancia: float | None
    kappa: float | None


class PeriodoOut(BaseModel):
    de: date | None
    ate: date | None


class AutoDecididasOut(BaseModel):
    quantidade: int
    percentual: float


class FilaResumoOut(BaseModel):
    pendentes: int
    decididas: int


class ProdutividadeOut(BaseModel):
    usuario_id: int
    decisoes: int


class QualidadeOut(BaseModel):
    periodo: PeriodoOut
    total_leituras: int
    com_foto: int
    sem_foto: int
    auto_decididas: AutoDecididasOut
    fila_humana: FilaResumoOut
    por_status: dict[str, int]
    quarentena_por_tipo: dict[str, int]
    defeitos_qualidade: dict[str, int]
    revisoes_por_decisao: dict[str, int]
    produtividade_por_auditor: list[ProdutividadeOut]
    tempo_medio_decisao_segundos: float | None
    decididas_conta_teste: int = Field(description="decisoes de E2E/demo, fora das medidas")
    jobs: dict[str, dict[str, int]]
    baseline: BaselineQualidadeOut
    por_lote: list[DecisoesLoteOut]
    por_detector: list[DecisoesDetectorOut]
    concordancia_maquina_humano: list[ConcordanciaMaquinaOut]


class SinalOut(BaseModel):
    """`desvio` = valor - baseline. `n` = denominador do valor no lote. `z`: carta p com
    sobredispersao (so nas fracoes: classes, auto-rejeicao e zona cinzenta)."""

    valor: float | None
    baseline: float | None
    desvio: float | None
    alerta: bool
    n: int
    z: float | None


class SinaisLoteOut(BaseModel):
    classes: dict[str, SinalOut]
    taxa_auto_rejeicao: SinalOut
    confianca_media: SinalOut
    discordancia: SinalOut
    zona_cinzenta: SinalOut


class LoteDriftOut(BaseModel):
    lote_id: int
    lote: str
    data_extracao: date | None
    na_baseline: bool
    total: int
    com_foto: int
    por_status: dict[str, int]
    quarentena_por_tipo: dict[str, int]
    modelos: list[str]
    taxa_reprovacao_humana: float | None
    n_fotos_com_score: int
    amostra_insuficiente: bool
    p_ruim_medio: float | None
    sinais: SinaisLoteOut
    alertas: list[str]


class ValoresBaselineOut(BaseModel):
    classes: dict[str, float | None]
    taxa_auto_rejeicao: float | None
    zona_cinzenta: float | None
    p_ruim_medio: float | None
    confianca_media: float | None
    discordancia: float | None


class BaselineDriftOut(BaseModel):
    lotes: list[str]
    n_fotos_com_score: int
    n_pares_discordancia: int
    valores: ValoresBaselineOut | None
    sobredispersao: dict[str, float] = Field(
        description="phi APLICADO na carta p (1 com menos de min_lotes_phi lotes na baseline)"
    )
    sobredispersao_estimada: dict[str, float] = Field(
        description="phi estimado entre os lotes da baseline (qui-quadrado/(k-1)), informativo"
    )


class CriterioDriftOut(BaseModel):
    min_fotos: int
    min_pares_discordancia: int
    classe_ativa: float
    inicio_zona_cinzenta: float
    desvio_classe: float
    desvio_rejeicao: float
    lotes_seguidos_rejeicao: int
    queda_confianca: float
    lotes_seguidos_confianca: int
    subida_discordancia: float
    subida_zona_cinzenta: float
    z_carta_p: float
    min_lotes_phi: int


class DriftOut(BaseModel):
    politica: str
    detector: str | None
    limiar_rejeita: float | None
    criterio: CriterioDriftOut
    baseline: BaselineDriftOut
    lotes: list[LoteDriftOut]


class DiagnosticoZonaOut(BaseModel):
    """Erro que a faixa p_ruim <= limiar teria no Lab 2 (dentro da amostra). Nao e limiar."""

    limiar: float
    fonte: Literal["lab02"]
    n: int
    ilegiveis: int
    taxa_erro: float | None
    limite_inferior_erro: float | None


class AutoAprovacaoOut(BaseModel):
    politica: str
    detector: str | None
    limiar_rejeita: float | None
    limiar_aprova: float | None
    ativa: bool
    contador_aplicavel: bool
    motivo: str
    alvo_erro: float
    confianca: float
    necessarias: int
    fotos_na_zona: int | None
    rotuladas_na_zona: int
    erros: int
    acumuladas_sem_erro: int
    limite_superior_erro: float | None
    meta_atingida: bool
    diagnostico: DiagnosticoZonaOut | None


# ---------------------------------------------------------------- auditoria (M8)


class QuarentenaCegaOut(BaseModel):
    """Inconsistencia da leitura sem nenhum id (nem da leitura, nem da foto)."""

    model_config = ConfigDict(extra="forbid")

    tipo: str
    severidade: str
    detalhe: dict[str, Any] | None


class ItemAuditoriaOut(BaseModel):
    """O que o segundo revisor recebe, igual para as origens fila, auto_aprovada e
    auto_rejeitada. Lista fechada (extra="forbid"): nada de status, historico, revisao
    anterior, scores da maquina nem id da leitura. O teste de vazamento confere."""

    model_config = ConfigDict(extra="forbid")

    auditoria: UUID
    lote: str
    linha_csv: int
    medidores: list[str]
    posicao_lida: int | None
    nota_codigo: str | None
    nota: NotaOut | None
    foto_principal: FotoOut | None
    fotos: list[FotoOut]
    quarentena: list[QuarentenaCegaOut]
    reservado_ate: datetime | None
    # Booleano, nao a contagem: o salto da contagem quando as automaticas sao sorteadas
    # em bloco diria a origem do proximo item.
    ha_mais: bool


class AuditoriaDecisaoOut(BaseModel):
    """So a decisao do proprio segundo revisor."""

    auditoria: UUID
    decisao: DecisaoHumana
    motivo: MotivoReprovacao | None
    observacao: str | None
    decidida_em: datetime


class MedidasConcordanciaOut(BaseModel):
    n: int | None
    concordancia_decisao: float | None
    kappa_decisao: float | None
    concordancia_motivo: float | None
    kappa_motivo: float | None


class TotalConcordanciaOut(MedidasConcordanciaOut):
    """`suprimido`: menos de `min_pares` pares; o supervisor nao ve a medida."""

    suprimido: bool


class DecisaoAutomaticaAuditoriaOut(BaseModel):
    """Erro da maquina num estrato (detector, politica), uma leitura auditada por estrato.
    Erro de auto-rejeitada: qualquer veredito que nao seja "reprovada por defeito de
    qualidade" (falso positivo); de auto-aprovada: qualquer reprovada."""

    detector: str
    politica: str
    etapa: str = Field(description="qualidade (triagem) ou validacao (divergencia, ponto B)")

    n: int | None
    erros: int | None
    taxa_erro: float | None
    limite_superior_erro: float | None = Field(
        description="limite superior unilateral de 95% (Clopper-Pearson) do erro"
    )
    alvo_erro: float
    necessarias: int | None = Field(
        description="auditorias que sustentariam erro <= alvo com 95%, com os erros de hoje"
    )
    alvo_atingido: bool | None
    suprimido: bool


class ConcordanciaLoteOut(MedidasConcordanciaOut):
    lote: str


class ConcordanciaDiaOut(MedidasConcordanciaOut):
    dia: date


class ConcordanciaAuditoriaOut(BaseModel):
    """`detalhe` = admin: contagens, por lote e serie. Supervisor: so totais >= min_pares."""

    rotulos_de_calibracao: dict[str, int] = Field(
        description="rotulos por rodada de calibracao/treino excluida da medida"
    )
    exclusao_incompleta: list[str] = Field(
        description="rodadas obrigatorias (lab02, inspecao_m5 e, com o detector qualidade@v1, "
        "inspecao_m7) sem nenhum rotulo importado"
    )
    taxa_configurada: float
    taxa_auto_rejeitada: float
    min_pares: int
    detalhe: bool
    decisoes_na_fila: int | None
    sorteadas: int | None
    taxa_observada: float | None
    pendentes: int | None
    invalidadas: int | None
    decididas: int | None
    total: TotalConcordanciaOut
    auto_aprovadas: DecisaoAutomaticaAuditoriaOut = Field(description="estrato da politica ativa")
    auto_rejeitadas: DecisaoAutomaticaAuditoriaOut = Field(description="estrato da politica ativa")
    estratos_auto_aprovadas: list[DecisaoAutomaticaAuditoriaOut] = Field(
        description="todos os estratos (so admin)"
    )
    estratos_auto_rejeitadas: list[DecisaoAutomaticaAuditoriaOut] = Field(
        description="todos os estratos (so admin)"
    )
    por_lote: list[ConcordanciaLoteOut]
    serie: list[ConcordanciaDiaOut]


# ------------------------------------------------- sugestao x decisao (solucao v2)


class ConcordanciaFilaOut(BaseModel):
    """Decisoes de analista (contas reais) numa fila sugerida.

    `concordancia`: em `sugere_reprovar`, a fracao reprovada; em `confirmar_leitura`, a
    aprovada; nas outras (sem lado sugerido), nula. `motivo_top1`/`motivo_top2`: entre as
    reprovadas com motivo sugerido, a fracao em que o motivo do analista (v2.2) e o 1o, ou
    esta entre os 2 primeiros, da maquina."""

    fila: FilaSugerida | None
    decididas: int
    aprovadas: int
    reprovadas: int
    em_lote: int
    concordancia: float | None
    reprovadas_com_motivo_sugerido: int = Field(
        description="reprovadas com motivo sugerido COM significado (inspecao.motivo_sugerido: "
        "na v3, foto com display em sugere_reprovar ou atencao): o denominador do top-k amplo"
    )
    reprovadas_motivo_sem_significado: int | None = Field(
        default=None,
        description="reprovadas com motivo sugerido que a regra tira do top-k (na v3: foto "
        "prevista sem display, ou fila confirmar_leitura). Nulo nas politicas legadas",
    )
    motivo_top1: float | None
    motivo_top2: float | None
    reprovadas_com_motivo_do_modelo: int | None = Field(
        default=None,
        description="reprovadas por reflexo, foco, obstrucao ou distancia, com motivo sugerido "
        "com significado: o denominador do top-k do modelo. Nulo (e "
        "os top-k do modelo tambem) em politica sem cabeca de motivo (so a v3 tem)",
    )
    motivo_top1_modelo: float | None = None
    motivo_top2_modelo: float | None = None


class ConcordanciaPoliticaOut(BaseModel):
    politica: str | None
    decididas: int
    filas: list[ConcordanciaFilaOut]
    decididas_em_lote: int
    filas_lote: list[ConcordanciaFilaOut]


class ConcordanciaSugestaoOut(BaseModel):
    """`decididas`/`filas`: so decisoes UNITARIAS (o numero principal; decidir em lote
    concorda com a sugestao por construcao) e de UMA politica, a de `politica` (a pedida ou,
    sem filtro, a vigente). Lote a parte em `filas_lote`. `por_politica` traz todas as
    politicas, cada uma com os seus blocos."""

    decididas: int
    filas: list[ConcordanciaFilaOut]
    politica: str | None = Field(
        default=None,
        description="a politica que o topo representa: a pedida em `politica` ou a vigente",
    )
    decididas_em_lote: int | None = None
    filas_lote: list[ConcordanciaFilaOut] | None = None
    por_politica: list[ConcordanciaPoliticaOut] | None = None


# ---------------------------------------------------------------------------
# Painel de operacao (`/painel/operacao`, `monitoramento.operacao`)
# ---------------------------------------------------------------------------


class HorasTipoOut(BaseModel):
    tipo: Literal["sem_display", "ilegivel", "legivel"]
    fotos: int = Field(description="fotos deste tipo resolvidas no periodo")
    fotos_medidas: int = Field(description="as com tempo medido, as que entram na conta")
    segundos_sistema_por_foto: float | None
    segundos_referencia_por_foto: float | None = Field(
        description="referencia do processo antigo aplicada (media ponderada pelos dias)"
    )
    horas: float


class ReferenciaOut(BaseModel):
    versao: str
    provisoria: bool
    origem: str
    segundos: dict[str, float] = Field(description="segundos por foto, por tipo")


class HorasDiaOut(BaseModel):
    dia: date
    horas: float


class HorasEconomizadasOut(BaseModel):
    horas: float | None = Field(description="nulo sem nenhuma foto com tempo medido e tipo")
    fotos_total: int = Field(description="fotos resolvidas no periodo")
    fotos_com_tipo: int
    fotos_medidas: int = Field(description="com tipo e tempo medido: as que entram na conta")
    fotos_sem_tipo: int = Field(description="sem foto ou sem fila sugerida: fora da conta")
    referencia: ReferenciaOut = Field(description="a referencia vigente no ultimo dia")
    versoes_no_periodo: list[str]
    por_tipo: list[HorasTipoOut]
    por_dia: list[HorasDiaOut]


class DecididasOut(BaseModel):
    total: int
    em_lote: int
    uma_a_uma: int


class PendenciaFilaOut(BaseModel):
    fila: FilaSugerida | None
    total: int


class RegraPrazoOut(BaseModel):
    """Regra do prazo (`inspecao.configuracao`): `ancora` + `horas`; `atencao_horas` antes de
    vencer o lote fica em atencao. `hipotese`: ainda nao confirmada com a Neoenergia."""

    ancora: Literal["dia_da_extracao", "hora_da_extracao", "importacao"]
    horas: int
    atencao_horas: int
    hipotese: bool


class RegraPrazoIn(BaseModel):
    ancora: Literal["dia_da_extracao", "hora_da_extracao", "importacao"]
    horas: int = Field(ge=1, le=720)
    atencao_horas: int = Field(ge=0, le=72)
    hipotese: bool = True

    @model_validator(mode="after")
    def _atencao_antes_do_prazo(self) -> "RegraPrazoIn":
        if self.atencao_horas >= self.horas:
            raise ValueError("a atencao precisa comecar antes do prazo vencer")
        return self


class PrazoOut(BaseModel):
    status: Literal["ok", "atencao", "atrasado", "sem_pendencia", "sem_data"]
    lote: str | None
    extraido_em: datetime | None
    prazo_em: datetime | None = Field(
        description="fim do dia seguinte ao da extracao (D+1, hipotese a confirmar)"
    )
    idade_horas: float | None
    pendentes_no_lote: int
    lotes_pendentes: int
    lotes_atrasados: int
    lotes_sem_data: int = Field(description="lotes pendentes sem data de extracao (sem prazo)")
    regra: RegraPrazoOut | None = None


class RitmoAnalistaOut(BaseModel):
    usuario_id: int
    nome: str
    decididas: int
    fotos_medidas: int
    horas_medidas: float
    fotos_por_hora: float | None


class RitmoOut(BaseModel):
    fotos_por_hora: float | None = Field(description="fotos por hora de decisao medida na tela")
    por_analista: list[RitmoAnalistaOut]


class ReprovacaoMotivoOut(BaseModel):
    motivo: MotivoAnalista
    total: int


class AcertoFilaItemOut(BaseModel):
    fila: FilaSugerida
    concordou: int
    total: int
    taxa: float | None


class AcertoFilaOut(BaseModel):
    concordou: int
    total: int
    taxa: float | None
    min_amostras: int = Field(description="abaixo disso, poucos dados para a taxa")
    por_fila: list[AcertoFilaItemOut]


class PainelOperacaoOut(BaseModel):
    periodo: Literal["hoje", "7d", "30d", "personalizado"]
    de: datetime
    ate: datetime
    horas_economizadas: HorasEconomizadasOut
    decididas: DecididasOut
    pendencias: list[PendenciaFilaOut]
    prazo: PrazoOut
    ritmo: RitmoOut
    reprovacoes_por_motivo: list[ReprovacaoMotivoOut]
    acerto_da_fila: AcertoFilaOut


# ------------------------------------------------------------------- leva B


SituacaoConsulta = Literal["pendente", "aprovada", "reprovada", "em_processamento", "decidida"]


class LeituraConsultaOut(BaseModel):
    """Linha da Consulta. `situacao` `decidida` com `decisao_oculta`: a leitura tem auditoria
    amostral pendente e a decisao so aparece depois dela (admin ve sempre)."""

    id: int
    lote: str
    lote_id: int
    linha_csv: int
    medidores: list[str]
    nota_codigo: str | None
    situacao: SituacaoConsulta
    decisao_oculta: bool
    fila_sugerida: FilaSugerida | None
    ingerido_em: datetime
    decidido_por_id: int | None
    decidido_por_nome: str | None
    decidido_em: datetime | None
    motivo_analista: MotivoAnalista | None
    em_lote: bool | None
    reaberturas: int = Field(description="quantas vezes a decisao desta leitura foi reaberta")


class EventoLinhaDoTempoOut(BaseModel):
    """Um acontecimento da leitura. `tipo`: `status` (a maquina ou a ingestao mudou o estado),
    `decisao` (revisao do analista), `decisao_registrada` (o estado final gravado), `reaberta` /
    `desfeita` (com `motivo_texto`), `auditoria_sorteada`, `auditoria_decidida` (segundo
    revisor, com `concordou`), `divergencia_mantida` / `divergencia_reaberta`."""

    tipo: Literal[
        "status",
        "decisao",
        "decisao_registrada",
        "reaberta",
        "desfeita",
        "auditoria_sorteada",
        "auditoria_decidida",
        "divergencia_mantida",
        "divergencia_reaberta",
    ]
    quando: datetime
    status: str | None = None
    ator: str | None = Field(default=None, description="ator nao humano (ingestao, modelo...)")
    usuario_id: int | None = None
    usuario_nome: str | None = None
    decisao: DecisaoHumana | None = None
    motivo_analista: MotivoAnalista | None = None
    observacao: str | None = None
    em_lote: bool | None = None
    fila_sugerida: FilaSugerida | None = None
    motivo_texto: str | None = None
    concordou: bool | None = None
    invalidada: bool | None = None


class LinhaDoTempoOut(BaseModel):
    leitura_id: int
    decisao_oculta: bool
    eventos: list[EventoLinhaDoTempoOut]


class ReabrirIn(BaseModel):
    motivo: str = Field(min_length=3, max_length=1000)


class ReaberturaOut(BaseModel):
    leitura_id: int
    status_atual: str
    fila_sugerida: FilaSugerida | None
    reaberta_em: datetime


class ManterDivergenciaIn(BaseModel):
    motivo: str | None = Field(default=None, max_length=1000)


class DivergenciaOut(BaseModel):
    """Decisao em que o segundo revisor da auditoria amostral decidiu o outro lado do analista.
    `situacao`: `pendente` (ninguem tratou e a decisao do analista e a vigente), `reaberta`,
    `mantida`, ou `superada` (a leitura ja foi reaberta e decidida de novo por outro caminho)."""

    auditoria: UUID
    leitura_id: int
    lote: str
    linha_csv: int
    medidores: list[str]
    analista_id: int
    analista_nome: str
    decisao_analista: DecisaoHumana
    motivo_analista: MotivoAnalista | None
    decidida_em: datetime
    revisor_id: int
    revisor_nome: str
    decisao_revisor: DecisaoHumana
    motivo_revisor: MotivoAnalista | None
    conferida_em: datetime
    situacao: Literal["pendente", "reaberta", "mantida", "superada"]
    tratada_por_nome: str | None
    tratada_em: datetime | None
    tratamento_motivo: str | None


class AtividadeOut(BaseModel):
    """Uma linha do registro de atividades: `fonte` `atividade` (eventos_admin) ou `acesso`
    (log_acesso: login, logout, falhas e troca de senha)."""

    fonte: Literal["atividade", "acesso"]
    id: int
    quando: datetime
    usuario_id: int | None
    usuario_nome: str | None
    acao: str
    alvo_tipo: str | None
    alvo_id: str | None
    detalhe: dict[str, Any] | None
    identificador: str | None = Field(
        default=None, description="e-mail digitado numa tentativa de login sem usuario"
    )


class ComponenteSaudeOut(BaseModel):
    ok: bool
    detalhe: str | None = None


class WorkerSaudeOut(BaseModel):
    """Worker vivo: concluiu algum job ha menos de `limite_minutos`, ou nao ha job esperando."""

    ok: bool
    ultimo_concluido_em: datetime | None
    pendentes: int
    processando: int
    com_erro_24h: int
    limite_minutos: int


class SaudeOut(BaseModel):
    status: Literal["ok", "degradado"]
    banco: ComponenteSaudeOut
    storage: ComponenteSaudeOut
    modelo: ComponenteSaudeOut
    politica_vigente: str | None
    worker: WorkerSaudeOut


class RecalcularIn(BaseModel):
    politica: str | None = Field(
        default=None,
        description="versao da politica (ex.: politica@v3); vazio: a do worker que pegar o job",
    )


class RetencaoOut(BaseModel):
    """Retencao de fotos e dados pessoais: desligada por padrao (depende da Neoenergia). So
    leitura na tela; liga-se por configuracao do servidor (runbook)."""

    ativa: bool
    dias: int
    lotes_elegiveis: int
    fotos_elegiveis: int


class DecisoesHojeOut(BaseModel):
    total: int
    aprovadas: int
    reprovadas: int
    em_lote: int


class MinhaContaOut(BaseModel):
    usuario: UsuarioOut
    acesso_anterior: datetime | None = Field(description="login anterior ao atual")
    decisoes_hoje: DecisoesHojeOut


class ResumoPrazoOut(BaseModel):
    """Para o aviso no menu: lotes com pendencia atrasados e em atencao, pela regra vigente."""

    lotes_atrasados: int
    lotes_atencao: int
    regra: RegraPrazoOut
