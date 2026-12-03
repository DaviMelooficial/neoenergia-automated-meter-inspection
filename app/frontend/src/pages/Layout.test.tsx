/** Menu por papel, aviso de lote atrasado e o modal de atalhos com `?`. */
import { fireEvent, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../api/servicos", async (importar) => {
  const real = await importar<typeof import("../api/servicos")>();
  return { ...real, painel: { ...real.painel, prazo: vi.fn() } };
});

import { painel } from "../api/servicos";
import { renderizarTela } from "../testeUtil";
import { Layout } from "./Layout";

describe("Layout", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(painel.prazo).mockResolvedValue({
      lotes_atrasados: 2,
      lotes_atencao: 0,
      regra: { ancora: "dia_da_extracao", horas: 48, atencao_horas: 6, hipotese: true },
    });
  });

  it("analista: Fila, Auditoria e Ajuda, sem grupos", () => {
    renderizarTela(<Layout />, { papel: "auditor" });
    expect(screen.getByRole("link", { name: "Fila" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Auditoria" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Ajuda" })).toBeInTheDocument();
    expect(screen.queryByLabelText("menu Operação")).not.toBeInTheDocument();
    expect(painel.prazo).not.toHaveBeenCalled();
  });

  it("supervisor: Operação e Dados, com o aviso de atrasados; sem Administração", async () => {
    renderizarTela(<Layout />, { papel: "supervisor" });
    expect(await screen.findByLabelText("2 lotes atrasados")).toBeInTheDocument();
    expect(screen.getByLabelText("menu Dados")).toBeInTheDocument();
    expect(screen.queryByLabelText("menu Administração")).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Auditoria" })).not.toBeInTheDocument();
    fireEvent.click(screen.getByLabelText("menu Operação"));
    expect(await screen.findByTestId("aviso-atrasados")).toHaveTextContent("2 atrasados");
    expect(screen.getByText("Divergências da auditoria")).toBeInTheDocument();
  });

  it("admin: Administração com Processamento e Registro de atividades", async () => {
    renderizarTela(<Layout />, { papel: "admin" });
    fireEvent.click(screen.getByLabelText("menu Administração"));
    expect(await screen.findByText("Processamento")).toBeInTheDocument();
    expect(screen.getByText("Registro de atividades")).toBeInTheDocument();
    expect(screen.getByText("Técnico")).toBeInTheDocument();
  });

  it("? abre os atalhos", async () => {
    renderizarTela(<Layout />, { papel: "auditor" });
    fireEvent.keyDown(window, { key: "?" });
    expect(await screen.findByTestId("modal-atalhos")).toBeInTheDocument();
  });
});
