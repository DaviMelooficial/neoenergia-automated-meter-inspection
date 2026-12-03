/** Tela Lotes: busca, filtros, ordenacao, paginacao, abrir o detalhe e exportar. API mockada. */
import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../api/servicos", async (importar) => {
  const real = await importar<typeof import("../api/servicos")>();
  return { ...real, operacao: { ...real.operacao, lotes: vi.fn() }, exportacoes: { decisoes: vi.fn() } };
});

import { exportacoes, operacao } from "../api/servicos";
import { renderizarTela } from "../testeUtil";
import { loteFicticio } from "./loteFixture";
import { Lotes } from "./Lotes";

const op = vi.mocked(operacao);

const nomes = () =>
  screen.getAllByTestId(/^lote-PSP/).map((tr) => tr.getAttribute("data-testid")!.replace("lote-", ""));

describe("Lotes", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    op.lotes.mockResolvedValue([
      loteFicticio(1, { pendentes: 5, prazo: { status: "atrasado", prazo_em: null } }),
      loteFicticio(2, { status_processamento: "falhou", erro_resumido: "x", pendentes: 0 }),
      loteFicticio(3, { pendentes: 50, prazo: { status: "atencao", prazo_em: null } }),
    ]);
  });

  it("lista com processamento, prazo e percentual; mais recente primeiro", async () => {
    renderizarTela(<Lotes />);
    expect(await screen.findByText("PSP_EXTRATLEITIMPL_010199_0000")).toBeInTheDocument();
    expect(nomes()).toEqual([
      "PSP_EXTRATLEITIMPL_030199_0000",
      "PSP_EXTRATLEITIMPL_020199_0000",
      "PSP_EXTRATLEITIMPL_010199_0000",
    ]);
    const linha = screen.getByTestId("lote-PSP_EXTRATLEITIMPL_010199_0000");
    expect(within(linha).getByText("atrasado")).toBeInTheDocument();
    expect(within(linha).getByText("60%")).toBeInTheDocument();
    expect(within(screen.getByTestId("lote-PSP_EXTRATLEITIMPL_020199_0000")).getByText("falhou")).toBeInTheDocument();
    expect(screen.getByTestId("total-lotes")).toHaveTextContent("3 de 3 lotes");
  });

  it("busca pelo nome e ordena pela coluna clicada", async () => {
    renderizarTela(<Lotes />);
    await screen.findByText("PSP_EXTRATLEITIMPL_010199_0000");
    fireEvent.click(screen.getByTestId("ordenar-pendentes"));
    expect(nomes()[0]).toBe("PSP_EXTRATLEITIMPL_020199_0000"); // 0 pendentes, crescente
    fireEvent.click(screen.getByTestId("ordenar-pendentes"));
    expect(nomes()[0]).toBe("PSP_EXTRATLEITIMPL_030199_0000"); // 50, decrescente

    fireEvent.change(screen.getByLabelText("buscar lote"), { target: { value: "020199" } });
    expect(nomes()).toEqual(["PSP_EXTRATLEITIMPL_020199_0000"]);
    expect(screen.getByTestId("total-lotes")).toHaveTextContent("1 de 3 lotes");
  });

  it("pagina de 20 em 20", async () => {
    op.lotes.mockResolvedValue(
      Array.from({ length: 25 }, (_, i) => loteFicticio(i + 1, { nome: `PSP_EXTRATLEITIMPL_${String(i).padStart(6, "0")}_0000` })),
    );
    renderizarTela(<Lotes />);
    await screen.findAllByTestId(/^lote-PSP/);
    expect(screen.getAllByTestId(/^lote-PSP/)).toHaveLength(20);
    fireEvent.click(screen.getByRole("button", { name: "2" }));
    expect(screen.getAllByTestId(/^lote-PSP/)).toHaveLength(5);
  });

  it("a linha abre o detalhe do lote", async () => {
    renderizarTela(<Lotes />, { rota: "/lotes", caminho: "/lotes" });
    fireEvent.click(await screen.findByTestId("lote-PSP_EXTRATLEITIMPL_030199_0000"));
    expect(screen.getByTestId("caminho")).toHaveTextContent("/lotes/3");
  });

  it("exportar por periodo pede a data e diz a chave de devolucao", async () => {
    vi.mocked(exportacoes.decisoes).mockResolvedValue("decisoes.xlsx");
    renderizarTela(<Lotes />);
    await screen.findByText("PSP_EXTRATLEITIMPL_010199_0000");
    fireEvent.click(screen.getByTestId("exportar-periodo"));
    expect(await screen.findByTestId("chave-devolucao")).toHaveTextContent("lote + linha do CSV + ID da foto");
    expect(screen.getByTestId("exportar-baixar")).toBeDisabled();
    fireEvent.change(screen.getByTestId("exportar-de"), { target: { value: "2026-12-01" } });
    fireEvent.change(screen.getByTestId("exportar-ate"), { target: { value: "2026-12-02" } });
    fireEvent.click(screen.getByTestId("exportar-baixar"));
    await waitFor(() => expect(screen.queryByTestId("chave-devolucao")).not.toBeInTheDocument());
    expect(exportacoes.decisoes).toHaveBeenCalledWith({
        formato: "xlsx",
        lote: undefined,
        de: "2026-12-01",
        ate: "2026-12-02",
        status: "decididas",
    });
  });
});
