/** Usuarios (admin): editar nome e redefinir senha com a temporaria mostrada uma vez. */
import { fireEvent, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../api/servicos", async (importar) => {
  const real = await importar<typeof import("../api/servicos")>();
  return { ...real, usuarios: { listar: vi.fn(), criar: vi.fn(), atualizar: vi.fn() } };
});

import { usuarios } from "../api/servicos";
import { renderizarTela, usuarioDe } from "../testeUtil";
import { Usuarios } from "./Usuarios";

const u = vi.mocked(usuarios);
const ana = { ...usuarioDe("auditor", 2), nome: "Ana" };

describe("Usuarios", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    u.listar.mockResolvedValue([usuarioDe("admin", 1), ana]);
    u.atualizar.mockResolvedValue(ana);
  });

  it("edita o nome", async () => {
    renderizarTela(<Usuarios />, { papel: "admin" });
    fireEvent.click(await screen.findByLabelText("ações de Ana"));
    fireEvent.click(await screen.findByText("Editar nome"));
    const campo = await screen.findByTestId("campo-novo-nome");
    fireEvent.change(campo, { target: { value: "Ana Paula" } });
    fireEvent.click(screen.getByRole("button", { name: "Salvar" }));
    await waitFor(() => expect(u.atualizar).toHaveBeenCalledWith(2, { nome: "Ana Paula" }));
  });

  it("redefine a senha e mostra a temporaria uma vez", async () => {
    renderizarTela(<Usuarios />, { papel: "admin" });
    fireEvent.click(await screen.findByLabelText("ações de Ana"));
    fireEvent.click(await screen.findByText("Redefinir senha"));
    fireEvent.click(await screen.findByTestId("confirmar-redefinir"));
    const senha = await screen.findByTestId("senha-temporaria");
    const enviada = (u.atualizar.mock.calls[0][1] as { resetar_senha: string }).resetar_senha;
    expect(u.atualizar.mock.calls[0][0]).toBe(2);
    expect(enviada).toMatch(/^[A-Za-z2-9]{16}$/);
    expect(senha).toHaveTextContent(enviada);
    expect(screen.getByRole("button", { name: "Copiar" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Fechar" }));
    await waitFor(() => expect(screen.queryByTestId("senha-temporaria")).not.toBeInTheDocument());
  });

  it("nao oferece redefinir a propria senha", async () => {
    renderizarTela(<Usuarios />, { papel: "admin" });
    fireEvent.click(await screen.findByLabelText("ações de Pessoa admin"));
    expect(await screen.findByText("Editar nome")).toBeInTheDocument();
    expect(screen.queryByText("Redefinir senha")).not.toBeInTheDocument();
  });

  it("busca por nome ou e-mail, filtra papel e mostra o ultimo acesso", async () => {
    u.listar.mockResolvedValue([
      { ...usuarioDe("admin", 1), ultimo_acesso: "2026-12-02T13:00:00Z" },
      ana,
      { ...usuarioDe("supervisor", 3), nome: "Caio", ativo: false },
    ]);
    renderizarTela(<Usuarios />, { papel: "admin" });
    expect(await screen.findByText("Ana")).toBeInTheDocument();
    expect(screen.getByText("02/12/2026, 10:00")).toBeInTheDocument();
    expect(screen.getAllByText("nunca entrou").length).toBe(2);
    fireEvent.change(screen.getByTestId("busca-usuarios"), { target: { value: "caio" } });
    await waitFor(() => expect(screen.queryByText("Ana")).not.toBeInTheDocument());
    expect(screen.getByText("Caio")).toBeInTheDocument();
    fireEvent.change(screen.getByTestId("busca-usuarios"), { target: { value: "ninguem" } });
    expect(await screen.findByTestId("tabela-vazia")).toHaveTextContent("Ninguém com esses filtros.");
  });

  it("estado de erro", async () => {
    u.listar.mockRejectedValue(new Error("rede"));
    renderizarTela(<Usuarios />, { papel: "admin" });
    expect(await screen.findByTestId("tabela-erro")).toBeInTheDocument();
  });
});
