/** Divergencias da auditoria: lista a tratar, Manter (registrada) e Reabrir com motivo. */
import { fireEvent, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { Divergencia } from "../api/servicos";

vi.mock("../api/servicos", async (importar) => {
  const real = await importar<typeof import("../api/servicos")>();
  return { ...real, divergencias: { listar: vi.fn(), manter: vi.fn(), reabrir: vi.fn() } };
});

import { divergencias } from "../api/servicos";
import { renderizarTela } from "../testeUtil";
import { Divergencias } from "./Divergencias";

const d = vi.mocked(divergencias);
const div: Divergencia = {
  auditoria: "00000000-0000-4000-8000-000000000001",
  leitura_id: 10,
  lote: "PSP_EXTRATLEITIMPL_990526_0001",
  linha_csv: 2,
  medidores: ["MED-1"],
  analista_id: 2,
  analista_nome: "Ana",
  decisao_analista: "aprovada",
  motivo_analista: null,
  decidida_em: "2026-12-01T12:00:00Z",
  revisor_id: 3,
  revisor_nome: "Caio",
  decisao_revisor: "reprovada",
  motivo_revisor: "reflexo",
  conferida_em: "2026-12-01T13:00:00Z",
  situacao: "pendente",
  tratada_por_nome: null,
  tratada_em: null,
  tratamento_motivo: null,
};

describe("Divergencias", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    d.listar.mockResolvedValue({ itens: [div], total: 1, pagina: 1, por_pagina: 50 });
  });

  it("mostra as duas decisoes e mantem a do analista", async () => {
    d.manter.mockResolvedValue({} as never);
    renderizarTela(<Divergencias />);
    expect(await screen.findByText("Ana: Aprovou")).toBeInTheDocument();
    expect(screen.getByText("Caio: Reprovou (Reflexo)")).toBeInTheDocument();
    expect(d.listar).toHaveBeenCalledWith(expect.objectContaining({ situacao: "pendente" }));
    fireEvent.click(screen.getByTestId("manter-10"));
    fireEvent.click(await screen.findByTestId("confirmar-divergencia"));
    await waitFor(() => expect(d.manter).toHaveBeenCalledWith(div.auditoria, ""));
  });

  it("reabrir exige motivo", async () => {
    d.reabrir.mockResolvedValue({ leitura_id: 10, status_atual: "fila_humana", fila_sugerida: null, reaberta_em: "x" });
    renderizarTela(<Divergencias />);
    fireEvent.click(await screen.findByTestId("reabrir-10"));
    const confirmar = await screen.findByTestId("confirmar-divergencia");
    expect(confirmar).toBeDisabled();
    fireEvent.change(screen.getByTestId("motivo-divergencia"), { target: { value: "revisor tem razão" } });
    fireEvent.click(confirmar);
    await waitFor(() => expect(d.reabrir).toHaveBeenCalledWith(div.auditoria, "revisor tem razão"));
  });

  it("vazio", async () => {
    d.listar.mockResolvedValue({ itens: [], total: 0, pagina: 1, por_pagina: 50 });
    renderizarTela(<Divergencias />);
    expect(await screen.findByTestId("tabela-vazia")).toHaveTextContent("Nenhuma divergência a tratar.");
  });
});
