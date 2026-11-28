/**
 * Painel de operacao: horas economizadas (com a marca de referencia inicial), decididas,
 * ritmo, acerto da fila, prazo D+1 com selo de status, pendencias, motivos e a equipe.
 * API mockada, numeros ficticios.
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

function dados(extra: Partial<PainelOperacao> = {}): PainelOperacao {
  return {
    periodo: "7d",
    de: "2026-11-22T03:00:00Z",
    ate: "2026-11-28T15:00:00Z",
    horas_economizadas: {
      horas: 12.4,
      fotos_contadas: 8200,
      fotos_sem_medicao: 0,
      fotos_sem_referencia: 0,
      referencia_inicial: true,
      min_amostras_unitarias: 30,
      por_fila: [],
      por_dia: ["22", "23", "24", "25", "26", "27", "28"].map((d, i) => ({
        dia: `2026-11-${d}`,
        horas: i * 0.5,
      })),
    },
    decididas: { total: 9100, em_lote: 8200, uma_a_uma: 900 },
    pendencias: [
      { fila: "sugere_reprovar", total: 300 },
      { fila: "atencao", total: 40 },
      { fila: "confirmar_leitura", total: 1200 },
      { fila: "sem_foto", total: 12 },
    ],
    prazo: {
      status: "atrasado",
      lote: "PSP_EXTRATLEITIMPL_990526_0001",
      extraido_em: "2026-11-25T06:00:00Z",
      prazo_em: "2026-11-27T03:00:00Z",
      idade_horas: 81,
      pendentes_no_lote: 40,
      lotes_pendentes: 3,
      lotes_atrasados: 1,
    },
    ritmo: {
      fotos_por_hora: 950.4,
      por_analista: [
        { usuario_id: 1, nome: "Ana", decididas: 6000, fotos_medidas: 6000, horas_medidas: 5, fotos_por_hora: 1200 },
        { usuario_id: 2, nome: "Bruno", decididas: 3100, fotos_medidas: 3000, horas_medidas: 5, fotos_por_hora: 600 },
      ],
    },
    reprovacoes_por_motivo: [
      { motivo: "foco", total: 500 },
      { motivo: "reflexo", total: 200 },
    ],
    acerto_da_fila: { concordou: 810, total: 900, taxa: 0.9, por_fila: [] },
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

  it("horas economizadas em destaque, com a marca de referencia inicial e o grafico por dia", async () => {
    renderizar();
    expect(await screen.findByTestId("horas-economizadas")).toHaveTextContent("12,4 h");
    expect(screen.getByText(/8\.200 fotos decididas em lote/)).toBeInTheDocument();
    expect(screen.getByTestId("referencia-inicial")).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "horas economizadas por dia" })).toBeInTheDocument();
    expect(p.operacao).toHaveBeenCalledWith("7d");
    // a explicacao da conta abre no icone de informacao
    fireEvent.click(screen.getByLabelText("como as horas são calculadas"));
    expect(await screen.findByText(/tempo médio de decidir uma a uma na mesma fila/)).toBeInTheDocument();
  });

  it("a tabela do grafico tem os mesmos numeros", async () => {
    renderizar();
    const bloco = await screen.findByTestId("bloco-horas");
    fireEvent.click(within(bloco).getByText("ver tabela"));
    const tabela = within(bloco).getByTestId("tabela-horas-por-dia");
    expect(tabela).toHaveTextContent("3,0 h");
    expect(tabela).toHaveTextContent("30 min");
  });

  it("sem medicao nao inventa horas", async () => {
    p.operacao.mockResolvedValue(
      dados({
        horas_economizadas: { ...dados().horas_economizadas, horas: null, fotos_contadas: 0, referencia_inicial: false },
      }),
    );
    renderizar();
    expect(await screen.findByTestId("horas-economizadas")).toHaveTextContent("—");
    expect(screen.getByText(/Ainda não há fotos decididas em lote com tempo medido/)).toBeInTheDocument();
    expect(screen.queryByTestId("referencia-inicial")).not.toBeInTheDocument();
  });

  it("numeros de acompanhamento e prazo com selo de status", async () => {
    renderizar();
    const decididas = await screen.findByTestId("bloco-decididas");
    expect(decididas).toHaveTextContent("9.100");
    expect(decididas).toHaveTextContent("8.200 em lote · 900 uma a uma");
    expect(screen.getByTestId("bloco-ritmo")).toHaveTextContent("950 fotos/h");
    expect(screen.getByTestId("bloco-acerto")).toHaveTextContent("90%");
    expect(screen.getByTestId("bloco-acerto")).toHaveTextContent("810 de 900");
    const prazo = screen.getByTestId("bloco-prazo");
    expect(within(prazo).getByTestId("status-atrasado")).toHaveTextContent("atrasado");
    expect(prazo).toHaveTextContent("990526_0001");
    expect(prazo).toHaveTextContent("há 3 dias");
    // vence as 00:00 (Recife) de 27/11: o prazo mostrado e o fim do D+1
    expect(prazo).toHaveTextContent("prazo até 26/11, 23:59");
    expect(screen.getByTestId("bloco-pendencias")).toHaveTextContent("1.552");
    expect(screen.getByTestId("bloco-reprovacoes")).toHaveTextContent("Foco");
    const equipe = screen.getByTestId("bloco-ritmo-equipe");
    expect(within(equipe).getByText("Ana")).toBeInTheDocument();
    expect(within(equipe).getByText("1.200")).toBeInTheDocument();
  });

  it("troca de periodo consulta de novo; hoje nao tem grafico por dia", async () => {
    renderizar();
    await screen.findByTestId("horas-economizadas");
    p.operacao.mockResolvedValue(dados({ periodo: "hoje" }));
    fireEvent.click(screen.getByText("Hoje"));
    await waitFor(() => expect(p.operacao).toHaveBeenLastCalledWith("hoje"));
    await waitFor(() =>
      expect(screen.queryByRole("img", { name: "horas economizadas por dia" })).not.toBeInTheDocument(),
    );
    fireEvent.click(screen.getByText("30 dias"));
    await waitFor(() => expect(p.operacao).toHaveBeenLastCalledWith("30d"));
  });

  it("prazo sem pendencia fica ok", async () => {
    p.operacao.mockResolvedValue(
      dados({
        prazo: {
          status: "sem_pendencia",
          lote: null,
          extraido_em: null,
          prazo_em: null,
          idade_horas: null,
          pendentes_no_lote: 0,
          lotes_pendentes: 0,
          lotes_atrasados: 0,
        },
      }),
    );
    renderizar();
    expect(await screen.findByTestId("status-ok")).toHaveTextContent("em dia");
  });

  it("formatarHoras: minutos abaixo de 1 h, uma casa acima", () => {
    expect(formatarHoras(0.25)).toBe("15 min");
    expect(formatarHoras(1)).toBe("1,0 h");
    expect(formatarHoras(12.44)).toBe("12,4 h");
    expect(formatarHoras(-0.1)).toBe("-6 min");
    expect(formatarHoras(10 / 3600)).toBe("10 s");
  });
});
