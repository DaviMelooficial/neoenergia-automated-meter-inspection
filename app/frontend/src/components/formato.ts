/** Datas e textos da leva B, sempre no fuso de Recife (o mesmo da API e das exportacoes). */
export const FUSO = "America/Recife";

/** "03/12/2026 14:05" ou "—". */
export function dataHora(iso: string | null | undefined): string {
  if (!iso) return "—";
  return new Date(iso).toLocaleString("pt-BR", {
    timeZone: FUSO,
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

/** Hoje em Recife, AAAA-MM-DD (para os campos de data). */
export function hojeRecife(agora = new Date()): string {
  return agora.toLocaleDateString("en-CA", { timeZone: FUSO });
}

/** Lote sem o prefixo fixo do nome do arquivo: "200526_0352". */
export const loteCurto = (nome: string) => nome.replace("PSP_EXTRATLEITIMPL_", "");
