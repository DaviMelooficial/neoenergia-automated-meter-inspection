/** Envio do lote: token renovado antes, corpo bruto (o File), nome na query e timeout longo. */
import axios from "axios";
import { afterEach, describe, expect, it, vi } from "vitest";

import { api } from "./client";
import { operacao, TEMPO_MAXIMO_ENVIO_MS } from "./servicos";

describe("operacao.importarLote", () => {
  afterEach(() => vi.restoreAllMocks());

  it("renova o token antes e envia o ZIP bruto com o nome na query", async () => {
    const ordem: string[] = [];
    vi.spyOn(axios, "post").mockImplementation(async () => {
      ordem.push("refresh");
      return { data: { access_token: "fresco", token_type: "bearer", expires_in: 900 } };
    });
    const post = vi.spyOn(api, "post").mockImplementation(async () => {
      ordem.push("upload");
      return { data: { lote: "L", lote_id: 1, job_id: 2, leituras: 3, fotos: 4 } };
    });
    const arquivo = new File([new Uint8Array(3)], "PSP_EXTRATLEITIMPL_200526_0352.zip");
    await operacao.importarLote(arquivo);
    expect(ordem).toEqual(["refresh", "upload"]);
    const [url, corpo, config] = post.mock.calls[0];
    expect(url).toBe("/lotes/upload");
    expect(corpo).toBe(arquivo);
    expect(config?.params).toEqual({ nome: "PSP_EXTRATLEITIMPL_200526_0352.zip" });
    expect(config?.headers).toEqual({ "Content-Type": "application/zip" });
    expect(config?.timeout).toBe(TEMPO_MAXIMO_ENVIO_MS);
  });
});
