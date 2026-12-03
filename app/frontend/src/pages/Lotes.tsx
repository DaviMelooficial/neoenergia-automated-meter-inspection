import {
  Alert,
  Button,
  Card,
  Group,
  Pagination,
  Progress,
  Select,
  Stack,
  Table,
  Text,
  TextInput,
  Title,
  UnstyledButton,
} from "@mantine/core";
import { useQuery } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";

import { mensagemDeErro } from "../api/client";
import { operacao, type LoteOut, type StatusLote } from "../api/servicos";
import { DialogoExportar } from "../components/DialogoExportar";
import {
  PRAZO,
  PROCESSAMENTO,
  dataDoLote,
  emAndamento,
  numero,
  porcentagem,
  type StatusPrazo,
} from "../components/lotes";
import { SeloStatus } from "../components/Status";

const POR_PAGINA = 20;

type Coluna = "nome" | "extracao" | "leituras" | "pendentes" | "decididas" | "pct" | "prazo";

const ORDEM_PRAZO: Record<StatusPrazo, number> = {
  atrasado: 0,
  atencao: 1,
  ok: 2,
  sem_data: 3,
  sem_pendencia: 4,
};

const chave: Record<Coluna, (l: LoteOut) => string | number> = {
  nome: (l) => l.nome,
  extracao: (l) => l.data_extracao ?? "",
  leituras: (l) => l.total_leituras ?? 0,
  pendentes: (l) => l.pendentes ?? 0,
  decididas: (l) => l.decididas ?? 0,
  pct: (l) => l.pct_concluido ?? -1,
  prazo: (l) => ORDEM_PRAZO[l.prazo?.status ?? "sem_pendencia"],
};

function Cabecalho({
  coluna,
  rotulo,
  ordem,
  aoOrdenar,
}: {
  coluna: Coluna;
  rotulo: string;
  ordem: { coluna: Coluna; asc: boolean };
  aoOrdenar: (c: Coluna) => void;
}) {
  const ativa = ordem.coluna === coluna;
  return (
    <Table.Th aria-sort={ativa ? (ordem.asc ? "ascending" : "descending") : undefined}>
      <UnstyledButton onClick={() => aoOrdenar(coluna)} data-testid={`ordenar-${coluna}`}>
        <Text size="sm" fw={600}>
          {rotulo} {ativa ? (ordem.asc ? "▲" : "▼") : ""}
        </Text>
      </UnstyledButton>
    </Table.Th>
  );
}

/**
 * Supervisor e admin: os lotes importados, com o processamento, o andamento da fila e o prazo
 * D+1. Busca, filtros, ordenacao e paginacao na tela (sao poucos lotes: um por dia). A linha
 * abre o detalhe do lote. Atualiza sozinha enquanto algum lote ainda esta processando.
 */
export function Lotes() {
  const navegar = useNavigate();
  const lista = useQuery({
    queryKey: ["lotes"],
    queryFn: operacao.lotes,
    refetchInterval: (q) => ((q.state.data ?? []).some(emAndamento) ? 5000 : false),
  });
  const [busca, setBusca] = useState("");
  const [status, setStatus] = useState<string | null>(null);
  const [prazo, setPrazo] = useState<string | null>(null);
  const [ordem, setOrdem] = useState<{ coluna: Coluna; asc: boolean }>({
    coluna: "extracao",
    asc: false,
  });
  const [pagina, setPagina] = useState(1);
  const [exportar, setExportar] = useState(false);

  const filtrados = useMemo(() => {
    const termo = busca.trim().toUpperCase();
    const itens = (lista.data ?? []).filter(
      (l) =>
        (!termo || l.nome.toUpperCase().includes(termo)) &&
        (!status || l.status_processamento === status) &&
        (!prazo || l.prazo?.status === prazo),
    );
    const f = chave[ordem.coluna];
    return [...itens].sort((a, b) => {
      const x = f(a);
      const y = f(b);
      const c = x < y ? -1 : x > y ? 1 : a.nome.localeCompare(b.nome);
      return ordem.asc ? c : -c;
    });
  }, [lista.data, busca, status, prazo, ordem]);

  const totalPaginas = Math.max(1, Math.ceil(filtrados.length / POR_PAGINA));
  const paginaAtual = Math.min(pagina, totalPaginas);
  const visiveis = filtrados.slice((paginaAtual - 1) * POR_PAGINA, paginaAtual * POR_PAGINA);

  const ordenar = (c: Coluna) => {
    setOrdem((o) => (o.coluna === c ? { coluna: c, asc: !o.asc } : { coluna: c, asc: true }));
    setPagina(1);
  };
  const filtrar = (fn: () => void) => {
    fn();
    setPagina(1);
  };

  return (
    <Stack>
      <Group justify="space-between">
        <Title order={2} className="k-titulo">
          Lotes
        </Title>
        <Group>
          <Button variant="default" onClick={() => setExportar(true)} data-testid="exportar-periodo">
            Exportar decisões por período
          </Button>
          <Button onClick={() => navegar("/lotes/importar")}>Importar lote</Button>
        </Group>
      </Group>

      <Group>
        <TextInput
          placeholder="buscar pelo nome do lote"
          aria-label="buscar lote"
          value={busca}
          onChange={(e) => {
            const v = e.currentTarget.value;
            filtrar(() => setBusca(v));
          }}
          w={280}
        />
        <Select
          placeholder="todos os status"
          aria-label="status do processamento"
          clearable
          data={(Object.keys(PROCESSAMENTO) as StatusLote[]).map((s) => ({
            value: s,
            label: PROCESSAMENTO[s].rotulo,
          }))}
          value={status}
          onChange={(v) => filtrar(() => setStatus(v))}
          w={210}
        />
        <Select
          placeholder="todos os prazos"
          aria-label="prazo"
          clearable
          data={(Object.keys(PRAZO) as StatusPrazo[]).map((s) => ({ value: s, label: PRAZO[s].rotulo }))}
          value={prazo}
          onChange={(v) => filtrar(() => setPrazo(v))}
          w={190}
        />
        <Text size="sm" c="dimmed" data-testid="total-lotes">
          {lista.data ? `${numero(filtrados.length)} de ${numero(lista.data.length)} lotes` : "…"}
        </Text>
      </Group>

      {lista.isError && (
        <Alert color="red" role="alert">
          {mensagemDeErro(lista.error, "não foi possível carregar os lotes")}
        </Alert>
      )}

      <Card withBorder className="k-card" p={0}>
        <Table highlightOnHover verticalSpacing="sm" horizontalSpacing="md">
          <Table.Thead>
            <Table.Tr>
              <Cabecalho coluna="nome" rotulo="Lote" ordem={ordem} aoOrdenar={ordenar} />
              <Cabecalho coluna="extracao" rotulo="Extração" ordem={ordem} aoOrdenar={ordenar} />
              <Table.Th>Processamento</Table.Th>
              <Cabecalho coluna="leituras" rotulo="Leituras" ordem={ordem} aoOrdenar={ordenar} />
              <Cabecalho coluna="pendentes" rotulo="Pendentes" ordem={ordem} aoOrdenar={ordenar} />
              <Cabecalho coluna="decididas" rotulo="Decididas" ordem={ordem} aoOrdenar={ordenar} />
              <Cabecalho coluna="pct" rotulo="Concluído" ordem={ordem} aoOrdenar={ordenar} />
              <Cabecalho coluna="prazo" rotulo="Prazo" ordem={ordem} aoOrdenar={ordenar} />
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {visiveis.map((l) => {
              const proc = PROCESSAMENTO[l.status_processamento ?? "concluido"];
              const pz = PRAZO[l.prazo?.status ?? "sem_pendencia"];
              return (
                <Table.Tr
                  key={l.id}
                  onClick={() => navegar(`/lotes/${l.id}`)}
                  style={{ cursor: "pointer" }}
                  data-testid={`lote-${l.nome}`}
                >
                  <Table.Td>
                    <Text size="sm" ff="monospace">
                      {l.nome}
                    </Text>
                  </Table.Td>
                  <Table.Td>{dataDoLote(l.data_extracao)}</Table.Td>
                  <Table.Td>
                    <SeloStatus estado={proc.estado} rotulo={proc.rotulo} />
                  </Table.Td>
                  <Table.Td>{numero(l.total_leituras)}</Table.Td>
                  <Table.Td>{numero(l.pendentes)}</Table.Td>
                  <Table.Td>{numero(l.decididas)}</Table.Td>
                  <Table.Td miw={120}>
                    <Text size="xs">{porcentagem(l.pct_concluido)}</Text>
                    <Progress value={(l.pct_concluido ?? 0) * 100} size="sm" aria-hidden />
                  </Table.Td>
                  <Table.Td>
                    {/* sem leituras ainda (importacao em andamento ou falhou): prazo nao se aplica */}
                    {l.status_processamento === "concluido" ? (
                      <SeloStatus estado={pz.estado} rotulo={pz.rotulo} />
                    ) : (
                      "—"
                    )}
                  </Table.Td>
                </Table.Tr>
              );
            })}
            {lista.data && visiveis.length === 0 && (
              <Table.Tr>
                <Table.Td colSpan={8}>
                  <Text size="sm" c="dimmed" ta="center" py="md">
                    Nenhum lote com esses filtros.
                  </Text>
                </Table.Td>
              </Table.Tr>
            )}
          </Table.Tbody>
        </Table>
      </Card>
      {totalPaginas > 1 && (
        <Group justify="center">
          <Pagination total={totalPaginas} value={paginaAtual} onChange={setPagina} />
        </Group>
      )}
      <DialogoExportar aberto={exportar} aoFechar={() => setExportar(false)} />
    </Stack>
  );
}
