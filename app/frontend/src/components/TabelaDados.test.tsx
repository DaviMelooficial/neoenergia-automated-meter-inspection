/** Tabela reutilizavel: ordem pelo cabecalho, busca e pagina locais, vazio, erro e carregando. */
import { MantineProvider } from "@mantine/core";
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { TabelaDados, useTabelaLocal, type Coluna } from "./TabelaDados";

type L = { id: number; nome: string };
const COLUNAS: Coluna<L>[] = [
  { chave: "id", rotulo: "Número", ordenavel: true, render: (l) => l.id },
  { chave: "nome", rotulo: "Nome", ordenavel: true, render: (l) => l.nome },
];
const DADOS: L[] = Array.from({ length: 30 }, (_, i) => ({ id: i + 1, nome: `pessoa ${i + 1}` }));

function Local() {
  const t = useTabelaLocal(DADOS, {
    buscar: (l, termo) => l.nome.includes(termo),
    valor: (l, campo) => (campo === "id" ? l.id : l.nome),
    ordemInicial: { campo: "id", direcao: "asc" },
    porPagina: 10,
  });
  return (
    <TabelaDados
      colunas={COLUNAS}
      linhas={t.linhas}
      chave={(l) => l.id}
      ordem={t.ordem}
      aoOrdenar={t.aoOrdenar}
      pagina={t.pagina}
      porPagina={t.porPagina}
      total={t.total}
      aoPaginar={t.aoPaginar}
      busca={{ ...t.busca, placeholder: "buscar" }}
      vazio="nada aqui"
    />
  );
}

const comMantine = (el: React.ReactElement) => render(<MantineProvider>{el}</MantineProvider>);

describe("TabelaDados", () => {
  it("ordena pelo cabecalho, pagina e busca na memoria", () => {
    comMantine(<Local />);
    expect(screen.getByText("pessoa 1")).toBeInTheDocument();
    expect(screen.queryByText("pessoa 11")).not.toBeInTheDocument();
    fireEvent.click(screen.getByLabelText("ordenar por Número"));
    expect(screen.getByText("pessoa 30")).toBeInTheDocument();
    expect(screen.getByText("30 no total")).toBeInTheDocument();
    fireEvent.change(screen.getByPlaceholderText("buscar"), { target: { value: "pessoa 2" } });
    expect(screen.getByText("pessoa 29")).toBeInTheDocument();
    fireEvent.change(screen.getByPlaceholderText("buscar"), { target: { value: "zzz" } });
    expect(screen.getByTestId("tabela-vazia")).toHaveTextContent("nada aqui");
  });

  it("erro com tentar de novo e carregando", () => {
    const tentar = vi.fn();
    const { rerender } = comMantine(
      <TabelaDados colunas={COLUNAS} linhas={undefined} chave={(l) => l.id} erro={new Error("x")} aoTentarDeNovo={tentar} />,
    );
    fireEvent.click(screen.getByRole("button", { name: "Tentar de novo" }));
    expect(tentar).toHaveBeenCalled();
    rerender(
      <MantineProvider>
        <TabelaDados colunas={COLUNAS} linhas={undefined} chave={(l) => l.id} carregando />
      </MantineProvider>,
    );
    expect(screen.getByLabelText("carregando")).toBeInTheDocument();
  });
});
