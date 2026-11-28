/**
 * Graficos do painel de operacao, em SVG, com os tokens de `graficos.css`. Uma serie por
 * grafico (sem legenda: o titulo do card diz o que e), barras finas (<= 24px) com ponta
 * arredondada de 4px e base reta, grade em linha fina, rotulos so no maximo e no ultimo
 * ponto, texto sempre na tinta (nunca na cor da serie). Cada marca responde a hover e a
 * foco de teclado com um tooltip; o card oferece a tabela com todos os numeros.
 */
import { Button, Group, Table } from "@mantine/core";
import { useState, type ReactNode } from "react";

import "./graficos.css";

const T = {
  tinta: "var(--viz-tinta)",
  tinta2: "var(--viz-tinta-2)",
  fraca: "var(--viz-tinta-fraca)",
  grade: "var(--viz-grade)",
  eixo: "var(--viz-eixo)",
  serie: "var(--viz-serie-1)",
  superficie: "var(--viz-superficie)",
};

export interface Ponto {
  rotulo: string;
  /** rotulo longo para tooltip e tabela (ex.: a data inteira) */
  detalhe?: string;
  valor: number;
}

/** Coluna com topo arredondado (4px) e base reta, crescendo da linha de base. */
function coluna(x: number, y: number, w: number, h: number) {
  if (h <= 0) return "";
  const r = Math.min(4, h, w / 2);
  return `M${x},${y + h}V${y + r}Q${x},${y} ${x + r},${y}H${x + w - r}Q${x + w},${y} ${x + w},${y + r}V${y + h}Z`;
}

/** Ticks redondos de 0 ate cobrir o maximo (3 ou 4 linhas). */
function ticks(max: number): number[] {
  if (max <= 0) return [0, 1];
  const bruto = max / 3;
  const pot = 10 ** Math.floor(Math.log10(bruto));
  const passo = [1, 2, 2.5, 5, 10].map((m) => m * pot).find((p) => p >= bruto) ?? bruto;
  const n = Math.ceil(max / passo);
  return Array.from({ length: n + 1 }, (_, i) => i * passo);
}

/** Tooltip sobre o grafico; `x` e `y` em % da area do SVG. */
function Dica({ x, y, children }: { x: number; y: number; children: ReactNode }) {
  return (
    <div
      role="tooltip"
      style={{
        position: "absolute",
        left: `${x}%`,
        top: `${y}%`,
        transform: "translate(-50%, -100%)",
        background: "var(--mantine-color-body)",
        border: `1px solid ${T.eixo}`,
        borderRadius: 6,
        padding: "6px 10px",
        fontSize: 12,
        pointerEvents: "none",
        whiteSpace: "nowrap",
        boxShadow: "0 4px 12px rgba(0,0,0,0.35)",
        zIndex: 2,
      }}
    >
      {children}
    </div>
  );
}

/** Colunas por dia (uma serie). Valores negativos crescem para baixo da linha de zero. */
export function ColunasPorDia({
  pontos,
  formato,
  titulo,
}: {
  pontos: Ponto[];
  formato: (v: number) => string;
  titulo: string;
}) {
  const [foco, setFoco] = useState<number | null>(null);
  const L = 640;
  const A = 200;
  const esq = 64; // cabe "0,05 min" no eixo
  const dir = 8;
  const topo = 18;
  const rodape = 24;
  const valores = pontos.map((p) => p.valor);
  const maxV = Math.max(0, ...valores);
  const minV = Math.min(0, ...valores);
  const marcas = ticks(maxV);
  const topoEscala = marcas.at(-1) ?? 1;
  const faixa = topoEscala - minV || 1;
  const base = A - rodape;
  const y = (v: number) => topo + ((topoEscala - v) / faixa) * (base - topo);
  const zero = y(0);
  const banda = (L - esq - dir) / Math.max(1, pontos.length);
  const larg = Math.max(2, Math.min(24, banda - 2));
  const iMax = valores.indexOf(maxV);
  const ultimo = pontos.length - 1;
  // Rotulos do eixo x: todos ate 10 pontos; acima, 1 a cada n.
  const cadaN = pontos.length <= 10 ? 1 : Math.ceil(pontos.length / 8);
  const cx = (i: number) => esq + banda * i + banda / 2;

  return (
    <div style={{ position: "relative" }}>
      <svg className="viz" width="100%" viewBox={`0 0 ${L} ${A}`} role="img" aria-label={titulo}>
        {marcas.map((t) => (
          <g key={t}>
            <line x1={esq} x2={L - dir} y1={y(t)} y2={y(t)} stroke={t === 0 ? T.eixo : T.grade} strokeWidth={1} />
            <text x={esq - 6} y={y(t) + 3} fontSize={10} fill={T.fraca} textAnchor="end">
              {formato(t)}
            </text>
          </g>
        ))}
        {pontos.map((p, i) => {
          const v = p.valor;
          const alto = v >= 0 ? y(v) : zero;
          const h = Math.abs(y(v) - zero);
          const rotular = v !== 0 && (i === iMax || i === ultimo);
          return (
            <g
              key={p.rotulo + i}
              className="marca"
              tabIndex={0}
              role="img"
              aria-label={`${p.detalhe ?? p.rotulo}: ${formato(v)}`}
              onPointerEnter={() => setFoco(i)}
              onPointerLeave={() => setFoco(null)}
              onFocus={() => setFoco(i)}
              onBlur={() => setFoco(null)}
              style={{ outline: "none" }}
            >
              {/* alvo de hover maior que a marca: a banda inteira */}
              <rect x={cx(i) - banda / 2} y={topo - 10} width={banda} height={base - topo + 10} fill="transparent" />
              {h > 0 &&
                (v >= 0 ? (
                  <path d={coluna(cx(i) - larg / 2, alto, larg, h)} fill={T.serie} />
                ) : (
                  <rect x={cx(i) - larg / 2} y={zero} width={larg} height={h} fill={T.serie} />
                ))}
              {foco === i && (
                <rect
                  x={cx(i) - larg / 2 - 2}
                  y={Math.min(alto, zero) - 2}
                  width={larg + 4}
                  height={Math.max(h, 1) + 4}
                  fill="none"
                  stroke={T.tinta}
                  strokeWidth={1}
                  rx={3}
                />
              )}
              {rotular && (
                <text x={cx(i)} y={alto - 5} fontSize={11} fill={T.tinta} textAnchor="middle" fontWeight={600}>
                  {formato(v)}
                </text>
              )}
              {(i % cadaN === 0 || i === ultimo) && (
                <text x={cx(i)} y={base + 15} fontSize={10} fill={T.tinta2} textAnchor="middle">
                  {p.rotulo}
                </text>
              )}
            </g>
          );
        })}
      </svg>
      {foco !== null && pontos[foco] && (
        <Dica x={(cx(foco) / L) * 100} y={(Math.min(y(Math.max(0, pontos[foco].valor)), zero) / A) * 100 - 4}>
          <div style={{ fontWeight: 700, color: T.tinta, fontSize: 14 }}>{formato(pontos[foco].valor)}</div>
          <div style={{ color: T.tinta2 }}>{pontos[foco].detalhe ?? pontos[foco].rotulo}</div>
        </Dica>
      )}
    </div>
  );
}

/** Barras horizontais ordenadas (uma serie), valor na ponta. */
export function BarrasOrdenadas({
  itens,
  formato = (v: number) => v.toLocaleString("pt-BR"),
  titulo,
}: {
  itens: Ponto[];
  formato?: (v: number) => string;
  titulo: string;
}) {
  const [foco, setFoco] = useState<number | null>(null);
  const passo = 30;
  const rotuloL = 200;
  const L = 560;
  const espacoValor = 70;
  const max = Math.max(1, ...itens.map((i) => i.valor));
  const largura = (v: number) => (v / max) * (L - rotuloL - espacoValor);
  return (
    <svg
      className="viz"
      width="100%"
      viewBox={`0 0 ${L} ${Math.max(1, itens.length) * passo}`}
      role="img"
      aria-label={titulo}
    >
      {itens.map((item, i) => {
        const w = largura(item.valor);
        const yb = i * passo + 8;
        return (
          <g
            key={item.rotulo}
            className="marca"
            tabIndex={0}
            role="img"
            aria-label={`${item.rotulo}: ${formato(item.valor)}`}
            onPointerEnter={() => setFoco(i)}
            onPointerLeave={() => setFoco(null)}
            onFocus={() => setFoco(i)}
            onBlur={() => setFoco(null)}
            style={{ outline: "none" }}
          >
            <title>{`${item.rotulo}: ${formato(item.valor)}`}</title>
            <rect x={0} y={i * passo} width={L} height={passo} fill="transparent" />
            <text x={0} y={yb + 11} fontSize={12} fill={T.tinta2}>
              {item.rotulo}
            </text>
            {w > 0 && (
              <path
                d={`M${rotuloL},${yb}H${rotuloL + w - 4}Q${rotuloL + w},${yb} ${rotuloL + w},${yb + 4}V${yb + 12}Q${rotuloL + w},${yb + 16} ${rotuloL + w - 4},${yb + 16}H${rotuloL}Z`}
                fill={T.serie}
              />
            )}
            {foco === i && w > 0 && (
              <rect x={rotuloL - 2} y={yb - 2} width={w + 4} height={20} fill="none" stroke={T.tinta} strokeWidth={1} rx={3} />
            )}
            <text x={rotuloL + w + 8} y={yb + 12} fontSize={12} fill={T.tinta} fontWeight={600}>
              {formato(item.valor)}
            </text>
          </g>
        );
      })}
    </svg>
  );
}

/** Alterna entre o grafico e a tabela com os mesmos numeros (o equivalente acessivel). */
export function GraficoOuTabela({
  grafico,
  colunas,
  linhas,
  rotulo,
}: {
  grafico: ReactNode;
  colunas: [string, string];
  linhas: [string, string][];
  rotulo: string;
}) {
  const [tabela, setTabela] = useState(false);
  return (
    <div>
      {tabela ? (
        <Table striped verticalSpacing={4} fz="sm" data-testid={`tabela-${rotulo}`}>
          <Table.Thead>
            <Table.Tr>
              <Table.Th>{colunas[0]}</Table.Th>
              <Table.Th ta="right">{colunas[1]}</Table.Th>
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {linhas.map(([a, b]) => (
              <Table.Tr key={a}>
                <Table.Td>{a}</Table.Td>
                <Table.Td ta="right" style={{ fontVariantNumeric: "tabular-nums" }}>
                  {b}
                </Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      ) : (
        grafico
      )}
      <Group justify="flex-end" mt={4}>
        <Button variant="subtle" color="gray" size="compact-xs" onClick={() => setTabela((t) => !t)}>
          {tabela ? "ver gráfico" : "ver tabela"}
        </Button>
      </Group>
    </div>
  );
}
