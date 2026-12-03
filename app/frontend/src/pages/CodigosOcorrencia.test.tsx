/** Codigos de ocorrencia: lista, previa da planilha e confirmacao. API mockada. */
import { fireEvent, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../api/servicos", async (importar) => {
  const real = await importar<typeof import("../api/servicos")>();
  return { ...real, notas: { listar: vi.fn(), enviarPlanilha: vi.fn() } };
});

import { notas } from "../api/servicos";
import { renderizarTela } from "../testeUtil";
import { CodigosOcorrencia } from "./CodigosOcorrencia";

const n = vi.mocked(notas);
const planilha = new File([new Uint8Array(5)], "notas.xlsx");

describe("CodigosOcorrencia", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    n.listar.mockResolvedValue([
      { codigo: "Z901", descricao: "exige foto", exige_foto: true, cena_esperada: null },
      { codigo: "Z902", descricao: "sem foto", exige_foto: false, cena_esperada: null },
    ]);
  });

  it("lista e busca", async () => {
    renderizarTela(<CodigosOcorrencia />, { papel: "admin" });
    expect(await screen.findByText("Z901")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("buscar código"), { target: { value: "sem foto" } });
    expect(screen.queryByText("Z901")).not.toBeInTheDocument();
    expect(screen.getByText("Z902")).toBeInTheDocument();
  });

  it("banco vazio avisa para enviar a planilha", async () => {
    n.listar.mockResolvedValue([]);
    renderizarTela(<CodigosOcorrencia />, { papel: "admin" });
    expect(await screen.findByTestId("sem-codigos")).toBeInTheDocument();
  });

  it("mostra a previa e so grava ao confirmar", async () => {
    n.enviarPlanilha.mockImplementation(async (_f, confirmar) => ({
      total_planilha: 3,
      novos: [{ codigo: "Z903", descricao: "nova", exige_foto: true }],
      alterados: [
        { codigo: "Z901", descricao_antes: "exige foto", descricao: "exige foto", exige_foto_antes: true, exige_foto: false },
      ],
      sem_mudanca: 1,
      ausentes_na_planilha: ["Z999"],
      aplicado: confirmar,
    }));
    renderizarTela(<CodigosOcorrencia />, { papel: "admin" });
    await screen.findByText("Z901");
    fireEvent.change(screen.getByTestId("entrada-planilha"), { target: { files: [planilha] } });
    const previa = await screen.findByTestId("previa-planilha");
    expect(previa).toHaveTextContent("3 códigos na planilha: 1 novos, 1 alterados e 1 sem mudança");
    expect(previa).toHaveTextContent("Z901: exige foto: sim → não");
    expect(previa).toHaveTextContent("continuam cadastrados: Z999");
    expect(n.enviarPlanilha).toHaveBeenCalledWith(planilha, false);

    fireEvent.click(screen.getByTestId("confirmar-planilha"));
    await waitFor(() => expect(n.enviarPlanilha).toHaveBeenCalledWith(planilha, true));
    await waitFor(() => expect(screen.queryByTestId("previa-planilha")).not.toBeInTheDocument());
    expect(n.listar).toHaveBeenCalledTimes(2);
  });
});
