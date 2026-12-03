/** Processamento (admin): saude, refazer triagem, recalcular com politica, prazo e retencao. */
import { fireEvent, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../api/servicos", async (importar) => {
  const real = await importar<typeof import("../api/servicos")>();
  return {
    ...real,
    processamento: {
      saude: vi.fn(),
      triagem: vi.fn(),
      recalcular: vi.fn(),
      sortearAuditoria: vi.fn(),
      prazo: vi.fn(),
      gravarPrazo: vi.fn(),
      retencao: vi.fn(),
    },
    jobs: { ...real.jobs, listar: vi.fn() },
    operacao: { ...real.operacao, lotes: vi.fn() },
  };
});

import { jobs, operacao, processamento } from "../api/servicos";
import { renderizarTela } from "../testeUtil";
import { loteFicticio } from "./loteFixture";
import { Processamento } from "./Processamento";

const p = vi.mocked(processamento);
const REGRA = { ancora: "dia_da_extracao" as const, horas: 48, atencao_horas: 6, hipotese: true };

describe("Processamento", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    p.saude.mockResolvedValue({
      status: "degradado",
      banco: { ok: true },
      storage: { ok: true },
      modelo: { ok: true, detalhe: "detector heuristica" },
      politica_vigente: "politica@v1",
      worker: { ok: false, ultimo_concluido_em: null, pendentes: 3, processando: 0, com_erro_24h: 0, limite_minutos: 10 },
    });
    p.prazo.mockResolvedValue(REGRA);
    p.gravarPrazo.mockImplementation(async (r) => r);
    p.retencao.mockResolvedValue({ ativa: false, dias: 0, lotes_elegiveis: 0, fotos_elegiveis: 0 });
    p.triagem.mockResolvedValue({} as never);
    p.recalcular.mockResolvedValue({} as never);
    vi.mocked(jobs.listar).mockResolvedValue([]);
    vi.mocked(operacao.lotes).mockResolvedValue([loteFicticio(7, { nome: "PSP_EXTRATLEITIMPL_990526_0001" })]);
  });

  it("saude, retencao desligada e jobs vazios", async () => {
    renderizarTela(<Processamento />, { papel: "admin" });
    expect(await screen.findByText(/3 na fila/)).toBeInTheDocument();
    expect(screen.getByText("com problema")).toBeInTheDocument();
    expect(await screen.findByTestId("retencao")).toHaveTextContent("Desligada");
    expect(await screen.findByTestId("tabela-vazia")).toHaveTextContent("Nenhuma tarefa");
  });

  it("refaz triagem e recalcula com a politica", async () => {
    renderizarTela(<Processamento />, { papel: "admin" });
    const lote = await screen.findByTestId("lote-processamento");
    fireEvent.click(lote);
    fireEvent.click(await screen.findByText("990526_0001"));
    fireEvent.click(screen.getByRole("button", { name: "Refazer triagem" }));
    await waitFor(() => expect(p.triagem).toHaveBeenCalledWith(7));
    fireEvent.change(screen.getByPlaceholderText("ex.: politica@v3"), { target: { value: "politica@v1" } });
    fireEvent.click(screen.getByRole("button", { name: "Recalcular sugestões" }));
    await waitFor(() => expect(p.recalcular).toHaveBeenCalledWith(7, "politica@v1"));
  });

  it("grava o prazo", async () => {
    renderizarTela(<Processamento />, { papel: "admin" });
    await screen.findByTestId("config-prazo");
    fireEvent.change(screen.getByLabelText("Prazo (horas)"), { target: { value: "24" } });
    fireEvent.click(screen.getByTestId("gravar-prazo"));
    await waitFor(() => expect(p.gravarPrazo).toHaveBeenCalledWith({ ...REGRA, horas: 24 }));
  });
});
