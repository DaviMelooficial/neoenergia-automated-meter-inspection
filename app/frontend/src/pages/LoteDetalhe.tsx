import {
  Alert,
  Anchor,
  Button,
  Card,
  Center,
  Group,
  List,
  Loader,
  Modal,
  Progress,
  SimpleGrid,
  Stack,
  Table,
  Text,
  TextInput,
  Title,
} from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type ReactNode } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";

import { mensagemDeErro } from "../api/client";
import { operacao, rotuloFila, rotuloInconsistencia, type LoteDetalheOut } from "../api/servicos";
import { useAuth } from "../auth/AuthContext";
import { DialogoExportar } from "../components/DialogoExportar";
import { PRAZO, PROCESSAMENTO, dataDoLote, dataHora, emAndamento, numero, porcentagem } from "../components/lotes";
import { SeloStatus } from "../components/Status";

/** `lotes.contagens`: o resultado da ingestao (lotes antigos nao tem `sem_foto`). */
type Contagens = {
  leituras?: number;
  fotos?: number;
  fotos_orfas?: number;
  sem_foto?: number;
  quarentena_por_severidade?: Record<string, number>;
};

function Dado({ rotulo, valor, testid }: { rotulo: string; valor: ReactNode; testid?: string }) {
  return (
    <Group justify="space-between" gap="xs" wrap="nowrap">
      <Text size="sm" c="dimmed">
        {rotulo}
      </Text>
      <Text size="sm" fw={600} data-testid={testid}>
        {valor}
      </Text>
    </Group>
  );
}

/** O que o processamento do lote esta fazendo agora, em texto para o supervisor. */
function andamento(l: LoteDetalheOut): string | null {
  const job = l.ultimo_job;
  if (l.status_processamento === "recebido") return "Na fila para processar.";
  if (l.status_processamento === "processando") return "Lendo o CSV e as fotos.";
  if (job?.progresso && job.progresso.triagem_pendente > 0) {
    const p = job.progresso;
    return `Análise das fotos: ${numero(p.triagem_concluida)} de ${numero(p.total)}.`;
  }
  return null;
}

/** Reprocessar apaga o lote e o importa de novo dos arquivos: duas confirmacoes. */
function DialogoReprocessar({
  lote,
  aberto,
  aoFechar,
}: {
  lote: LoteDetalheOut;
  aberto: boolean;
  aoFechar: () => void;
}) {
  const qc = useQueryClient();
  const [etapa, setEtapa] = useState<1 | 2>(1);
  const [confirmacao, setConfirmacao] = useState("");
  const perdas = lote.perdas_reprocessamento;
  const fechar = () => {
    setEtapa(1);
    setConfirmacao("");
    aoFechar();
  };
  const reprocessar = useMutation({
    mutationFn: () => operacao.reprocessarLote(lote.nome),
    onSuccess: () => {
      notifications.show({ color: "green", message: "Reprocessamento iniciado." });
      void qc.invalidateQueries({ queryKey: ["lote", lote.id] });
      void qc.invalidateQueries({ queryKey: ["lotes"] });
      fechar();
    },
    onError: (e) => notifications.show({ color: "red", message: mensagemDeErro(e) }),
  });
  const falhou = lote.status_processamento === "falhou";

  return (
    <Modal opened={aberto} onClose={fechar} title={<Text fw={700}>{falhou ? "Tentar de novo" : "Reprocessar lote"}</Text>}>
      {!lote.pode_reprocessar ? (
        <Stack>
          <Alert color="red" role="alert" data-testid="reprocessar-recusado">
            Este lote já tem trabalho dos analistas e não pode ser reprocessado: reprocessar
            apagaria {numero(perdas.revisoes)} decisões, {numero(perdas.auditorias)} conferências de
            auditoria, {numero(perdas.rotulos)} rótulos e {numero(perdas.quarentena_resolvida)}{" "}
            registros de quarentena já resolvidos.
          </Alert>
          <Group justify="flex-end">
            <Button variant="default" onClick={fechar}>
              Fechar
            </Button>
          </Group>
        </Stack>
      ) : etapa === 1 ? (
        <Stack>
          <Text size="sm">
            {falhou
              ? "O lote será importado de novo a partir dos arquivos enviados."
              : "O lote será apagado e importado de novo a partir dos arquivos enviados. Isto se perde:"}
          </Text>
          {!falhou && (
            <List size="sm" data-testid="reprocessar-perdas">
              <List.Item>{numero(lote.total_leituras)} leituras com o histórico e as sugestões</List.Item>
              <List.Item>os registros de quarentena (nenhum foi resolvido ainda)</List.Item>
              <List.Item>nenhuma decisão de analista (o lote não tem nenhuma)</List.Item>
            </List>
          )}
          <Group justify="flex-end">
            <Button variant="default" onClick={fechar}>
              Cancelar
            </Button>
            <Button onClick={() => (falhou ? reprocessar.mutate() : setEtapa(2))} loading={reprocessar.isPending} data-testid="reprocessar-continuar">
              {falhou ? "Tentar de novo" : "Continuar"}
            </Button>
          </Group>
        </Stack>
      ) : (
        <Stack>
          <Text size="sm">
            Para confirmar, digite o nome do lote: <b>{lote.nome}</b>
          </Text>
          <TextInput
            aria-label="nome do lote"
            value={confirmacao}
            onChange={(e) => setConfirmacao(e.currentTarget.value)}
            data-testid="reprocessar-nome"
          />
          <Group justify="flex-end">
            <Button variant="default" onClick={fechar}>
              Cancelar
            </Button>
            <Button
              color="red"
              disabled={confirmacao.trim() !== lote.nome}
              loading={reprocessar.isPending}
              onClick={() => reprocessar.mutate()}
              data-testid="reprocessar-confirmar"
            >
              Reprocessar
            </Button>
          </Group>
        </Stack>
      )}
    </Modal>
  );
}

/** Descartar o lote cuja importacao falhou: apaga o registro e os arquivos para reenviar. */
function DialogoDescartar({
  lote,
  aberto,
  aoFechar,
}: {
  lote: LoteDetalheOut;
  aberto: boolean;
  aoFechar: () => void;
}) {
  const qc = useQueryClient();
  const navegar = useNavigate();
  const descartar = useMutation({
    mutationFn: () => operacao.descartarLote(lote.id),
    onSuccess: () => {
      notifications.show({ color: "green", message: `Lote ${lote.nome} descartado. Pode enviar de novo.` });
      void qc.invalidateQueries({ queryKey: ["lotes"] });
      navegar("/lotes");
    },
    onError: (e) => notifications.show({ color: "red", message: mensagemDeErro(e) }),
  });
  return (
    <Modal opened={aberto} onClose={aoFechar} title={<Text fw={700}>Descartar lote</Text>}>
      <Stack>
        <Text size="sm">
          O lote <b>{lote.nome}</b> e os arquivos enviados serão apagados. Depois disso, o mesmo lote
          pode ser enviado de novo, corrigido.
        </Text>
        <Group justify="flex-end">
          <Button variant="default" onClick={aoFechar}>
            Cancelar
          </Button>
          <Button color="red" loading={descartar.isPending} onClick={() => descartar.mutate()} data-testid="descartar-confirmar">
            Descartar
          </Button>
        </Group>
      </Stack>
    </Modal>
  );
}

/**
 * Detalhe do lote: processamento da importacao, contagens, andamento da fila, quarentena por
 * tipo (com link para a Quarentena filtrada) e exportacao. Admin: reprocessar e recalcular
 * sugestoes. Atualiza sozinho enquanto o lote processa.
 */
export function LoteDetalhe() {
  const { id } = useParams();
  const loteId = Number(id);
  const { temPapel } = useAuth();
  const admin = temPapel("admin");
  const qc = useQueryClient();
  const consulta = useQuery({
    queryKey: ["lote", loteId],
    queryFn: () => operacao.lote(loteId),
    enabled: Number.isFinite(loteId),
    refetchInterval: (q) => (q.state.data && emAndamento(q.state.data) ? 3000 : false),
  });
  const [exportar, setExportar] = useState(false);
  const [reprocessar, setReprocessar] = useState(false);
  const [recalcular, setRecalcular] = useState(false);
  const [descartar, setDescartar] = useState(false);
  const recalculo = useMutation({
    mutationFn: () => operacao.recalcularSugestoes(loteId),
    onSuccess: () => {
      notifications.show({ color: "green", message: "Recálculo das sugestões iniciado." });
      setRecalcular(false);
      void qc.invalidateQueries({ queryKey: ["lote", loteId] });
    },
    onError: (e) => notifications.show({ color: "red", message: mensagemDeErro(e) }),
  });

  if (consulta.isLoading) {
    return (
      <Center p="xl">
        <Loader aria-label="carregando o lote" />
      </Center>
    );
  }
  if (consulta.isError || !consulta.data) {
    return (
      <Alert color="red" role="alert">
        {mensagemDeErro(consulta.error, "não foi possível carregar o lote")}
      </Alert>
    );
  }
  const l = consulta.data;
  const proc = PROCESSAMENTO[l.status_processamento ?? "concluido"];
  const pz = PRAZO[l.prazo?.status ?? "sem_pendencia"];
  const c = (l.contagens ?? {}) as Contagens;
  const sev = c.quarentena_por_severidade ?? {};
  const texto = andamento(l);
  const progresso = l.ultimo_job?.progresso;

  return (
    <Stack>
      <Anchor component={Link} to="/lotes" size="sm">
        ← Lotes
      </Anchor>
      <Group justify="space-between" align="flex-end">
        <div>
          <Text className="k-kicker">Lote</Text>
          <Title order={2} className="k-titulo" ff="monospace">
            {l.nome}
          </Title>
        </div>
        <Group>
          <Button component={Link} to={`/fila?lote=${encodeURIComponent(l.nome)}`} variant="default">
            Abrir na Fila
          </Button>
          <Button variant="default" onClick={() => setExportar(true)} data-testid="exportar-lote">
            Exportar decisões
          </Button>
          {admin && (
            <>
              <Button variant="default" onClick={() => setRecalcular(true)} disabled={l.status_processamento !== "concluido"}>
                Recalcular sugestões
              </Button>
              <Button
                color={l.status_processamento === "falhou" ? undefined : "red"}
                variant={l.status_processamento === "falhou" ? "filled" : "light"}
                onClick={() => setReprocessar(true)}
                disabled={!l.arquivos_no_servidor || emAndamento(l)}
                title={!l.arquivos_no_servidor ? "os arquivos do lote não estão no servidor" : undefined}
                data-testid="btn-reprocessar"
              >
                {l.status_processamento === "falhou" ? "Tentar de novo" : "Reprocessar"}
              </Button>
              {l.status_processamento === "falhou" && (
                <Button color="red" variant="light" onClick={() => setDescartar(true)} data-testid="btn-descartar">
                  Descartar lote
                </Button>
              )}
            </>
          )}
        </Group>
      </Group>

      {l.status_processamento === "falhou" && (
        <Alert color="red" role="alert" title="A importação falhou" data-testid="erro-lote">
          {l.erro_resumido ?? "sem detalhe"}
        </Alert>
      )}
      {texto && (
        <Card withBorder p="md" data-testid="andamento">
          <Text size="sm" mb={6}>
            {texto}
          </Text>
          {progresso && progresso.total > 0 && (
            <Progress value={(progresso.triagem_concluida / progresso.total) * 100} animated />
          )}
        </Card>
      )}

      <SimpleGrid cols={{ base: 1, md: 3 }}>
        <Card withBorder className="k-card" p="md">
          <Text className="k-kicker" mb="xs">
            Importação
          </Text>
          <Stack gap={6}>
            <Dado rotulo="Situação" valor={<SeloStatus estado={proc.estado} rotulo={proc.rotulo} />} />
            <Dado rotulo="Extração" valor={dataDoLote(l.data_extracao)} />
            <Dado rotulo="Importado por" valor={l.importado_por_nome ?? "—"} />
            <Dado rotulo="Importado em" valor={dataHora(l.importado_em ?? l.ingerido_em)} />
            <Dado rotulo="Arquivo" valor={l.csv_nome} />
          </Stack>
        </Card>
        <Card withBorder className="k-card" p="md">
          <Text className="k-kicker" mb="xs">
            Conteúdo
          </Text>
          <Stack gap={6}>
            <Dado rotulo="Leituras" valor={numero(c.leituras ?? l.total_leituras)} testid="cont-leituras" />
            <Dado rotulo="Fotos" valor={numero(c.fotos ?? l.total_fotos_disco)} />
            <Dado rotulo="Leituras sem foto" valor={c.sem_foto === undefined ? "—" : numero(c.sem_foto)} />
            <Dado rotulo="Fotos sem registro" valor={numero(c.fotos_orfas)} />
            <Dado rotulo="Quarentena bloqueante" valor={numero(sev.bloqueante)} testid="cont-bloqueante" />
            <Dado rotulo="Quarentena informativa" valor={numero(sev.informativo)} />
          </Stack>
        </Card>
        <Card withBorder className="k-card" p="md">
          <Text className="k-kicker" mb="xs">
            Andamento
          </Text>
          <Stack gap={6}>
            <Dado rotulo="Decididas" valor={`${numero(l.decididas)} (${porcentagem(l.pct_concluido)})`} testid="cont-decididas" />
            <Progress value={(l.pct_concluido ?? 0) * 100} size="sm" aria-hidden />
            {Object.entries(l.pendentes_por_fila ?? {}).map(([fila, n]) => (
              <Dado
                key={fila}
                rotulo={`Pendentes: ${fila === "outras" ? "Outras" : rotuloFila(fila as never)}`}
                valor={numero(n)}
              />
            ))}
            {l.em_processamento ? <Dado rotulo="Em análise pela máquina" valor={numero(l.em_processamento)} /> : null}
            <Dado
              rotulo="Prazo (D+1)"
              valor={l.status_processamento === "concluido" ? <SeloStatus estado={pz.estado} rotulo={pz.rotulo} /> : "—"}
            />
            {l.prazo?.prazo_em && <Dado rotulo="Vence em" valor={dataHora(l.prazo.prazo_em)} />}
          </Stack>
        </Card>
      </SimpleGrid>

      <Card withBorder className="k-card" p={0}>
        <Text className="k-kicker" p="md" pb={0}>
          Quarentena por tipo
        </Text>
        <Table verticalSpacing="xs" horizontalSpacing="md" data-testid="quarentena-lote">
          <Table.Thead>
            <Table.Tr>
              <Table.Th>Tipo</Table.Th>
              <Table.Th>Severidade</Table.Th>
              <Table.Th>Pendentes</Table.Th>
              <Table.Th>Resolvidos</Table.Th>
              <Table.Th />
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {l.quarentena?.map((q) => (
              <Table.Tr key={`${q.tipo}-${q.severidade}`}>
                <Table.Td>{rotuloInconsistencia(q.tipo)}</Table.Td>
                <Table.Td>{q.severidade === "bloqueante" ? "bloqueante" : "informativa"}</Table.Td>
                <Table.Td>{numero(q.pendentes)}</Table.Td>
                <Table.Td>{numero(q.resolvidos)}</Table.Td>
                <Table.Td>
                  <Anchor
                    component={Link}
                    size="sm"
                    to={`/quarentena?${new URLSearchParams({ lote: l.nome, tipo: q.tipo, severidade: q.severidade })}`}
                  >
                    Ver na Quarentena
                  </Anchor>
                </Table.Td>
              </Table.Tr>
            ))}
            {(l.quarentena?.length ?? 0) === 0 && (
              <Table.Tr>
                <Table.Td colSpan={5}>
                  <Text size="sm" c="dimmed">
                    Nenhum registro em quarentena neste lote.
                  </Text>
                </Table.Td>
              </Table.Tr>
            )}
          </Table.Tbody>
        </Table>
      </Card>

      <DialogoExportar aberto={exportar} aoFechar={() => setExportar(false)} lote={l.nome} />
      {admin && <DialogoReprocessar lote={l} aberto={reprocessar} aoFechar={() => setReprocessar(false)} />}
      {admin && <DialogoDescartar lote={l} aberto={descartar} aoFechar={() => setDescartar(false)} />}
      <Modal opened={recalcular} onClose={() => setRecalcular(false)} title={<Text fw={700}>Recalcular sugestões</Text>}>
        <Stack>
          <Text size="sm">
            A máquina refaz a sugestão de fila das leituras pendentes deste lote, sem abrir as
            fotos de novo. Nenhuma decisão é tomada nem desfeita.
          </Text>
          <Group justify="flex-end">
            <Button variant="default" onClick={() => setRecalcular(false)}>
              Cancelar
            </Button>
            <Button onClick={() => recalculo.mutate()} loading={recalculo.isPending} data-testid="recalcular-confirmar">
              Recalcular
            </Button>
          </Group>
        </Stack>
      </Modal>
    </Stack>
  );
}
