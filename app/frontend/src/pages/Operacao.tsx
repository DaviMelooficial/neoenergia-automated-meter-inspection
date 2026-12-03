import {
  ActionIcon,
  Alert,
  Badge,
  Button,
  Card,
  Center,
  Grid,
  Group,
  Loader,
  Menu,
  Popover,
  Progress,
  SegmentedControl,
  SimpleGrid,
  Stack,
  Table,
  Text,
  TextInput,
  Title,
  UnstyledButton,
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
import { baixarCsv } from "../components/csv";
import { hojeRecife } from "../components/formato";
import { BarrasOrdenadas, ColunasPorDia, GraficoOuTabela } from "../components/GraficosOperacao";
import { SeloStatus } from "../components/Status";
import { CLIENTE } from "../config";

const PERIODOS: { value: PeriodoPainel; label: string }[] = [
  { value: "hoje", label: "Hoje" },
  { value: "7d", label: "7 dias" },
  { value: "30d", label: "30 dias" },
  { value: "personalizado", label: "Período" },
];

const diasAtras = (n: number) => hojeRecife(new Date(Date.now() - n * 86_400_000));

/** As tabelas do painel em CSV (no padrao das exportacoes: `;`, BOM, protecao de formula). */
function exportar(p: PainelOperacao, tabela: "ritmo" | "motivos" | "pendencias" | "horas") {
  const sufixo = `${p.de.slice(0, 10)}_${p.ate.slice(0, 10)}`;
  if (tabela === "ritmo") {
    baixarCsv(
      `ritmo_por_analista_${sufixo}.csv`,
      ["Analista", "Fotos decididas", "Com tempo medido", "Horas de tela", "Fotos por hora de tela"],
      p.ritmo.por_analista.map((a) => [
        a.nome,
        a.decididas,
        a.fotos_medidas,
        Number(a.horas_medidas.toFixed(2)),
        a.fotos_por_hora == null ? null : Math.round(a.fotos_por_hora),
      ]),
    );
  } else if (tabela === "motivos") {
    baixarCsv(
      `reprovacoes_por_motivo_${sufixo}.csv`,
      ["Motivo", "Reprovações"],
      p.reprovacoes_por_motivo.map((m) => [rotuloMotivo(m.motivo), m.total]),
    );
  } else if (tabela === "pendencias") {
    baixarCsv(
      `pendencias_por_fila_${hojeRecife()}.csv`,
      ["Fila", "Pendentes"],
      p.pendencias.map((x) => [rotuloFila(x.fila), x.total]),
    );
  } else {
    baixarCsv(
      `horas_economizadas_por_dia_${sufixo}.csv`,
      ["Dia", "Horas economizadas"],
      p.horas_economizadas.por_dia.map((d) => [d.dia.split("-").reverse().join("/"), Number(d.horas.toFixed(2))]),
    );
  }
}

const num = (v: number) => v.toLocaleString("pt-BR");
const dec = (v: number, casas = 1) =>
  v.toLocaleString("pt-BR", { minimumFractionDigits: casas, maximumFractionDigits: casas });

/** Minutos abaixo de 1 h ("menos de 1 min" quando nao chega a um), horas com uma casa a
 * partir dai. Sinal preservado. */
export function formatarHoras(h: number): string {
  const sinal = h < 0 ? "-" : "";
  const a = Math.abs(h);
  if (a >= 1) return `${sinal}${dec(a)} h`;
  const min = Math.round(a * 60);
  if (min === 0) return a > 0 ? `${sinal}menos de 1 min` : "0 min";
  return `${sinal}${num(min)} min`;
}

/** Unidade do eixo, escolhida pelo maior valor: minutos abaixo de 1 h, horas acima. */
function unidadeDoGrafico(horas: number[]): { fator: number; sufixo: string; casas: number } {
  const max = Math.max(0, ...horas.map(Math.abs));
  if (max >= 1) return { fator: 1, sufixo: "h", casas: 1 };
  // menos de 1 min no maior dia: duas casas, para os ticks do eixo nao se repetirem
  return { fator: 60, sufixo: "min", casas: max * 60 < 1 ? 2 : 1 };
}

const segundos = (s: number) => `${s.toLocaleString("pt-BR", { maximumFractionDigits: 2 })} s`;
const ROTULO_TIPO: Record<string, string> = {
  sem_display: "sem display",
  ilegivel: "ilegível",
  legivel: "legível",
};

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
    v === 0 ? "0" : `${v.toLocaleString("pt-BR", { maximumFractionDigits: unidade.casas })} ${unidade.sufixo}`;
  const semDado = h.horas == null;
  const semGanho = !semDado && h.horas! <= 0;
  const ref = h.referencia;
  const tabelaRef = Object.entries(ref.segundos)
    .map(([t, v]) => `${ROTULO_TIPO[t] ?? t} ${segundos(v)}`)
    .join("; ");
  return (
    <Bloco
      titulo="Horas economizadas"
      testid="bloco-horas"
      extra={
        <Info rotulo="como as horas são calculadas">
          Por foto resolvida com tempo medido: a referência do tipo da foto menos o tempo de tela ativa
          gasto nela no sistema, uma a uma ou em lote.{" "}
          {ref.provisoria
            ? `Referência provisória até o piloto: mediana do rotulador manual (${tabelaRef}).`
            : `Referência: ${ref.origem} (${tabelaRef}).`}
        </Info>
      }
    >
      <Grid gutter="xl" align="flex-start">
        <Grid.Col span={{ base: 12, md: p.periodo === "hoje" ? 12 : 4 }}>
          <Stack gap={6}>
            <div className="k-heroi" data-testid="horas-economizadas">
              {semDado ? "—" : semGanho ? "Sem ganho" : formatarHoras(h.horas!)}
            </div>
            <Text size="sm" c="dimmed" data-testid="horas-contexto">
              {semDado
                ? "Ainda não há fotos resolvidas com tempo medido neste período."
                : semGanho
                  ? `sem ganho no período: o sistema levou ${formatarHoras(-h.horas!)} a mais que a referência`
                  : ref.provisoria
                    ? "economizadas frente à referência provisória (rotulador manual)"
                    : "economizadas frente ao processo antigo no período"}
            </Text>
            <Text size="sm" data-testid="cobertura">
              {num(h.fotos_medidas)} de {num(h.fotos_com_tipo)} fotos resolvidas com tempo medido
            </Text>
            {h.fotos_sem_tipo > 0 && (
              <Text size="xs" c="dimmed" data-testid="fora-da-conta">
                {num(h.fotos_sem_tipo)} sem foto ou sem tipo ficaram fora da conta
              </Text>
            )}
            {ref.provisoria && (
              <Popover width={320} position="bottom-start" withArrow shadow="md">
                <Popover.Target>
                  <UnstyledButton
                    aria-label="referência provisória (rotulador manual): detalhes"
                    data-testid="referencia-provisoria"
                    w="fit-content"
                    style={{ borderRadius: 999 }}
                  >
                    <Badge variant="outline" color="gray" tt="none" style={{ cursor: "pointer" }}>
                      referência provisória (rotulador manual)
                    </Badge>
                  </UnstyledButton>
                </Popover.Target>
                <Popover.Dropdown>
                  <Text size="sm">
                    Enquanto o tempo do processo antigo da Neoenergia não é medido no piloto, a referência é
                    provisória ({ref.origem}): {tabelaRef} por foto.
                  </Text>
                </Popover.Dropdown>
              </Popover>
            )}
          </Stack>
        </Grid.Col>
        {p.periodo !== "hoje" && (
          <Grid.Col span={{ base: 12, md: 8 }}>
            <Text size="xs" c="dimmed" mb={4}>
              Por dia ({unidade.sufixo === "h" ? "horas" : "minutos"})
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
  const info = (
    <Info rotulo="como o prazo é contado">
      D+1 contado da data de extração do lote: vence no fim do dia seguinte. É uma hipótese a confirmar
      com a Neoenergia.
    </Info>
  );
  const semData =
    p.lotes_sem_data > 0 ? (
      <Text size="sm" c="dimmed" data-testid="lotes-sem-data">
        {num(p.lotes_sem_data)} lote{p.lotes_sem_data === 1 ? "" : "s"} sem data de extração
      </Text>
    ) : null;
  if (p.status === "sem_pendencia") {
    return (
      <Bloco titulo="Prazo D+1" testid="bloco-prazo" extra={info}>
        <SeloStatus estado="ok" rotulo="em dia" />
        <Text size="sm" c="dimmed" mt="sm">
          Nenhum lote com pendência.
        </Text>
      </Bloco>
    );
  }
  if (p.status === "sem_data") {
    return (
      <Bloco titulo="Prazo D+1" testid="bloco-prazo" extra={info}>
        <SeloStatus estado="indefinido" rotulo="sem data de extração" />
        <Text size="sm" c="dimmed" mt="sm">
          Os lotes pendentes não têm data de extração: o prazo não pode ser calculado.
        </Text>
        {semData}
      </Bloco>
    );
  }
  const rotulo = { ok: "no prazo", atencao: "vence em breve", atrasado: "atrasado" }[p.status];
  const dias = (p.idade_horas ?? 0) / 24;
  const idade =
    dias >= 1
      ? `${num(Math.floor(dias))} dia${Math.floor(dias) === 1 ? "" : "s"}`
      : `${num(Math.floor(p.idade_horas ?? 0))} h`;
  return (
    <Bloco titulo="Prazo D+1" testid="bloco-prazo" extra={info}>
      <SeloStatus estado={p.status} rotulo={rotulo} />
      <Text size="sm" mt="sm">
        Lote mais antigo pendente: <b>{(p.lote ?? "").replace("PSP_EXTRATLEITIMPL_", "")}</b>, há {idade}
      </Text>
      <Text size="sm" c="dimmed">
        {num(p.pendentes_no_lote)} pendentes · prazo até {p.prazo_em ? dataHora(ultimoMinuto(p.prazo_em)) : "—"}
        {p.lotes_atrasados > 0 && ` · ${num(p.lotes_atrasados)} de ${num(p.lotes_pendentes)} lotes atrasados`}
      </Text>
      {semData}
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
              <Table.Th ta="right">Com tempo medido</Table.Th>
              <Table.Th ta="right">Fotos por hora de tela</Table.Th>
              <Table.Th w="30%" />
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {r.por_analista.map((a) => (
              <Table.Tr key={a.usuario_id}>
                <Table.Td>{a.nome}</Table.Td>
                <Table.Td ta="right" style={{ fontVariantNumeric: "tabular-nums" }}>
                  {num(a.decididas)}
                </Table.Td>
                <Table.Td ta="right" style={{ fontVariantNumeric: "tabular-nums" }}>
                  {num(a.fotos_medidas)}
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
                      aria-label={`${a.nome}: ${Math.round(a.fotos_por_hora)} fotos por hora de tela`}
                    />
                  )}
                </Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      )}
      <Text size="xs" c="dimmed" mt="xs">
        Fotos por hora de tela: só as fotos com tempo medido, sobre o tempo de tela ativo nelas. Não é hora
        trabalhada.
      </Text>
    </Bloco>
  );
}

function Concordancia({ a }: { a: PainelOperacao["acerto_da_fila"] }) {
  const pct = (x: number | null) => (x == null ? "—" : `${num(Math.round(x * 100))}%`);
  return (
    <Bloco
      titulo="Concordância com a fila sugerida (decisões uma a uma)"
      testid="bloco-acerto"
      extra={
        <Info rotulo="o que é a concordância">
          Nas fotos decididas uma a uma: quantas vezes o analista reprovou o que estava em “Sugere
          reprovar” ou aprovou o que estava em “Confirmar leitura”. Abaixo de {a.min_amostras} decisões, poucos
          dados para a taxa.
        </Info>
      }
    >
      <div className="k-valor">{a.total >= a.min_amostras ? pct(a.taxa) : "poucos dados"}</div>
      <Text size="sm" c="dimmed" mt={4}>
        {num(a.concordou)} de {num(a.total)} decisões
      </Text>
      <Stack gap={2} mt="xs">
        {a.por_fila.map((f) => (
          <Text key={f.fila} size="sm" data-testid={`concordancia-${f.fila}`}>
            {rotuloFila(f.fila)}: {f.total >= a.min_amostras ? pct(f.taxa) : "poucos dados"}{" "}
            <Text span size="sm" c="dimmed">
              (n = {num(f.total)})
            </Text>
          </Text>
        ))}
      </Stack>
    </Bloco>
  );
}

/** Painel de operacao (supervisor e acima): o ganho em horas e o andamento da fila. */
export function Operacao() {
  const [periodo, setPeriodo] = useState<PeriodoPainel>("7d");
  const [de, setDe] = useState(() => diasAtras(6));
  const [ate, setAte] = useState(() => hojeRecife());
  const personalizado = periodo === "personalizado";
  const intervaloValido = !personalizado || (Boolean(de) && Boolean(ate) && de <= ate);
  const q = useQuery({
    queryKey: ["painel-operacao", periodo, personalizado ? de : null, personalizado ? ate : null],
    queryFn: () => painel.operacao(periodo, personalizado ? { de, ate } : {}),
    enabled: intervaloValido,
    placeholderData: keepPreviousData,
    refetchInterval: 60_000,
  });
  const p = q.data;

  return (
    <Stack gap="lg">
      <Group justify="space-between" align="flex-end" wrap="wrap">
        <div>
          <Text className="k-kicker">{CLIENTE.nome}</Text>
          <Title order={1} className="k-titulo">
            Operação
          </Title>
        </div>
        <Group align="flex-end" gap="sm">
          {personalizado && (
            <>
              <TextInput type="date" label="De" value={de} onChange={(e) => setDe(e.currentTarget.value)} data-testid="periodo-de" />
              <TextInput type="date" label="Até" value={ate} onChange={(e) => setAte(e.currentTarget.value)} data-testid="periodo-ate" />
            </>
          )}
          <SegmentedControl
            aria-label="período"
            value={periodo}
            onChange={(v) => setPeriodo(v as PeriodoPainel)}
            data={PERIODOS}
            data-testid="periodo"
          />
          <Menu position="bottom-end">
            <Menu.Target>
              <Button variant="default" disabled={!p} data-testid="exportar-painel">
                Exportar CSV
              </Button>
            </Menu.Target>
            <Menu.Dropdown>
              {p && (
                <>
                  <Menu.Item onClick={() => exportar(p, "ritmo")}>Ritmo por analista</Menu.Item>
                  <Menu.Item onClick={() => exportar(p, "motivos")}>Reprovações por motivo</Menu.Item>
                  <Menu.Item onClick={() => exportar(p, "pendencias")}>Pendências por fila</Menu.Item>
                  <Menu.Item onClick={() => exportar(p, "horas")}>Horas economizadas por dia</Menu.Item>
                </>
              )}
            </Menu.Dropdown>
          </Menu>
        </Group>
      </Group>
      {!intervaloValido && (
        <Alert color="yellow" data-testid="periodo-invalido">
          Escolha o início e o fim do período, com o início antes do fim.
        </Alert>
      )}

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
                valor={
                  p.ritmo.fotos_por_hora == null ? "—" : `${num(Math.round(p.ritmo.fotos_por_hora))} fotos/h`
                }
                sub={`por hora de tela ativa, não hora trabalhada · medido em ${num(
                  p.ritmo.por_analista.reduce((s, x) => s + x.fotos_medidas, 0),
                )} de ${num(p.decididas.total)} fotos`}
              />
              <Concordancia a={p.acerto_da_fila} />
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
