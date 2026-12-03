/**
 * Tela da fila v2: uma aba por fila sugerida com a contagem do resumo, aba inicial na
 * primeira fila com item livre, aba "Outras" so quando existe, e o modo de cada fila
 * (grade em lote, uma a uma, lista sem foto). API mockada, dados ficticios.
 */
import { MantineProvider } from "@mantine/core";
import { Notifications } from "@mantine/notifications";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { LeituraOut, ResumoFilaHumana } from "../api/servicos";

vi.mock("../api/servicos", async (importar) => {
  const real = await importar<typeof import("../api/servicos")>();
  return {
    ...real,
    fila: {
      proxima: vi.fn(),
      decidir: vi.fn(),
      liberar: vi.fn(),
      listar: vi.fn(),
      resumo: vi.fn(),
      decidirLote: vi.fn(),
    },
    operacao: {
      ...real.operacao,
      fotoBlob: vi.fn(async () => "blob:mock"),
      lotes: vi.fn(async () => []),
    },
  };
});

import { fila } from "../api/servicos";
import { Fila } from "./Fila";

const f = vi.mocked(fila);

function resumo(livres: [number, number, number, number], legado = 0): ResumoFilaHumana {
  const nomes = ["sugere_reprovar", "atencao", "confirmar_leitura", "sem_foto"] as const;
  const filas: ResumoFilaHumana["filas"] = nomes.map((fila, i) => ({
    fila,
    total: livres[i] + 1,
    livres: livres[i],
  }));
  if (legado) filas.push({ fila: null, total: legado, livres: legado });
  const soma = filas.reduce((a, x) => a + x.livres, 0);
  return { total: soma + 4, livres: soma, filas, politica_vigente: { versao: "politica@v3", rodada: "r1" } };
}

function leitura(id: number): LeituraOut {
  return {
    id,
    lote: "PSP_EXTRATLEITIMPL_990526_0001",
    linha_csv: id,
    medidores: [`99${id}`],
    posicao_lida: 2000 + id,
    nota_codigo: null,
    status_atual: "fila_humana",
    foto_principal: null,
    reservado_por: 1,
    reservado_ate: null,
    criado_em: new Date().toISOString(),
    nota: null,
    fotos: [],
    historico: [],
    inferencias: [],
    quarentena: [],
    revisoes: [],
    fila_sugerida: "atencao",
    p_reprovar: 0.6,
    motivo_sugerido: null,
    cena_prevista: null,
  };
}

function renderizar(rota = "/") {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <MantineProvider>
      <Notifications />
      <QueryClientProvider client={client}>
        <MemoryRouter initialEntries={[rota]}>
          <Fila />
        </MemoryRouter>
      </QueryClientProvider>
    </MantineProvider>,
  );
}

describe("Fila (abas v2)", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    f.listar.mockResolvedValue({ itens: [], total: 0, pagina: 1, por_pagina: 48 });
    f.proxima.mockImplementation(async () => leitura(7));
    f.liberar.mockResolvedValue({} as never);
  });

  it("4 abas com a contagem livre de cada fila", async () => {
    f.resumo.mockResolvedValue(resumo([37, 5, 60, 3]));
    renderizar();
    expect(await screen.findByTestId("contagem-sugere_reprovar")).toHaveTextContent("37");
    expect(screen.getByTestId("contagem-atencao")).toHaveTextContent("5");
    expect(screen.getByTestId("contagem-confirmar_leitura")).toHaveTextContent("60");
    expect(screen.getByTestId("contagem-sem_foto")).toHaveTextContent("3");
    expect(screen.getByTestId("aba-sugere_reprovar")).toHaveTextContent("Sugere reprovar");
    expect(screen.getByTestId("resumo-total")).toHaveTextContent("105 livres de 109 pendentes");
    // versao da politica e rodada nao aparecem para o analista
    expect(screen.queryByText(/politica@v3/)).not.toBeInTheDocument();
    expect(screen.queryByTestId("aba-outras")).not.toBeInTheDocument();
    // sugere reprovar abre na grade em lote, pedindo so essa fila
    await screen.findByTestId("sel-todas");
    expect(f.listar).toHaveBeenCalledWith(expect.objectContaining({ fila: "sugere_reprovar" }));
    expect(f.proxima).not.toHaveBeenCalled();
  });

  it("abre na primeira fila com item livre e troca de aba devolvendo a reserva", async () => {
    f.resumo.mockResolvedValue(resumo([0, 2, 10, 0]));
    renderizar();
    await screen.findByText("leitura #7");
    expect(screen.getByTestId("aba-atencao")).toHaveAttribute("aria-selected", "true");
    expect(f.proxima).toHaveBeenCalledWith([], { fila: "atencao" });

    fireEvent.click(screen.getByTestId("aba-confirmar_leitura"));
    await screen.findByTestId("leitura-destaque");
    expect(f.liberar).toHaveBeenCalledWith(7); // a reserva da aba anterior volta
    expect(f.proxima).toHaveBeenLastCalledWith([], { fila: "confirmar_leitura" });
  });

  it("sem foto: lista (sem miniaturas) com decisao em lote", async () => {
    f.resumo.mockResolvedValue(resumo([0, 0, 0, 2]));
    f.listar.mockResolvedValue({
      itens: [
        { ...leitura(31), fila_sugerida: "sem_foto", p_reprovar: null },
        { ...leitura(32), fila_sugerida: "sem_foto", p_reprovar: null },
      ],
      total: 2,
      pagina: 1,
      por_pagina: 48,
    });
    renderizar();
    const lista = await screen.findByTestId("lista-lote");
    expect(within(lista).getByText("#31")).toBeInTheDocument();
    expect(screen.queryByTestId("grade-lote")).not.toBeInTheDocument();
    expect(screen.getByTestId("btn-reprovar-lote")).toBeDisabled();
    expect(f.listar).toHaveBeenCalledWith(expect.objectContaining({ fila: "sem_foto" }));
  });

  it("aba Outras so aparece com leitura sem sugestao e pede so as sem sugestao", async () => {
    f.resumo.mockResolvedValue(resumo([0, 0, 0, 0], 4));
    renderizar();
    const aba = await screen.findByTestId("aba-outras");
    expect(aba).toHaveTextContent("Outras");
    expect(screen.queryByText(/legado/i)).not.toBeInTheDocument();
    fireEvent.click(aba);
    await screen.findByText("leitura #7");
    expect(f.proxima).toHaveBeenLastCalledWith([], { sem_sugestao: true });
  });

  it("falha no resumo avisa, mas a fila continua utilizavel", async () => {
    f.resumo.mockRejectedValue(new Error("rede"));
    renderizar();
    expect(await screen.findByText(/Não foi possível carregar as contagens/)).toBeInTheDocument();
    expect(screen.getByTestId("aba-sugere_reprovar")).toHaveAttribute("aria-selected", "true");
    await screen.findByTestId("sel-todas");
  });

  it("resumo mudando depois da primeira carga nao troca a aba sozinho", async () => {
    f.resumo.mockResolvedValueOnce(resumo([0, 2, 10, 0])).mockResolvedValue(resumo([9, 0, 10, 0]));
    f.decidir.mockResolvedValue({} as never);
    renderizar();
    await screen.findByText("leitura #7");
    expect(screen.getByTestId("aba-atencao")).toHaveAttribute("aria-selected", "true");
    f.proxima.mockImplementation(async () => leitura(8));
    fireEvent.keyDown(window, { key: "a" }); // decide: o resumo e consultado de novo
    await screen.findByText("leitura #8");
    await waitFor(() => expect(screen.getByTestId("contagem-sugere_reprovar")).toHaveTextContent("9"));
    expect(screen.getByTestId("aba-atencao")).toHaveAttribute("aria-selected", "true");
    expect(f.liberar).not.toHaveBeenCalled();
  });

  it("sugestao de politica antiga nao ganha selo de legado nem texto de politica", async () => {
    const r = resumo([3, 1, 0, 0]);
    r.filas[0].motivos = [{ motivo: "reflexo", total: 3, livres: 3 }];
    f.resumo.mockResolvedValue(r);
    f.listar.mockResolvedValue({ itens: [], total: 0, pagina: 1, por_pagina: 48 });
    renderizar();
    // motivos do resumo vao para a grade
    expect(await screen.findByText("Reflexo (3)")).toBeInTheDocument();
    f.proxima.mockImplementation(async () => ({ ...leitura(9), politica_sugestao: "politica@v1" }));
    fireEvent.click(screen.getByTestId("aba-atencao"));
    await screen.findByText("leitura #9");
    expect(screen.queryByText(/legado/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/politica@v1/)).not.toBeInTheDocument();
    expect(screen.queryByText(/quem decide/i)).not.toBeInTheDocument();
  });

  it("?lote= filtra resumo, grade e uma a uma pelo lote e permite voltar a todos", async () => {
    f.resumo.mockResolvedValue(resumo([0, 2, 0, 0]));
    renderizar("/fila?lote=PSP_EXTRATLEITIMPL_010199_0000");
    await screen.findByText("leitura #7");
    expect(screen.getByTestId("filtro-lote")).toHaveTextContent("PSP_EXTRATLEITIMPL_010199_0000");
    expect(f.resumo).toHaveBeenCalledWith({ lote: "PSP_EXTRATLEITIMPL_010199_0000" });
    expect(f.proxima).toHaveBeenCalledWith([], {
      fila: "atencao",
      lote: "PSP_EXTRATLEITIMPL_010199_0000",
    });
    fireEvent.click(screen.getByTestId("aba-sugere_reprovar"));
    await screen.findByTestId("sel-todas");
    expect(f.listar).toHaveBeenCalledWith(
      expect.objectContaining({ fila: "sugere_reprovar", lote: "PSP_EXTRATLEITIMPL_010199_0000" }),
    );
    fireEvent.click(screen.getByRole("button", { name: "Limpar filtros" }));
    await waitFor(() => expect(screen.queryByTestId("filtro-lote")).not.toBeInTheDocument());
    await waitFor(() => expect(f.resumo).toHaveBeenLastCalledWith({ lote: undefined }));
  });

  it("a busca por medidor e a nota vao para a uma a uma e para a grade", async () => {
    f.resumo.mockResolvedValue(resumo([0, 2, 0, 0]));
    renderizar("/fila");
    await screen.findByText("leitura #7");
    fireEvent.change(screen.getByTestId("fila-busca-medidor"), { target: { value: " MED-1 " } });
    fireEvent.change(screen.getByPlaceholderText("código"), { target: { value: "V10" } });
    fireEvent.click(screen.getByRole("button", { name: "Filtrar" }));
    await waitFor(() =>
      expect(f.proxima).toHaveBeenLastCalledWith(
        [],
        expect.objectContaining({ fila: "atencao", medidor: "MED-1", nota: "V10" }),
      ),
    );
    expect(screen.getByTestId("filtro-lote")).toHaveTextContent("MED-1");
    fireEvent.click(screen.getByTestId("aba-sugere_reprovar"));
    await screen.findByTestId("sel-todas");
    expect(f.listar).toHaveBeenCalledWith(
      expect.objectContaining({ fila: "sugere_reprovar", medidor: "MED-1", nota: "V10" }),
    );
  });
});
