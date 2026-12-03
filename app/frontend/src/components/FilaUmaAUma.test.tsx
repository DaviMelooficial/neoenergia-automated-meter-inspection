/**
 * O fluxo uma a uma (aceite do M4, agora dentro de cada fila sugerida): 20 decisoes so
 * pelo teclado, motivo v2.2 obrigatorio na reprovacao, fila vazia e erro ao pular.
 * A API e mockada; o fluxo e real. Dados ficticios.
 */
import { MantineProvider } from "@mantine/core";
import { Notifications, notifications } from "@mantine/notifications";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { AxiosError, type AxiosResponse } from "axios";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { FilaSugerida, LeituraOut } from "../api/servicos";

vi.mock("../api/servicos", async (importar) => {
  const real = await importar<typeof import("../api/servicos")>();
  return {
    ...real,
    fila: { proxima: vi.fn(), decidir: vi.fn(), liberar: vi.fn(), listar: vi.fn() },
    consulta: { ...real.consulta, reabrir: vi.fn() },
    operacao: { ...real.operacao, fotoBlob: vi.fn(async () => "blob:mock") },
  };
});

import { consulta, fila, operacao } from "../api/servicos";
import { FilaUmaAUma, JANELA_DESFAZER_MS, MOTIVO_DESFAZER } from "./FilaUmaAUma";

const filaMock = vi.mocked(fila);

/** Tempo medido (ms) ou nulo (decidido antes da foto chegar): os testes de fluxo nao fixam o relogio. */
const TEMPO = { asymmetricMatch: (v: unknown) => v === null || typeof v === "number" };

function leitura(id: number, extra: Partial<LeituraOut> = {}): LeituraOut {
  return {
    id,
    lote: "PSP_EXTRATLEITIMPL_990526_0001",
    linha_csv: id,
    medidores: [`99${id}`],
    posicao_lida: 1000 + id,
    nota_codigo: null,
    status_atual: "fila_humana",
    foto_principal: {
      id,
      nome_arquivo: `f${id}.jpg`,
      sequencia: 0,
      principal: true,
      largura: 360,
      altura: 480,
      bytes: 1,
      url: `/api/fotos/${id}/arquivo`,
    },
    reservado_por: 1,
    reservado_ate: null,
    criado_em: new Date().toISOString(),
    nota: null,
    fotos: [],
    historico: [],
    inferencias: [],
    quarentena: [],
    revisoes: [],
    fila_sugerida: "atencao",
    p_reprovar: 0.7,
    motivo_sugerido: [
      { motivo: "foco", p: 0.6 },
      { motivo: "reflexo", p: 0.2 },
    ],
    cena_prevista: "digital",
    ...extra,
  };
}

function erro404() {
  return new AxiosError("fila vazia", "404", undefined, null, {
    status: 404,
    data: { detail: "fila vazia" },
  } as AxiosResponse);
}

function arvore(props: { fila?: FilaSugerida | null; destacarLeitura?: boolean }, client: QueryClient) {
  return (
    <MantineProvider>
      <Notifications />
      <QueryClientProvider client={client}>
        <FilaUmaAUma fila={props.fila === undefined ? "atencao" : props.fila} destacarLeitura={props.destacarLeitura} />
      </QueryClientProvider>
    </MantineProvider>
  );
}

function adiada<T>() {
  let resolver!: (v: T) => void;
  const promessa = new Promise<T>((r) => (resolver = r));
  return { promessa, resolver };
}

function renderizar(props: { fila?: FilaSugerida | null; destacarLeitura?: boolean } = {}) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <MantineProvider>
      <Notifications />
      <QueryClientProvider client={client}>
        <FilaUmaAUma fila={props.fila === undefined ? "atencao" : props.fila} destacarLeitura={props.destacarLeitura} />
      </QueryClientProvider>
    </MantineProvider>,
  );
}

const tecla = (key: string) => fireEvent.keyDown(window, { key });

describe("FilaUmaAUma", () => {
  let proximoId: number;

  beforeEach(() => {
    vi.clearAllMocks();
    notifications.clean(); // o store de notificacoes e global: nao herda avisos do teste anterior
    proximoId = 1;
    filaMock.proxima.mockImplementation(async () => leitura(proximoId++));
    filaMock.decidir.mockImplementation(async (id, dados) => ({
      id,
      usuario_id: 1,
      decisao: dados.decisao,
      motivo: dados.motivo ?? null,
      observacao: dados.observacao ?? null,
      criado_em: new Date().toISOString(),
    }));
    filaMock.liberar.mockResolvedValue({} as never);
    filaMock.listar.mockResolvedValue({ itens: [], total: 0, pagina: 1, por_pagina: 4 });
  });

  it("20 decisoes so pelo teclado, alternando aprovar e reprovar com motivo", async () => {
    renderizar();
    await screen.findByText("leitura #1");

    for (let i = 1; i <= 20; i++) {
      if (i % 2 === 1) {
        tecla("a");
      } else {
        tecla("2"); // reflexo
        tecla("r");
      }
      await screen.findByText(`leitura #${i + 1}`);
    }

    expect(filaMock.decidir).toHaveBeenCalledTimes(20);
    const ids = filaMock.decidir.mock.calls.map(([id]) => id);
    expect(new Set(ids).size).toBe(20);
    expect(filaMock.decidir.mock.calls[0][1]).toEqual({
      decisao: "aprovada",
      motivo_analista: null,
      observacao: null,
      tempo_decisao_ms: TEMPO,
    });
    expect(filaMock.decidir.mock.calls[1][1]).toEqual({
      decisao: "reprovada",
      motivo_analista: "reflexo",
      observacao: null,
      tempo_decisao_ms: TEMPO,
    });
    // so a fila da aba: a proxima e sempre pedida com o filtro
    expect(filaMock.proxima.mock.calls.every(([, filtro]) => filtro?.fila === "atencao")).toBe(true);
    expect(screen.getByText("20", { selector: "b" })).toBeInTheDocument();
  });

  it("R sem motivo nao decide e avisa; motivo e limpo apos cada item", async () => {
    renderizar();
    await screen.findByText("leitura #1");
    tecla("r");
    await screen.findByText(/escolha o motivo/i);
    expect(filaMock.decidir).not.toHaveBeenCalled();

    tecla("5");
    tecla("r");
    await screen.findByText("leitura #2");
    expect(filaMock.decidir).toHaveBeenCalledWith(1, {
      decisao: "reprovada",
      motivo_analista: "display_apagado",
      observacao: null,
      tempo_decisao_ms: TEMPO,
    });

    // O motivo nao vaza para o proximo item.
    tecla("r");
    await waitFor(() => expect(screen.getAllByText(/escolha o motivo/i).length).toBeGreaterThan(0));
    expect(filaMock.decidir).toHaveBeenCalledTimes(1);
  });

  it("'outro' exige observacao", async () => {
    renderizar();
    await screen.findByText("leitura #1");
    tecla("6");
    tecla("r");
    await screen.findByText(/descreva o motivo/i);
    expect(filaMock.decidir).not.toHaveBeenCalled();
  });

  it("espaco pula: libera a reserva e exclui o item nas proximas chamadas", async () => {
    renderizar();
    await screen.findByText("leitura #1");
    tecla(" ");
    await screen.findByText("leitura #2");
    expect(filaMock.liberar).toHaveBeenCalledWith(1);
    expect(filaMock.proxima).toHaveBeenLastCalledWith([1], { fila: "atencao" });
    expect(filaMock.decidir).not.toHaveBeenCalled();
  });

  it("falha ao pular mostra erro e nao exclui o item", async () => {
    filaMock.liberar.mockRejectedValueOnce(new Error("rede"));
    renderizar();
    await screen.findByText("leitura #1");
    tecla(" ");
    await screen.findByText(/não foi possível pular/i);
    expect(screen.getByText("leitura #1")).toBeInTheDocument();
    tecla(" ");
    await screen.findByText("leitura #2");
    expect(filaMock.proxima).toHaveBeenLastCalledWith([1], { fila: "atencao" });
  });

  it("404 na proxima mostra fila vazia", async () => {
    filaMock.proxima.mockRejectedValue(erro404());
    renderizar();
    await screen.findByText("Fila vazia");
    expect(screen.queryByTestId("leitura-atual")).not.toBeInTheDocument();
  });

  it("409 ao decidir avisa e carrega o proximo", async () => {
    filaMock.decidir.mockRejectedValueOnce(
      new AxiosError("conflito", "409", undefined, null, { status: 409, data: {} } as AxiosResponse),
    );
    renderizar();
    await screen.findByText("leitura #1");
    tecla("a");
    await screen.findByText("leitura #2");
    await screen.findByText(/já foi decidido/i);
    expect(screen.getByText("0", { selector: "b" })).toBeInTheDocument(); // nao contou
  });

  it("mostra a sugestao v2 no painel e marca o motivo sugerido sem pre-selecionar", async () => {
    renderizar();
    await screen.findByText("leitura #1");
    expect(screen.getByTestId("fila-sugerida")).toHaveTextContent("Atenção");
    expect(screen.getByTestId("sugerido-foco")).toHaveTextContent("sugerido 60%");
    expect(screen.getByTestId("sugerido-reflexo")).toHaveTextContent("sugerido 20%");
    expect(document.querySelector('input[value="foco"]')).not.toBeChecked();
    // sem motivo escolhido, R nao decide: a sugestao nunca vira decisao sozinha
    tecla("r");
    await screen.findByText(/escolha o motivo/i);
    expect(filaMock.decidir).not.toHaveBeenCalled();
  });

  it("prevista sem display: nenhum motivo marcado como sugerido, nada pre-selecionado", async () => {
    filaMock.proxima.mockImplementation(async () =>
      leitura(proximoId++, {
        fila_sugerida: "sugere_reprovar",
        politica_sugestao: "politica@v3",
        cena_prevista: "sem_display",
        motivo_com_significado: false,
      }),
    );
    renderizar({ fila: "sugere_reprovar" });
    await screen.findByText("leitura #1");
    expect(screen.getByTestId("motivo-sem-display")).toHaveTextContent("Sem display");
    expect(screen.queryByTestId(/^sugerido-/)).not.toBeInTheDocument();
    expect(document.querySelectorAll('input[type="radio"]:checked')).toHaveLength(0);
  });

  it("confirmar leitura na v3: motivo sem significado, nenhum sugerido e bloco omitido", async () => {
    filaMock.proxima.mockImplementation(async () =>
      leitura(proximoId++, {
        fila_sugerida: "confirmar_leitura",
        politica_sugestao: "politica@v3",
        motivo_com_significado: false,
      }),
    );
    renderizar({ fila: "confirmar_leitura" });
    await screen.findByText("leitura #1");
    expect(screen.queryByTestId(/^sugerido-/)).not.toBeInTheDocument();
    expect(screen.queryByText("Motivo provável")).not.toBeInTheDocument();
  });

  it("confirmar leitura: leitura declarada em destaque e A aprova", async () => {
    filaMock.proxima.mockImplementation(async () =>
      leitura(proximoId++, { fila_sugerida: "confirmar_leitura", p_reprovar: 0.05, motivo_sugerido: null }),
    );
    renderizar({ fila: "confirmar_leitura", destacarLeitura: true });
    await screen.findByText("leitura #1");
    expect(screen.getByTestId("leitura-destaque")).toHaveTextContent("1001");
    tecla("a");
    await screen.findByText("leitura #2");
    expect(filaMock.decidir).toHaveBeenCalledWith(1, {
      decisao: "aprovada",
      motivo_analista: null,
      observacao: null,
      tempo_decisao_ms: TEMPO,
    });
    expect(filaMock.proxima).toHaveBeenCalledWith([], { fila: "confirmar_leitura" });
  });

  it("mede o tempo de decisao da foto carregada ate o clique, por item", async () => {
    let agora = 1_000_000;
    const relogio = vi.spyOn(Date, "now").mockImplementation(() => agora);
    try {
      renderizar();
      await screen.findByText("leitura #1");
      await waitFor(() => expect(screen.getByTestId("visualizador").querySelector("img")).not.toBeNull());
      agora += 4_200;
      tecla("a");
      await screen.findByText("leitura #2");
      await waitFor(() => expect(screen.getByTestId("visualizador").querySelector("img")).not.toBeNull());
      agora += 1_500; // o segundo item conta do zero, nao do primeiro
      tecla("a");
      await screen.findByText("leitura #3");
      expect(filaMock.decidir.mock.calls[0][1].tempo_decisao_ms).toBe(4_200);
      expect(filaMock.decidir.mock.calls[1][1].tempo_decisao_ms).toBe(1_500);
    } finally {
      relogio.mockRestore();
    }
  });

  it("foto carregando nao conta; aba oculta e ociosidade tambem nao", async () => {
    let agora = 2_000_000;
    const relogio = vi.spyOn(Date, "now").mockImplementation(() => agora);
    const visibilidade = vi.spyOn(document, "visibilityState", "get");
    let entregar!: (src: string) => void;
    vi.mocked(operacao.fotoBlob).mockImplementationOnce(() => new Promise((r) => (entregar = r)));
    try {
      renderizar();
      await screen.findByText("leitura #1");
      await waitFor(() => expect(typeof entregar).toBe("function")); // a foto foi pedida
      agora += 8_000; // foto ainda chegando
      entregar("blob:lenta");
      await waitFor(() => expect(screen.getByTestId("visualizador").querySelector("img")).not.toBeNull());
      agora += 1_000;
      visibilidade.mockReturnValue("hidden");
      document.dispatchEvent(new Event("visibilitychange"));
      agora += 120_000;
      visibilidade.mockReturnValue("visible");
      document.dispatchEvent(new Event("visibilitychange"));
      agora += 500;
      fireEvent.pointerMove(window);
      agora += 90_000; // parado: so 60 s contam
      tecla("a");
      await screen.findByText("leitura #2");
      expect(filaMock.decidir.mock.calls[0][1].tempo_decisao_ms).toBe(1_000 + 500 + 60_000);
    } finally {
      visibilidade.mockRestore();
      relogio.mockRestore();
    }
  });

  it("sem fila (aba Outras) pede so leituras sem sugestao, sem mandar fila junto", async () => {
    renderizar({ fila: null });
    await screen.findByText("leitura #1");
    expect(filaMock.proxima).toHaveBeenCalledWith([], { sem_sugestao: true });
    // a lista ao lado vem por outra consulta: sob carga chega depois da leitura
    await waitFor(() =>
      expect(filaMock.listar).toHaveBeenCalledWith({ sem_sugestao: true, por_pagina: 4 }),
    );
  });

  it("proxima em voo no unmount: a resposta que chega depois devolve a reserva", async () => {
    const pendente = adiada<LeituraOut>();
    filaMock.proxima.mockReturnValueOnce(pendente.promessa);
    const { unmount } = renderizar();
    await waitFor(() => expect(filaMock.proxima).toHaveBeenCalledTimes(1));
    unmount();
    pendente.resolver(leitura(42));
    await waitFor(() => expect(filaMock.liberar).toHaveBeenCalledWith(42));
  });

  it("voltar rapido para a fila espera o liberar anterior antes de pedir a proxima", async () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const primeira = render(arvore({}, client));
    await screen.findByText("leitura #1");
    const liberacao = adiada<never>();
    filaMock.liberar.mockReturnValueOnce(liberacao.promessa);
    primeira.unmount(); // libera a leitura 1, ainda em voo
    expect(filaMock.liberar).toHaveBeenCalledWith(1);

    render(arvore({}, client));
    await new Promise((r) => setTimeout(r, 50));
    expect(filaMock.proxima).toHaveBeenCalledTimes(1); // segura ate o liberar voltar
    liberacao.resolver(undefined as never);
    await screen.findByText("leitura #2");
    expect(filaMock.proxima).toHaveBeenCalledTimes(2);
  });

  it("Desfazer chama o reabrir da propria decisao e devolve a foto para a fila", async () => {
    vi.mocked(consulta.reabrir).mockResolvedValue({
      leitura_id: 1,
      status_atual: "fila_humana",
      fila_sugerida: "atencao",
      reaberta_em: new Date().toISOString(),
    });
    renderizar();
    await screen.findByText("leitura #1");
    tecla("a");
    await screen.findByText("leitura #2");
    expect(screen.getByTestId("aviso-desfazer")).toHaveTextContent("Foto aprovada");
    fireEvent.click(screen.getByRole("button", { name: "Desfazer" }));
    await waitFor(() => expect(consulta.reabrir).toHaveBeenCalledWith(1, MOTIVO_DESFAZER));
    await waitFor(() => expect(filaMock.liberar).toHaveBeenCalledWith(2));
    await waitFor(() => expect(screen.queryByTestId("aviso-desfazer")).not.toBeInTheDocument());
    expect(screen.getByText(/decididas nesta sessão/)).toHaveTextContent("0");
  });

  it("o Desfazer some depois da janela", async () => {
    renderizar();
    await screen.findByText("leitura #1");
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      tecla("a");
      await screen.findByText("leitura #2");
      expect(screen.getByTestId("aviso-desfazer")).toBeInTheDocument();
      await vi.advanceTimersByTimeAsync(JANELA_DESFAZER_MS + 50);
      await waitFor(() => expect(screen.queryByTestId("aviso-desfazer")).not.toBeInTheDocument());
      expect(consulta.reabrir).not.toHaveBeenCalled();
    } finally {
      vi.useRealTimers();
    }
  });
});
