/** Registro de atividades: as duas fontes em texto e o filtro de acao. */
import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../api/servicos", async (importar) => {
  const real = await importar<typeof import("../api/servicos")>();
  return {
    ...real,
    atividades: { listar: vi.fn(), acoes: vi.fn(async () => ["login", "decisao_reaberta"]) },
    usuarios: { ...real.usuarios, nomes: vi.fn(async () => []) },
  };
});

import { atividades } from "../api/servicos";
import { renderizarTela } from "../testeUtil";
import { RegistroAtividades } from "./RegistroAtividades";

const a = vi.mocked(atividades);

describe("RegistroAtividades", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    a.listar.mockResolvedValue({
      itens: [
        {
          fonte: "atividade",
          id: 1,
          quando: "2026-12-01T13:00:00Z",
          usuario_id: 2,
          usuario_nome: "Bia",
          acao: "decisao_reaberta",
          alvo_tipo: "leitura",
          alvo_id: "10",
          detalhe: { motivo: "conferir" },
        },
        {
          fonte: "acesso",
          id: 5,
          quando: "2026-12-01T12:00:00Z",
          usuario_id: null,
          usuario_nome: null,
          acao: "login_falho",
          alvo_tipo: null,
          alvo_id: null,
          detalhe: null,
          identificador: "x@y.com",
        },
      ],
      total: 2,
      pagina: 1,
      por_pagina: 50,
    });
  });

  it("mostra quem, o que e sobre o que, e filtra pela acao", async () => {
    renderizarTela(<RegistroAtividades />, { papel: "admin" });
    await screen.findByText("leitura 10 · motivo: conferir");
    const tabela = within(screen.getByTestId("tabela-atividades"));
    expect(tabela.getByText("Reabriu decisão")).toBeInTheDocument();
    expect(tabela.getByText("Tentativa de entrada recusada")).toBeInTheDocument();
    expect(tabela.getByText("x@y.com")).toBeInTheDocument();
    fireEvent.click(screen.getByTestId("filtro-acao"));
    fireEvent.click(await screen.findByText("Entrou"));
    await waitFor(() => expect(a.listar).toHaveBeenLastCalledWith(expect.objectContaining({ acao: "login", pagina: 1 })));
  });
});
