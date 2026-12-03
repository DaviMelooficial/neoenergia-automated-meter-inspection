/** Detalhe do lote: contagens, links filtrados, reprocessar com confirmacao dupla (e recusa
 * com decisoes), tentar de novo, recalcular e polling do processamento. API mockada. */
import { fireEvent, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../api/servicos", async (importar) => {
  const real = await importar<typeof import("../api/servicos")>();
  return {
    ...real,
    operacao: {
      ...real.operacao,
      lote: vi.fn(),
      reprocessarLote: vi.fn(),
      recalcularSugestoes: vi.fn(),
      descartarLote: vi.fn(),
    },
    exportacoes: { decisoes: vi.fn() },
  };
});

import { exportacoes, operacao } from "../api/servicos";
import { renderizarTela } from "../testeUtil";
import { detalheFicticio } from "./loteFixture";
import { LoteDetalhe } from "./LoteDetalhe";

const op = vi.mocked(operacao);
const NOME = "PSP_EXTRATLEITIMPL_010199_0000";
const abrir = (papel: "supervisor" | "admin" = "admin") =>
  renderizarTela(<LoteDetalhe />, { papel, rota: "/lotes/1", caminho: "/lotes/:id" });

describe("LoteDetalhe", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    op.lote.mockResolvedValue(detalheFicticio());
    op.reprocessarLote.mockResolvedValue({} as never);
    op.recalcularSugestoes.mockResolvedValue({} as never);
  });

  it("mostra contagens, andamento e quarentena com link filtrado pelo lote", async () => {
    abrir("supervisor");
    expect(await screen.findByText(NOME)).toBeInTheDocument();
    expect(op.lote).toHaveBeenCalledWith(1);
    expect(screen.getByTestId("cont-leituras")).toHaveTextContent("100");
    expect(screen.getByTestId("cont-bloqueante")).toHaveTextContent("3");
    expect(screen.getByTestId("cont-decididas")).toHaveTextContent("60 (60%)");
    expect(screen.getByText("nota exige foto e não há foto")).toBeInTheDocument();
    // supervisor nao ve as acoes de admin
    expect(screen.queryByTestId("btn-reprocessar")).not.toBeInTheDocument()
    fireEvent.click(screen.getAllByText("Ver na Quarentena")[0]);
    expect(screen.getByTestId("caminho")).toHaveTextContent(
      `/quarentena?lote=${NOME}&tipo=nota_exige_sem_foto&severidade=bloqueante`,
    );
  });

  it("abre a fila filtrada pelo lote", async () => {
    abrir("supervisor");
    fireEvent.click(await screen.findByText("Abrir na Fila"));
    expect(screen.getByTestId("caminho")).toHaveTextContent(`/fila?lote=${NOME}`);
  });

  it("reprocessar pede duas confirmacoes, a segunda com o nome do lote", async () => {
    abrir();
    fireEvent.click(await screen.findByTestId("btn-reprocessar"));
    expect(await screen.findByTestId("reprocessar-perdas")).toHaveTextContent("100 leituras");
    fireEvent.click(screen.getByTestId("reprocessar-continuar"));
    const confirmar = await screen.findByTestId("reprocessar-confirmar");
    expect(confirmar).toBeDisabled();
    fireEvent.change(screen.getByTestId("reprocessar-nome"), { target: { value: "outro" } });
    expect(confirmar).toBeDisabled();
    fireEvent.change(screen.getByTestId("reprocessar-nome"), { target: { value: NOME } });
    fireEvent.click(confirmar);
    await waitFor(() => expect(op.reprocessarLote).toHaveBeenCalledWith(NOME));
  });

  it("lote com decisoes: reprocessar e recusado com o que se perderia", async () => {
    op.lote.mockResolvedValue(
      detalheFicticio({ pode_reprocessar: false, perdas_reprocessamento: { revisoes: 12, auditorias: 2, rotulos: 12, quarentena_resolvida: 4 } }),
    );
    abrir();
    fireEvent.click(await screen.findByTestId("btn-reprocessar"));
    expect(await screen.findByTestId("reprocessar-recusado")).toHaveTextContent("12 decisões");
    expect(screen.getByTestId("reprocessar-recusado")).toHaveTextContent("4 registros de quarentena");
    expect(screen.queryByTestId("reprocessar-continuar")).not.toBeInTheDocument();
    expect(op.reprocessarLote).not.toHaveBeenCalled();
  });

  it("importacao que falhou mostra o motivo e permite tentar de novo", async () => {
    op.lote.mockResolvedValue(
      detalheFicticio({ status_processamento: "falhou", erro_resumido: "os arquivos do lote nao foram encontrados" }),
    );
    abrir();
    expect(await screen.findByTestId("erro-lote")).toHaveTextContent("os arquivos do lote");
    fireEvent.click(screen.getByTestId("btn-reprocessar"));
    fireEvent.click(await screen.findByTestId("reprocessar-continuar"));
    await waitFor(() => expect(op.reprocessarLote).toHaveBeenCalledWith(NOME));
  });

  it("recalcular sugestoes com confirmacao", async () => {
    abrir();
    fireEvent.click(await screen.findByText("Recalcular sugestões"));
    fireEvent.click(await screen.findByTestId("recalcular-confirmar"));
    await waitFor(() => expect(op.recalcularSugestoes).toHaveBeenCalledWith(1));
  });

  it("enquanto processa, mostra o andamento e consulta de novo", async () => {
    op.lote.mockResolvedValueOnce(
      detalheFicticio({
        status_processamento: "concluido",
        em_processamento: 30,
        ultimo_job: {
          id: 9,
          tipo: "ingerir_lote",
          status: "concluido",
          payload: {},
          tentativas: 1,
          max_tentativas: 1,
          agendado_para: "2099-01-01T10:00:00Z",
          criado_em: "2099-01-01T10:00:00Z",
          iniciado_em: null,
          concluido_em: null,
          progresso: { total: 100, triagem_pendente: 30, triagem_concluida: 70 },
        },
      }),
    );
    abrir("supervisor");
    expect(await screen.findByTestId("andamento")).toHaveTextContent("Análise das fotos: 70 de 100.");
    await waitFor(() => expect(op.lote).toHaveBeenCalledTimes(2), { timeout: 6000 });
    await waitFor(() => expect(screen.queryByTestId("andamento")).not.toBeInTheDocument());
  });

  it("exporta o lote, com as pendentes se pedido", async () => {
    vi.mocked(exportacoes.decisoes).mockResolvedValue("x.csv");
    abrir("supervisor");
    fireEvent.click(await screen.findByTestId("exportar-lote"));
    fireEvent.click(await screen.findByLabelText("Incluir as pendentes (com a decisão em branco)"));
    fireEvent.click(screen.getByText("CSV"));
    fireEvent.click(screen.getByTestId("exportar-baixar"));
    await waitFor(() => expect(screen.queryByTestId("chave-devolucao")).not.toBeInTheDocument());
    expect(exportacoes.decisoes).toHaveBeenCalledWith({
      formato: "csv",
      lote: NOME,
      de: undefined,
      ate: undefined,
      status: "todas",
    });
  });

  it("lote que falhou: admin descarta com confirmacao e volta para Lotes", async () => {
    op.lote.mockResolvedValue(detalheFicticio({ status_processamento: "falhou", erro_resumido: "x" }));
    op.descartarLote.mockResolvedValue({} as never);
    abrir();
    fireEvent.click(await screen.findByTestId("btn-descartar"));
    fireEvent.click(await screen.findByTestId("descartar-confirmar"));
    await waitFor(() => expect(op.descartarLote).toHaveBeenCalledWith(1));
    expect(await screen.findByTestId("caminho")).toHaveTextContent("/lotes");
  });

  it("lote processado nao oferece descartar", async () => {
    abrir();
    await screen.findByTestId("btn-reprocessar");
    expect(screen.queryByTestId("btn-descartar")).not.toBeInTheDocument();
  });
});
