/**
 * Processamento (so admin): saude do sistema, andamento dos jobs, refazer a triagem de um
 * lote, recalcular as sugestoes com uma politica, sortear a conferencia, o prazo das leituras
 * e a retencao de dados (so leitura: liga-se no servidor). Toda acao fica no registro.
 */
import {
  Alert,
  Badge,
  Button,
  Card,
  Group,
  NumberInput,
  Select,
  SimpleGrid,
  Stack,
  Switch,
  Text,
  TextInput,
  Title,
} from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";

import { mensagemDeErro } from "../api/client";
import {
  jobs,
  operacao,
  processamento,
  type JobDetalheOut,
  type RegraPrazo,
} from "../api/servicos";
import { dataHora, loteCurto } from "../components/formato";
import { SeloStatus } from "../components/Status";
import { TabelaDados, type Coluna } from "../components/TabelaDados";

const TIPO_JOB: Record<string, string> = {
  ingerir_lote: "Importação do lote",
  reprocessar_lote: "Triagem do lote",
  recalcular_decisao: "Recálculo das sugestões",
  triagem_qualidade: "Triagem de uma foto",
  validacao_leitura: "Validação",
};
const STATUS_JOB: Record<string, { rotulo: string; cor: string }> = {
  pendente: { rotulo: "na fila", cor: "gray" },
  processando: { rotulo: "processando", cor: "blue" },
  concluido: { rotulo: "concluído", cor: "green" },
  erro: { rotulo: "falhou", cor: "red" },
};
const ANCORAS = [
  { value: "dia_da_extracao", label: "início do dia da extração" },
  { value: "hora_da_extracao", label: "hora da extração" },
  { value: "importacao", label: "chegada do lote no sistema" },
];

const COLUNAS_JOBS: Coluna<JobDetalheOut>[] = [
  { chave: "tipo", rotulo: "Tarefa", render: (j) => TIPO_JOB[j.tipo] ?? j.tipo },
  { chave: "lote", rotulo: "Lote", render: (j) => (j.lote ? loteCurto(j.lote) : "—") },
  {
    chave: "status",
    rotulo: "Situação",
    render: (j) => (
      <Badge color={STATUS_JOB[j.status]?.cor ?? "gray"} variant="light">
        {STATUS_JOB[j.status]?.rotulo ?? j.status}
      </Badge>
    ),
  },
  { chave: "criado", rotulo: "Pedida em", render: (j) => dataHora(j.criado_em) },
  { chave: "concluido", rotulo: "Concluída em", render: (j) => dataHora(j.concluido_em) },
  { chave: "erro", rotulo: "Observação", render: (j) => j.erro_resumido ?? "" },
];

function Saude() {
  const saude = useQuery({ queryKey: ["saude"], queryFn: processamento.saude, refetchInterval: 30_000 });
  if (saude.isError) {
    return (
      <Alert color="red" role="alert">
        Não foi possível consultar a saúde do sistema ({mensagemDeErro(saude.error)}).
      </Alert>
    );
  }
  const s = saude.data;
  const item = (rotulo: string, ok: boolean | undefined, detalhe?: string | null) => (
    <Card withBorder key={rotulo}>
      <Text className="k-kicker">{rotulo}</Text>
      <Group mt={6} gap="xs">
        <SeloStatus estado={ok === undefined ? "indefinido" : ok ? "ok" : "erro"} rotulo={ok === undefined ? "consultando" : ok ? "funcionando" : "com problema"} />
      </Group>
      {detalhe && (
        <Text size="xs" c="dimmed" mt={4}>
          {detalhe}
        </Text>
      )}
    </Card>
  );
  return (
    <SimpleGrid cols={{ base: 1, sm: 2, lg: 4 }} data-testid="saude">
      {item("Banco de dados", s?.banco.ok, s?.banco.detalhe)}
      {item("Armazenamento de fotos", s?.storage.ok, s?.storage.detalhe)}
      {item("Modelo", s?.modelo.ok, s ? (s.politica_vigente ? `política ${s.politica_vigente}` : s.modelo.detalhe) : null)}
      {item(
        "Processamento",
        s?.worker.ok,
        s
          ? `${s.worker.pendentes} na fila, ${s.worker.processando} em andamento; última conclusão ${dataHora(s.worker.ultimo_concluido_em)}`
          : null,
      )}
    </SimpleGrid>
  );
}

function Prazo() {
  const qc = useQueryClient();
  const atual = useQuery({ queryKey: ["regra-prazo"], queryFn: processamento.prazo });
  const [regra, setRegra] = useState<RegraPrazo | null>(null);
  useEffect(() => {
    if (atual.data) setRegra(atual.data);
  }, [atual.data]);
  const gravar = useMutation({
    mutationFn: (r: RegraPrazo) => processamento.gravarPrazo(r),
    onSuccess: () => {
      notifications.show({ color: "green", message: "Prazo atualizado em todas as telas." });
      void qc.invalidateQueries({ queryKey: ["regra-prazo"] });
      void qc.invalidateQueries({ queryKey: ["prazo-resumo"] });
    },
    onError: (e) => notifications.show({ color: "red", message: mensagemDeErro(e) }),
  });
  if (atual.isError) return <Alert color="red">Não foi possível carregar o prazo.</Alert>;
  if (!regra) return <Text c="dimmed">Carregando…</Text>;
  return (
    <Stack gap="sm" data-testid="config-prazo">
      <Group grow align="flex-end">
        <Select
          label="Conta a partir de"
          data={ANCORAS}
          value={regra.ancora}
          onChange={(v) => v && setRegra({ ...regra, ancora: v as RegraPrazo["ancora"] })}
          allowDeselect={false}
        />
        <NumberInput
          label="Prazo (horas)"
          min={1}
          max={720}
          value={regra.horas}
          onChange={(v) => setRegra({ ...regra, horas: Number(v) || 1 })}
        />
        <NumberInput
          label="Aviso antes de vencer (horas)"
          min={0}
          max={72}
          value={regra.atencao_horas}
          onChange={(v) => setRegra({ ...regra, atencao_horas: Number(v) || 0 })}
        />
      </Group>
      <Switch
        label="Regra ainda não confirmada com a Neoenergia"
        checked={regra.hipotese}
        onChange={(e) => setRegra({ ...regra, hipotese: e.currentTarget.checked })}
      />
      <Group>
        <Button onClick={() => gravar.mutate(regra)} loading={gravar.isPending} data-testid="gravar-prazo">
          Salvar prazo
        </Button>
        <Text size="xs" c="dimmed">
          Padrão: 48 h a partir do início do dia da extração (fim do dia seguinte).
        </Text>
      </Group>
    </Stack>
  );
}

export function Processamento() {
  const qc = useQueryClient();
  const lotes = useQuery({ queryKey: ["lotes"], queryFn: operacao.lotes });
  const lista = useQuery({ queryKey: ["jobs"], queryFn: () => jobs.listar({ limite: 50 }), refetchInterval: 15_000 });
  const retencao = useQuery({ queryKey: ["retencao"], queryFn: processamento.retencao });
  const [loteId, setLoteId] = useState<string | null>(null);
  const [politica, setPolitica] = useState("");

  const avisar = (mensagem: string) => {
    notifications.show({ color: "green", message: mensagem });
    void qc.invalidateQueries({ queryKey: ["jobs"] });
  };
  const aoErro = (e: unknown) => notifications.show({ color: "red", message: mensagemDeErro(e) });
  const triagem = useMutation({
    mutationFn: () => processamento.triagem(Number(loteId)),
    onSuccess: () => avisar("Triagem do lote pedida. Acompanhe na lista de tarefas."),
    onError: aoErro,
  });
  const recalcular = useMutation({
    mutationFn: () => processamento.recalcular(Number(loteId), politica.trim() || undefined),
    onSuccess: () => avisar("Recálculo das sugestões pedido. Decisões já tomadas não mudam."),
    onError: aoErro,
  });
  const sortear = useMutation({
    mutationFn: processamento.sortearAuditoria,
    onSuccess: (r) =>
      avisar(`Conferência sorteada: ${Object.values(r).reduce((a, b) => a + b, 0)} decisões novas.`),
    onError: aoErro,
  });

  return (
    <Stack>
      <Title order={2} className="k-titulo">
        Processamento
      </Title>
      <Saude />

      <Card withBorder className="k-card">
        <Text className="k-kicker" mb="sm">
          Ações sobre um lote
        </Text>
        <Group align="flex-end">
          <Select
            label="Lote"
            placeholder="escolha o lote"
            searchable
            data={(lotes.data ?? []).map((l) => ({ value: String(l.id), label: loteCurto(l.nome) }))}
            value={loteId}
            onChange={setLoteId}
            w={260}
            data-testid="lote-processamento"
          />
          <Button disabled={!loteId} loading={triagem.isPending} onClick={() => triagem.mutate()}>
            Refazer triagem
          </Button>
          <TextInput
            label="Política (opcional)"
            placeholder="ex.: politica@v3"
            value={politica}
            onChange={(e) => setPolitica(e.currentTarget.value)}
            w={200}
          />
          <Button
            variant="default"
            disabled={!loteId}
            loading={recalcular.isPending}
            onClick={() => recalcular.mutate()}
          >
            Recalcular sugestões
          </Button>
        </Group>
        <Text size="xs" c="dimmed" mt="xs">
          Refazer a triagem analisa de novo as fotos ainda sem análise. Recalcular muda só a fila
          sugerida do que está pendente. Nenhuma das duas mexe em decisão de analista.
        </Text>
        <Group mt="md">
          <Button variant="default" loading={sortear.isPending} onClick={() => sortear.mutate()}>
            Sortear conferência das decisões sem sorteio
          </Button>
        </Group>
      </Card>

      <Card withBorder>
        <Text className="k-kicker" mb="sm">
          Prazo das leituras
        </Text>
        <Prazo />
      </Card>

      <Card withBorder>
        <Text className="k-kicker" mb="xs">
          Retenção de fotos e dados pessoais
        </Text>
        {retencao.data ? (
          <Text size="sm" data-testid="retencao">
            {retencao.data.ativa
              ? `Ligada: fotos e números de medidor de lotes concluídos há mais de ${retencao.data.dias} dias são removidos (${retencao.data.lotes_elegiveis} lotes hoje).`
              : "Desligada. O prazo de guarda depende da definição da Neoenergia; enquanto isso, nada é removido."}
          </Text>
        ) : (
          <Text size="sm" c="dimmed">
            {retencao.isError ? "Não foi possível consultar." : "Carregando…"}
          </Text>
        )}
      </Card>

      <Card withBorder p={0}>
        <Text className="k-kicker" p="md" pb={0}>
          Tarefas recentes
        </Text>
        <TabelaDados
          testid="tabela-jobs"
          colunas={COLUNAS_JOBS}
          linhas={lista.data}
          chave={(j) => j.id}
          carregando={lista.isLoading}
          erro={lista.error}
          aoTentarDeNovo={() => void lista.refetch()}
          vazio="Nenhuma tarefa ainda."
        />
      </Card>
    </Stack>
  );
}
