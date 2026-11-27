import { MantineProvider } from "@mantine/core";
import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import type { LeituraOut } from "../api/servicos";
import { PainelLeitura } from "./PainelLeitura";
import { PoliticaVigenteContext } from "./politicaVigente";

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
  it("mostra o motivo da entrada mais recente na fila, nao da primeira", () => {
    render(
      <MantineProvider>
        <PainelLeitura
          leitura={leitura([
            entrada("recebida", null),
            entrada("triagem_qualidade", null),
            entrada("fila_humana", { politica: "politica@v0", decisao: "humano" }),
            entrada("triagem_qualidade", { motivo: "recalcular_decisao" }),
            entrada("rejeitada_qualidade", { politica: "politica@v1", decisao: "rejeitar" }),
            entrada("triagem_qualidade", { motivo: "recalcular_decisao" }),
            entrada("fila_humana", { politica: "politica@v2", decisao: "humano" }),
          ])}
        />
      </MantineProvider>,
    );
    expect(screen.getByText(/Na fila por: humano · politica@v2/)).toBeInTheDocument();
    expect(screen.queryByText(/politica@v0/)).not.toBeInTheDocument();
  });

  it("modelo treinado: mostra ilegivel como o score que decide e os defeitos como informativos", () => {
    const saida = { ilegivel: 0.97, fora_de_foco: 0.8, glare: 0.1, cena: { digital: 0.9 } };
    render(
      <MantineProvider>
        <PainelLeitura
          leitura={leitura(
            [],
            [{ modelo: "qualidade@v1", saida, latencia_ms: 5, criado_em: "" }],
          )}
        />
      </MantineProvider>,
    );
    expect(screen.getByText("ilegível (decide)")).toBeInTheDocument();
    expect(screen.getByText("97%")).toBeInTheDocument();
    expect(screen.getByTestId("defeitos-informativos")).toBeInTheDocument();
  });

  it("heuristica: sem barra de ilegivel nem aviso de defeitos informativos", () => {
    render(
      <MantineProvider>
        <PainelLeitura
          leitura={leitura(
            [],
            [{ modelo: "heuristica@v1", saida: { fora_de_foco: 0.9 }, latencia_ms: 3, criado_em: "" }],
          )}
        />
      </MantineProvider>,
    );
    expect(screen.queryByText("ilegível (decide)")).not.toBeInTheDocument();
    expect(screen.queryByTestId("defeitos-informativos")).not.toBeInTheDocument();
    expect(screen.getByText("90%")).toBeInTheDocument();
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
    expect(sugestao).toHaveTextContent("chance de reprovar");
    expect(sugestao).toHaveTextContent("93%");
    expect(sugestao).toHaveTextContent("Cena prevista: eletromecânico");
    expect(sugestao).toHaveTextContent("Obstrução (tampa suja, objeto) 55%");
    expect(sugestao).toHaveTextContent("Distância ou enquadramento 25%");
    expect(screen.queryByText("fora_de_foco")).not.toBeInTheDocument();
    expect(screen.queryByTestId("sinais-legado")).not.toBeInTheDocument();
  });

  it("v2 sem display: sem motivo provavel e cena ausente vira traco", () => {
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
    expect(screen.getByTestId("sugestao-modelo")).toHaveTextContent("Cena prevista: —");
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

  it("legado (sem fila sugerida): mantem as classes do v1 e diz que e legado", () => {
    render(
      <MantineProvider>
        <PainelLeitura
          leitura={leitura(
            [],
            [{ modelo: "heuristica@v1", saida: { glare: 0.4 }, latencia_ms: 3, criado_em: "" }],
          )}
        />
      </MantineProvider>,
    );
    expect(screen.getByTestId("sinais-legado")).toBeInTheDocument();
    expect(screen.getByText("glare")).toBeInTheDocument();
    expect(screen.getByText("40%")).toBeInTheDocument();
    expect(screen.queryByTestId("sugestao-modelo")).not.toBeInTheDocument();
  });

  it("mostra a politica da sugestao discreta e marca como legado a de politica anterior", () => {
    const base = { ...leitura([]), fila_sugerida: "sugere_reprovar" as const, p_reprovar: 0.9 };
    const { unmount } = render(
      <MantineProvider>
        <PoliticaVigenteContext.Provider value="politica@v3">
          <PainelLeitura leitura={{ ...base, politica_sugestao: "politica@v3", rodada_sugestao: "r9", cena_prevista: "sem_display" }} />
        </PoliticaVigenteContext.Provider>
      </MantineProvider>,
    );
    expect(screen.getByTestId("politica-sugestao")).toHaveTextContent("politica@v3 · r9");
    expect(screen.queryByTestId("sugestao-legada")).not.toBeInTheDocument();
    expect(screen.getByTestId("sugestao-modelo")).toHaveTextContent("Cena prevista: sem display");
    unmount();

    const v1 = { ...base, politica_sugestao: "politica@v1", cena_prevista: "nao_medidor" };
    const segundo = render(
      <MantineProvider>
        <PoliticaVigenteContext.Provider value="politica@v3">
          <PainelLeitura leitura={v1} />
        </PoliticaVigenteContext.Provider>
      </MantineProvider>,
    );
    expect(screen.getByTestId("sugestao-legada")).toHaveTextContent("legado");
    expect(screen.getByTestId("politica-sugestao")).toHaveTextContent("política anterior à vigente");
    expect(screen.getByTestId("sugestao-modelo")).toHaveTextContent("Cena prevista: não é medidor");
    segundo.unmount();

    // vigente desconhecida (resumo sem politica_vigente): nada e marcado como legado
    render(
      <MantineProvider>
        <PainelLeitura leitura={v1} />
      </MantineProvider>,
    );
    expect(screen.queryByTestId("sugestao-legada")).not.toBeInTheDocument();
    expect(screen.getByTestId("politica-sugestao")).toHaveTextContent("politica@v1");
  });
});
