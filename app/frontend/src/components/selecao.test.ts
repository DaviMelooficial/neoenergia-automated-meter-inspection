import { describe, expect, it } from "vitest";

import { aplicarClique } from "./selecao";

const ids = [10, 11, 12, 13, 14];

describe("aplicarClique", () => {
  it("clique simples alterna so o item", () => {
    const s = aplicarClique(new Set(), ids, 2, null, false);
    expect([...s]).toEqual([12]);
    expect([...aplicarClique(s, ids, 2, 2, false)]).toEqual([]);
  });

  it("shift marca a faixa desde a ancora, nos dois sentidos", () => {
    const desce = aplicarClique(new Set([11]), ids, 3, 1, true);
    expect([...desce].sort()).toEqual([11, 12, 13]);
    const sobe = aplicarClique(new Set([13]), ids, 0, 3, true);
    expect([...sobe].sort()).toEqual([10, 11, 12, 13]);
  });

  it("shift sobre item marcado desmarca a faixa inteira", () => {
    const s = aplicarClique(new Set(ids), ids, 3, 1, true);
    expect([...s].sort()).toEqual([10, 14]);
  });

  it("shift sem ancora (ou ancora fora da lista) vira clique simples", () => {
    expect([...aplicarClique(new Set(), ids, 4, null, true)]).toEqual([14]);
    expect([...aplicarClique(new Set(), ids, 1, 9, true)]).toEqual([11]);
  });

  it("nao altera o Set recebido", () => {
    const original = new Set([10]);
    aplicarClique(original, ids, 2, 0, true);
    expect([...original]).toEqual([10]);
  });
});
