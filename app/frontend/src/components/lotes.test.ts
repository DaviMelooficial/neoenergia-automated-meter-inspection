import { describe, expect, it } from "vitest";

import { dataDoLote, emAndamento, porcentagem, validarArquivo } from "./lotes";
import { gerarSenhaTemporaria } from "./senha";

const arquivo = (nome: string, bytes = 10) => ({ name: nome, size: bytes }) as File;

describe("lotes", () => {
  it("valida o nome do ZIP pelo padrao do lote", () => {
    expect(validarArquivo(arquivo("PSP_EXTRATLEITIMPL_200526_0352.zip"))).toBeNull();
    expect(validarArquivo(arquivo("PSP_EXTRATLEITIMPL_200526_0352.ZIP"))).toBeNull();
    expect(validarArquivo(arquivo("PSP_EXTRATLEITIMPL_200526_0352 (1).zip"))).not.toBeNull();
    expect(validarArquivo(arquivo("PSP_EXTRATLEITIMPL_200526_0352.rar"))).not.toBeNull();
    expect(validarArquivo(arquivo("PSP_EXTRATLEITIMPL_200526_0352.zip", 301 * 1024 * 1024))).toMatch("300 MB");
  });

  it("formata data, percentual e andamento", () => {
    expect(dataDoLote("2026-05-20T00:00:00")).toBe("20/05/2026");
    expect(dataDoLote(null)).toBe("—");
    expect(porcentagem(0.4567)).toBe("45,7%");
    expect(porcentagem(null)).toBe("—");
    expect(emAndamento({ status_processamento: "concluido", em_processamento: 0 })).toBe(false);
    expect(emAndamento({ status_processamento: "concluido", em_processamento: 3 })).toBe(true);
    expect(emAndamento({ status_processamento: "recebido", em_processamento: 0 })).toBe(true);
  });

  it("gera senha temporaria sem caracteres ambiguos", () => {
    const a = gerarSenhaTemporaria();
    expect(a).toMatch(/^[A-HJ-NP-Za-km-z2-9]{16}$/);
    expect(gerarSenhaTemporaria()).not.toBe(a);
  });
});
