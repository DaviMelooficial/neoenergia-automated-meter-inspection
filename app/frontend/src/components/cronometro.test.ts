import { describe, expect, it } from "vitest";

import { Cronometro, OCIOSO_MS } from "./cronometro";

function relogio() {
  let t = 1_000_000;
  return { agora: () => t, andar: (ms: number) => (t += ms) };
}

describe("Cronometro", () => {
  it("nulo ate iniciar; conta o tempo ativo depois", () => {
    const r = relogio();
    const c = new Cronometro(r.agora);
    expect(c.ler()).toBeNull();
    c.iniciar();
    r.andar(4_000);
    expect(c.ler()).toBe(4_000);
    c.zerar();
    expect(c.ler()).toBeNull();
  });

  it("aba oculta pausa e a volta retoma", () => {
    const r = relogio();
    const c = new Cronometro(r.agora);
    c.iniciar();
    r.andar(2_000);
    c.visibilidade(true);
    r.andar(300_000); // 5 min em outra aba
    expect(c.ler()).toBe(2_000);
    c.visibilidade(false);
    r.andar(1_500);
    expect(c.ler()).toBe(3_500);
  });

  it("sem interacao por 60 s pausa; a proxima interacao retoma", () => {
    const r = relogio();
    const c = new Cronometro(r.agora);
    c.iniciar();
    r.andar(10_000);
    c.interacao();
    r.andar(600_000); // 10 min parado
    // conta ate 60 s depois da ultima interacao
    expect(c.ler()).toBe(10_000 + OCIOSO_MS);
    c.interacao(); // voltou
    r.andar(3_000);
    expect(c.ler()).toBe(10_000 + OCIOSO_MS + 3_000);
  });

  it("interacao continua mantem o relogio correndo", () => {
    const r = relogio();
    const c = new Cronometro(r.agora);
    c.iniciar();
    for (let i = 0; i < 5; i++) {
      r.andar(50_000);
      c.interacao();
    }
    expect(c.ler()).toBe(250_000);
  });

  it("iniciado com a aba oculta so conta depois que ela aparece", () => {
    const r = relogio();
    const c = new Cronometro(r.agora);
    c.visibilidade(true);
    c.iniciar();
    r.andar(30_000);
    expect(c.ler()).toBe(0);
    c.visibilidade(false);
    r.andar(2_000);
    expect(c.ler()).toBe(2_000);
  });
});
