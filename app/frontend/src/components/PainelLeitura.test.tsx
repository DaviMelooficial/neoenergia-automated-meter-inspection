import { MantineProvider } from "@mantine/core";
import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import type { LeituraOut } from "../api/servicos";
import { PainelLeitura } from "./PainelLeitura";

type Historico = LeituraOut["historico"][number];

function entrada(status: string, detalhe: Record<string, unknown> | null): Historico {
  return { status, ator: "modelo:heuristica@v1", confianca: null, detalhe, criado_em: "" };
}

type Inferencia = LeituraOut["inferencias"][number];

function leitura(historico: Historico[], inferencias: Inferencia[] = []): LeituraOut {
  return {
    id: 1,
    lote: "PSP_EXTRATLEITIMPL_990526_0001",
    linha_csv: 2,
    medidores: ["3101"],
    posicao_lida: 1001,
    nota_codigo: null,
    status_atual: "fila_humana",
    foto_principal: null,
    reservado_por: null,
    reservado_ate: null,
    criado_em: new Date().toISOString(),
    nota: null,
    fotos: [],
    historico,
    inferencias,
    quarentena: [],
    revisoes: [],
  };
}

describe("PainelLeitura", () => {
  it("sem fila sugerida: so os dados declarados, sem bloco de sugestao nem texto tecnico", () => {
    render(
      <MantineProvider>
        <PainelLeitura
          leitura={leitura(
            [entrada("fila_humana", { politica: "politica@v2", decisao: "humano" })],
            [{ modelo: "qualidade@v1", saida: { ilegivel: 0.97, glare: 0.4 }, latencia_ms: 5, criado_em: "" }],
          )}
        />
      </MantineProvider>,
    );
    expect(screen.getByTestId("posicao-lida")).toHaveTextContent("1001");
    expect(screen.queryByTestId("sugestao-modelo")).not.toBeInTheDocument();
    expect(screen.queryByText(/politica@/)).not.toBeInTheDocument();
    expect(screen.queryByText(/legado/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/Na fila por/)).not.toBeInTheDocument();
    expect(screen.queryByText("glare")).not.toBeInTheDocument();
  });

  it("inconsistencias em texto claro, nao o codigo interno", () => {
    const l: LeituraOut = {
      ...leitura([]),
      quarentena: [
        {
          id: 1,
          lote_id: 1,
          leitura_id: 1,
          foto_id: null,
          tipo: "medidor_multiplo",
          severidade: "informativo",
          detalhe: null,
          resolvido: false,
          resolvido_por: null,
          resolvido_em: null,
          criado_em: "",
        },
      ],
    };
    render(
      <MantineProvider>
        <PainelLeitura leitura={l} />
      </MantineProvider>,
    );
    expect(screen.getByText("mais de um medidor")).toBeInTheDocument();
    expect(screen.queryByText("medidor_multiplo")).not.toBeInTheDocument();
  });

  it("v2: fila sugerida, chance de reprovar, cena e motivo top-2, sem as classes do v1", () => {
    const l: LeituraOut = {
      ...leitura([], [{ modelo: "qualidade@v2", saida: { fora_de_foco: 0.8 }, latencia_ms: 5, criado_em: "" }]),
      fila_sugerida: "sugere_reprovar",
      p_reprovar: 0.93,
      cena_prevista: "eletromecanico",
      motivo_sugerido: [
        { motivo: "obstrucao", p: 0.55 },
        { motivo: "distancia", p: 0.25 },
      ],
    };
    render(
      <MantineProvider>
        <PainelLeitura leitura={l} />
      </MantineProvider>,
    );
    const sugestao = screen.getByTestId("sugestao-modelo");
    expect(screen.getByTestId("fila-sugerida")).toHaveTextContent("Sugere reprovar");
    expect(sugestao).toHaveTextContent("Chance de reprovar");
    expect(sugestao).toHaveTextContent("93%");
    expect(screen.getByTestId("cena-prevista")).toHaveTextContent("eletromecânico");
    expect(sugestao).toHaveTextContent("Obstrução (tampa suja, objeto) 55%");
    expect(sugestao).toHaveTextContent("Distância ou enquadramento 25%");
    expect(screen.queryByText("fora_de_foco")).not.toBeInTheDocument();
  });

  it("v2 sem cena nem motivo: sem selo de cena e sem motivo provavel", () => {
    const l: LeituraOut = {
      ...leitura([]),
      fila_sugerida: "confirmar_leitura",
      p_reprovar: 0.04,
      cena_prevista: null,
      motivo_sugerido: null,
    };
    render(
      <MantineProvider>
        <PainelLeitura leitura={l} />
      </MantineProvider>,
    );
    expect(screen.queryByTestId("cena-prevista")).not.toBeInTheDocument();
    expect(screen.queryByText("Motivo provável")).not.toBeInTheDocument();
  });

  it("v3 prevista sem display: 'Sem display' no lugar do motivo provavel", () => {
    const l: LeituraOut = {
      ...leitura([]),
      fila_sugerida: "sugere_reprovar",
      p_reprovar: 0.99,
      politica_sugestao: "politica@v3",
      cena_prevista: "sem_display",
      motivo_com_significado: false,
      motivo_sugerido: [
        { motivo: "reflexo", p: 0.6 },
        { motivo: "foco", p: 0.3 },
      ],
    };
    render(
      <MantineProvider>
        <PainelLeitura leitura={l} />
      </MantineProvider>,
    );
    const sugestao = screen.getByTestId("sugestao-modelo");
    expect(sugestao).toHaveTextContent("Motivo provável");
    expect(screen.getByTestId("motivo-sem-display")).toHaveTextContent("Sem display");
    expect(sugestao).not.toHaveTextContent("Reflexo");
    expect(sugestao).not.toHaveTextContent("Foco");
  });

  it("motivo sem significado fora de sem display (v3, confirmar leitura): bloco omitido", () => {
    const l: LeituraOut = {
      ...leitura([]),
      fila_sugerida: "confirmar_leitura",
      p_reprovar: 0.02,
      politica_sugestao: "politica@v3",
      cena_prevista: "digital",
      motivo_com_significado: false,
      motivo_sugerido: [{ motivo: "reflexo", p: 0.6 }],
    };
    render(
      <MantineProvider>
        <PainelLeitura leitura={l} />
      </MantineProvider>,
    );
    expect(screen.queryByText("Motivo provável")).not.toBeInTheDocument();
    expect(screen.queryByTestId("motivo-sem-display")).not.toBeInTheDocument();
  });

  it("cena sem_display com motivo valido pela regra (politica sem cena): mostra o motivo", () => {
    const l: LeituraOut = {
      ...leitura([]),
      fila_sugerida: "sugere_reprovar",
      p_reprovar: 0.9,
      politica_sugestao: null,
      cena_prevista: "sem_display",
      motivo_com_significado: true,
      motivo_sugerido: [{ motivo: "reflexo", p: 0.6 }],
    };
    render(
      <MantineProvider>
        <PainelLeitura leitura={l} />
      </MantineProvider>,
    );
    expect(screen.queryByTestId("motivo-sem-display")).not.toBeInTheDocument();
    expect(screen.getByTestId("sugestao-modelo")).toHaveTextContent("Reflexo 60%");
  });

  it("sugestao sem politica nem rodada na tela, so a cena em texto", () => {
    const l: LeituraOut = {
      ...leitura([]),
      fila_sugerida: "sugere_reprovar",
      p_reprovar: 0.9,
      politica_sugestao: "politica@v1",
      rodada_sugestao: "r9",
      cena_prevista: "nao_medidor",
    };
    render(
      <MantineProvider>
        <PainelLeitura leitura={l} />
      </MantineProvider>,
    );
    const sugestao = screen.getByTestId("sugestao-modelo");
    expect(screen.getByTestId("cena-prevista")).toHaveTextContent("não é medidor");
    expect(sugestao).not.toHaveTextContent("politica@v1");
    expect(sugestao).not.toHaveTextContent(/\br9\b/);
    expect(sugestao).not.toHaveTextContent(/legado|quem decide/i);
  });
});
