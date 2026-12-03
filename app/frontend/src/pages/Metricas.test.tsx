/**
 * Tela de metricas do M8: baseline, auto-aprovacao desligada com o motivo e o
 * contador dos 600, drift com alerta e auditoria. API mockada, valores ficticios.
 */
import { MantineProvider } from "@mantine/core";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { AxiosError, type AxiosResponse } from "axios";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type {
  AutoAprovacao,
  ConcordanciaAuditoria,
  ConcordanciaFila,
  ConcordanciaSugestao,
  LoteDrift,
  MetricasDrift,
  MetricasQualidade,
  SinalDrift,
} from "../api/servicos";

vi.mock("../api/servicos", async (importar) => {
  const real = await importar<typeof import("../api/servicos")>();
  return {
    ...real,
    metricas: {
      qualidade: vi.fn(),
      drift: vi.fn(),
      autoAprovacao: vi.fn(),
      auditoria: vi.fn(),
      sugestao: vi.fn(),
    },
  };
});

import { metricas } from "../api/servicos";
import { Metricas } from "./Metricas";

const m = vi.mocked(metricas);
const LOTE_A = "PSP_EXTRATLEITIMPL_990526_0001";
const LOTE_B = "PSP_EXTRATLEITIMPL_990726_0001";

const decisoes = (com_foto: number, rej: number, fila: number, apr: number, rep: number) => ({
  com_foto,
  contagens: {
    auto_rejeitada: rej,
    auto_aprovada: 0,
    fila_humana: fila,
    aprovada_humano: apr,
    reprovada_humano: rep,
    em_processamento: 0,
  },
  taxas: {
    auto_rejeitada: rej / com_foto,
    auto_aprovada: 0,
    fila_humana: fila / com_foto,
    aprovada_humano: apr / com_foto,
    reprovada_humano: rep / com_foto,
    em_processamento: 0,
  },
});

const qualidade: MetricasQualidade = {
  periodo: { de: "2026-05-20", ate: "2026-07-03" },
  total_leituras: 120,
  com_foto: 100,
  sem_foto: 20,
  auto_decididas: { quantidade: 4, percentual: 4 },
  fila_humana: { pendentes: 90, decididas: 6 },
  por_status: { fila_humana: 90, rejeitada_qualidade: 4 },
  quarentena_por_tipo: { foto_orfa: 3 },
  defeitos_qualidade: { glare: 2 },
  revisoes_por_decisao: { aprovada: 4, reprovada: 2 },
  produtividade_por_auditor: [],
  tempo_medio_decisao_segundos: 12,
  decididas_conta_teste: 55,
  jobs: {},
  baseline: { lotes: [LOTE_A, LOTE_B], ...decisoes(100, 4, 90, 4, 2) },
  por_lote: [
    { lote: LOTE_A, data_extracao: "2026-05-20", ...decisoes(50, 1, 45, 2, 2) },
    { lote: LOTE_B, data_extracao: "2026-07-03", ...decisoes(50, 3, 45, 2, 0) },
  ],
  por_detector: [{ detector: "heuristica@v1", politica: "politica@v1", ...decisoes(100, 4, 90, 4, 2) }],
  concordancia_maquina_humano: [
    {
      fonte: "producao",
      escopo: "decisoes de auditor (fora da amostra)",
      politica: "politica@v1",
      n: 6,
      matriz: { rejeita_ilegivel: 0, rejeita_legivel: 0, passa_ilegivel: 2, passa_legivel: 4 },
      concordancia: 4 / 6,
      kappa: 0,
    },
  ],
};

const sinal = (valor: number, baseline: number, alerta = false): SinalDrift => ({
  valor,
  baseline,
  desvio: valor - baseline,
  alerta,
  n: 50,
  z: null,
});

function lote(nome: string, na_baseline: boolean, rej: number, alertas: string[]): LoteDrift {
  return {
    lote_id: na_baseline ? 1 : 2,
    lote: nome,
    data_extracao: null,
    na_baseline,
    total: 60,
    com_foto: 50,
    por_status: {},
    quarentena_por_tipo: {},
    modelos: ["heuristica@v1"],
    taxa_reprovacao_humana: null,
    n_fotos_com_score: 50,
    amostra_insuficiente: false,
    p_ruim_medio: 0.1,
    sinais: {
      classes: { fora_de_foco: sinal(0.05, 0.05), glare: sinal(0, 0) },
      taxa_auto_rejeicao: sinal(rej, 0.02, alertas.length > 0),
      confianca_media: sinal(0.9, 0.9),
      discordancia: sinal(0.1, 0.1),
      zona_cinzenta: sinal(0.04, 0.04),
    },
    alertas,
  };
}

const drift: MetricasDrift = {
  politica: "politica@v1",
  detector: "heuristica@v1",
  limiar_rejeita: 0.85,
  criterio: {
    min_fotos: 100,
    min_pares_discordancia: 30,
    classe_ativa: 0.5,
    inicio_zona_cinzenta: 0.5,
    desvio_classe: 0.1,
    desvio_rejeicao: 0.1,
    lotes_seguidos_rejeicao: 3,
    queda_confianca: 0.05,
    lotes_seguidos_confianca: 2,
    subida_discordancia: 0.1,
    subida_zona_cinzenta: 0.1,
    z_carta_p: 3,
    min_lotes_phi: 5,
  },
  baseline: {
    lotes: [LOTE_A],
    n_fotos_com_score: 50,
    n_pares_discordancia: 40,
    valores: {
      classes: { fora_de_foco: 0.05, glare: 0 },
      taxa_auto_rejeicao: 0.02,
      zona_cinzenta: 0.04,
      p_ruim_medio: 0.1,
      confianca_media: 0.9,
      discordancia: 0.1,
    },
    sobredispersao: { taxa_auto_rejeicao: 1 },
    sobredispersao_estimada: { taxa_auto_rejeicao: 4.9 },
  },
  lotes: [
    lote(LOTE_A, true, 0.02, []),
    lote(LOTE_B, false, 0.3, ["auto-rejeicao: +28.0 p.p. contra a baseline, 3 lotes seguidos"]),
  ],
};

const auto: AutoAprovacao = {
  politica: "politica@v1",
  detector: "heuristica@v1",
  limiar_rejeita: 0.85,
  limiar_aprova: null,
  ativa: false,
  contador_aplicavel: false,
  motivo:
    "Auto-aprovacao desligada: politica@v1 nao define limiar_aprova, e o detector heuristica@v1 nao tem zona de aprovacao com erro baixo.",
  alvo_erro: 0.005,
  confianca: 0.95,
  necessarias: 600,
  fotos_na_zona: null,
  rotuladas_na_zona: 0,
  erros: 0,
  acumuladas_sem_erro: 0,
  limite_superior_erro: null,
  meta_atingida: false,
  diagnostico: {
    limiar: 0.05,
    fonte: "lab02",
    n: 20,
    ilegiveis: 7,
    taxa_erro: 0.35,
    limite_inferior_erro: 0.18,
  },
};

const autoLigada: AutoAprovacao = {
  ...auto,
  politica: "politica@vX",
  limiar_aprova: 0.04,
  ativa: true,
  contador_aplicavel: true,
  motivo: "politica@vX define limiar_aprova = 0.04.",
  fotos_na_zona: 40,
  rotuladas_na_zona: 12,
  acumuladas_sem_erro: 12,
  limite_superior_erro: 0.2209,
};

const auditoria: ConcordanciaAuditoria = {
  rotulos_de_calibracao: { lab02: 500, a: 0, b: 0, desempate: 0, inspecao_m5: 0 },
  exclusao_incompleta: ["inspecao_m5"],
  taxa_configurada: 0.07,
  min_pares: 10,
  detalhe: true,
  auto_aprovadas: {
    detector: "heuristica@v1",
    politica: "politica@v1",
    etapa: "qualidade",
    n: 0,
    erros: 0,
    taxa_erro: null,
    limite_superior_erro: null,
    alvo_erro: 0.005,
    necessarias: 598,
    alvo_atingido: false,
    suprimido: false,
  },
  auto_rejeitadas: {
    detector: "heuristica@v1",
    politica: "politica@v1",
    etapa: "qualidade",
    n: 12,
    erros: 1,
    taxa_erro: 1 / 12,
    limite_superior_erro: 0.339,
    alvo_erro: 0.01,
    necessarias: 473,
    alvo_atingido: false,
    suprimido: false,
  },
  taxa_auto_rejeitada: 1,
  invalidadas: 0,
  estratos_auto_aprovadas: [],
  estratos_auto_rejeitadas: [],
  decisoes_na_fila: 100,
  sorteadas: 7,
  taxa_observada: 0.07,
  pendentes: 3,
  decididas: 4,
  total: {
    n: 4,
    concordancia_decisao: 0.75,
    kappa_decisao: 0.5,
    concordancia_motivo: 0.5,
    kappa_motivo: 1 / 3,
    suprimido: false,
  },
  por_lote: [],
  serie: [
    {
      dia: "2026-10-15",
      n: 2,
      concordancia_decisao: 1,
      kappa_decisao: null,
      concordancia_motivo: 1,
      kappa_motivo: null,
    },
    {
      dia: "2026-10-16",
      n: 4,
      concordancia_decisao: 0.75,
      kappa_decisao: 0.5,
      concordancia_motivo: 0.5,
      kappa_motivo: 1 / 3,
    },
  ],
};

const fila = (
  f: ConcordanciaFila["fila"],
  d: number,
  apr: number,
  rep: number,
  conc: number | null,
  extra: Partial<ConcordanciaFila> = {},
): ConcordanciaFila => ({
  fila: f,
  decididas: d,
  aprovadas: apr,
  reprovadas: rep,
  em_lote: 0,
  concordancia: conc,
  reprovadas_com_motivo_sugerido: 0,
  motivo_top1: null,
  motivo_top2: null,
  reprovadas_com_motivo_do_modelo: null,
  motivo_top1_modelo: null,
  motivo_top2_modelo: null,
  ...extra,
});

// So decisoes UNITARIAS em `decididas`/`filas`; o lote vem a parte.
const sugestao: ConcordanciaSugestao = {
  decididas: 140,
  filas: [
    fila("sugere_reprovar", 80, 8, 72, 0.9, {
      reprovadas_com_motivo_sugerido: 50,
      motivo_top1: 0.62,
      motivo_top2: 0.84,
      reprovadas_com_motivo_do_modelo: 40,
      motivo_top1_modelo: 0.7,
      motivo_top2_modelo: 0.9,
    }),
    fila("atencao", 10, 1, 9, null, { reprovadas_com_motivo_sugerido: 6, motivo_top1: 0.5, motivo_top2: 0.6667 }),
    fila("confirmar_leitura", 50, 40, 10, 0.8),
    fila("sem_foto", 0, 0, 0, null),
  ],
  politica: "politica@v3",
  decididas_em_lote: 300,
  filas_lote: [
    fila("sugere_reprovar", 200, 5, 195, 0.975, { em_lote: 200 }),
    fila("confirmar_leitura", 100, 100, 0, 1, { em_lote: 100 }),
  ],
  por_politica: [
    {
      politica: "politica@v3",
      decididas: 120,
      decididas_em_lote: 280,
      filas: [fila("sugere_reprovar", 70, 7, 63, 0.9), fila("confirmar_leitura", 50, 40, 10, 0.8)],
      filas_lote: [],
    },
    {
      politica: "politica@v1",
      decididas: 20,
      decididas_em_lote: 20,
      filas: [fila("sugere_reprovar", 10, 1, 9, 0.9)],
      filas_lote: [],
    },
  ],
};

function renderizar(esquema: "light" | "dark" = "light") {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <MantineProvider forceColorScheme={esquema}>
      <QueryClientProvider client={client}>
        <Metricas />
      </QueryClientProvider>
    </MantineProvider>,
  );
}

describe("Metricas", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    m.qualidade.mockResolvedValue(qualidade);
    m.drift.mockResolvedValue(drift);
    m.autoAprovacao.mockResolvedValue(auto);
    m.auditoria.mockResolvedValue(auditoria);
    m.sugestao.mockResolvedValue(sugestao);
  });

  it("concordancia com a sugestao: numero principal so unitario, top-k amplo e do modelo", async () => {
    renderizar();
    const painel = await screen.findByTestId("painel-sugestao");
    expect(within(painel).getByTestId("sugestao-unitarias")).toHaveTextContent("140 decisões unitárias");
    const tabela = within(painel).getByTestId("tabela-sugestao");
    const linha = (rotulo: string) => within(tabela).getByText(rotulo).closest("tr")!;
    const reprovar = linha("Sugere reprovar");
    expect(reprovar).toHaveTextContent("80");
    expect(reprovar).toHaveTextContent(/90,0\s*%.*reprovadas/);
    expect(reprovar).toHaveTextContent("62,0% · 84,0% (n 50)");
    expect(reprovar).toHaveTextContent("70,0% · 90,0% (n 40)"); // vocabulario do modelo
    expect(linha("Atenção")).toHaveTextContent("sem lado sugerido");
    expect(linha("Confirmar leitura")).toHaveTextContent(/80,0\s*%.*aprovadas/);
    expect(linha("Sem foto")).toHaveTextContent("—");
  });

  it("fila com lado sugerido e sem decisao: traco, nao 'sem lado sugerido'", async () => {
    m.sugestao.mockResolvedValue({
      ...sugestao,
      decididas: 1,
      filas: [
        fila("sugere_reprovar", 0, 0, 0, null),
        fila("atencao", 0, 0, 0, null),
        fila("confirmar_leitura", 1, 0, 1, 0),
      ],
    });
    renderizar();
    const tabela = await screen.findByTestId("tabela-sugestao");
    const linha = (rotulo: string) => within(tabela).getByText(rotulo).closest("tr")!;
    expect(linha("Sugere reprovar")).not.toHaveTextContent("sem lado sugerido");
    expect(linha("Sugere reprovar").children[4]).toHaveTextContent("—");
    expect(linha("Atenção")).toHaveTextContent("sem lado sugerido");
    expect(linha("Confirmar leitura")).toHaveTextContent(/0,0\s*%.*aprovadas/);
  });

  it("top-k amplo: reprovadas com motivo sem significado contadas a parte, tambem no lote", async () => {
    m.sugestao.mockResolvedValue({
      ...sugestao,
      decididas: 2,
      filas: [
        fila("sugere_reprovar", 2, 0, 2, 1, {
          reprovadas_com_motivo_sugerido: 1,
          motivo_top1: 1,
          motivo_top2: 1,
          reprovadas_motivo_sem_significado: 1,
        }),
      ],
      decididas_em_lote: 12,
      filas_lote: [
        fila("sugere_reprovar", 12, 0, 12, 1, {
          em_lote: 12,
          reprovadas_com_motivo_sugerido: 0,
          motivo_top1: null,
          motivo_top2: null,
          reprovadas_motivo_sem_significado: 12,
        }),
      ],
    });
    renderizar();
    const tabela = await screen.findByTestId("tabela-sugestao");
    expect(within(tabela).getByTestId("sem-significado-sugere_reprovar")).toHaveTextContent(
      "1 fora (motivo sem significado)",
    );
    const lote = screen.getByTestId("sugestao-lote");
    const linha = within(lote).getByText("Sugere reprovar").closest("tr")!;
    expect(linha).toHaveTextContent("—");
    expect(linha).toHaveTextContent("12 fora (motivo sem significado)");
    expect(screen.getByText(/ficam fora dos dois top-k e são contadas à parte/)).toBeInTheDocument();
  });

  it("lote a parte e rotulado, fora do numero principal", async () => {
    renderizar();
    const lote = await screen.findByTestId("sugestao-lote");
    expect(lote).toHaveTextContent("Decisões em lote");
    expect(lote).toHaveTextContent("à parte");
    expect(lote).toHaveTextContent("300 decisões");
    expect(within(lote).getByText("Sugere reprovar").closest("tr")).toHaveTextContent("97,5%");
    expect(within(screen.getByTestId("tabela-sugestao")).queryByText("200")).not.toBeInTheDocument();
  });

  it("por politica: tabela sem filtro; o seletor pede a politica a API", async () => {
    renderizar();
    const tabela = await screen.findByTestId("tabela-por-politica");
    expect(within(tabela).getByText("politica@v3").closest("tr")).toHaveTextContent("120");
    expect(within(tabela).getByText("politica@v1")).toBeInTheDocument();

    // sem filtro o topo e da vigente, rotulado
    expect(screen.getByTestId("sugestao-politica")).toHaveTextContent("Política: politica@v3 vigente");

    m.sugestao.mockImplementation(async (p?: string) =>
      p === "politica@v1"
        ? {
            ...sugestao,
            politica: "politica@v1",
            decididas: 20,
            filas: [fila("sugere_reprovar", 20, 2, 18, 0.9, { reprovadas_com_motivo_sugerido: 10, motivo_top1: 0.5, motivo_top2: 0.7 })],
          }
        : sugestao,
    );
    fireEvent.click(screen.getByRole("textbox", { name: "política da sugestão" }));
    fireEvent.click(await screen.findByRole("option", { name: "politica@v1" }));
    await waitFor(() => expect(m.sugestao).toHaveBeenCalledWith("politica@v1", { de: undefined, ate: undefined }));
    expect(await screen.findByText("20 decisões unitárias")).toBeInTheDocument();
    expect(screen.getByTestId("sugestao-politica")).toHaveTextContent("Política: politica@v1");
    expect(screen.getByTestId("sugestao-politica")).not.toHaveTextContent("vigente");
    // por_politica vem completo mesmo com filtro
    expect(within(screen.getByTestId("tabela-por-politica")).getByText("politica@v3")).toBeInTheDocument();
    // v1 nao tem cabeca de motivo: top-k do modelo nulo vira traco com explicacao
    const linha = within(screen.getByTestId("tabela-sugestao")).getByText("Sugere reprovar").closest("tr")!;
    expect(linha).toHaveTextContent("50,0% · 70,0% (n 10)");
    expect(linha.lastElementChild).toHaveTextContent("—");
    expect(screen.getByTestId("sem-motivo-modelo")).toHaveTextContent("só a v3 tem");
  });

  it("503 sem politica vigente: mostra a mensagem da API no lugar do painel", async () => {
    m.sugestao.mockRejectedValue(
      new AxiosError("503", "503", undefined, null, {
        status: 503,
        data: { detail: "nenhuma politica vigente: detector nao configurado" },
      } as AxiosResponse),
    );
    renderizar();
    expect(await screen.findByTestId("sugestao-sem-vigente")).toHaveTextContent(
      "Sem política vigente da sugestão: nenhuma politica vigente: detector nao configurado",
    );
    expect(screen.queryByText(/Não foi possível carregar parte das métricas/)).not.toBeInTheDocument();
    // sem politicas com decisao no 503: nada para consultar
    expect(screen.queryByTestId("seletor-politica")).not.toBeInTheDocument();
  });

  it("503 sem politica vigente: o seletor de politica historica continua disponivel", async () => {
    m.sugestao.mockImplementation(async (p?: string) => {
      if (p === "politica@v1") return { ...sugestao, politica: "politica@v1", decididas: 20 };
      throw new AxiosError("503", "503", undefined, null, {
        status: 503,
        data: { detail: "detector mal configurado", politicas: ["politica@v3", "politica@v1"] },
      } as AxiosResponse);
    });
    renderizar();
    const card = await screen.findByTestId("sugestao-sem-vigente");
    expect(card).toHaveTextContent("Escolha uma política histórica");
    fireEvent.click(within(card).getByRole("textbox", { name: "política da sugestão" }));
    fireEvent.click(await screen.findByRole("option", { name: "politica@v1" }));
    await waitFor(() => expect(m.sugestao).toHaveBeenCalledWith("politica@v1", { de: undefined, ate: undefined }));
    expect(await screen.findByText("20 decisões unitárias")).toBeInTheDocument();
    expect(screen.getByTestId("sugestao-politica")).toHaveTextContent("Política: politica@v1");
    expect(screen.queryByTestId("sugestao-sem-vigente")).not.toBeInTheDocument();
  });

  it("sem decisao com fila sugerida: mensagem de vazio", async () => {
    m.sugestao.mockResolvedValue({ decididas: 0, filas: [], decididas_em_lote: 0, filas_lote: [], por_politica: [] });
    renderizar();
    expect(await screen.findByTestId("sugestao-vazia")).toBeInTheDocument();
  });

  it("auto-aprovacao fica numa secao rotulada como legado", async () => {
    renderizar();
    const secao = await screen.findByTestId("secao-legado");
    expect(within(secao).getByText("legado")).toBeInTheDocument();
    expect(within(secao).getByTestId("auto-aprovacao")).toBeInTheDocument();
    const tabela = await screen.findByTestId("tabela-baseline");
    expect(within(tabela).getByText("Auto-rejeitada (legado)")).toBeInTheDocument();
  });

  it("explica a auto-aprovacao desligada, sem limiar candidato, e o contador contra os 600", async () => {
    renderizar();
    const painel = await screen.findByTestId("auto-aprovacao");
    expect(within(painel).getByText("auto-aprovação desligada")).toBeInTheDocument();
    expect(within(painel).getByText(/Por que a auto-aprovação está desligada/)).toBeInTheDocument();
    expect(within(painel).getByText(auto.motivo)).toBeInTheDocument();
    expect(within(painel).getByTestId("contador-600")).toHaveTextContent("0 de 600");
    expect(within(painel).getByTestId("limite-superior")).toHaveTextContent("—");
    expect(within(painel).getByText(/não se aplica a esta política/)).toBeInTheDocument();
    expect(within(painel).getByTestId("diagnostico-zona")).toHaveTextContent(
      "7 das 20 fotos com p_ruim ≤ 0,05 são ilegíveis (35,0%",
    );
    expect(painel).not.toHaveTextContent(/candidato do M8/);
    expect(within(painel).getByText("p_ruim ≥ 0,85")).toBeInTheDocument();
  });

  it("com limiar_aprova, conta e mostra o limite de Clopper-Pearson ao lado", async () => {
    m.autoAprovacao.mockResolvedValue(autoLigada);
    renderizar();
    const painel = await screen.findByTestId("auto-aprovacao");
    expect(within(painel).getByTestId("contador-600")).toHaveTextContent("12 de 600");
    expect(within(painel).getByTestId("limite-superior")).toHaveTextContent("22,09%");
    expect(within(painel).getByRole("progressbar")).toHaveAttribute("aria-valuenow", "2");
    expect(within(painel).getByText(/fica em 0 para este detector e limiar/)).toBeInTheDocument();
  });

  it("mostra a baseline dos lotes e as taxas por lote", async () => {
    renderizar();
    const tabela = await screen.findByTestId("tabela-baseline");
    const linha = within(tabela).getByText("Baseline (2 lotes)").closest("tr")!;
    expect(linha).toHaveTextContent("4,00%");
    expect(within(tabela).getByText("990526")).toBeInTheDocument();
    expect(screen.getByText("auditores (produção)")).toBeInTheDocument();
    expect(screen.getByText("decisoes de auditor (fora da amostra)")).toBeInTheDocument();
    expect(screen.getByTestId("contas-teste")).toHaveTextContent("55 leituras decididas por contas de teste");
  });

  it("drift: alerta com icone e rotulo, nunca so a cor", async () => {
    renderizar();
    const tabela = await screen.findByTestId("tabela-drift");
    expect(within(tabela).getByText(/⚠ auto-rejeicao: \+28.0 p.p./)).toBeInTheDocument();
    expect(within(tabela).getByText("✓ nenhum")).toBeInTheDocument();
    const grafico = screen.getByRole("img", { name: "Taxa de auto-rejeição" });
    const alerta = grafico.querySelector("[data-alerta]")!;
    expect(alerta).toHaveTextContent("⚠");
    expect(alerta.querySelector("path")).toHaveAttribute("fill", "var(--viz-critico)");
  });

  it("drift da politica@v2: grafico da unica chave dela (ilegivel), sem as 5 classes", async () => {
    const soIlegivel = (l: LoteDrift): LoteDrift => ({
      ...l,
      sinais: { ...l.sinais, classes: { ilegivel: sinal(0.05, 0.04) } },
    });
    m.drift.mockResolvedValue({
      ...drift,
      politica: "politica@v2",
      detector: "qualidade@v1",
      limiar_rejeita: 0.976,
      lotes: drift.lotes.map(soIlegivel),
    });
    renderizar();
    await screen.findByTestId("tabela-drift");
    expect(screen.getByRole("img", { name: "Classe ativa: Ilegível" })).toBeInTheDocument();
    expect(screen.queryByRole("img", { name: "Classe ativa: Fora de foco" })).toBeNull();
  });

  it("auditoria amostral: concordancia e kappa continuos", async () => {
    renderizar();
    const painel = await screen.findByTestId("painel-auditoria");
    const cartao = within(painel).getByText("Concordância").parentElement!;
    expect(cartao).toHaveTextContent("75,0%");
    expect(within(painel).getByText("0,500")).toBeInTheDocument();
    expect(within(painel).getByTestId("exclusao-incompleta")).toHaveTextContent("inspecao_m5");
    expect(within(painel).getByTestId("auditoria-auto")).toHaveTextContent(
      "12 auditadas, falso positivo 8,3% (até 33,9% com 95%). Alvo (precisão ≥ 99%) ainda não " +
        "sustentado: são precisas 473 auditorias com 1 erro(s).",
    );
    expect(within(painel).getByRole("img", { name: "concordância acumulada por dia" })).toBeInTheDocument();
  });

  it("10 auto-rejeicoes sem erro: mostra o limite de 25,9% e nao declara o alvo batido", async () => {
    m.auditoria.mockResolvedValue({
      ...auditoria,
      auto_rejeitadas: {
        detector: "heuristica@v1",
        politica: "politica@v1",
        etapa: "qualidade",
        n: 10,
        erros: 0,
        taxa_erro: 0,
        limite_superior_erro: 0.2589,
        alvo_erro: 0.01,
        necessarias: 299,
        alvo_atingido: false,
        suprimido: false,
      },
    });
    renderizar();
    const painel = await screen.findByTestId("painel-auditoria");
    const auto = within(painel).getByTestId("auditoria-auto");
    expect(auto).toHaveTextContent("falso positivo 0,0% (até 25,9% com 95%)");
    expect(auto).toHaveTextContent("ainda não sustentado: são precisas 299 auditorias");
    expect(auto).not.toHaveTextContent("sustentado com 95%");
  });

  it("auditoria para supervisor: sem contagens e com a medida oculta abaixo do minimo", async () => {
    m.auditoria.mockResolvedValue({
      ...auditoria,
      detalhe: false,
      decisoes_na_fila: null,
      sorteadas: null,
      taxa_observada: null,
      pendentes: null,
      decididas: null,
      total: {
        n: null,
        concordancia_decisao: null,
        kappa_decisao: null,
        concordancia_motivo: null,
        kappa_motivo: null,
        suprimido: true,
      },
      auto_aprovadas: {
        detector: "heuristica@v1",
        politica: "politica@v1",
        etapa: "qualidade",
        n: null,
        erros: null,
        taxa_erro: null,
        limite_superior_erro: null,
        alvo_erro: 0.01,
        necessarias: null,
        alvo_atingido: null,
        suprimido: true,
      },
      auto_rejeitadas: {
        detector: "heuristica@v1",
        politica: "politica@v1",
        etapa: "qualidade",
        n: null,
        erros: null,
        taxa_erro: null,
        limite_superior_erro: null,
        alvo_erro: 0.01,
        necessarias: null,
        alvo_atingido: null,
        suprimido: true,
      },
      invalidadas: null,
      por_lote: [],
      serie: [],
    });
    renderizar();
    const painel = await screen.findByTestId("painel-auditoria");
    expect(within(painel).queryByText("Sorteadas")).not.toBeInTheDocument();
    expect(within(painel).getByTestId("auditoria-suprimida")).toHaveTextContent("Menos de 10");
    expect(within(painel).getByTestId("auditoria-auto")).toHaveTextContent("oculto");
    expect(within(painel).queryByRole("img")).not.toBeInTheDocument();
  });

  it.each(["light", "dark"] as const)("graficos usam so tokens de tema (%s)", async (esquema) => {
    renderizar(esquema);
    await screen.findByTestId("tabela-drift");
    expect(document.documentElement).toHaveAttribute("data-mantine-color-scheme", esquema);
    const cores = [...document.querySelectorAll("svg.viz [fill], svg.viz [stroke]")].flatMap((el) =>
      ["fill", "stroke"].map((a) => el.getAttribute(a)).filter((v): v is string => v !== null),
    );
    expect(cores.length).toBeGreaterThan(0);
    expect(cores.every((c) => c.startsWith("var(--viz-") || c === "transparent" || c === "none")).toBe(true);
  });

  it("erro de carga aparece", async () => {
    m.drift.mockRejectedValue(new Error("x"));
    renderizar();
    expect(await screen.findByText(/Não foi possível carregar parte das métricas/)).toBeInTheDocument();
  });

  it("o periodo da tela Tecnico vai para a concordancia com a sugestao", async () => {
    renderizar();
    await screen.findByTestId("painel-sugestao");
    fireEvent.change(screen.getByLabelText("Decisões de"), { target: { value: "2026-11-01" } });
    fireEvent.change(screen.getByLabelText("até"), { target: { value: "2026-11-30" } });
    await waitFor(() =>
      expect(m.sugestao).toHaveBeenLastCalledWith(undefined, { de: "2026-11-01", ate: "2026-11-30" }),
    );
  });
});

