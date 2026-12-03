/** Funcoes tipadas da API. Os tipos vem de `tipos.ts`, gerado do OpenAPI. */
import { api, renovarToken } from "./client";
import type { components } from "./tipos";

type S = components["schemas"];
export type UsuarioOut = S["UsuarioOut"];
export type TokenOut = S["TokenOut"];
export type LeituraOut = S["LeituraOut"];
export type LeituraResumoOut = S["LeituraResumoOut"];
export type PaginaLeituras = S["Pagina_LeituraResumoOut_"];
export type PaginaQuarentena = S["PaginaQuarentenaOut"];
export type QuarentenaOut = S["QuarentenaOut"];
export type ResolverLoteQuarentenaIn = S["ResolverLoteQuarentenaIn"];
export type ResolverLoteQuarentenaOut = S["ResolverLoteQuarentenaOut"];
/** Teto do lote por filtro, o mesmo da API (`schemas.LIMITE_QUARENTENA_FILTRO`). */
export const LIMITE_QUARENTENA_FILTRO = 20_000;
export type RevisaoOut = S["RevisaoOut"];
export type LoteOut = S["LoteOut"];
export type LoteDetalheOut = S["LoteDetalheOut"];
export type UploadLoteOut = S["UploadLoteOut"];
export type JobOut = S["JobOut"];
export type JobDetalheOut = S["JobDetalheOut"];
export type NotaOut = S["NotaOut"];
export type PreviaPlanilhaNotas = S["PreviaPlanilhaNotasOut"];
export type StatusLote = S["StatusLote"];
export type PrazoLote = S["PrazoLoteOut"];
export type DecisaoIn = S["DecisaoIn"];
export type DecisaoFilaIn = S["DecisaoFilaIn"];
export type MotivoReprovacao = S["MotivoReprovacao"];
export type Papel = S["Papel"];
export type UsuarioIn = S["UsuarioIn"];
export type UsuarioPatch = S["UsuarioPatch"];
export type FilaSugerida = S["FilaSugerida"];
export type MotivoAnalista = S["MotivoAnalista"];
export type MotivoSugerido = S["MotivoSugeridoOut"];
export type ResumoFilaHumana = S["ResumoFilaHumanaOut"];
export type DecisaoLoteIn = S["DecisaoLoteIn"];
export type DecisaoLoteOut = S["DecisaoLoteOut"];
export type RecusaLote = NonNullable<S["DecisaoLoteItemOut"]["recusa"]>;
/** Motivo do filtro pelo top-1 sugerido (`motivo=` em /fila-humana e /proxima): todo o v2.2. */
export type MotivoFiltro = MotivoAnalista;
export type ResumoMotivo = S["ResumoMotivoOut"];
/** Cena prevista pela v3 (`cena=` em /fila-humana e /proxima; `resumo.filas[].cenas`). */
export type CenaPrevista = S["CenaPrevista"];
export type ResumoCena = S["ResumoCenaOut"];
/**
 * Regra unica de "motivo sugerido com significado", a mesma do backend
 * (`inspecao.motivo_sugerido`), que a calcula e manda em `motivo_com_significado`: na v3
 * (politica com cena), so foto com display em "Sugere reprovar" ou "Atencao"; nas legadas,
 * sempre. Sem o campo (sugestao oculta, resposta antiga), vale o motivo como veio.
 */
type ComSugestao = { cena_prevista?: string | null; motivo_com_significado?: boolean | null };
export const motivoComSignificado = (l: ComSugestao) => l.motivo_com_significado !== false;
/** Foto prevista sem display numa politica com cena: `sem_display` e, pela regra do
 * backend, motivo sem significado (so politica com cena chega a `false`). */
export const previstaSemDisplay = (l: ComSugestao) =>
  l.cena_prevista === "sem_display" && l.motivo_com_significado === false;

/** 300 MB a 1 Mbit/s levam ~40 min; acima de 20 min o envio e cancelado com erro claro. */
export const TEMPO_MAXIMO_ENVIO_MS = 20 * 60 * 1000;

export const ORDEM_PAPEL: Record<Papel, number> = { auditor: 1, supervisor: 2, admin: 3 };

/**
 * Motivos do esquema v2.2, o vocabulario que o analista ve e a API recebe em
 * `motivo_analista` (ela grava no enum antigo). As teclas seguem a posicao do v1
 * (1 foco, 2 reflexo, 3 obstrucao, 4 distancia), para nao trocar o habito do auditor.
 */
export const MOTIVOS: { valor: MotivoAnalista; rotulo: string; tecla: string }[] = [
  { valor: "foco", rotulo: "Foco", tecla: "1" },
  { valor: "reflexo", rotulo: "Reflexo", tecla: "2" },
  { valor: "obstrucao", rotulo: "Obstrução (tampa suja, objeto)", tecla: "3" },
  { valor: "distancia", rotulo: "Distância ou enquadramento", tecla: "4" },
  { valor: "display_apagado", rotulo: "Display apagado", tecla: "5" },
  { valor: "outro", rotulo: "Outro (descrever)", tecla: "6" },
];

export const rotuloMotivo = (m: MotivoAnalista) => MOTIVOS.find((x) => x.valor === m)?.rotulo ?? m;

/** As 4 filas sugeridas pela maquina, na ordem das abas. So sugerem: quem decide e o analista. */
export const FILAS: { valor: FilaSugerida; rotulo: string; cor: string; descricao: string }[] = [
  {
    valor: "sugere_reprovar",
    rotulo: "Sugere reprovar",
    cor: "red",
    descricao: "Confira as miniaturas e reprove em lotes do mesmo motivo. Aprove as que estiverem boas.",
  },
  {
    valor: "atencao",
    rotulo: "Atenção",
    cor: "yellow",
    descricao: "Fotos com dúvida. Revise uma a uma.",
  },
  {
    valor: "confirmar_leitura",
    rotulo: "Confirmar leitura",
    cor: "green",
    descricao: "Confira se a leitura declarada bate com o display.",
  },
  {
    valor: "sem_foto",
    rotulo: "Sem foto",
    cor: "gray",
    descricao: "Registros que chegaram sem imagem.",
  },
];

export const rotuloFila = (f: FilaSugerida | null | undefined) =>
  f ? (FILAS.find((x) => x.valor === f)?.rotulo ?? f) : "Outras";

/** Inconsistencias da ingestao (quarentena), em texto para quem decide. */
export const ROTULO_INCONSISTENCIA: Record<string, string> = {
  nota_exige_sem_foto: "nota exige foto e não há foto",
  foto_referenciada_ausente: "foto citada no registro não chegou",
  foto_sem_exigencia: "foto sem exigência da nota",
  codigo_nao_mapeado: "código de nota desconhecido",
  foto_orfa: "foto sem registro",
  medidor_multiplo: "mais de um medidor",
  posicao_invalida: "leitura declarada inválida",
  posicao_ausente: "leitura declarada ausente",
};
export const rotuloInconsistencia = (t: string) => ROTULO_INCONSISTENCIA[t] ?? t.replace(/_/g, " ");

/** Cenas do detector: v1 tem 4 (digital, eletromecanico, ocorrencia, nao_medidor); v3 tem 3
 * (digital, eletromecanico, sem_display). Leia sempre junto com `politica_sugestao`. */
export const ROTULO_CENA: Record<string, string> = {
  digital: "digital",
  eletromecanico: "eletromecânico",
  ocorrencia: "ocorrência",
  nao_medidor: "não é medidor",
  sem_display: "sem display",
};

/** O que cada recusa do lote quer dizer, para o analista. */
export const ROTULO_RECUSA: Record<RecusaLote, string> = {
  nao_encontrada: "leitura não encontrada",
  indisponivel: "decidida ou reservada por outro analista, ou já fora da fila",
  fila_mudou: "mudou de fila depois da listagem; confira na outra aba",
  ja_decidida_por_voce: "já decidida por você",
  chave_com_outra_decisao: "já decidida por você com outra decisão; nada mudou neste item",
};

// ------------------------------------------------------------------ auth
export const auth = {
  login: (email: string, senha: string) =>
    api.post<TokenOut>("/auth/login", { email, senha }).then((r) => r.data),
  logout: () => api.post("/auth/logout"),
  me: () => api.get<UsuarioOut>("/auth/me").then((r) => r.data),
  trocarSenha: (senha_atual: string, senha_nova: string) =>
    api.post("/auth/senha", { senha_atual, senha_nova }),
  /** Minha conta: o usuario, o login anterior e as decisoes de hoje. */
  conta: () => api.get<MinhaConta>("/auth/conta").then((r) => r.data),
};

// ------------------------------------------------------------------ fila
export const fila = {
  listar: (
    params: {
      lote?: string;
      nota?: string;
      fila?: FilaSugerida;
      politica?: string;
      motivo?: MotivoFiltro;
      cena?: CenaPrevista;
      sem_sugestao?: boolean;
      medidor?: string;
      /** Vazio: score com `fila`, senao antigas. `antigas`/`recentes`: so pela data do lote. */
      ordenar?: OrdemFila;
      pagina?: number;
      por_pagina?: number;
    } = {},
  ) => api.get<PaginaLeituras>("/fila-humana", { params }).then((r) => r.data),
  resumo: (params: { lote?: string; politica?: string } = {}) =>
    api.get<ResumoFilaHumana>("/fila-humana/resumo", { params }).then((r) => r.data),
  /** `fila` e `sem_sugestao` juntos dao 422: o legado e justamente o que nao tem fila. */
  proxima: (
    excluir: number[] = [],
    filtro: {
      lote?: string;
      fila?: FilaSugerida;
      sem_sugestao?: boolean;
      medidor?: string;
      nota?: string;
    } = {},
  ) =>
    api
      .post<LeituraOut>("/fila-humana/proxima", null, {
        params: { excluir, ...filtro },
        paramsSerializer: { indexes: null }, // excluir=1&excluir=2
      })
      .then((r) => r.data),
  liberar: (id: number) => api.post(`/fila-humana/${id}/liberar`),
  decidir: (id: number, dados: DecisaoFilaIn) =>
    api.post<RevisaoOut>(`/fila-humana/${id}/decisao`, dados).then((r) => r.data),
  /** A mesma decisao para ate 200 leituras, num clique; cada item volta aceito ou recusado. */
  decidirLote: (dados: DecisaoLoteIn) =>
    api.post<DecisaoLoteOut>("/fila-humana/decisao-lote", dados).then((r) => r.data),
};

// ------------------------------------------------------------------ operacao
export const operacao = {
  lotes: () => api.get<LoteOut[]>("/lotes").then((r) => r.data),
  /** Detalhe do lote (supervisor+): quarentena por tipo, o que um reprocessamento apagaria e
   * o ultimo job de ingestao. */
  lote: (id: number) => api.get<LoteDetalheOut>(`/lotes/${id}`).then((r) => r.data),
  /** ZIP da pasta do lote, `<lote>.zip`, como corpo bruto (a API le em streaming).
   * `aoProgredir` recebe de 0 a 1 do envio. O token e renovado antes de comecar: um envio
   * de minutos nao pode vencer no meio (e o arquivo nunca e reenviado sozinho). */
  importarLote: async (arquivo: File, aoProgredir?: (fracao: number) => void) => {
    await renovarToken();
    return api
      .post<UploadLoteOut>("/lotes/upload", arquivo, {
        params: { nome: arquivo.name },
        headers: { "Content-Type": "application/zip" },
        timeout: TEMPO_MAXIMO_ENVIO_MS,
        onUploadProgress: (e) => {
          if (aoProgredir && e.total) aoProgredir(e.loaded / e.total);
        },
      })
      .then((r) => r.data);
  },
  /** Admin: apaga o lote cuja importacao falhou (registro e arquivos), para reenviar. */
  descartarLote: (id: number) => api.delete(`/lotes/${id}`),
  /** Admin: ingere de novo a partir dos arquivos do servidor. Lote com decisao humana: 409. */
  reprocessarLote: (lote: string) =>
    api.post<JobOut>("/ingest/batch", { lote, reprocessar: true }).then((r) => r.data),
  /** Admin: reaplica a politica aos resultados gravados (so a fila sugerida das pendentes). */
  recalcularSugestoes: (id: number) =>
    api.post<JobOut>(`/lotes/${id}/recalcular`).then((r) => r.data),
  leitura: (id: number) => api.get<LeituraOut>(`/leituras/${id}`).then((r) => r.data),
  /** A rota exige token, entao <img src> nao serve: baixa o binario e cria um object URL. */
  fotoBlob: (url: string) =>
    api
      .get<Blob>(url.replace(/^\/api/, ""), { responseType: "blob" })
      .then((r) => URL.createObjectURL(r.data)),
};

// ------------------------------------------------------------------ jobs
export const jobs = {
  listar: (params: { tipo?: string; status?: string; lote?: string; limite?: number } = {}) =>
    api.get<JobDetalheOut[]>("/jobs", { params }).then((r) => r.data),
  obter: (id: number) => api.get<JobDetalheOut>(`/jobs/${id}`).then((r) => r.data),
};

// ------------------------------------------------------------------ codigos de ocorrencia
export const notas = {
  listar: () => api.get<NotaOut[]>("/notas").then((r) => r.data),
  /** Sem `confirmar`: so a previa. Com `confirmar`: aplica o mesmo arquivo. */
  enviarPlanilha: (arquivo: File, confirmar: boolean) => {
    const corpo = new FormData();
    corpo.append("arquivo", arquivo, arquivo.name);
    return api
      .post<PreviaPlanilhaNotas>("/notas/planilha", corpo, { params: { confirmar } })
      .then((r) => r.data);
  },
};

// ------------------------------------------------------------------ exportacao
export type FiltroExportacao = {
  lote?: string;
  de?: string;
  ate?: string;
  status?: "decididas" | "todas";
  formato: "csv" | "xlsx";
};

/** Nome do arquivo no Content-Disposition, com um padrao se nao vier. */
function nomeDoArquivo(disposicao: string | undefined, padrao: string): string {
  const m = /filename="?([^";]+)"?/.exec(disposicao ?? "");
  return m?.[1] ?? padrao;
}

/** Baixa um arquivo de uma rota da API (com token) e devolve o nome salvo. */
export async function baixar(rota: string, params: object, padrao: string): Promise<string> {
  const r = await api.get<Blob>(rota, { params, responseType: "blob" });
  const nome = nomeDoArquivo(r.headers["content-disposition"], padrao);
  salvarBlob(r.data, nome);
  return nome;
}

/** Entrega um blob ao navegador como download. */
export function salvarBlob(dados: Blob, nome: string): void {
  const url = URL.createObjectURL(dados);
  const link = document.createElement("a");
  link.href = url;
  link.download = nome;
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export const exportacoes = {
  /** Baixa o arquivo (a rota exige token, entao nao serve um link direto). */
  decisoes: async (filtro: FiltroExportacao) => {
    const r = await api.get<Blob>("/exportacoes/decisoes", { params: filtro, responseType: "blob" });
    const nome = nomeDoArquivo(r.headers["content-disposition"], `decisoes.${filtro.formato}`);
    const url = URL.createObjectURL(r.data);
    const link = document.createElement("a");
    link.href = url;
    link.download = nome;
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    return nome;
  },
};

// ------------------------------------------------------------------ quarentena
export const quarentena = {
  listar: (params: {
    tipo?: string;
    severidade?: string;
    resolvido?: boolean;
    lote?: string;
    medidor?: string;
    leitura?: number;
    pagina?: number;
    por_pagina?: number;
  }) => api.get<PaginaQuarentena>("/quarentena", { params }).then((r) => r.data),
  /** CSV do filtro da tela (mesmos parametros da listagem, sem pagina). */
  exportar: (params: {
    tipo?: string;
    severidade?: string;
    resolvido?: boolean;
    lote?: string;
    medidor?: string;
    leitura?: number;
  }) => baixar("/quarentena/exportar", params, "quarentena.csv"),
  resumo: () =>
    api
      .get<Record<string, { pendentes: number; resolvidos: number }>>("/quarentena/resumo")
      .then((r) => r.data),
  resolver: (id: number, observacao?: string) =>
    api.post<QuarentenaOut>(`/quarentena/${id}/resolver`, { observacao }).then((r) => r.data),
  /** Por ids (ate 500) ou por filtro com a contagem vista (`esperado`; mudou = 409 com `atual`). */
  resolverLote: (dados: ResolverLoteQuarentenaIn) =>
    api.post<ResolverLoteQuarentenaOut>("/quarentena/resolver-lote", dados).then((r) => r.data),
};

// ------------------------------------------------------------------ metricas
export type MetricasQualidade = S["QualidadeOut"];
export type MetricasDrift = S["DriftOut"];
export type LoteDrift = S["LoteDriftOut"];
export type SinalDrift = S["SinalOut"];
export type AutoAprovacao = S["AutoAprovacaoOut"];
export type ConcordanciaAuditoria = S["ConcordanciaAuditoriaOut"];
export type ItemAuditoria = S["ItemAuditoriaOut"];
export type ConcordanciaSugestao = S["ConcordanciaSugestaoOut"];
export type ConcordanciaFila = S["ConcordanciaFilaOut"];
export type ConcordanciaPolitica = S["ConcordanciaPoliticaOut"];
export type AuditoriaDecisao = S["AuditoriaDecisaoOut"];

export const metricas = {
  qualidade: () => api.get<MetricasQualidade>("/metricas/qualidade").then((r) => r.data),
  drift: () => api.get<MetricasDrift>("/metricas/drift").then((r) => r.data),
  autoAprovacao: () => api.get<AutoAprovacao>("/metricas/auto-aprovacao").then((r) => r.data),
  auditoria: () => api.get<ConcordanciaAuditoria>("/metricas/auditoria").then((r) => r.data),
  sugestao: (politica?: string, periodo: { de?: string; ate?: string } = {}) =>
    api
      .get<ConcordanciaSugestao>("/metricas/sugestao", { params: { politica, ...periodo } })
      .then((r) => r.data),
};

// ------------------------------------------------------------------ painel de operacao
export type PainelOperacao = S["PainelOperacaoOut"];
export type PeriodoPainel = PainelOperacao["periodo"];

export const painel = {
  /** `personalizado` exige `de` e `ate` (AAAA-MM-DD, dias de Recife). */
  operacao: (periodo: PeriodoPainel, intervalo: { de?: string; ate?: string } = {}) =>
    api
      .get<PainelOperacao>("/painel/operacao", { params: { periodo, ...intervalo } })
      .then((r) => r.data),
  /** Lotes atrasados e em atencao (aviso no menu Lotes). */
  prazo: () => api.get<ResumoPrazo>("/painel/prazo").then((r) => r.data),
};

// ------------------------------------------------------------------ auditoria amostral
export const auditoria = {
  proxima: () => api.post<ItemAuditoria>("/auditoria/proxima").then((r) => r.data),
  liberar: (codigo: string) => api.post(`/auditoria/${codigo}/liberar`),
  decidir: (codigo: string, dados: DecisaoIn) =>
    api.post<AuditoriaDecisao>(`/auditoria/${codigo}/decisao`, dados).then((r) => r.data),
};

// ------------------------------------------------------------------ usuarios
export type UsuarioNome = S["UsuarioNomeOut"];

export const usuarios = {
  listar: () => api.get<UsuarioOut[]>("/usuarios").then((r) => r.data),
  /** Supervisor e acima: id, nome e papel (filtros "decidido por" e "usuário"). */
  nomes: () => api.get<UsuarioNome[]>("/usuarios/nomes").then((r) => r.data),
  criar: (dados: UsuarioIn) => api.post<UsuarioOut>("/usuarios", dados).then((r) => r.data),
  atualizar: (id: number, dados: UsuarioPatch) =>
    api.patch<UsuarioOut>(`/usuarios/${id}`, dados).then((r) => r.data),
};

// ------------------------------------------------------------------ leva B
export type OrdemFila = "antigas" | "recentes" | "score";
export type MinhaConta = S["MinhaContaOut"];
export type ResumoPrazo = S["ResumoPrazoOut"];
export type RegraPrazo = S["RegraPrazoOut"];
export type LeituraConsulta = S["LeituraConsultaOut"];
export type PaginaConsulta = S["Pagina_LeituraConsultaOut_"];
export type SituacaoConsulta = LeituraConsulta["situacao"];
export type LinhaDoTempo = S["LinhaDoTempoOut"];
export type EventoLinhaDoTempo = S["EventoLinhaDoTempoOut"];
export type ReaberturaOut = S["ReaberturaOut"];
export type Divergencia = S["DivergenciaOut"];
export type PaginaDivergencias = S["Pagina_DivergenciaOut_"];
export type Atividade = S["AtividadeOut"];
export type PaginaAtividades = S["Pagina_AtividadeOut_"];
export type Saude = S["SaudeOut"];
export type Retencao = S["RetencaoOut"];

export type FiltroConsulta = {
  medidor?: string;
  lote?: string;
  nota?: string;
  situacao?: Exclude<SituacaoConsulta, "decidida">;
  fila_sugerida?: FilaSugerida;
  de?: string;
  ate?: string;
  periodo_por?: "ingestao" | "decisao";
  decidido_por?: number;
  leitura?: number;
};
export type OrdemConsulta = "ingestao" | "decisao" | "lote" | "situacao" | "nota";
export type Direcao = "asc" | "desc";

export const consulta = {
  listar: (
    filtro: FiltroConsulta & {
      ordenar?: OrdemConsulta;
      direcao?: Direcao;
      pagina?: number;
      por_pagina?: number;
    },
  ) => api.get<PaginaConsulta>("/leituras", { params: filtro }).then((r) => r.data),
  exportar: (filtro: FiltroConsulta & { ordenar?: OrdemConsulta; direcao?: Direcao }) =>
    baixar("/leituras/exportar", filtro, "consulta_leituras.csv"),
  linhaDoTempo: (id: number) =>
    api.get<LinhaDoTempo>(`/leituras/${id}/linha-do-tempo`).then((r) => r.data),
  /** Supervisor: reabre a decisao. Analista: desfaz a propria decisao logo depois dela. */
  reabrir: (id: number, motivo: string) =>
    api.post<ReaberturaOut>(`/leituras/${id}/reabrir`, { motivo }).then((r) => r.data),
};

export const divergencias = {
  listar: (params: {
    situacao?: "pendente" | "reaberta" | "mantida" | "superada" | "todas";
    lote?: string;
    pagina?: number;
    por_pagina?: number;
  }) => api.get<PaginaDivergencias>("/divergencias", { params }).then((r) => r.data),
  manter: (codigo: string, motivo?: string) =>
    api.post(`/divergencias/${codigo}/manter`, { motivo: motivo || null }),
  reabrir: (codigo: string, motivo: string) =>
    api.post<ReaberturaOut>(`/divergencias/${codigo}/reabrir`, { motivo }).then((r) => r.data),
};

export const atividades = {
  listar: (params: {
    usuario?: number;
    acao?: string;
    de?: string;
    ate?: string;
    pagina?: number;
    por_pagina?: number;
  }) => api.get<PaginaAtividades>("/registro-atividades", { params }).then((r) => r.data),
  acoes: () => api.get<string[]>("/registro-atividades/acoes").then((r) => r.data),
};

export const processamento = {
  saude: () => api.get<Saude>("/processamento/saude").then((r) => r.data),
  triagem: (loteId: number) =>
    api.post<JobOut>(`/processamento/lotes/${loteId}/triagem`).then((r) => r.data),
  recalcular: (loteId: number, politica?: string) =>
    api
      .post<JobOut>(`/processamento/lotes/${loteId}/recalcular`, { politica: politica || null })
      .then((r) => r.data),
  sortearAuditoria: () =>
    api.post<Record<string, number>>("/processamento/auditoria/sortear").then((r) => r.data),
  prazo: () => api.get<RegraPrazo>("/processamento/prazo").then((r) => r.data),
  gravarPrazo: (regra: RegraPrazo) =>
    api.put<RegraPrazo>("/processamento/prazo", regra).then((r) => r.data),
  retencao: () => api.get<Retencao>("/processamento/retencao").then((r) => r.data),
};
