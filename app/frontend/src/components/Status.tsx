/**
 * Selo de status: icone + rotulo, nunca so a cor. As cores de status sao reservadas e
 * nao usam o laranja da marca (paleta de status do guia de visualizacao, passo escuro).
 */
export type Estado = "ok" | "atencao" | "atrasado" | "erro" | "indefinido";

export const STATUS: Record<Estado, { cor: string; icone: string; nome: string }> = {
  ok: { cor: "#0ca30c", icone: "✓", nome: "ok" },
  atencao: { cor: "#fab219", icone: "!", nome: "atenção" },
  atrasado: { cor: "#e66767", icone: "✕", nome: "atrasado" },
  erro: { cor: "#e66767", icone: "✕", nome: "erro" },
  // sem informacao para julgar (ex.: lote sem data de extracao): neutro, nunca "ok"
  indefinido: { cor: "#a8a19b", icone: "?", nome: "indefinido" },
};

export function SeloStatus({ estado, rotulo }: { estado: Estado; rotulo?: string }) {
  const s = STATUS[estado];
  return (
    <span
      data-testid={`status-${estado}`}
      style={{
        display: "inline-flex",
        alignItems: "center",
        gap: 6,
        padding: "2px 10px 2px 4px",
        borderRadius: 999,
        border: `1px solid ${s.cor}`,
        fontSize: 13,
        fontWeight: 600,
        color: "var(--mantine-color-text)",
      }}
    >
      <span
        aria-hidden="true"
        style={{
          display: "inline-flex",
          alignItems: "center",
          justifyContent: "center",
          width: 18,
          height: 18,
          borderRadius: 999,
          background: s.cor,
          color: "#161412",
          fontSize: 11,
          fontWeight: 800,
        }}
      >
        {s.icone}
      </span>
      {rotulo ?? s.nome}
    </span>
  );
}
