/** Textos e selos da tela Lotes: processamento da importacao e prazo D+1. */
import type { LoteOut, PrazoLote, StatusLote } from "../api/servicos";
import type { Estado } from "./Status";

/** Mesmo padrao da API (`ingest.parser.PADRAO_LOTE`), com a extensao do ZIP. */
export const PADRAO_ZIP_LOTE = /^PSP_EXTRATLEITIMPL_[0-9]{6}_[0-9]{4}\.zip$/i;
export const MB = 1024 * 1024;
/** Teto do ZIP, o mesmo da API (`ingest.upload.MAX_ZIP`). */
export const MAX_ZIP_MB = 300;

/** O nome do ZIP precisa ser o nome do lote; o resto a API confere (CSV, fotos, tamanho). */
export function validarArquivo(arquivo: File): string | null {
  if (!PADRAO_ZIP_LOTE.test(arquivo.name)) {
    return "O arquivo precisa ser o ZIP da pasta do lote, com o nome do lote, por exemplo PSP_EXTRATLEITIMPL_200526_0352.zip.";
  }
  if (arquivo.size > MAX_ZIP_MB * MB) return `O ZIP passa de ${MAX_ZIP_MB} MB.`;
  return null;
}

export const PROCESSAMENTO: Record<StatusLote, { estado: Estado; rotulo: string }> = {
  recebido: { estado: "indefinido", rotulo: "na fila para processar" },
  processando: { estado: "indefinido", rotulo: "processando" },
  concluido: { estado: "ok", rotulo: "processado" },
  falhou: { estado: "erro", rotulo: "falhou" },
};

export type StatusPrazo = PrazoLote["status"];

export const PRAZO: Record<StatusPrazo, { estado: Estado; rotulo: string }> = {
  ok: { estado: "ok", rotulo: "no prazo" },
  atencao: { estado: "atencao", rotulo: "vence em breve" },
  atrasado: { estado: "atrasado", rotulo: "atrasado" },
  sem_data: { estado: "indefinido", rotulo: "sem data" },
  sem_pendencia: { estado: "ok", rotulo: "sem pendência" },
};

/** O lote ainda esta mudando sozinho: importacao em andamento ou leituras na triagem. */
export const emAndamento = (l: Pick<LoteOut, "status_processamento" | "em_processamento">) =>
  l.status_processamento === "recebido" ||
  l.status_processamento === "processando" ||
  (l.em_processamento ?? 0) > 0;

export const numero = (n: number | null | undefined) => (n ?? 0).toLocaleString("pt-BR");

export const porcentagem = (x: number | null | undefined) =>
  x === null || x === undefined
    ? "—"
    : `${(x * 100).toLocaleString("pt-BR", { maximumFractionDigits: 1 })}%`;

/** Data do lote (AAAA-MM-DD...) em dd/mm/aaaa, sem passar por fuso. */
export function dataDoLote(iso: string | null | undefined): string {
  if (!iso) return "—";
  const [a, m, d] = iso.slice(0, 10).split("-");
  return `${d}/${m}/${a}`;
}

/** Data e hora em America/Recife. */
export function dataHora(iso: string | null | undefined): string {
  if (!iso) return "—";
  return new Date(iso).toLocaleString("pt-BR", {
    timeZone: "America/Recife",
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}
