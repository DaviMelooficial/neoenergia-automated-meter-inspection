/**
 * Cronometro de tempo de tela ATIVO para o tempo de decisao (painel de operacao).
 *
 * Conta so enquanto a aba esta visivel e ha interacao: pausa com a aba oculta
 * (`visibilitychange`) e depois de `OCIOSO_MS` sem mouse, teclado, rolagem ou toque (os
 * 60 s ate notar a ociosidade contam: o analista pode estar so olhando a foto). Retoma na
 * proxima interacao. `ler()` devolve nulo se nunca foi iniciado (ex.: foto ainda carregando).
 */
import { useEffect, useMemo } from "react";

export const OCIOSO_MS = 60_000;

export class Cronometro {
  private acumulado = 0;
  private desde: number | null = null; // inicio do trecho ativo atual
  private ultimaInteracao = 0;
  private iniciado = false;
  private oculto = false;

  constructor(private agora: () => number = () => Date.now()) {}

  /** Zera e para: nada medido ate o proximo `iniciar`. */
  zerar(): void {
    this.acumulado = 0;
    this.desde = null;
    this.iniciado = false;
  }

  /** Zera e comeca a contar agora (se a aba estiver visivel). */
  iniciar(): void {
    const t = this.agora();
    this.acumulado = 0;
    this.iniciado = true;
    this.ultimaInteracao = t;
    this.desde = this.oculto ? null : t;
  }

  /** Fim do trecho ativo: o momento atual, ou o limite de ociosidade se ele passou. */
  private fimDoTrecho(t: number): number {
    return Math.min(t, this.ultimaInteracao + OCIOSO_MS);
  }

  private fecharTrecho(t: number): void {
    if (this.desde !== null) this.acumulado += Math.max(0, this.fimDoTrecho(t) - this.desde);
    this.desde = null;
  }

  interacao(): void {
    if (!this.iniciado || this.oculto) return;
    const t = this.agora();
    if (this.desde !== null && t > this.ultimaInteracao + OCIOSO_MS) this.fecharTrecho(t);
    if (this.desde === null) this.desde = t;
    this.ultimaInteracao = t;
  }

  visibilidade(oculta: boolean): void {
    const t = this.agora();
    this.oculto = oculta;
    if (!this.iniciado) return;
    if (oculta) {
      this.fecharTrecho(t);
    } else {
      this.desde = t;
      this.ultimaInteracao = t;
    }
  }

  /** Milissegundos ativos ate agora; nulo se nunca iniciado. */
  ler(): number | null {
    if (!this.iniciado) return null;
    const t = this.agora();
    const trecho = this.desde !== null ? Math.max(0, this.fimDoTrecho(t) - this.desde) : 0;
    return Math.round(this.acumulado + trecho);
  }
}

const EVENTOS = ["pointermove", "pointerdown", "keydown", "wheel", "scroll", "touchstart"] as const;

/** Um cronometro ligado aos eventos de interacao e de visibilidade da janela. */
export function useCronometro(): Cronometro {
  const c = useMemo(() => new Cronometro(), []);
  useEffect(() => {
    const interacao = () => c.interacao();
    const visivel = () => c.visibilidade(document.visibilityState === "hidden");
    c.visibilidade(document.visibilityState === "hidden");
    for (const e of EVENTOS) window.addEventListener(e, interacao, { passive: true, capture: true });
    document.addEventListener("visibilitychange", visivel);
    return () => {
      for (const e of EVENTOS) window.removeEventListener(e, interacao, { capture: true });
      document.removeEventListener("visibilitychange", visivel);
    };
  }, [c]);
  return c;
}
