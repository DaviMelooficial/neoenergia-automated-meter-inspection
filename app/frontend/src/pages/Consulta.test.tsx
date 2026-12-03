/** Consulta: busca por medidor, filtros, ordem pelo cabecalho, exportacao, detalhe com linha do
 * tempo, decisao oculta em conferencia e Reabrir com motivo. API mockada, dados ficticios. */
import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { LeituraConsulta, LeituraOut } from "../api/servicos";

vi.mock("../api/servicos", async (importar) => {
  const real = await importar<typeof import("../api/servicos")>();
  return {
    ...real,
    consulta: { listar: vi.fn(), exportar: vi.fn(), linhaDoTempo: vi.fn(), reabrir: vi.fn() },
    usuarios: { ...real.usuarios, nomes: vi.fn(async () => [{ id: 3, nome: "Ana", papel: "auditor", ativo: true }]) },
    operacao: {
      ...real.operacao,
      lotes: vi.fn(async () => []),
      leitura: vi.fn(),
      fotoBlob: vi.fn(async () => "blob:x"),
    },
  };
});

import { consulta, operacao } from "../api/servicos";
import { renderizarTela } from "../testeUtil";
import { Consulta } from "./Consulta";

const c = vi.mocked(consulta);
const op = vi.mocked(operacao);

const item = (extra: Partial<LeituraConsulta> = {}): LeituraConsulta => ({
  id: 10,
  lote: "PSP_EXTRATLEITIMPL_990526_0001",
  lote_id: 1,
  linha_csv: 5,
  medidores: ["MED-1"],
  nota_codigo: null,
  situacao: "reprovada",
  decisao_oculta: false,
  fila_sugerida: "atencao",
  ingerido_em: "2026-12-01T12:00:00Z",
  decidido_por_id: 3,
  decidido_por_nome: "Ana",
  decidido_em: "2026-12-01T13:00:00Z",
  motivo_analista: "reflexo",
  em_lote: false,
  reaberturas: 0,
  ...extra,
});

const leitura = (extra: Partial<LeituraOut> = {}): LeituraOut => ({
  id: 10,
  lote: "PSP_EXTRATLEITIMPL_990526_0001",
  linha_csv: 5,
  medidores: ["MED-1"],
  posicao_lida: 1234,
  nota_codigo: null,
  status_atual: "reprovada_humano",
  foto_principal: null,
  reservado_por: null,
  reservado_ate: null,
  criado_em: "2026-12-01T12:00:00Z",
  nota: null,
  fotos: [],
  historico: [],
  inferencias: [],
  quarentena: [],
  revisoes: [
    {
      id: 1,
      usuario_id: 3,
      decisao: "reprovada",
      motivo: "glare",
      motivo_analista: "reflexo",
      observacao: null,
      criado_em: "2026-12-01T13:00:00Z",
    },
  ],
  ...extra,
});

describe("Consulta", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    c.listar.mockResolvedValue({ itens: [item()], total: 1, pagina: 1, por_pagina: 50 });
    c.linhaDoTempo.mockResolvedValue({
      leitura_id: 10,
      decisao_oculta: false,
      eventos: [
        { tipo: "decisao", quando: "2026-12-01T13:00:00Z", usuario_nome: "Ana", decisao: "reprovada", motivo_analista: "reflexo" },
        { tipo: "reaberta", quando: "2026-12-01T14:00:00Z", usuario_nome: "Bia", motivo_texto: "conferir" },
      ],
    });
    op.leitura.mockResolvedValue(leitura());
  });

  it("busca pelo medidor, filtra, ordena e exporta", async () => {
    renderizarTela(<Consulta />);
    expect(await screen.findByText("MED-1")).toBeInTheDocument();
    fireEvent.change(screen.getByTestId("busca-medidor"), { target: { value: " MED-9 " } });
    fireEvent.click(screen.getByRole("button", { name: "Buscar" }));
    await waitFor(() => expect(c.listar).toHaveBeenLastCalledWith(expect.objectContaining({ medidor: "MED-9", pagina: 1 })));
    fireEvent.click(screen.getByLabelText("ordenar por Decidido em"));
    await waitFor(() =>
      expect(c.listar).toHaveBeenLastCalledWith(expect.objectContaining({ ordenar: "decisao", direcao: "desc" })),
    );
    c.exportar.mockResolvedValue("consulta_leituras.csv");
    fireEvent.click(screen.getByTestId("exportar-consulta"));
    await waitFor(() => expect(c.exportar).toHaveBeenCalledWith(expect.objectContaining({ medidor: "MED-9" })));
  });

  it("?leitura= abre o detalhe com a linha do tempo e reabre com motivo", async () => {
    c.reabrir.mockResolvedValue({ leitura_id: 10, status_atual: "fila_humana", fila_sugerida: "atencao", reaberta_em: "x" });
    renderizarTela(<Consulta />, { rota: "/?leitura=10" });
    await waitFor(() => expect(c.listar).toHaveBeenCalledWith(expect.objectContaining({ leitura: 10 })));
    const tempo = await screen.findByTestId("linha-do-tempo");
    expect(within(tempo).getByText("Ana reprovou (Reflexo)")).toBeInTheDocument();
    expect(within(tempo).getByText("Bia reabriu a decisão")).toBeInTheDocument();
    expect(within(tempo).getByText("Motivo: conferir")).toBeInTheDocument();
    expect(screen.getByTestId("decisao-atual")).toHaveTextContent("Reprovada");
    fireEvent.click(screen.getByTestId("botao-reabrir"));
    const confirmar = await screen.findByTestId("confirmar-reabrir");
    expect(confirmar).toBeDisabled(); // motivo obrigatorio
    fireEvent.change(screen.getByTestId("motivo-reabrir"), { target: { value: "reflexo fora dos dígitos" } });
    fireEvent.click(confirmar);
    await waitFor(() => expect(c.reabrir).toHaveBeenCalledWith(10, "reflexo fora dos dígitos"));
  });

  it("decisao em conferencia fica oculta e sem Reabrir", async () => {
    c.listar.mockResolvedValue({
      itens: [item({ situacao: "decidida", decisao_oculta: true, decidido_por_nome: null })],
      total: 1,
      pagina: 1,
      por_pagina: 50,
    });
    op.leitura.mockResolvedValue(leitura({ status_atual: "decidida", revisoes: [] }));
    c.linhaDoTempo.mockResolvedValue({ leitura_id: 10, decisao_oculta: true, eventos: [] });
    renderizarTela(<Consulta />);
    expect(await screen.findByText("Em conferência")).toBeInTheDocument();
    fireEvent.click(screen.getByText("MED-1"));
    expect(await screen.findByTestId("decisao-oculta")).toBeInTheDocument();
    expect(screen.queryByTestId("botao-reabrir")).not.toBeInTheDocument();
  });

  it("vazio e erro", async () => {
    c.listar.mockResolvedValueOnce({ itens: [], total: 0, pagina: 1, por_pagina: 50 });
    const { unmount } = renderizarTela(<Consulta />);
    expect(await screen.findByTestId("tabela-vazia")).toHaveTextContent("Nenhuma leitura");
    unmount();
    c.listar.mockRejectedValueOnce(new Error("rede"));
    renderizarTela(<Consulta />);
    expect(await screen.findByTestId("tabela-erro")).toBeInTheDocument();
  });
});
