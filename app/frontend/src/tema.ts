/**
 * Tema da marca Korvian (cores medidas no pitch). Escuro por padrao.
 *
 * - `dark`: os neutros quentes da marca. O Mantine usa dark[7] no fundo da pagina, dark[6]
 *   em cards e campos, dark[4] nas bordas, dark[2] no texto secundario e dark[0] no texto.
 * - `korvian`: o laranja. Botao preenchido usa o tom 5 (#ED5E29) com texto escuro
 *   (contraste 5,4:1; branco sobre ele seria 3,4:1, abaixo do AA). No tema claro, o tom 7
 *   (#B64B22) com texto branco (5,2:1).
 * - Status (ok, atencao, atrasado, erro) nao usam o laranja: ver `STATUS` em
 *   `components/Status.tsx`.
 */
import { createTheme, type MantineColorsTuple } from "@mantine/core";

export const MARCA = {
  fundo: "#161412",
  superficie: "#231F1C",
  laranja: "#ED5E29",
  laranjaEscuro: "#B64B22",
  branco: "#F8F8F8",
  texto2: "#B8B1AB",
  texto3: "#A8A19B",
  divisor: "#5D5B5A",
} as const;

const korvian: MantineColorsTuple = [
  "#FFF1EA",
  "#FFDCCB",
  "#FDB797",
  "#F98F61",
  "#F26E37",
  "#ED5E29",
  "#D9521F",
  "#B64B22",
  "#923B19",
  "#702C12",
];

const dark: MantineColorsTuple = [
  MARCA.branco,
  MARCA.texto2,
  MARCA.texto3,
  "#7A746F",
  MARCA.divisor,
  "#38322E",
  MARCA.superficie,
  MARCA.fundo,
  "#100E0D",
  "#0A0908",
];

const TITULOS = '"Inter Tight Variable", "Inter Variable", system-ui, -apple-system, "Segoe UI", sans-serif';

export const tema = createTheme({
  primaryColor: "korvian",
  primaryShade: { light: 7, dark: 5 },
  colors: { korvian, dark },
  autoContrast: true,
  // #ED5E29 tem luminancia 0,26: acima do limiar ganha texto escuro (AA).
  luminanceThreshold: 0.25,
  black: MARCA.fundo,
  white: "#FFFFFF",
  fontFamily: '"Inter Variable", system-ui, -apple-system, "Segoe UI", sans-serif',
  fontFamilyMonospace: 'ui-monospace, "SF Mono", Menlo, Consolas, monospace',
  headings: {
    fontFamily: TITULOS,
    fontWeight: "800",
  },
  defaultRadius: "md",
  radius: { xs: "2px", sm: "4px", md: "6px", lg: "8px", xl: "12px" },
  cursorType: "pointer",
  components: {
    Title: {
      styles: { root: { letterSpacing: "-0.02em" } },
    },
    Card: {
      defaultProps: { radius: "md" },
    },
    Tabs: {
      defaultProps: { color: "korvian" },
    },
  },
});
