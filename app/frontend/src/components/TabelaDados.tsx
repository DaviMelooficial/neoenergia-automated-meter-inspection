/**
 * Tabela reutilizavel das telas com lista: busca, ordenacao clicavel no cabecalho, paginacao
 * e os estados de carregando, vazio e erro. Controlada: quem usa guarda a ordem e a pagina
 * (a API pagina e ordena) ou usa `useTabelaLocal` para fazer tudo na memoria.
 */
import {
  Alert,
  Box,
  Button,
  Center,
  Group,
  Loader,
  Pagination,
  Table,
  Text,
  TextInput,
  UnstyledButton,
} from "@mantine/core";
import { useMemo, useState, type ReactNode } from "react";

import { mensagemDeErro } from "../api/client";

export type Direcao = "asc" | "desc";
export interface Ordem {
  campo: string;
  direcao: Direcao;
}

export interface Coluna<T> {
  chave: string;
  rotulo: string;
  /** Mostra a seta e alterna a ordem ao clicar no cabecalho. */
  ordenavel?: boolean;
  render: (linha: T) => ReactNode;
  largura?: number | string;
  alinhar?: "left" | "right" | "center";
}

interface Props<T> {
  colunas: Coluna<T>[];
  linhas: T[] | undefined;
  chave: (linha: T) => string | number;
  carregando?: boolean;
  erro?: unknown;
  aoTentarDeNovo?: () => void;
  vazio?: ReactNode;
  ordem?: Ordem;
  aoOrdenar?: (ordem: Ordem) => void;
  pagina?: number;
  porPagina?: number;
  total?: number;
  aoPaginar?: (pagina: number) => void;
  busca?: { valor: string; aoMudar: (v: string) => void; placeholder: string; rotulo?: string };
  aoClicarLinha?: (linha: T) => void;
  testid?: string;
}

export function TabelaDados<T>(p: Props<T>) {
  const paginas = p.total && p.porPagina ? Math.max(1, Math.ceil(p.total / p.porPagina)) : 1;

  const cabecalho = (c: Coluna<T>) => {
    if (!c.ordenavel || !p.aoOrdenar) return c.rotulo;
    const ativa = p.ordem?.campo === c.chave;
    const seta = ativa ? (p.ordem?.direcao === "asc" ? " ▲" : " ▼") : "";
    return (
      <UnstyledButton
        onClick={() =>
          p.aoOrdenar?.({
            campo: c.chave,
            direcao: ativa && p.ordem?.direcao === "desc" ? "asc" : "desc",
          })
        }
        aria-label={`ordenar por ${c.rotulo}`}
        fw={600}
        fz="sm"
      >
        {c.rotulo}
        {seta}
      </UnstyledButton>
    );
  };

  let corpo: ReactNode;
  if (p.erro) {
    corpo = (
      <Alert color="red" role="alert" m="md" data-testid="tabela-erro">
        <Group justify="space-between">
          <Text size="sm">Não foi possível carregar a lista. {mensagemDeErro(p.erro, "")}</Text>
          {p.aoTentarDeNovo && (
            <Button size="xs" variant="default" onClick={p.aoTentarDeNovo}>
              Tentar de novo
            </Button>
          )}
        </Group>
      </Alert>
    );
  } else if (p.carregando && !p.linhas) {
    corpo = (
      <Center p="xl">
        <Loader aria-label="carregando" />
      </Center>
    );
  } else if (!p.linhas?.length) {
    corpo = (
      <Text c="dimmed" ta="center" p="xl" data-testid="tabela-vazia">
        {p.vazio ?? "Nada encontrado."}
      </Text>
    );
  } else {
    corpo = (
      <Table.ScrollContainer minWidth={600}>
        <Table striped highlightOnHover verticalSpacing="xs" horizontalSpacing="md">
          <Table.Thead>
            <Table.Tr>
              {p.colunas.map((c) => (
                <Table.Th key={c.chave} w={c.largura} ta={c.alinhar}>
                  {cabecalho(c)}
                </Table.Th>
              ))}
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {p.linhas.map((l) => (
              <Table.Tr
                key={p.chave(l)}
                onClick={p.aoClicarLinha ? () => p.aoClicarLinha?.(l) : undefined}
                style={p.aoClicarLinha ? { cursor: "pointer" } : undefined}
              >
                {p.colunas.map((c) => (
                  <Table.Td key={c.chave} ta={c.alinhar}>
                    {c.render(l)}
                  </Table.Td>
                ))}
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      </Table.ScrollContainer>
    );
  }

  return (
    <Box data-testid={p.testid}>
      {p.busca && (
        <TextInput
          mb="sm"
          label={p.busca.rotulo}
          placeholder={p.busca.placeholder}
          aria-label={p.busca.rotulo ?? p.busca.placeholder}
          value={p.busca.valor}
          onChange={(e) => p.busca?.aoMudar(e.currentTarget.value)}
          maw={420}
        />
      )}
      {corpo}
      {p.aoPaginar && paginas > 1 && (
        <Group justify="space-between" p="sm">
          <Text size="sm" c="dimmed">
            {p.total?.toLocaleString("pt-BR")} no total
          </Text>
          <Pagination value={p.pagina ?? 1} onChange={p.aoPaginar} total={paginas} size="sm" />
        </Group>
      )}
    </Box>
  );
}

/**
 * Busca, ordem e pagina na memoria, para listas pequenas que a API devolve inteiras
 * (usuarios, tabelas do painel). `valor(linha, campo)` da o que ordenar.
 */
export function useTabelaLocal<T>(
  dados: T[] | undefined,
  opcoes: {
    buscar?: (linha: T, termo: string) => boolean;
    valor: (linha: T, campo: string) => string | number | null | undefined;
    ordemInicial: Ordem;
    porPagina?: number;
  },
) {
  const [termo, setTermo] = useState("");
  const [ordem, setOrdem] = useState<Ordem>(opcoes.ordemInicial);
  const [pagina, setPagina] = useState(1);
  const porPagina = opcoes.porPagina ?? 25;
  const { buscar, valor } = opcoes;

  const filtradas = useMemo(() => {
    const t = termo.trim().toLowerCase();
    const lista = (dados ?? []).filter((l) => !t || !buscar || buscar(l, t));
    const sinal = ordem.direcao === "asc" ? 1 : -1;
    return [...lista].sort((a, b) => {
      const va = valor(a, ordem.campo);
      const vb = valor(b, ordem.campo);
      if (va === vb) return 0;
      if (va === null || va === undefined) return 1;
      if (vb === null || vb === undefined) return -1;
      return (typeof va === "number" && typeof vb === "number"
        ? va - vb
        : String(va).localeCompare(String(vb), "pt-BR")) * sinal;
    });
  }, [dados, termo, ordem, buscar, valor]);

  return {
    linhas: filtradas.slice((pagina - 1) * porPagina, pagina * porPagina),
    todas: filtradas,
    total: filtradas.length,
    pagina,
    porPagina,
    aoPaginar: setPagina,
    ordem,
    aoOrdenar: (o: Ordem) => {
      setOrdem(o);
      setPagina(1);
    },
    busca: {
      valor: termo,
      aoMudar: (v: string) => {
        setTermo(v);
        setPagina(1);
      },
    },
  };
}
