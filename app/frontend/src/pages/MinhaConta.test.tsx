/** Minha conta e Ajuda: dados do usuario, decisoes de hoje e as definicoes dos motivos. */
import { screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

vi.mock("../api/servicos", async (importar) => {
  const real = await importar<typeof import("../api/servicos")>();
  return { ...real, auth: { ...real.auth, conta: vi.fn() } };
});

import { auth } from "../api/servicos";
import { renderizarTela, usuarioDe } from "../testeUtil";
import { Ajuda } from "./Ajuda";
import { MinhaConta } from "./MinhaConta";

describe("MinhaConta", () => {
  it("mostra nome, papel, acesso anterior e as decisoes de hoje", async () => {
    vi.mocked(auth.conta).mockResolvedValue({
      usuario: usuarioDe("auditor"),
      acesso_anterior: "2026-12-02T13:00:00Z",
      decisoes_hoje: { total: 12, aprovadas: 9, reprovadas: 3, em_lote: 4 },
    });
    renderizarTela(<MinhaConta />, { papel: "auditor" });
    expect(await screen.findByTestId("dados-conta")).toHaveTextContent("Pessoa auditor");
    expect(screen.getByTestId("dados-conta")).toHaveTextContent("Analista");
    expect(screen.getByTestId("dados-conta")).toHaveTextContent("02/12/2026");
    expect(screen.getByTestId("decisoes-hoje")).toHaveTextContent("12");
    expect(screen.getByRole("button", { name: "Trocar senha" })).toBeInTheDocument();
  });

  it("erro", async () => {
    vi.mocked(auth.conta).mockRejectedValue(new Error("rede"));
    renderizarTela(<MinhaConta />, { papel: "auditor" });
    expect(await screen.findByRole("alert")).toHaveTextContent("Não foi possível carregar");
  });
});

describe("Ajuda", () => {
  it("as filas, os seis motivos e os atalhos", () => {
    renderizarTela(<Ajuda />, { papel: "auditor" });
    expect(screen.getByText(/Sugere reprovar:/)).toBeInTheDocument();
    expect(screen.getByTestId("definicoes-motivos").querySelectorAll("li")).toHaveLength(6);
    expect(screen.getAllByText("Aprovar a foto").length).toBeGreaterThan(0);
  });
});
