/**
 * Decisao em lote: selecao (checkbox, todas da pagina, Shift+clique), filtro pelo motivo
 * sugerido, dialogo de confirmacao com a contagem e o motivo, e resultado parcial com
 * recusas que continuam visiveis. API mockada, dados ficticios.
 */
import { MantineProvider } from "@mantine/core";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { AxiosError, type AxiosResponse } from "axios";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { LeituraResumoOut, MotivoAnalista } from "../api/servicos";

vi.mock("../api/servicos", async (importar) => {
  const real = await importar<typeof import("../api/servicos")>();
  return {
    ...real,
    fila: { listar: vi.fn(), decidirLote: vi.fn() },
    operacao: { ...real.operacao, fotoBlob: vi.fn(async () => "blob:mock") },
  };
});

import { fila, operacao } from "../api/servicos";
import { GradeLote } from "./GradeLote";

const f = vi.mocked(fila);

function item(id: number, motivo: MotivoAnalista | null, p = 0.95): LeituraResumoOut {
  return {
    id,
    lote: "PSP_EXTRATLEITIMPL_990526_0001",
    linha_csv: id,
    medidores: [`99${id}`],
    posicao_lida: 3000 + id,
    nota_codigo: null,
    status_atual: "fila_humana",
    foto_principal: {
      id,
      nome_arquivo: `ficticia_${id}.jpg`,
      sequencia: 0,
      principal: true,
      largura: 360,
      altura: 480,
      bytes: 1,
      url: `/api/fotos/${id}/arquivo`,
    },
    reservado_por: null,
    reservado_ate: null,
    criado_em: new Date().toISOString(),
    fila_sugerida: "sugere_reprovar",
    p_reprovar: p,
    motivo_sugerido: motivo
      ? [
          { motivo, p: 0.7 },
          { motivo: motivo === "foco" ? "reflexo" : "foco", p: 0.2 },
        ]
      : null,
    cena_prevista: "digital",
  };
}

// 3 foco, 2 reflexo, 1 sem motivo sugerido
const ITENS = [
  item(1, "foco", 0.99),
  item(2, "reflexo", 0.98),
  item(3, "foco", 0.97),
  item(4, "foco", 0.96),
  item(5, "reflexo", 0.95),
  item(6, null, 0.94),
];

// Fotos previstas sem display: o motivo sugerido delas nao tem significado.
const semDisplay = (id: number) => ({
  ...item(id, "reflexo", 0.999),
  cena_prevista: "sem_display",
  politica_sugestao: "politica@v3",
  motivo_com_significado: false,
});

// "Servidor" da listagem: filtra como a API (`motivo=` so com display na v3; `cena=`).
let servidor: LeituraResumoOut[] = ITENS;
function listarComoApi(
  params: { motivo?: string; cena?: string; pagina?: number; por_pagina?: number } = {},
) {
  let itens = servidor;
  if (params.motivo) {
    itens = itens.filter(
      (l) => l.motivo_sugerido?.[0]?.motivo === params.motivo && l.cena_prevista !== "sem_display",
    );
  }
  if (params.cena) itens = itens.filter((l) => l.cena_prevista === params.cena);
  return Promise.resolve({ itens, total: itens.length, pagina: params.pagina ?? 1, por_pagina: params.por_pagina ?? 48 });
}

function renderizar(props: Partial<Parameters<typeof GradeLote>[0]> = {}) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const onDecidiu = vi.fn();
  render(
    <MantineProvider>
      <QueryClientProvider client={client}>
        <GradeLote
          fila="sugere_reprovar"
          modo="miniaturas"
          acoes={{ reprovar: true, aprovar: true }}
          onDecidiu={onDecidiu}
          {...props}
        />
      </QueryClientProvider>
    </MantineProvider>,
  );
  return { onDecidiu };
}

const sel = (id: number) => screen.getByTestId(`sel-${id}`);
const contagem = () => screen.getByTestId("contagem-selecao");

describe("GradeLote", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    servidor = ITENS;
    f.listar.mockImplementation(listarComoApi);
    vi.mocked(operacao.fotoBlob).mockImplementation(async () => "blob:mock");
  });

  it("checkbox, todas da pagina e Shift+clique para faixa", async () => {
    renderizar();
    await screen.findByTestId("grade-lote");
    expect(f.listar).toHaveBeenCalledWith({
      fila: "sugere_reprovar",
      motivo: undefined,
      pagina: 1,
      por_pagina: 48,
    });
    expect(screen.getByTestId("btn-reprovar-lote")).toBeDisabled();

    fireEvent.click(sel(2));
    fireEvent.click(sel(5), { shiftKey: true }); // faixa 2..5
    expect(contagem()).toHaveTextContent("4 selecionadas");
    expect(sel(1)).not.toBeChecked();
    expect(sel(4)).toBeChecked();
    expect(sel(6)).not.toBeChecked();
    expect(screen.getByTestId("sel-todas")).toHaveAttribute("data-indeterminate", "true");

    fireEvent.click(screen.getByTestId("sel-todas"));
    expect(contagem()).toHaveTextContent("6 selecionadas");
    fireEvent.click(screen.getByTestId("sel-todas"));
    expect(contagem()).toHaveTextContent("0 selecionadas");
  });

  it("checkboxes acessiveis e foto grande ao clicar na miniatura", async () => {
    renderizar();
    await screen.findByTestId("grade-lote");
    expect(screen.getByLabelText("selecionar leitura 3")).toBe(sel(3));
    fireEvent.click(screen.getByLabelText("abrir foto da leitura 3 em tamanho grande"));
    const modal = await screen.findByRole("dialog");
    expect(within(modal).getByText("Leitura #3")).toBeInTheDocument();
    expect(within(modal).getByTestId("sugestao-modelo")).toHaveTextContent("Foco 70%");
    expect(sel(3)).not.toBeChecked(); // abrir nao seleciona
  });

  it("filtro por motivo vai para a API: total do motivo, lote homogeneo e pergunta com contagem", async () => {
    renderizar();
    await screen.findByTestId("grade-lote");
    const filtro = screen.getByTestId("filtro-motivo");
    // sem resumo: todos os motivos do vocabulario, sem contagem
    expect(within(filtro).getByText("Todos")).toBeInTheDocument();
    expect(within(filtro).getByText("Reflexo")).toBeInTheDocument();
    expect(within(filtro).getByText("Display apagado")).toBeInTheDocument();
    expect(screen.getByTestId("total-filtro")).toHaveTextContent("6 na fila");

    fireEvent.click(within(filtro).getByText("Foco"));
    await waitFor(() =>
      expect(screen.getByTestId("total-filtro")).toHaveTextContent("3 na fila com 1º motivo Foco"),
    );
    expect(f.listar).toHaveBeenLastCalledWith(expect.objectContaining({ motivo: "foco", pagina: 1 }));
    expect(screen.queryByTestId("item-2")).not.toBeInTheDocument();
    expect(screen.getByTestId("item-4")).toBeInTheDocument();
    fireEvent.click(screen.getByTestId("sel-todas"));
    expect(contagem()).toHaveTextContent("3 selecionadas");

    fireEvent.click(screen.getByTestId("btn-reprovar-lote"));
    expect(await screen.findByTestId("pergunta-lote")).toHaveTextContent(
      "Reprovar 3 fotos com motivo Foco?",
    );
    expect(screen.queryByTestId("aviso-divergentes")).not.toBeInTheDocument();
    expect(f.decidirLote).not.toHaveBeenCalled(); // abrir o dialogo nao decide nada
  });

  it("chips com a contagem da fila inteira (resumo), so dos motivos presentes", async () => {
    renderizar({
      motivos: [
        { motivo: "foco", total: 130, livres: 120 },
        { motivo: "display_apagado", total: 9, livres: 7 },
      ],
    });
    await screen.findByTestId("grade-lote");
    const filtro = screen.getByTestId("filtro-motivo");
    expect(within(filtro).getByText("Foco (120)")).toBeInTheDocument();
    expect(within(filtro).getByText("Display apagado (7)")).toBeInTheDocument();
    expect(within(filtro).queryByText(/Reflexo/)).not.toBeInTheDocument();
    expect(screen.getByTestId("total-filtro")).not.toHaveTextContent(/contagens|resumo/);
    fireEvent.click(within(filtro).getByText("Display apagado (7)"));
    await waitFor(() =>
      expect(f.listar).toHaveBeenLastCalledWith(expect.objectContaining({ motivo: "display_apagado" })),
    );
  });

  describe("fotos previstas sem display", () => {
    const CENAS = [
      { cena: "digital" as const, total: 6, livres: 6 },
      { cena: "sem_display" as const, total: 2, livres: 2 },
    ];
    beforeEach(() => {
      servidor = [semDisplay(51), semDisplay(52), ...ITENS];
    });

    it("chip 'Sem display' primeiro, filtra por cena; a grade mostra 'Sem display' no lugar do motivo", async () => {
      renderizar({ motivos: [{ motivo: "reflexo", total: 2, livres: 2 }], cenas: CENAS });
      await screen.findByTestId("grade-lote");
      const filtro = screen.getByTestId("filtro-motivo");
      const chips = [...filtro.querySelectorAll("input")].map((c) => c.getAttribute("value"));
      expect(chips.slice(0, 3)).toEqual(["todos", "sem_display", "reflexo"]);
      expect(within(filtro).getByText("Sem display (2)")).toBeInTheDocument();
      expect(within(filtro).getByText("Reflexo (2)")).toBeInTheDocument(); // so com display
      const card = screen.getByTestId("item-51");
      expect(within(card).getByTestId("sem-display-51")).toHaveTextContent("Sem display");
      expect(within(card).queryByText(/Reflexo/)).not.toBeInTheDocument();
      expect(within(screen.getByTestId("item-2")).getByText(/Reflexo/)).toBeInTheDocument();

      fireEvent.click(within(filtro).getByText("Sem display (2)"));
      await waitFor(() =>
        expect(screen.getByTestId("total-filtro")).toHaveTextContent("2 na fila prevista sem display"),
      );
      const chamada = f.listar.mock.calls.at(-1)![0]!;
      expect(chamada).toMatchObject({ cena: "sem_display", pagina: 1 });
      expect(chamada.motivo).toBeUndefined();
      expect(screen.queryByTestId("item-1")).not.toBeInTheDocument();
    });

    it("lote so de fotos sem display: 'outro' e 'sem display' pre-preenchidos, editaveis", async () => {
      f.decidirLote.mockResolvedValue({
        decisao: "reprovada",
        aceitas: 2,
        recusadas: 0,
        itens: [
          { id: 51, ok: true, revisao_id: 1, erro: null },
          { id: 52, ok: true, revisao_id: 2, erro: null },
        ],
      });
      renderizar({ cenas: CENAS });
      await screen.findByTestId("grade-lote");
      // sem filtro: a selecao so de sem display ja traz o padrao
      fireEvent.click(sel(51));
      fireEvent.click(sel(52));
      fireEvent.click(screen.getByTestId("btn-reprovar-lote"));
      expect(await screen.findByTestId("pergunta-lote")).toHaveTextContent(
        "Reprovar 2 fotos com motivo Outro (descrever)?",
      );
      const modal = document.querySelector(".mantine-Modal-content") as HTMLElement;
      const obs = within(modal).getByRole("textbox") as HTMLTextAreaElement;
      expect(obs.value).toBe("sem display");
      expect(screen.queryByTestId("aviso-divergentes")).not.toBeInTheDocument();
      fireEvent.change(obs, { target: { value: "sem display, caixa fechada" } });
      fireEvent.click(modal.querySelector('input[value="obstrucao"]')!);
      // trocar para um motivo de display avisa: o modelo previu sem display
      expect(await screen.findByTestId("aviso-divergentes")).toHaveTextContent("2 fotos");
      fireEvent.click(modal.querySelector('input[value="outro"]')!);
      expect(f.decidirLote).not.toHaveBeenCalled(); // so o clique final decide
      fireEvent.click(screen.getByTestId("confirmar-lote"));
      await waitFor(() =>
        expect(f.decidirLote).toHaveBeenCalledWith({
          ids: [51, 52],
          decisao: "reprovada",
          motivo_analista: "outro",
          observacao: "sem display, caixa fechada",
          fila: "sugere_reprovar",
          chave_idempotencia: expect.any(String),
          tempo_lote_ms: expect.any(Number),
        }),
      );
    });

    it("selecao mista (com e sem display) abre sem motivo e sem observacao", async () => {
      renderizar({ cenas: CENAS });
      await screen.findByTestId("grade-lote");
      fireEvent.click(sel(51));
      fireEvent.click(sel(1));
      fireEvent.click(screen.getByTestId("btn-reprovar-lote"));
      expect(await screen.findByTestId("pergunta-lote")).toHaveTextContent("Reprovar 2 fotos?");
      expect(screen.getByTestId("confirmar-lote")).toBeDisabled();
      const modal = document.querySelector(".mantine-Modal-content") as HTMLElement;
      expect((within(modal).getByRole("textbox") as HTMLTextAreaElement).value).toBe("");
    });
  });

  it("confirmar leitura em lote: motivo sem significado (v3) nao aparece; legado aparece", async () => {
    servidor = [
      { ...item(61, "reflexo", 0.02), fila_sugerida: "confirmar_leitura", motivo_com_significado: false },
      { ...item(62, "foco", 0.03), fila_sugerida: "confirmar_leitura" }, // sem o campo: legado
    ];
    renderizar({ fila: "confirmar_leitura", acoes: { reprovar: false, aprovar: true } });
    await screen.findByTestId("grade-lote");
    expect(within(screen.getByTestId("item-61")).queryByText(/Reflexo|Foco/)).not.toBeInTheDocument();
    expect(within(screen.getByTestId("item-61")).queryByText("sem motivo sugerido")).not.toBeInTheDocument();
    expect(within(screen.getByTestId("item-62")).getByText(/Foco/)).toBeInTheDocument();
  });

  it("recusa chave_com_outra_decisao tem mensagem propria", async () => {
    f.decidirLote.mockResolvedValue({
      decisao: "aprovada",
      aceitas: 0,
      recusadas: 1,
      itens: [{ id: 2, ok: false, revisao_id: null, erro: "x", recusa: "chave_com_outra_decisao" }],
    });
    renderizar();
    await screen.findByTestId("grade-lote");
    fireEvent.click(sel(2));
    fireEvent.click(screen.getByTestId("btn-aprovar-lote"));
    fireEvent.click(await screen.findByTestId("confirmar-lote"));
    expect(await screen.findByTestId("resultado-lote")).toHaveTextContent(
      "leitura #2: já decidida por você com outra decisão; nada mudou neste item",
    );
  });

  it("cancelar o dialogo nao chama a API", async () => {
    renderizar();
    await screen.findByTestId("grade-lote");
    fireEvent.click(sel(1));
    fireEvent.click(screen.getByTestId("btn-aprovar-lote"));
    expect(await screen.findByTestId("pergunta-lote")).toHaveTextContent("Aprovar 1 foto?");
    fireEvent.click(screen.getByRole("button", { name: "Cancelar" }));
    await waitFor(() => expect(screen.queryByTestId("pergunta-lote")).not.toBeInTheDocument());
    expect(f.decidirLote).not.toHaveBeenCalled();
    expect(contagem()).toHaveTextContent("1 selecionada");
  });

  it("selecao mista abre sem motivo, exige escolha e avisa as divergentes", async () => {
    renderizar();
    await screen.findByTestId("grade-lote");
    fireEvent.click(sel(1)); // foco
    fireEvent.click(sel(2)); // reflexo
    fireEvent.click(screen.getByTestId("btn-reprovar-lote"));
    expect(await screen.findByTestId("pergunta-lote")).toHaveTextContent("Reprovar 2 fotos?");
    expect(screen.getByTestId("confirmar-lote")).toBeDisabled();
    fireEvent.click(document.querySelector('.mantine-Modal-content input[value="reflexo"]')!);
    expect(screen.getByTestId("pergunta-lote")).toHaveTextContent("Reprovar 2 fotos com motivo Reflexo?");
    expect(screen.getByTestId("aviso-divergentes")).toHaveTextContent("1 foto da seleção");
    expect(screen.getByTestId("confirmar-lote")).toBeEnabled();
  });

  it("sucesso parcial: aceitas saem, recusadas ficam visiveis com o motivo da recusa", async () => {
    f.decidirLote.mockResolvedValue({
      decisao: "aprovada",
      aceitas: 2,
      recusadas: 3,
      itens: [
        { id: 1, ok: true, revisao_id: 101, erro: null },
        { id: 2, ok: false, revisao_id: null, erro: "x", recusa: "ja_decidida_por_voce" },
        { id: 3, ok: false, revisao_id: null, erro: "item indisponivel para decisao", recusa: "indisponivel" },
        { id: 4, ok: true, revisao_id: 102, erro: null },
        { id: 5, ok: false, revisao_id: null, erro: "fila mudou", recusa: "fila_mudou" },
      ],
    });
    const { onDecidiu } = renderizar();
    await screen.findByTestId("grade-lote");
    fireEvent.click(sel(1));
    fireEvent.click(sel(5), { shiftKey: true });
    // a nova consulta ja nao traz as decididas nem a recusada 3 (reservada por outro)
    servidor = ITENS.filter((l) => ![1, 2, 3, 4].includes(l.id));
    fireEvent.click(screen.getByTestId("btn-aprovar-lote"));
    fireEvent.click(await screen.findByTestId("confirmar-lote"));

    const resultado = await screen.findByTestId("resultado-lote");
    expect(f.decidirLote).toHaveBeenCalledWith({
      ids: [1, 2, 3, 4, 5],
      decisao: "aprovada",
      motivo_analista: null,
      observacao: null,
      fila: "sugere_reprovar",
      chave_idempotencia: expect.any(String),
      tempo_lote_ms: expect.any(Number),
    });
    // ja decidida por voce conta como sucesso, nao como recusa
    expect(resultado).toHaveTextContent("Lote registrado: 2 aceitas, 1 já decidida por você, 2 recusadas");
    expect(resultado).toHaveTextContent(
      "leitura #3: decidida ou reservada por outro analista, ou já fora da fila",
    );
    expect(resultado).toHaveTextContent("leitura #5: mudou de fila depois da listagem");
    expect(resultado).not.toHaveTextContent("leitura #2:");
    expect(screen.queryByTestId("item-1")).not.toBeInTheDocument();
    expect(screen.queryByTestId("item-2")).not.toBeInTheDocument();
    expect(screen.queryByTestId("item-4")).not.toBeInTheDocument();
    await waitFor(() => expect(f.listar).toHaveBeenCalledTimes(2)); // pagina consultada de novo
    expect(screen.getByTestId("item-3")).toBeInTheDocument();
    expect(screen.getByTestId("recusada-3")).toHaveTextContent("recusada: decidida ou reservada por outro");
    expect(sel(5)).toBeEnabled(); // ainda na consulta: pode ir para outro lote
    expect(sel(3)).toBeDisabled(); // fora da consulta nova: so informativa
    expect(contagem()).toHaveTextContent("0 selecionadas");
    expect(onDecidiu).toHaveBeenCalledTimes(1);
    // a recusa fica ate o analista atualizar a lista
    fireEvent.click(screen.getAllByRole("button", { name: "Atualizar lista" })[0]);
    await waitFor(() => expect(screen.queryByTestId("recusada-3")).not.toBeInTheDocument());
  });

  it("ja decidida por voce com outra decisao: mostra a decisao gravada", async () => {
    f.decidirLote.mockResolvedValue({
      decisao: "aprovada",
      aceitas: 0,
      recusadas: 2,
      itens: [
        {
          id: 1,
          ok: false,
          revisao_id: null,
          erro: "x",
          recusa: "ja_decidida_por_voce",
          decisao_gravada: "reprovada",
          motivo_gravado: "foco",
          difere_do_pedido: true,
        },
        {
          id: 2,
          ok: false,
          revisao_id: null,
          erro: "x",
          recusa: "ja_decidida_por_voce",
          decisao_gravada: "aprovada",
          motivo_gravado: null,
          difere_do_pedido: false,
        },
      ],
    });
    renderizar();
    await screen.findByTestId("grade-lote");
    fireEvent.click(sel(1));
    fireEvent.click(sel(2), { shiftKey: true });
    fireEvent.click(screen.getByTestId("btn-aprovar-lote"));
    fireEvent.click(await screen.findByTestId("confirmar-lote"));
    const resultado = await screen.findByTestId("resultado-lote");
    expect(resultado).toHaveTextContent("Lote registrado: 0 aceitas, 2 já decididas por você, 0 recusadas");
    expect(screen.getByTestId("ja-decidida-1")).toHaveTextContent(
      "leitura #1: você já decidiu este item como reprovada (Foco); nada mudou nele",
    );
    // mesma decisao que a pedida: reenvio comum, sem aviso
    expect(screen.queryByTestId("ja-decidida-2")).not.toBeInTheDocument();
  });

  it("5xx no lote: resultado incerto, pede atualizar a lista; nada sai da grade", async () => {
    f.decidirLote.mockRejectedValue(
      new AxiosError("falha", "500", undefined, null, { status: 500, data: {} } as AxiosResponse),
    );
    renderizar();
    await screen.findByTestId("grade-lote");
    fireEvent.click(sel(2));
    fireEvent.click(screen.getByTestId("btn-aprovar-lote"));
    fireEvent.click(await screen.findByTestId("confirmar-lote"));
    const alerta = await screen.findByRole("alert");
    expect(alerta).toHaveTextContent(/Resultado do lote incerto/);
    expect(alerta).toHaveTextContent(/Atualizar lista/);
    expect(alerta).not.toHaveTextContent(/nada foi decidido/);
    expect(screen.getByTestId("item-2")).toBeInTheDocument();
    expect(contagem()).toHaveTextContent("1 selecionada");
  });

  it("5xx: Tentar de novo reenvia o mesmo lote com a MESMA chave; dialogo novo gera chave nova", async () => {
    f.decidirLote
      .mockRejectedValueOnce(new AxiosError("timeout", "ECONNABORTED"))
      .mockResolvedValueOnce({
        decisao: "aprovada",
        aceitas: 1,
        recusadas: 0,
        itens: [{ id: 2, ok: true, revisao_id: 7, erro: null }],
      })
      .mockResolvedValueOnce({
        decisao: "aprovada",
        aceitas: 1,
        recusadas: 0,
        itens: [{ id: 5, ok: true, revisao_id: 8, erro: null }],
      });
    renderizar();
    await screen.findByTestId("grade-lote");
    fireEvent.click(sel(2));
    fireEvent.click(screen.getByTestId("btn-aprovar-lote"));
    fireEvent.click(await screen.findByTestId("confirmar-lote"));
    fireEvent.click(await screen.findByTestId("reenviar-lote"));
    await screen.findByTestId("resultado-lote");
    const [primeira, segunda] = f.decidirLote.mock.calls.map(([d]) => d);
    expect(segunda.chave_idempotencia).toBe(primeira.chave_idempotencia);
    expect(segunda.ids).toEqual([2]);

    fireEvent.click(sel(5));
    fireEvent.click(screen.getByTestId("btn-aprovar-lote"));
    fireEvent.click(await screen.findByTestId("confirmar-lote"));
    await waitFor(() => expect(f.decidirLote).toHaveBeenCalledTimes(3));
    expect(f.decidirLote.mock.calls[2][0].chave_idempotencia).not.toBe(primeira.chave_idempotencia);
  });

  it("4xx de validacao no lote: diz que nada foi decidido", async () => {
    f.decidirLote.mockRejectedValue(
      new AxiosError("422", "422", undefined, null, {
        status: 422,
        data: { detail: "ids repetidos no lote" },
      } as AxiosResponse),
    );
    renderizar();
    await screen.findByTestId("grade-lote");
    fireEvent.click(sel(2));
    fireEvent.click(screen.getByTestId("btn-aprovar-lote"));
    fireEvent.click(await screen.findByTestId("confirmar-lote"));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "A API recusou o lote; nada foi decidido: ids repetidos no lote",
    );
  });

  it("duplo clique em confirmar envia um lote so", async () => {
    let soltar!: () => void;
    f.decidirLote.mockImplementation(
      () =>
        new Promise((r) => {
          soltar = () => r({ decisao: "aprovada", aceitas: 1, recusadas: 0, itens: [{ id: 2, ok: true, revisao_id: 1, erro: null }] });
        }),
    );
    renderizar();
    await screen.findByTestId("grade-lote");
    fireEvent.click(sel(2));
    fireEvent.click(screen.getByTestId("btn-aprovar-lote"));
    const botao = await screen.findByTestId("confirmar-lote");
    fireEvent.click(botao);
    fireEvent.click(botao);
    // enviando: Esc nao fecha o dialogo
    fireEvent.keyDown(screen.getByRole("dialog"), { key: "Escape" });
    expect(screen.getByTestId("pergunta-lote")).toBeInTheDocument();
    soltar();
    await screen.findByTestId("resultado-lote");
    expect(f.decidirLote).toHaveBeenCalledTimes(1);
  });

  it("avisa no dialogo as selecionadas cuja miniatura nao carregou", async () => {
    vi.mocked(operacao.fotoBlob).mockImplementation((url: string) =>
      url.includes("/5/") || url.includes("/6/") ? new Promise(() => undefined) : Promise.resolve("blob:mock"),
    );
    renderizar();
    await screen.findByTestId("grade-lote");
    await waitFor(() => expect(screen.getAllByRole("img").length).toBe(4));
    fireEvent.click(screen.getByTestId("sel-todas"));
    fireEvent.click(screen.getByTestId("btn-aprovar-lote"));
    expect(await screen.findByTestId("aviso-nao-carregadas")).toHaveTextContent(
      "2 fotos da seleção ainda não tiveram a miniatura carregada",
    );
  });

  it("ancora do Shift e o id: some depois de uma nova consulta da lista", async () => {
    renderizar();
    await screen.findByTestId("grade-lote");
    fireEvent.click(sel(2));
    fireEvent.click(screen.getAllByRole("button", { name: "Atualizar lista" })[0]);
    await waitFor(() => expect(f.listar).toHaveBeenCalledTimes(2));
    fireEvent.click(sel(5), { shiftKey: true }); // sem ancora: vira clique simples
    expect(contagem()).toHaveTextContent("1 selecionada");
  });

  it("confirmar leitura em lote: so aprovar", async () => {
    renderizar({ fila: "confirmar_leitura", acoes: { reprovar: false, aprovar: true } });
    await screen.findByTestId("grade-lote");
    expect(screen.queryByTestId("btn-reprovar-lote")).not.toBeInTheDocument();
    expect(screen.getByTestId("btn-aprovar-lote")).toBeInTheDocument();
  });

  it("sem foto: lista, motivo 'outro' ja escolhido com observacao editavel", async () => {
    f.listar.mockResolvedValue({
      itens: [item(41, null), item(42, null)].map((l) => ({ ...l, foto_principal: null, p_reprovar: null })),
      total: 2,
      pagina: 1,
      por_pagina: 48,
    });
    f.decidirLote.mockResolvedValue({
      decisao: "reprovada",
      aceitas: 2,
      recusadas: 0,
      itens: [
        { id: 41, ok: true, revisao_id: 1, erro: null },
        { id: 42, ok: true, revisao_id: 2, erro: null },
      ],
    });
    renderizar({
      fila: "sem_foto",
      modo: "lista",
      motivoPadrao: "outro",
      observacaoPadrao: "registro sem foto",
    });
    await screen.findByTestId("lista-lote");
    // aprovar nao herda a observacao padrao da reprovacao
    f.decidirLote.mockResolvedValueOnce({
      decisao: "aprovada",
      aceitas: 0,
      recusadas: 1,
      itens: [{ id: 41, ok: false, revisao_id: null, erro: "item indisponivel para decisao" }],
    });
    fireEvent.click(sel(41));
    fireEvent.click(screen.getByTestId("btn-aprovar-lote"));
    expect(await screen.findByTestId("pergunta-lote")).toHaveTextContent("Aprovar 1 foto?");
    fireEvent.click(screen.getByTestId("confirmar-lote"));
    await waitFor(() =>
      expect(f.decidirLote).toHaveBeenCalledWith({
        ids: [41],
        decisao: "aprovada",
        motivo_analista: null,
        observacao: null,
        fila: "sem_foto",
        chave_idempotencia: expect.any(String),
        tempo_lote_ms: expect.any(Number),
      }),
    );
    await screen.findByTestId("resultado-lote");
    await waitFor(() => expect(screen.queryByTestId("pergunta-lote")).not.toBeInTheDocument());
    expect(screen.queryByTestId("filtro-motivo")).not.toBeInTheDocument();
    fireEvent.click(screen.getByTestId("sel-todas"));
    fireEvent.click(screen.getByTestId("btn-reprovar-lote"));
    expect(await screen.findByTestId("pergunta-lote")).toHaveTextContent(
      "Reprovar 2 fotos com motivo Outro (descrever)?",
    );
    fireEvent.click(screen.getByTestId("confirmar-lote"));
    await screen.findByTestId("resultado-lote");
    expect(f.decidirLote).toHaveBeenCalledWith({
      ids: [41, 42],
      decisao: "reprovada",
      motivo_analista: "outro",
      observacao: "registro sem foto",
      fila: "sem_foto",
      chave_idempotencia: expect.any(String),
      tempo_lote_ms: expect.any(Number),
    });
  });

  it("mede o tempo do lote da grade carregada ate a confirmacao, olhando as miniaturas incluido", async () => {
    let agora = 5_000_000;
    const relogio = vi.spyOn(Date, "now").mockImplementation(() => agora);
    try {
      f.decidirLote.mockImplementation(async (d) => ({
        decisao: d.decisao,
        aceitas: d.ids.length,
        recusadas: 0,
        itens: d.ids.map((id, i) => ({ id, ok: true, revisao_id: 100 + i, erro: null })),
      }));
      renderizar();
      await screen.findByTestId("grade-lote");
      agora += 9_000; // olhando as miniaturas: conta, o primeiro clique nao recomeca
      fireEvent.click(sel(1));
      agora += 4_000;
      fireEvent.click(sel(2));
      agora += 2_000;
      fireEvent.click(screen.getByTestId("btn-aprovar-lote"));
      fireEvent.click(await screen.findByTestId("confirmar-lote"));
      await waitFor(() => expect(f.decidirLote).toHaveBeenCalledTimes(1));
      expect(f.decidirLote.mock.calls[0][0].tempo_lote_ms).toBe(15_000);

      // depois do lote enviado: conta do zero de novo
      servidor = ITENS.filter((l) => ![1, 2].includes(l.id));
      await waitFor(() => expect(screen.queryByTestId("item-1")).not.toBeInTheDocument());
      agora += 3_000;
      fireEvent.click(sel(3));
      fireEvent.click(screen.getByTestId("btn-aprovar-lote"));
      fireEvent.click(await screen.findByTestId("confirmar-lote"));
      await waitFor(() => expect(f.decidirLote).toHaveBeenCalledTimes(2));
      expect(f.decidirLote.mock.calls[1][0].tempo_lote_ms).toBe(3_000);
    } finally {
      relogio.mockRestore();
    }
  });

  it("desmarcar tudo e selecionar de novo nao recomeca o tempo", async () => {
    let agora = 6_000_000;
    const relogio = vi.spyOn(Date, "now").mockImplementation(() => agora);
    try {
      f.decidirLote.mockResolvedValue({ decisao: "aprovada", aceitas: 1, recusadas: 0, itens: [] });
      renderizar();
      await screen.findByTestId("grade-lote");
      agora += 5_000;
      fireEvent.click(sel(1));
      fireEvent.click(sel(1)); // selecao volta a zero
      agora += 1_000;
      fireEvent.click(sel(2)); // recomeca do zero? nao
      fireEvent.click(screen.getByTestId("btn-aprovar-lote"));
      fireEvent.click(await screen.findByTestId("confirmar-lote"));
      await waitFor(() => expect(f.decidirLote).toHaveBeenCalledTimes(1));
      expect(f.decidirLote.mock.calls[0][0].tempo_lote_ms).toBe(6_000);
    } finally {
      relogio.mockRestore();
    }
  });

  it("aba oculta e ociosidade nao contam no tempo do lote", async () => {
    let agora = 7_000_000;
    const relogio = vi.spyOn(Date, "now").mockImplementation(() => agora);
    const visibilidade = vi.spyOn(document, "visibilityState", "get");
    try {
      f.decidirLote.mockResolvedValue({ decisao: "aprovada", aceitas: 1, recusadas: 0, itens: [] });
      renderizar();
      await screen.findByTestId("grade-lote");
      agora += 2_000;
      visibilidade.mockReturnValue("hidden");
      document.dispatchEvent(new Event("visibilitychange"));
      agora += 600_000; // 10 min em outra aba
      visibilidade.mockReturnValue("visible");
      document.dispatchEvent(new Event("visibilitychange"));
      agora += 1_000;
      fireEvent.pointerMove(window);
      agora += 300_000; // 5 min parado: so os primeiros 60 s contam
      fireEvent.click(sel(1));
      fireEvent.click(screen.getByTestId("btn-aprovar-lote"));
      fireEvent.click(await screen.findByTestId("confirmar-lote"));
      await waitFor(() => expect(f.decidirLote).toHaveBeenCalledTimes(1));
      expect(f.decidirLote.mock.calls[0][0].tempo_lote_ms).toBe(2_000 + 1_000 + 60_000);
    } finally {
      visibilidade.mockRestore();
      relogio.mockRestore();
    }
  });

  it("estados de vazio e de erro ao listar", async () => {
    f.listar.mockResolvedValueOnce({ itens: [], total: 0, pagina: 1, por_pagina: 48 });
    renderizar();
    expect(await screen.findByText("Fila vazia.")).toBeInTheDocument();
  });

  it("erro ao listar oferece tentar de novo", async () => {
    f.listar.mockRejectedValueOnce(new Error("rede"));
    renderizar();
    expect(await screen.findByText("Não foi possível carregar a fila")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Tentar de novo" }));
    await screen.findByTestId("grade-lote");
  });
});
