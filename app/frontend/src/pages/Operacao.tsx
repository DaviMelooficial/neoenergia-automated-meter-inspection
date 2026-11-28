import {
  ActionIcon,
  Alert,
  Badge,
  Card,
  Center,
  Grid,
  Group,
  Loader,
  Popover,
  Progress,
  SegmentedControl,
  SimpleGrid,
  Stack,
  Table,
  Text,
  Title,
} from "@mantine/core";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useState, type ReactNode } from "react";

import { mensagemDeErro } from "../api/client";
import {
  painel,
  rotuloFila,
  rotuloMotivo,
  type PainelOperacao,
  type PeriodoPainel,
} from "../api/servicos";
import { BarrasOrdenadas, ColunasPorDia, GraficoOuTabela } from "../components/GraficosOperacao";
import { SeloStatus } from "../components/Status";

const PERIODOS: { value: PeriodoPainel; label: string }[] = [
  { value: "hoje", label: "Hoje" },
  { value: "7d", label: "7 dias" },
  { value: "30d", label: "30 dias" },
];

const num = (v: number) => v.toLocaleString("pt-BR");
const dec = (v: number, casas = 1) =>
  v.toLocaleString("pt-BR", { minimumFractionDigits: casas, maximumFractionDigits: casas });

/** Horas com uma casa; abaixo de 1 h, em minutos; abaixo de 1 min, em segundos. */
export function formatarHoras(h: number): string {
  if (Math.abs(h) >= 1) return `${dec(h)} h`;
  if (Math.abs(h) * 60 >= 1) return `${num(Math.round(h * 60))} min`;
  return `${num(Math.round(h * 3600))} s`;
}

/** Unidade do grafico por dia, escolhida pelo maior valor: o eixo inteiro fala uma so. */
function unidadeDoGrafico(horas: number[]): { fator: number; sufixo: string } {
  const max = Math.max(0, ...horas.map(Math.abs));
  if (max >= 1) return { fator: 1, sufixo: "h" };
  if (max * 60 >= 1) return { fator: 60, sufixo: "min" };
  return { fator: 3600, sufixo: "s" };
}

const diaCurto = (iso: string) => {
  const [, m, d] = iso.split("-");
  return `${d}/${m}`;
};
const diaLongo = (iso: string) =>
  new Date(`${iso}T12:00:00`).toLocaleDateString("pt-BR", { weekday: "short", day: "2-digit", month: "2-digit" });

/** O prazo vem como o instante em que vence (00:00 do dia D+2); mostra o ultimo minuto do D+1. */
const ultimoMinuto = (iso: string) => new Date(new Date(iso).getTime() - 60_000).toISOString();

const dataHora = (iso: string) =>
  new Date(iso).toLocaleString("pt-BR", {
    day: "2-digit",
    month: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    timeZone: "America/Recife",
  });

function Bloco({ titulo, extra, children, testid }: { titulo: string; extra?: ReactNode; children: ReactNode; testid?: string }) {
  return (
    <Card withBorder className="k-card" padding="lg" h="100%" data-testid={testid}>
      <Group justify="space-between" mb="sm" wrap="nowrap" align="flex-start">
        <Text className="k-kicker">{titulo}</Text>
        {extra}
      </Group>
      {children}
    </Card>
  );
}

function Info({ rotulo, children }: { rotulo: string; children: ReactNode }) {
  return (
    <Popover width={320} position="bottom-end" withArrow shadow="md">
      <Popover.Target>
        <ActionIcon variant="outline" color="gray" size="sm" radius="xl" aria-label={rotulo}>
          <span aria-hidden="true" style={{ fontSize: 12, fontWeight: 700, fontFamily: "Georgia, serif" }}>
            i
          </span>
        </ActionIcon>
      </Popover.Target>
      <Popover.Dropdown>
        <Text size="sm">{children}</Text>
      </Popover.Dropdown>
    </Popover>
  );
}

function HorasEconomizadas({ p }: { p: PainelOperacao }) {
  const h = p.horas_economizadas;
  const unidade = unidadeDoGrafico(h.por_dia.map((d) => d.horas));
  const pontos = h.por_dia.map((d) => ({
    rotulo: diaCurto(d.dia),
    detalhe: diaLongo(d.dia),
    valor: d.horas * unidade.fator,
  }));
  const eixo = (v: number) =>
    v === 0 ? "0" : `${v.toLocaleString("pt-BR", { maximumFractionDigits: 1 })} ${unidade.sufixo}`;
  const semDado = h.horas == null;
  return (
    <Bloco
      titulo="Horas economizadas"
      testid="bloco-horas"
      extra={
        <Info rotulo="como as horas são calculadas">
          Para cada foto decidida em lote: o tempo médio de decidir uma a uma na mesma fila menos o
          tempo por foto no lote, os dois medidos no sistema.
        </Info>
      }
    >
      <Grid gutter="xl" align="flex-end">
        <Grid.Col span={{ base: 12, md: p.periodo === "hoje" ? 12 : 4 }}>
          <Stack gap={6}>
            <div className="k-heroi" data-testid="horas-economizadas">
              {semDado ? "—" : formatarHoras(h.horas!)}
            </div>
            <Text size="sm" c="dimmed">
              {semDado
                ? "Ainda não há fotos decididas em lote com tempo medido neste período."
                : `em ${num(h.fotos_contadas)} foto${h.fotos_contadas === 1 ? "" : "s"} decidida${h.fotos_contadas === 1 ? "" : "s"} em lote`}
            </Text>
            {h.fotos_sem_medicao + h.fotos_sem_referencia > 0 && (
              <Text size="xs" c="dimmed" data-testid="fora-da-conta">
                {num(h.fotos_sem_medicao + h.fotos_sem_referencia)} foto
                {h.fotos_sem_medicao + h.fotos_sem_referencia === 1 ? "" : "s"} em lote sem tempo medido
                {h.fotos_sem_referencia > 0 ? " ou sem referência" : ""} ficaram fora da conta
              </Text>
            )}
            {h.referencia_inicial && (
              <Popover width={320} position="bottom-start" withArrow shadow="md">
                <Popover.Target>
                  <Badge
                    variant="outline"
                    color="gray"
                    tt="none"
                    w="fit-content"
                    style={{ cursor: "pointer" }}
                    data-testid="referencia-inicial"
                  >
                    referência inicial
                  </Badge>
                </Popover.Target>
                <Popover.Dropdown>
                  <Text size="sm">
                    Enquanto uma fila tem menos de {h.min_amostras_unitarias} decisões uma a uma medidas, o
                    tempo de referência é o medido no nosso rotulador: sem display 1,7 s, ilegível 6,1 s,
                    legível 7,9 s por foto.
                  </Text>
                </Popover.Dropdown>
              </Popover>
            )}
          </Stack>
        </Grid.Col>
        {p.periodo !== "hoje" && (
          <Grid.Col span={{ base: 12, md: 8 }}>
            <Text size="xs" c="dimmed" mb={4}>
              Horas economizadas por dia
            </Text>
            <GraficoOuTabela
              rotulo="horas-por-dia"
              grafico={<ColunasPorDia pontos={pontos} formato={eixo} titulo="horas economizadas por dia" />}
              colunas={["Dia", "Horas economizadas"]}
              linhas={h.por_dia.map((d) => [diaLongo(d.dia), formatarHoras(d.horas)])}
            />
          </Grid.Col>
        )}
      </Grid>
    </Bloco>
  );
}

function Numero({ titulo, valor, sub, testid, extra }: { titulo: string; valor: ReactNode; sub?: ReactNode; testid?: string; extra?: ReactNode }) {
  return (
    <Bloco titulo={titulo} testid={testid} extra={extra}>
      <div className="k-valor">{valor}</div>
      {sub && (
        <Text size="sm" c="dimmed" mt={4}>
          {sub}
        </Text>
      )}
    </Bloco>
  );
}

function Prazo({ p }: { p: PainelOperacao["prazo"] }) {
  if (p.status === "sem_pendencia") {
    return (
      <Bloco titulo="Prazo D+1" testid="bloco-prazo">
        <SeloStatus estado="ok" rotulo="em dia" />
        <Text size="sm" c="dimmed" mt="sm">
          Nenhum lote com pendência.
        </Text>
      </Bloco>
    );
  }
  const rotulo = { ok: "no prazo", atencao: "vence em breve", atrasado: "atrasado" }[p.status];
  const dias = (p.idade_horas ?? 0) / 24;
  const idade = dias >= 1 ? `${num(Math.floor(dias))} dia${Math.floor(dias) === 1 ? "" : "s"}` : `${num(Math.floor(p.idade_horas ?? 0))} h`;
  return (
    <Bloco titulo="Prazo D+1" testid="bloco-prazo">
      <SeloStatus estado={p.status} rotulo={rotulo} />
      <Text size="sm" mt="sm">
        Lote mais antigo pendente: <b>{(p.lote ?? "").replace("PSP_EXTRATLEITIMPL_", "")}</b>, há {idade}
      </Text>
      <Text size="sm" c="dimmed">
        {num(p.pendentes_no_lote)} pendentes · prazo até {p.prazo_em ? dataHora(ultimoMinuto(p.prazo_em)) : "—"}
        {p.lotes_atrasados > 0 && ` · ${num(p.lotes_atrasados)} de ${num(p.lotes_pendentes)} lotes atrasados`}
      </Text>
    </Bloco>
  );
}

function Pendencias({ p }: { p: PainelOperacao["pendencias"] }) {
  const total = p.reduce((s, x) => s + x.total, 0);
  return (
    <Bloco titulo="Pendências por fila" testid="bloco-pendencias">
      <div className="k-valor">{num(total)}</div>
      <Text size="sm" c="dimmed" mb="md">
        fotos para decidir agora
      </Text>
      <GraficoOuTabela
        rotulo="pendencias"
        grafico={
          <BarrasOrdenadas
            titulo="pendências por fila"
            itens={[...p].sort((a, b) => b.total - a.total).map((x) => ({ rotulo: rotuloFila(x.fila), valor: x.total }))}
          />
        }
        colunas={["Fila", "Pendentes"]}
        linhas={p.map((x) => [rotuloFila(x.fila), num(x.total)])}
      />
    </Bloco>
  );
}

function Reprovacoes({ p }: { p: PainelOperacao["reprovacoes_por_motivo"] }) {
  const total = p.reduce((s, x) => s + x.total, 0);
  return (
    <Bloco titulo="Reprovações por motivo" testid="bloco-reprovacoes">
      <div className="k-valor">{num(total)}</div>
      <Text size="sm" c="dimmed" mb="md">
        fotos reprovadas no período
      </Text>
      {p.length === 0 ? (
        <Text size="sm" c="dimmed">
          Nenhuma reprovação no período.
        </Text>
      ) : (
        <GraficoOuTabela
          rotulo="reprovacoes"
          grafico={
            <BarrasOrdenadas
              titulo="reprovações por motivo"
              itens={p.map((x) => ({ rotulo: rotuloMotivo(x.motivo), valor: x.total }))}
            />
          }
          colunas={["Motivo", "Reprovações"]}
          linhas={p.map((x) => [rotuloMotivo(x.motivo), num(x.total)])}
        />
      )}
    </Bloco>
  );
}

function RitmoEquipe({ r }: { r: PainelOperacao["ritmo"] }) {
  const max = Math.max(1, ...r.por_analista.map((a) => a.fotos_por_hora ?? 0));
  return (
    <Bloco titulo="Ritmo por analista" testid="bloco-ritmo-equipe">
      {r.por_analista.length === 0 ? (
        <Text size="sm" c="dimmed">
          Nenhuma decisão no período.
        </Text>
      ) : (
        <Table verticalSpacing="xs" fz="sm">
          <Table.Thead>
            <Table.Tr>
              <Table.Th>Analista</Table.Th>
              <Table.Th ta="right">Fotos decididas</Table.Th>
              <Table.Th ta="right">Fotos por hora</Table.Th>
              <Table.Th w="35%" />
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {r.por_analista.map((a) => (
              <Table.Tr key={a.usuario_id}>
                <Table.Td>{a.nome}</Table.Td>
                <Table.Td ta="right" style={{ fontVariantNumeric: "tabular-nums" }}>
                  {num(a.decididas)}
                </Table.Td>
                <Table.Td ta="right" fw={600} style={{ fontVariantNumeric: "tabular-nums" }}>
                  {a.fotos_por_hora == null ? "—" : num(Math.round(a.fotos_por_hora))}
                </Table.Td>
                <Table.Td>
                  {a.fotos_por_hora != null && (
                    <Progress
                      value={(a.fotos_por_hora / max) * 100}
                      size="sm"
                      color="var(--viz-serie-1)"
                      aria-label={`${a.nome}: ${Math.round(a.fotos_por_hora)} fotos por hora`}
                    />
                  )}
                </Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      )}
    </Bloco>
  );
}

/** Painel de operacao (supervisor e acima): o ganho em horas e o andamento da fila. */
export function Operacao() {
  const [periodo, setPeriodo] = useState<PeriodoPainel>("7d");
  const q = useQuery({
    queryKey: ["painel-operacao", periodo],
    queryFn: () => painel.operacao(periodo),
    placeholderData: keepPreviousData,
    refetchInterval: 60_000,
  });
  const p = q.data;

  return (
    <Stack gap="lg">
      <Group justify="space-between" align="flex-end" wrap="wrap">
        <div>
          <Text className="k-kicker">Neoenergia Pernambuco</Text>
          <Title order={1} className="k-titulo">
            Operação
          </Title>
        </div>
        <SegmentedControl
          aria-label="período"
          value={periodo}
          onChange={(v) => setPeriodo(v as PeriodoPainel)}
          data={PERIODOS}
          data-testid="periodo"
        />
      </Group>

      {q.isError && (
        <Alert color="red" role="alert" title="Não foi possível carregar o painel">
          {mensagemDeErro(q.error, "erro ao carregar o painel")}
        </Alert>
      )}

      {q.isLoading ? (
        <Center p="xl">
          <Loader aria-label="carregando o painel" />
        </Center>
      ) : (
        p && (
          // refetch (troca de periodo): mantem o painel anterior esmaecido, sem piscar
          <Stack gap="lg" style={{ opacity: q.isFetching && q.isPlaceholderData ? 0.55 : 1, transition: "opacity 150ms" }}>
            <HorasEconomizadas p={p} />

            <SimpleGrid cols={{ base: 1, sm: 2, lg: 4 }} spacing="lg">
              <Numero
                titulo="Fotos decididas"
                testid="bloco-decididas"
                valor={num(p.decididas.total)}
                sub={`${num(p.decididas.em_lote)} em lote · ${num(p.decididas.uma_a_uma)} uma a uma`}
              />
              <Numero
                titulo="Ritmo"
                testid="bloco-ritmo"
                valor={p.ritmo.fotos_por_hora == null ? "—" : `${num(Math.round(p.ritmo.fotos_por_hora))} fotos/h`}
                sub="da equipe, no tempo de tela medido"
              />
              <Numero
                titulo="O sistema acertou a fila"
                testid="bloco-acerto"
                valor={p.acerto_da_fila.taxa == null ? "—" : `${num(Math.round(p.acerto_da_fila.taxa * 100))}%`}
                sub={
                  p.acerto_da_fila.total
                    ? `o analista concordou em ${num(p.acerto_da_fila.concordou)} de ${num(p.acerto_da_fila.total)} fotos decididas uma a uma`
                    : "sem decisões uma a uma em Sugere reprovar ou Confirmar leitura"
                }
                extra={
                  <Info rotulo="o que é o acerto da fila">
                    Nas fotos decididas uma a uma: quantas vezes o analista reprovou o que estava em
                    “Sugere reprovar” ou aprovou o que estava em “Confirmar leitura”.
                  </Info>
                }
              />
              <Prazo p={p.prazo} />
            </SimpleGrid>

            <SimpleGrid cols={{ base: 1, md: 2 }} spacing="lg">
              <Pendencias p={p.pendencias} />
              <Reprovacoes p={p.reprovacoes_por_motivo} />
            </SimpleGrid>

            <RitmoEquipe r={p.ritmo} />
          </Stack>
        )
      )}
    </Stack>
  );
}
