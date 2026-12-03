/** Importar lote: validacao do nome no cliente, progresso do envio, resultado com link para o
 * lote e erro da API. API mockada. */
import { fireEvent, screen, waitFor } from "@testing-library/react";
import { AxiosError, type AxiosResponse } from "axios";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../api/servicos", async (importar) => {
  const real = await importar<typeof import("../api/servicos")>();
  return { ...real, operacao: { ...real.operacao, importarLote: vi.fn() } };
});

import { operacao } from "../api/servicos";
import { renderizarTela } from "../testeUtil";
import { ImportarLote } from "./ImportarLote";

const op = vi.mocked(operacao);
const zip = (nome: string) => new File([new Uint8Array(10)], nome, { type: "application/zip" });
const NOME = "PSP_EXTRATLEITIMPL_200526_0352";

function escolher(arquivo: File) {
  fireEvent.change(screen.getByTestId("entrada-arquivo"), { target: { files: [arquivo] } });
}

describe("ImportarLote", () => {
  beforeEach(() => vi.clearAllMocks());

  it("recusa no cliente o ZIP sem o nome do lote", () => {
    renderizarTela(<ImportarLote />);
    escolher(zip("fotos.zip"));
    expect(screen.getByTestId("aviso-nome")).toHaveTextContent("com o nome do lote");
    expect(screen.getByTestId("importar")).toBeDisabled();
    expect(op.importarLote).not.toHaveBeenCalled();
  });

  it("arrastar o arquivo tambem escolhe", () => {
    renderizarTela(<ImportarLote />);
    fireEvent.drop(screen.getByTestId("area-soltar"), { dataTransfer: { files: [zip(`${NOME}.zip`)] } });
    expect(screen.getByTestId("arquivo-escolhido")).toHaveTextContent(`${NOME}.zip`);
    expect(screen.getByTestId("importar")).toBeEnabled();
  });

  it("envia com progresso e mostra o resultado com o link do lote", async () => {
    let resolver: (v: Awaited<ReturnType<typeof operacao.importarLote>>) => void = () => undefined;
    op.importarLote.mockImplementation((_arquivo, aoProgredir) => {
      aoProgredir?.(0.42);
      return new Promise((r) => {
        resolver = r;
      });
    });
    renderizarTela(<ImportarLote />);
    escolher(zip(`${NOME}.zip`));
    fireEvent.click(screen.getByTestId("importar"));
    expect(await screen.findByTestId("progresso-envio")).toHaveTextContent("Enviando… 42%");
    resolver({ lote: NOME, lote_id: 7, job_id: 70, leituras: 3000, fotos: 2990 });
    const resultado = await screen.findByTestId("resultado-importacao");
    expect(resultado).toHaveTextContent("3.000 leituras e 2.990 fotos");
    fireEvent.click(screen.getByText("Acompanhar o lote"));
    expect(screen.getByTestId("caminho")).toHaveTextContent("/lotes/7");
  });

  it("mostra o motivo da recusa da API", async () => {
    op.importarLote.mockRejectedValue(
      new AxiosError("422", "ERR", undefined, undefined, {
        status: 422,
        data: { detail: "arquivo nao e uma imagem JPEG: x.jpg" },
      } as AxiosResponse),
    );
    renderizarTela(<ImportarLote />);
    escolher(zip(`${NOME}.zip`));
    fireEvent.click(screen.getByTestId("importar"));
    await waitFor(() =>
      expect(screen.getByTestId("erro-importacao")).toHaveTextContent("nao e uma imagem JPEG"),
    );
  });

  it("sem espaco no servidor (507) mostra a mensagem da API", async () => {
    op.importarLote.mockRejectedValue(
      new AxiosError("507", "ERR", undefined, undefined, {
        status: 507,
        data: { detail: "sem espaco no servidor para receber o lote; avise o administrador" },
      } as AxiosResponse),
    );
    renderizarTela(<ImportarLote />);
    escolher(zip(`${NOME}.zip`));
    fireEvent.click(screen.getByTestId("importar"));
    await waitFor(() =>
      expect(screen.getByTestId("erro-importacao")).toHaveTextContent("sem espaco no servidor"),
    );
  });

  it("recusa no cliente nome com digitos nao ASCII", () => {
    renderizarTela(<ImportarLote />);
    escolher(zip("PSP_EXTRATLEITIMPL_\uff10\uff11\uff10\uff11\uff19\uff19_0000.zip"));
    expect(screen.getByTestId("aviso-nome")).toBeInTheDocument();
  });
});
