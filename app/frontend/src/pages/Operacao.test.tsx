/**
 * Painel de operacao: horas economizadas (cobertura, referencia provisoria, sem ganho),
 * decididas, ritmo (tempo de tela, cobertura), concordancia com a fila (poucos dados), prazo
 * D+1 (sem data de extracao), pendencias, motivos e a equipe. API mockada, numeros ficticios.
 */
import { MantineProvider } from "@mantine/core";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { PainelOperacao } from "../api/servicos";

vi.mock("../api/servicos", async (importar) => {
  const real = await importar<typeof import("../api/servicos")>();
  return { ...real, painel: { operacao: vi.fn() } };
});

import { painel } from "../api/servicos";
import { formatarHoras, Operacao } from "./Operacao";

const p = vi.mocked(painel);

type Horas = PainelOperacao["horas_economizadas"];
type Prazo = PainelOperacao["prazo"];

const HORAS: Horas = {
  horas: 12.4,
  fotos_total: 9100,
  fotos_com_tipo: 9000,
  fotos_medidas: 8200,
  fotos_sem_tipo: 100,
  referencia: {
    versao: "rotulador-v2.2",
    provisoria: true,
    origem: "rotulador manual v2.2, mediana de 1.000 fotos (um rotulador)",
    segundos: { sem_display: 1.1, ilegivel: 4.4, legivel: 6.65 },
  },
  versoes_no_periodo: ["rotulador-v2.2"],
  por_tipo: [],
  por_dia: ["22", "23", "24", "25", "26", "27", "28"].map((d, i) => ({ dia: `2026-11-${d}`, horas: i * 0.5 })),
};

const PRAZO: Prazo = {
  status: "atrasado",
  lote: "PSP_EXTRATLEITIMPL_990526_0001",
  extraido_em: "2026-11-25T06:00:00Z",
  prazo_em: "2026-11-27T03:00:00Z",
  idade_horas: 81,
  pendentes_no_lote: 40,
  lotes_pendentes: 3,
  lotes_atrasados: 1,
  lotes_sem_data: 0,
};

function dados(extra: Partial<PainelOperacao> = {}): PainelOperacao {
  return {
    periodo: "7d",
    de: "2026-11-22T03:00:00Z",
    ate: "2026-11-28T15:00:00Z",
    horas_economizadas: HORAS,
    decididas: { total: 9100, em_lote: 8200, uma_a_uma: 900 },
    pendencias: [
      { fila: "sugere_reprovar", total: 300 },
      { fila: "atencao", total: 40 },
      { fila: "confirmar_leitura", total: 1200 },
      { fila: "sem_foto", total: 12 },
    ],
    prazo: PRAZO,
    ritmo: {
      fotos_por_hora: 950.4,
      por_analista: [
        { usuario_id: 1, nome: "Ana", decididas: 6000, fotos_medidas: 5000, horas_medidas: 5, fotos_por_hora: 1000 },
        { usuario_id: 2, nome: "Bruno", decididas: 3100, fotos_medidas: 3000, horas_medidas: 5, fotos_por_hora: 600 },
      ],
    },
    reprovacoes_por_motivo: [
      { motivo: "foco", total: 500 },
      { motivo: "reflexo", total: 200 },
    ],
    acerto_da_fila: {
      concordou: 810,
      total: 900,
      taxa: 0.9,
      min_amostras: 30,
      por_fila: [
        { fila: "sugere_reprovar", concordou: 790, total: 880, taxa: 790 / 880 },
        { fila: "confirmar_leitura", concordou: 20, total: 20, taxa: 1 },
      ],
    },
    ...extra,
  };
}

function renderizar() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <MantineProvider>
      <QueryClientProvider client={client}>
        <Operacao />
      </QueryClientProvider>
    </MantineProvider>,
  );
}

describe("Operacao", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    p.operacao.mockResolvedValue(dados());
  });

  it("horas em destaque com cobertura, referencia provisoria e grafico por dia", async () => {
    renderizar();
    expect(await screen.findByTestId("horas-economizadas")).toHaveTextContent("12,4 h");
    expect(screen.getByTestId("cobertura")).toHaveTextContent("8.200 de 9.000 fotos resolvidas com tempo medido");
    expect(screen.getByTestId("fora-da-conta")).toHaveTextContent("100 sem foto ou sem tipo");
    expect(screen.getByRole("img", { name: "horas economizadas por dia" })).toBeInTheDocument();
    expect(p.operacao).toHaveBeenCalledWith("7d", {});
    // a explicacao descreve a referencia em uso
    fireEvent.click(screen.getByLabelText("como as horas são calculadas"));
    const explicacao = await screen.findByText(/a referência do tipo da foto menos o tempo de tela ativa/);
    expect(explicacao).toHaveTextContent("mediana do rotulador manual");
    expect(explicacao).toHaveTextContent("sem display 1,1 s; ilegível 4,4 s; legível 6,65 s");
    expect(explicacao).not.toHaveTextContent("processo antigo");
    expect(screen.getByTestId("horas-contexto")).toHaveTextContent(
      "frente à referência provisória (rotulador manual)",
    );
  });

  it("selo de referencia provisoria e um botao (abre pelo teclado)", async () => {
    renderizar();
    const selo = await screen.findByTestId("referencia-provisoria");
    expect(selo.tagName).toBe("BUTTON");
    expect(selo).toHaveTextContent("referência provisória (rotulador manual)");
    selo.focus();
    expect(selo).toHaveFocus();
    fireEvent.click(selo); // Enter/Espaco num <button> disparam click
    expect(await screen.findByText(/não é medido no piloto/)).toBeInTheDocument();
  });

  it("a tabela do grafico tem os mesmos numeros", async () => {
    renderizar();
    const bloco = await screen.findByTestId("bloco-horas");
    fireEvent.click(within(bloco).getByText("ver tabela"));
    const tabela = within(bloco).getByTestId("tabela-horas-por-dia");
    expect(tabela).toHaveTextContent("3,0 h");
    expect(tabela).toHaveTextContent("30 min");
  });

  it("valor negativo aparece como sem ganho no periodo", async () => {
    p.operacao.mockResolvedValue(dados({ horas_economizadas: { ...HORAS, horas: -0.5 } }));
    renderizar();
    expect(await screen.findByTestId("horas-economizadas")).toHaveTextContent("Sem ganho");
    expect(screen.getByTestId("horas-contexto")).toHaveTextContent("sem ganho no período");
    expect(screen.getByTestId("horas-contexto")).toHaveTextContent("30 min a mais");
  });

  it("sem medicao nao inventa horas", async () => {
    p.operacao.mockResolvedValue(
      dados({ horas_economizadas: { ...HORAS, horas: null, fotos_medidas: 0, fotos_sem_tipo: 0 } }),
    );
    renderizar();
    expect(await screen.findByTestId("horas-economizadas")).toHaveTextContent("—");
    expect(screen.getByText(/Ainda não há fotos resolvidas com tempo medido/)).toBeInTheDocument();
  });

  it("referencia medida nao mostra o selo provisorio", async () => {
    p.operacao.mockResolvedValue(
      dados({ horas_economizadas: { ...HORAS, referencia: { ...HORAS.referencia, provisoria: false } } }),
    );
    renderizar();
    await screen.findByTestId("horas-economizadas");
    expect(screen.queryByTestId("referencia-provisoria")).not.toBeInTheDocument();
  });

  it("decididas, ritmo com cobertura e tempo de tela, concordancia por fila", async () => {
    renderizar();
    const decididas = await screen.findByTestId("bloco-decididas");
    expect(decididas).toHaveTextContent("8.200 em lote · 900 uma a uma");
    const ritmo = screen.getByTestId("bloco-ritmo");
    expect(ritmo).toHaveTextContent("950 fotos/h");
    expect(ritmo).toHaveTextContent("não hora trabalhada");
    expect(ritmo).toHaveTextContent("medido em 8.000 de 9.100 fotos");
    const conc = screen.getByTestId("bloco-acerto");
    expect(conc).toHaveTextContent("Concordância com a fila sugerida (decisões uma a uma)");
    expect(conc).toHaveTextContent("90%");
    expect(screen.getByTestId("concordancia-sugere_reprovar")).toHaveTextContent("90% (n = 880)");
    // menos de 30 decisoes na fila: poucos dados em vez da taxa
    expect(screen.getByTestId("concordancia-confirmar_leitura")).toHaveTextContent("poucos dados (n = 20)");
    const equipe = screen.getByTestId("bloco-ritmo-equipe");
    expect(within(equipe).getByText("Com tempo medido")).toBeInTheDocument();
    expect(within(equipe).getByText("Fotos por hora de tela")).toBeInTheDocument();
  });

  it("concordancia geral com poucas decisoes mostra poucos dados", async () => {
    p.operacao.mockResolvedValue(
      dados({ acerto_da_fila: { concordou: 4, total: 5, taxa: 0.8, min_amostras: 30, por_fila: [] } }),
    );
    renderizar();
    const conc = await screen.findByTestId("bloco-acerto");
    expect(conc).toHaveTextContent("poucos dados");
    expect(conc).not.toHaveTextContent("80%");
  });

  it("prazo atrasado com selo e o fim do D+1", async () => {
    renderizar();
    const prazo = await screen.findByTestId("bloco-prazo");
    expect(within(prazo).getByTestId("status-atrasado")).toHaveTextContent("atrasado");
    expect(prazo).toHaveTextContent("há 3 dias");
    expect(prazo).toHaveTextContent("prazo até 26/11, 23:59");
    expect(screen.getByTestId("bloco-pendencias")).toHaveTextContent("1.552");
  });

  it("lote sem data de extracao nao aparece como no prazo", async () => {
    p.operacao.mockResolvedValue(
      dados({
        prazo: {
          ...PRAZO,
          status: "sem_data",
          lote: null,
          extraido_em: null,
          prazo_em: null,
          idade_horas: null,
          lotes_atrasados: 0,
          lotes_sem_data: 2,
        },
      }),
    );
    renderizar();
    const prazo = await screen.findByTestId("bloco-prazo");
    expect(within(prazo).getByTestId("status-indefinido")).toHaveTextContent("sem data de extração");
    expect(within(prazo).queryByTestId("status-ok")).not.toBeInTheDocument();
    expect(prazo).toHaveTextContent("2 lotes sem data de extração");
  });

  it("troca de periodo consulta de novo; hoje nao tem grafico por dia", async () => {
    renderizar();
    await screen.findByTestId("horas-economizadas");
    p.operacao.mockResolvedValue(dados({ periodo: "hoje" }));
    fireEvent.click(screen.getByText("Hoje"));
    await waitFor(() => expect(p.operacao).toHaveBeenLastCalledWith("hoje", {}));
    await waitFor(() =>
      expect(screen.queryByRole("img", { name: "horas economizadas por dia" })).not.toBeInTheDocument(),
    );
    fireEvent.click(screen.getByText("30 dias"));
    await waitFor(() => expect(p.operacao).toHaveBeenLastCalledWith("30d", {}));
  });

  it("formatarHoras: minutos abaixo de 1 h, horas com uma casa a partir dai", () => {
    expect(formatarHoras(0)).toBe("0 min");
    expect(formatarHoras(5 / 3600)).toBe("menos de 1 min");
    expect(formatarHoras(0.25)).toBe("15 min");
    expect(formatarHoras(1)).toBe("1,0 h");
    expect(formatarHoras(12.44)).toBe("12,4 h");
    expect(formatarHoras(-0.1)).toBe("-6 min");
  });

  it("periodo personalizado pede de e ate; invertido nao consulta", async () => {
    renderizar();
    await screen.findByTestId("bloco-decididas");
    fireEvent.click(screen.getByText("Período"));
    fireEvent.change(await screen.findByTestId("periodo-de"), { target: { value: "2026-11-01" } });
    fireEvent.change(screen.getByTestId("periodo-ate"), { target: { value: "2026-11-10" } });
    await waitFor(() =>
      expect(p.operacao).toHaveBeenLastCalledWith("personalizado", { de: "2026-11-01", ate: "2026-11-10" }),
    );
    const chamadas = p.operacao.mock.calls.length;
    fireEvent.change(screen.getByTestId("periodo-de"), { target: { value: "2026-11-20" } });
    expect(await screen.findByTestId("periodo-invalido")).toBeInTheDocument();
    expect(p.operacao.mock.calls.length).toBe(chamadas);
  });
});
