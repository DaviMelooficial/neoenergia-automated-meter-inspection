/** CSV gerado na tela: `;`, BOM, aspas quando precisa e protecao de formula. */
import { describe, expect, it } from "vitest";

import { gerarCsv, seguro } from "./csv";

describe("csv", () => {
  it("protege formula e converte numero e booleano", () => {
    expect(seguro("=SOMA(A1)")).toBe("'=SOMA(A1)");
    expect(seguro("-1")).toBe("'-1");
    expect(seguro("@x")).toBe("'@x");
    expect(seguro(1.5)).toBe("1,5");
    expect(seguro(true)).toBe("sim");
    expect(seguro(null)).toBe("");
  });

  it("BOM, separador ; e aspas em campo com ; ou aspas", () => {
    const csv = gerarCsv(["A", "B"], [["x;y", 'diz "oi"'], [1, null]]);
    expect(csv.startsWith("﻿A;B\r\n")).toBe(true);
    expect(csv).toContain('"x;y";"diz ""oi"""\r\n');
    expect(csv.endsWith("1;\r\n")).toBe(true);
  });
});
