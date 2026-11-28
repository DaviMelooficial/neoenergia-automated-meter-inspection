/** Logo Korvian recriado em SVG: estrela de quatro pontas concava e o nome em caixa alta. */
const ESTRELA = "M12 0Q13.2 10.8 24 12Q13.2 13.2 12 24Q10.8 13.2 0 12Q10.8 10.8 12 0Z";

export function EstrelaKorvian({ tamanho = 22, cor = "currentColor" }: { tamanho?: number; cor?: string }) {
  return (
    <svg width={tamanho} height={tamanho} viewBox="0 0 24 24" aria-hidden="true" focusable="false">
      <path d={ESTRELA} fill={cor} />
    </svg>
  );
}

export function LogoKorvian({ tamanho = 20 }: { tamanho?: number }) {
  return (
    <span
      role="img"
      aria-label="Korvian"
      style={{ display: "inline-flex", alignItems: "center", gap: tamanho * 0.45, color: "var(--mantine-color-text)" }}
    >
      <EstrelaKorvian tamanho={tamanho} />
      <span
        aria-hidden="true"
        style={{
          fontFamily: '"Inter Variable", system-ui, sans-serif',
          fontWeight: 600,
          fontSize: tamanho * 0.68,
          letterSpacing: "0.32em",
          lineHeight: 1,
        }}
      >
        KORVIAN
      </span>
    </span>
  );
}
