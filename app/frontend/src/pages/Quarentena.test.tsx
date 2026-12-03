/**
 * Quarentena em lote: selecao por linha, da pagina e do filtro inteiro, dialogo com a
 * contagem, resultado com recusas, contagem mudada (409), duplo envio. API mockada.
 */
import { MantineProvider } from "@mantine/core";
import { Notifications } from "@mantine/notifications";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { AxiosError, type AxiosResponse } from "axios";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { QuarentenaOut } from "../api/servicos";

vi.mock("../api/servicos", async (importar) => {
  const real = await importar<typeof import("../api/servicos")>();
  return {
    ...real,
    quarentena: {
      listar: vi.fn(),
      resumo: vi.fn(),
      resolver: vi.fn(),
      resolverLote: vi.fn(),
      exportar: vi.fn(),
    },
    operacao: { ...real.operacao, lotes: vi.fn(async () => []), fotoBlob: vi.fn(async () => "blob:x") },
  };
});

import { quarentena } from "../api/servicos";
import { detalheEmTexto, Quarentena } from "./Quarentena";

const q = vi.mocked(quarentena);

function registro(id: number): QuarentenaOut {
  return {
    id,
    lote_id: 1,
    leitura_id: 100 + id,
    foto_id: null,
    tipo: "foto_orfa",
    severidade: "bloqueante",
    detalhe: null,
    resolvido: false,
    resolvido_por: null,
    resolvido_em: null,
    criado_em: "2026-11-27T10:00:00Z",
  };
}

function renderizar(rota = "/") {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <MantineProvider>
      <Notifications />
      <QueryClientProvider client={client}>
        <MemoryRouter initialEntries={[rota]}>
          <Quarentena />
        </MemoryRouter>
      </QueryClientProvider>
    </MantineProvider>,
  );
}

describe("Quarentena em lote", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    q.listar.mockResolvedValue({
      itens: [1, 2, 3].map(registro),
      total: 137,
      pagina: 1,
      por_pagina: 50,
      ate_id: 900,
    });
    q.resumo.mockResolvedValue({ foto_orfa: { pendentes: 137, resolvidos: 0 } });
  });

  it("seleciona linhas, confirma com a contagem e mostra resolvidos e recusados", async () => {
    q.resolverLote.mockResolvedValue({
      resolvidos: 1,
      recusados: 1,
      itens: [
        { id: 1, ok: true, recusa: null },
        { id: 3, ok: false, recusa: "ja_resolvido" },
      ],
    });
    renderizar();
    fireEvent.click(await screen.findByTestId("sel-1"));
    fireEvent.click(screen.getByTestId("sel-3"));
    expect(screen.getByTestId("contagem-selecao")).toHaveTextContent("2 selecionados");
    fireEvent.click(screen.getByTestId("btn-resolver-lote"));
    expect(await screen.findByTestId("pergunta-lote")).toHaveTextContent("Resolver 2 registros?");
    expect(q.resolverLote).not.toHaveBeenCalled(); // so o clique final resolve
    fireEvent.change(screen.getByPlaceholderText("opcional"), { target: { value: "conferido" } });
    fireEvent.click(screen.getByTestId("confirmar-lote"));
    const resultado = await screen.findByTestId("resultado-lote");
    expect(q.resolverLote).toHaveBeenCalledWith({ ids: [1, 3], observacao: "conferido" });
    expect(resultado).toHaveTextContent("1 resolvido, 1 recusado");
    expect(resultado).toHaveTextContent("registro #3: já estava resolvido");
    // lista e resumo consultados de novo
    await waitFor(() => expect(q.listar).toHaveBeenCalledTimes(2));
    expect(q.resumo).toHaveBeenCalledTimes(2);
  });

  it("todos da pagina", async () => {
    q.resolverLote.mockResolvedValue({ resolvidos: 3, recusados: 0, itens: [] });
    renderizar();
    await screen.findByTestId("sel-1");
    fireEvent.click(screen.getByTestId("sel-pagina"));
    expect(screen.getByTestId("contagem-selecao")).toHaveTextContent("3 selecionados");
    fireEvent.click(screen.getByTestId("btn-resolver-lote"));
    fireEvent.click(await screen.findByTestId("confirmar-lote"));
    await screen.findByTestId("resultado-lote");
    expect(q.resolverLote).toHaveBeenCalledWith({ ids: [1, 2, 3], observacao: null });
  });

  it("todos do filtro vai pelo filtro com a contagem vista", async () => {
    q.resolverLote.mockResolvedValue({ resolvidos: 137, recusados: 0, itens: [] });
    renderizar();
    await screen.findByTestId("sel-1");
    fireEvent.click(screen.getByTestId("sel-filtro"));
    expect(screen.getByTestId("contagem-selecao")).toHaveTextContent("137 selecionados");
    fireEvent.click(screen.getByTestId("btn-resolver-lote"));
    expect(await screen.findByTestId("pergunta-lote")).toHaveTextContent("Resolver 137 registros?");
    expect(screen.getByTestId("aviso-filtro")).toHaveTextContent(
      "Serão resolvidos 137 registros do filtro, dos quais a tela mostra só uma página",
    );
    fireEvent.click(screen.getByTestId("confirmar-lote"));
    expect(await screen.findByTestId("resultado-lote")).toHaveTextContent("137 resolvidos, 0 recusados");
    expect(q.resolverLote).toHaveBeenCalledWith({
      filtro: { tipo: null, severidade: "bloqueante" },
      ate_id: 900,
      esperado: 137,
      observacao: null,
    });
  });

  it("contagem mudou (409): avisa a nova contagem e diz que nada foi resolvido", async () => {
    q.resolverLote.mockRejectedValue(
      new AxiosError("409", "409", undefined, null, {
        status: 409,
        data: { detail: "mudou", atual: 140 },
      } as AxiosResponse),
    );
    renderizar();
    await screen.findByTestId("sel-1");
    fireEvent.click(screen.getByTestId("sel-filtro"));
    fireEvent.click(screen.getByTestId("btn-resolver-lote"));
    fireEvent.click(await screen.findByTestId("confirmar-lote"));
    const aviso = await screen.findByTestId("resultado-mudou");
    expect(aviso).toHaveTextContent("nada foi resolvido");
    expect(aviso).toHaveTextContent("140 registros");
  });

  it("duplo clique envia um lote so e o dialogo nao fecha durante o envio", async () => {
    let concluir!: (v: { resolvidos: number; recusados: number; itens: [] }) => void;
    q.resolverLote.mockImplementation(() => new Promise((r) => (concluir = r)));
    renderizar();
    fireEvent.click(await screen.findByTestId("sel-1"));
    fireEvent.click(screen.getByTestId("btn-resolver-lote"));
    const confirmar = await screen.findByTestId("confirmar-lote");
    fireEvent.click(confirmar);
    fireEvent.click(confirmar);
    expect(q.resolverLote).toHaveBeenCalledTimes(1);
    fireEvent.keyDown(document.activeElement ?? document.body, { key: "Escape" });
    expect(screen.getByTestId("pergunta-lote")).toBeInTheDocument();
    concluir({ resolvidos: 1, recusados: 0, itens: [] });
    await screen.findByTestId("resultado-lote");
    await waitFor(() => expect(screen.queryByTestId("pergunta-lote")).not.toBeInTheDocument());
  });

  it("aba de resolvidas nao tem selecao", async () => {
    renderizar();
    await screen.findByTestId("sel-1");
    fireEvent.click(screen.getByRole("tab", { name: "Resolvidas" }));
    await waitFor(() => expect(screen.queryByTestId("btn-resolver-lote")).not.toBeInTheDocument());
    expect(screen.queryByTestId("sel-1")).not.toBeInTheDocument();
  });

  it("acima de 20 mil no filtro avisa antes e nao deixa enviar", async () => {
    q.listar.mockResolvedValue({
      itens: [1, 2, 3].map(registro),
      total: 20_001,
      pagina: 1,
      por_pagina: 50,
      ate_id: 99_999,
    });
    renderizar();
    await screen.findByTestId("sel-1");
    fireEvent.click(screen.getByTestId("sel-filtro"));
    fireEvent.click(screen.getByTestId("btn-resolver-lote"));
    expect(await screen.findByTestId("aviso-teto")).toHaveTextContent("até 20.000 registros");
    expect(screen.getByTestId("confirmar-lote")).toBeDisabled();
    fireEvent.click(screen.getByTestId("confirmar-lote"));
    expect(q.resolverLote).not.toHaveBeenCalled();
  });

  it("vindo do lote: filtra por lote e tipo, e o lote vai junto no 'todos do filtro'", async () => {
    q.resolverLote.mockResolvedValue({ resolvidos: 137, recusados: 0, itens: [] });
    renderizar("/quarentena?lote=PSP_EXTRATLEITIMPL_010199_0000&tipo=foto_orfa&severidade=informativo");
    await waitFor(() =>
      expect((screen.getByTestId("filtro-lote") as HTMLInputElement).value).toBe("010199_0000"),
    );
    expect(q.listar).toHaveBeenCalledWith(
      expect.objectContaining({
        lote: "PSP_EXTRATLEITIMPL_010199_0000",
        tipo: "foto_orfa",
        severidade: "informativo",
      }),
    );
    await screen.findByTestId("sel-filtro");
    fireEvent.click(screen.getByTestId("sel-filtro"));
    fireEvent.click(screen.getByTestId("btn-resolver-lote"));
    fireEvent.click(await screen.findByTestId("confirmar-lote"));
    await waitFor(() =>
      expect(q.resolverLote).toHaveBeenCalledWith(
        expect.objectContaining({
          filtro: { tipo: "foto_orfa", severidade: "informativo", lote: "PSP_EXTRATLEITIMPL_010199_0000" },
        }),
      ),
    );
  });

  it("busca por medidor e leitura, link para a Consulta, detalhe em texto e nome de quem resolveu", async () => {
    q.listar.mockResolvedValue({
      itens: [
        { ...registro(1), medidores: ["MED-9"], detalhe: { quantidade: 2, resolucao: "ok" } },
        {
          ...registro(2),
          leitura_id: null,
          foto_id: 55,
          resolvido: true,
          resolvido_por: "usuario:7",
          resolvido_por_nome: "Bia",
          resolvido_em: "2026-11-28T10:00:00Z",
        },
      ],
      total: 2,
      pagina: 1,
      por_pagina: 50,
      ate_id: 2,
    });
    renderizar();
    expect(await screen.findByTestId("link-leitura-101")).toHaveAttribute("href", "/consulta?leitura=101");
    expect(screen.getByText("medidores: 2 · observação: ok")).toBeInTheDocument();
    expect(screen.queryByText(/\{/)).not.toBeInTheDocument(); // nada de JSON cru
    expect(screen.getByText(/Bia/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Ver foto" })).toBeInTheDocument();

    fireEvent.change(screen.getByTestId("busca-medidor"), { target: { value: "MED-9" } });
    fireEvent.change(screen.getByTestId("busca-leitura"), { target: { value: "101" } });
    fireEvent.click(screen.getByRole("button", { name: "Buscar" }));
    await waitFor(() =>
      expect(q.listar).toHaveBeenLastCalledWith(expect.objectContaining({ medidor: "MED-9", leitura: 101 })),
    );
    // com busca, "todos do filtro" nao vale (o lote por filtro nao filtra por medidor)
    expect(screen.getByTestId("sel-filtro")).toBeDisabled();
  });

  it("exporta o filtro em CSV", async () => {
    q.exportar.mockResolvedValue("quarentena.csv");
    renderizar();
    fireEvent.click(await screen.findByTestId("exportar-quarentena"));
    await waitFor(() =>
      expect(q.exportar).toHaveBeenCalledWith(
        expect.objectContaining({ severidade: "bloqueante", resolvido: false }),
      ),
    );
    expect(q.exportar.mock.calls[0][0]).not.toHaveProperty("pagina");
  });

  it("estados de vazio e de erro", async () => {
    q.listar.mockResolvedValueOnce({ itens: [], total: 0, pagina: 1, por_pagina: 50, ate_id: null });
    const { unmount } = renderizar();
    expect(await screen.findByTestId("tabela-vazia")).toHaveTextContent("Nenhuma inconsistência pendente");
    unmount();
    q.listar.mockRejectedValueOnce(new Error("rede"));
    renderizar();
    expect(await screen.findByTestId("tabela-erro")).toBeInTheDocument();
  });

  it("detalhe em texto", () => {
    expect(detalheEmTexto(null)).toBe("");
    expect(detalheEmTexto({ resolucao_em_lote: true, posicao: "abc" })).toBe(
      "resolvido em lote · leitura declarada: abc",
    );
  });
});
