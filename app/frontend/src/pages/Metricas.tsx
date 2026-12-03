import {
  Alert,
  Badge,
  Card,
  Grid,
  Group,
  Progress,
  Select,
  SimpleGrid,
  Stack,
  Table,
  Text,
  TextInput,
  Title,
} from "@mantine/core";
import { useQuery } from "@tanstack/react-query";
import axios from "axios";
import { useState } from "react";

import { mensagemDeErro } from "../api/client";
import {
  FILAS,
  metricas,
  rotuloFila,
  type AutoAprovacao,
  type ConcordanciaAuditoria,
  type ConcordanciaFila,
  type ConcordanciaSugestao,
  type LoteDrift,
  type MetricasDrift,
  type MetricasQualidade,
  type SinalDrift,
} from "../api/servicos";
import { BarrasHorizontais, LinhaAcumulada, pct, SerieLotes } from "../components/Graficos";

const BUCKETS = [
  // auto-rejeitada e auto-aprovada sao do legado: na solucao v2 a maquina nao decide
  ["auto_rejeitada", "Auto-rejeitada (legado)"],
  ["fila_humana", "Fila humana"],
  ["aprovada_humano", "Aprovada (humano)"],
  ["reprovada_humano", "Reprovada (humano)"],
  ["auto_aprovada", "Auto-aprovada (legado)"],
  ["em_processamento", "Em processamento"],
] as const;

const CLASSES: [string, string][] = [
  ["fora_de_foco", "Fora de foco"],
  ["glare", "Reflexo"],
  ["tampa_suja", "Tampa suja"],
  ["enquadramento_incorreto", "Enquadramento"],
  ["display_apagado", "Display apagado"],
  // politica@v2 (modelo do M7): a unica chave que ela le
  ["ilegivel", "Ilegível"],
];

export const loteCurto = (nome: string) => nome.replace("PSP_EXTRATLEITIMPL_", "").split("_")[0];
const num = (v: number) => v.toLocaleString("pt-BR");
const dec = (v: number | null | undefined, casas = 2) =>
  v == null ? "—" : v.toFixed(casas).replace(".", ",");

function Cartao({ titulo, valor, sub }: { titulo: string; valor: string | number; sub?: string }) {
  return (
    <Card withBorder>
      <Text size="xs" c="dimmed">
        {titulo}
      </Text>
      <Text fw={600} fz={26}>
        {valor}
      </Text>
      {sub && (
        <Text size="xs" c="dimmed">
          {sub}
        </Text>
      )}
    </Card>
  );
}

const LADO_SUGERIDO: Partial<Record<string, string>> = {
  sugere_reprovar: "reprovadas",
  confirmar_leitura: "aprovadas",
};

function celulaConcordancia(f: ConcordanciaFila) {
  if (f.concordancia == null && f.fila && LADO_SUGERIDO[f.fila]) {
    // fila com lado sugerido, mas sem decisao ainda: nada a medir
    return (
      <Text span size="xs" c="dimmed">
        —
      </Text>
    );
  }
  return f.concordancia == null ? (
    <Text span size="xs" c="dimmed">
      sem lado sugerido
    </Text>
  ) : (
    <>
        {pct(f.concordancia)}{" "}
        <Text span size="xs" c="dimmed">
          {f.fila ? LADO_SUGERIDO[f.fila] : ""}
        </Text>
    </>
  );
}

function BadgeFila({ fila }: { fila: ConcordanciaFila["fila"] }) {
  return (
    <Badge variant="light" color={FILAS.find((x) => x.valor === fila)?.cor ?? "gray"} tt="none">
      {rotuloFila(fila)}
    </Badge>
  );
}

/** top-k com o n (denominador) ao lado. */
function topK(t1: number | null | undefined, t2: number | null | undefined, n: number | null | undefined) {
  if (t1 == null && t2 == null) return "—";
  return `${pct(t1)} · ${pct(t2)}${n ? ` (n ${num(n)})` : ""}`;
}

/** Decisoes UNITARIAS por fila: o numero principal da maquina. */
/** Top-k amplo e, a parte, as reprovadas cujo motivo sugerido nao tem significado (na v3:
 * foto prevista sem display ou fila "Confirmar leitura"), que ficam fora do denominador. */
function celulaTopkAmplo(f: ConcordanciaFila) {
  const fora = f.reprovadas_motivo_sem_significado ?? 0;
  return (
    <>
      {topK(f.motivo_top1, f.motivo_top2, f.reprovadas_com_motivo_sugerido)}
      {fora > 0 && (
        <Text span size="xs" c="dimmed" data-testid={`sem-significado-${f.fila}`}>
          {" "}
          · {num(fora)} fora (motivo sem significado)
        </Text>
      )}
    </>
  );
}

function TabelaUnitaria({ filas }: { filas: ConcordanciaFila[] }) {
  const semModelo = filas.every((f) => f.reprovadas_com_motivo_do_modelo == null);
  return (
    <>
    <Table striped data-testid="tabela-sugestao">
      <Table.Thead>
        <Table.Tr>
          <Table.Th>Fila sugerida</Table.Th>
          <Table.Th>Decididas</Table.Th>
          <Table.Th>Aprovadas</Table.Th>
          <Table.Th>Reprovadas</Table.Th>
          <Table.Th>Concordância</Table.Th>
          <Table.Th>Motivo top-1 · top-2 (amplo)</Table.Th>
          <Table.Th>Motivo top-1 · top-2 (vocabulário do modelo)</Table.Th>
        </Table.Tr>
      </Table.Thead>
      <Table.Tbody>
        {filas.map((f) => (
          <Table.Tr key={f.fila ?? "sem"}>
            <Table.Td>
              <BadgeFila fila={f.fila} />
            </Table.Td>
            <Table.Td>{num(f.decididas)}</Table.Td>
            <Table.Td>{num(f.aprovadas)}</Table.Td>
            <Table.Td>{num(f.reprovadas)}</Table.Td>
            <Table.Td>{celulaConcordancia(f)}</Table.Td>
            <Table.Td>{celulaTopkAmplo(f)}</Table.Td>
            <Table.Td
              title={
                f.reprovadas_com_motivo_do_modelo == null
                  ? "política sem cabeça de motivo: só a v3 sugere motivo no vocabulário do modelo"
                  : undefined
              }
            >
              {topK(f.motivo_top1_modelo, f.motivo_top2_modelo, f.reprovadas_com_motivo_do_modelo)}
            </Table.Td>
          </Table.Tr>
        ))}
      </Table.Tbody>
    </Table>
    {semModelo && (
      <Text size="xs" c="dimmed" mt={4} data-testid="sem-motivo-modelo">
        Motivo no vocabulário do modelo: “—” nesta política, que não tem cabeça de motivo (só a v3 tem).
      </Text>
    )}
    </>
  );
}

/** Solucao v2: a maquina so sugere a fila; a medida dela e a concordancia do analista com
 * o lado sugerido (sugere reprovar -> reprovou; confirmar leitura -> aprovou) e o acerto do
 * motivo sugerido entre as reprovadas. O numero principal e so de decisoes UNITARIAS: o
 * lote vem a parte (aprovar em lote "Confirmar leitura" concorda por construcao). */
export function PainelSugestao({
  s,
  politicas,
  politica,
  onPolitica,
}: {
  s: ConcordanciaSugestao;
  politicas: string[];
  politica: string | null;
  onPolitica: (p: string | null) => void;
}) {
  const filasLote = (s.filas_lote ?? []).filter((f) => f.decididas > 0);
  // por_politica vem sempre completo, com ou sem filtro
  const porPolitica = s.por_politica ?? [];
  return (
    <Card withBorder data-testid="painel-sugestao">
      <Group justify="space-between" mb="xs" wrap="wrap">
        <Title order={5}>Concordância com a sugestão</Title>
        <Group gap="sm">
          <Select
            aria-label="política da sugestão"
            data={[{ value: "", label: "Vigente" }, ...politicas.map((p) => ({ value: p, label: p }))]}
            value={politica ?? ""}
            onChange={(v) => onPolitica(v ? v : null)}
            allowDeselect={false}
            size="xs"
            w={200}
            data-testid="seletor-politica"
          />
          <Text size="sm" c="dimmed" data-testid="sugestao-unitarias">
            {num(s.decididas)} decisões unitárias
          </Text>
        </Group>
      </Group>
      <Text size="sm" mb={4} data-testid="sugestao-politica">
        Política:{" "}
        <Text span ff="monospace" fw={600}>
          {s.politica ?? "—"}
        </Text>{" "}
        {politica === null && (
          <Badge size="sm" variant="light" color="green">
            vigente
          </Badge>
        )}
      </Text>
      <Text size="xs" c="dimmed" mb="sm">
        Tudo abaixo, exceto a tabela por política, é só desta política. A máquina só sugere a fila; quem decide é o analista. Número principal: só decisões uma a uma.
        Concordância: em “Sugere reprovar”, a fração reprovada; em “Confirmar leitura”, a aprovada. Motivo
        top-1/top-2: entre as reprovadas com motivo sugerido, a fração em que o motivo do analista é o 1º da
        máquina, ou um dos 2 primeiros; “vocabulário do modelo” conta só reflexo, foco, obstrução e distância.
        Na v3 o motivo sugerido só tem significado com display, em “Sugere reprovar” ou “Atenção”: foto prevista
        sem display e “Confirmar leitura” ficam fora dos dois top-k e são contadas à parte. Só contas reais.
      </Text>
      {s.decididas === 0 ? (
        <Text size="sm" c="dimmed" data-testid="sugestao-vazia">
          Nenhuma decisão unitária de analista com fila sugerida ainda.
        </Text>
      ) : (
        <TabelaUnitaria filas={s.filas} />
      )}

      <Stack gap={4} mt="md" data-testid="sugestao-lote">
        <Group gap="xs">
          <Title order={6}>Decisões em lote</Title>
          <Badge variant="outline" color="gray" size="sm">
            à parte
          </Badge>
          <Text size="sm" c="dimmed">
            {num(s.decididas_em_lote ?? 0)} decisões
          </Text>
        </Group>
        <Text size="xs" c="dimmed">
          Fora do número principal: aprovar em lote “Confirmar leitura” concorda com a sugestão por
          construção, e o lote mede o analista escolhendo a seleção, não a máquina.
        </Text>
        {filasLote.length > 0 && (
          <Table striped>
            <Table.Thead>
              <Table.Tr>
                <Table.Th>Fila sugerida</Table.Th>
                <Table.Th>Decididas</Table.Th>
                <Table.Th>Aprovadas</Table.Th>
                <Table.Th>Reprovadas</Table.Th>
                <Table.Th>Concordância</Table.Th>
                <Table.Th>Motivo top-1 · top-2 (amplo)</Table.Th>
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {filasLote.map((f) => (
                <Table.Tr key={f.fila ?? "sem"}>
                  <Table.Td>
                    <BadgeFila fila={f.fila} />
                  </Table.Td>
                  <Table.Td>{num(f.decididas)}</Table.Td>
                  <Table.Td>{num(f.aprovadas)}</Table.Td>
                  <Table.Td>{num(f.reprovadas)}</Table.Td>
                  <Table.Td>{celulaConcordancia(f)}</Table.Td>
                  <Table.Td>{celulaTopkAmplo(f)}</Table.Td>
                </Table.Tr>
              ))}
            </Table.Tbody>
          </Table>
        )}
      </Stack>

      {porPolitica.length > 0 && (
        <Stack gap={4} mt="md">
          <Title order={6}>Por política</Title>
          <Text size="xs" c="dimmed">
            p_reprovar e cena só se comparam dentro da mesma política. Decisões unitárias.
          </Text>
          <Table striped data-testid="tabela-por-politica">
            <Table.Thead>
              <Table.Tr>
                <Table.Th>Política</Table.Th>
                <Table.Th>Unitárias</Table.Th>
                <Table.Th>Em lote</Table.Th>
                <Table.Th>Sugere reprovar: reprovadas</Table.Th>
                <Table.Th>Confirmar leitura: aprovadas</Table.Th>
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {porPolitica.map((pp) => {
                const fila = (f: string) => pp.filas.find((x) => x.fila === f);
                return (
                  <Table.Tr key={pp.politica ?? "sem"} fw={pp.politica === s.politica ? 700 : undefined}>
                    <Table.Td ff="monospace">{pp.politica ?? "sem política"}</Table.Td>
                    <Table.Td>{num(pp.decididas)}</Table.Td>
                    <Table.Td>{num(pp.decididas_em_lote)}</Table.Td>
                    <Table.Td>{pct(fila("sugere_reprovar")?.concordancia)}</Table.Td>
                    <Table.Td>{pct(fila("confirmar_leitura")?.concordancia)}</Table.Td>
                  </Table.Tr>
                );
              })}
            </Table.Tbody>
          </Table>
        </Stack>
      )}
    </Card>
  );
}

/** T-M8-05: por que a auto-aprovacao esta desligada e quanta evidencia ja existe. */
export function PainelAutoAprovacao({ e }: { e: AutoAprovacao }) {
  const progresso = Math.min(100, (100 * e.acumuladas_sem_erro) / e.necessarias);
  return (
    <Card withBorder data-testid="auto-aprovacao">
      <Group justify="space-between" mb="xs">
        <Title order={5}>Limiares da política {e.politica}</Title>
        <Badge color={e.ativa ? "green" : "gray"} variant="light">
          auto-aprovação {e.ativa ? "ligada" : "desligada"}
        </Badge>
      </Group>
      <Table withRowBorders={false} verticalSpacing={2} mb="sm">
        <Table.Tbody>
          <Table.Tr>
            <Table.Td c="dimmed">Detector</Table.Td>
            <Table.Td ff="monospace">{e.detector ?? "nenhum"}</Table.Td>
          </Table.Tr>
          <Table.Tr>
            <Table.Td c="dimmed">limiar_rejeita</Table.Td>
            <Table.Td>
              {e.limiar_rejeita == null ? "desligado" : `p_ruim ≥ ${dec(e.limiar_rejeita)}`}
            </Table.Td>
          </Table.Tr>
          <Table.Tr>
            <Table.Td c="dimmed">limiar_aprova</Table.Td>
            <Table.Td>{e.limiar_aprova == null ? "desligado" : `p_ruim ≤ ${dec(e.limiar_aprova)}`}</Table.Td>
          </Table.Tr>
        </Table.Tbody>
      </Table>
      {!e.ativa && (
        <Alert color="yellow" title="ⓘ Por que a auto-aprovação está desligada" mb="sm">
          <Text size="sm">{e.motivo}</Text>
        </Alert>
      )}
      <Group justify="space-between" mb={4}>
        <Text size="sm" fw={600}>
          Rótulos acumulados na zona de aprovação
        </Text>
        <Group gap="md">
          <Text size="sm" data-testid="contador-600">
            <b>{num(e.acumuladas_sem_erro)}</b> de {num(e.necessarias)}
          </Text>
          <Text size="sm" c="dimmed" data-testid="limite-superior">
            erro máx. (95%, Clopper-Pearson):{" "}
            {e.limite_superior_erro == null ? "—" : pct(e.limite_superior_erro, 2)}
          </Text>
        </Group>
      </Group>
      <Progress value={progresso} aria-label="rótulos acumulados contra os necessários" />
      <Text size="xs" c="dimmed" mt="xs">
        {e.contador_aplicavel ? (
          <>
            Conta as fotos com p_ruim ≤ {dec(e.limiar_aprova)} (limiar da política) que têm decisão de auditor
            com legibilidade definida: {num(e.rotuladas_na_zona)} de {num(e.fotos_na_zona ?? 0)} fotos na
            zona. Erro é uma delas julgada ilegível pelo auditor; depois de um erro, o contador fica em 0 para
            este detector e limiar até surgir um limiar ou detector novo. O alvo é erro abaixo de{" "}
            {pct(e.alvo_erro)}.{e.erros > 0 && ` Erros encontrados: ${e.erros}.`}
          </>
        ) : (
          <>
            O contador não se aplica a esta política: ela não tem zona de aprovação. Ele passa a contar quando
            um detector tiver limiar_aprova próprio, calibrado (M7).
          </>
        )}
      </Text>
      {e.diagnostico && e.diagnostico.n > 0 && (
        <Text size="xs" c="dimmed" mt={4} data-testid="diagnostico-zona">
          Diagnóstico, não candidato a limiar: no Lab 2 (conjunto de calibração, dentro da amostra),{" "}
          {num(e.diagnostico.ilegiveis)} das {num(e.diagnostico.n)} fotos com p_ruim ≤{" "}
          {dec(e.diagnostico.limiar)} são ilegíveis ({pct(e.diagnostico.taxa_erro)}; ao menos{" "}
          {pct(e.diagnostico.limite_inferior_erro)} com 95%).
        </Text>
      )}
    </Card>
  );
}

function TabelaDecisoes({ q }: { q: MetricasQualidade }) {
  const linhas = [
    ...q.por_lote.map((l) => ({ chave: l.lote, nome: loteCurto(l.lote), d: l, forte: false })),
    { chave: "baseline", nome: `Baseline (${q.baseline.lotes.length} lotes)`, d: q.baseline, forte: true },
  ];
  return (
    <Table striped mt="sm" data-testid="tabela-baseline">
      <Table.Thead>
        <Table.Tr>
          <Table.Th>Lote</Table.Th>
          <Table.Th>Com foto</Table.Th>
          {BUCKETS.slice(0, 4).map(([k, r]) => (
            <Table.Th key={k}>{r}</Table.Th>
          ))}
        </Table.Tr>
      </Table.Thead>
      <Table.Tbody>
        {linhas.map(({ chave, nome, d, forte }) => (
          <Table.Tr key={chave} fw={forte ? 700 : undefined}>
            <Table.Td ff="monospace">{nome}</Table.Td>
            <Table.Td>{num(d.com_foto)}</Table.Td>
            {BUCKETS.slice(0, 4).map(([k]) => (
              <Table.Td key={k}>
                {pct(d.taxas[k], 2)}{" "}
                <Text span size="xs" c="dimmed">
                  ({num(d.contagens[k] ?? 0)})
                </Text>
              </Table.Td>
            ))}
          </Table.Tr>
        ))}
      </Table.Tbody>
    </Table>
  );
}

function Concordancia({ q }: { q: MetricasQualidade }) {
  return (
    <Table mt="sm">
      <Table.Thead>
        <Table.Tr>
          <Table.Th>Humano</Table.Th>
          <Table.Th>Pares</Table.Th>
          <Table.Th>Rejeita × ilegível</Table.Th>
          <Table.Th>Rejeita × legível</Table.Th>
          <Table.Th>Passa × ilegível</Table.Th>
          <Table.Th>Passa × legível</Table.Th>
          <Table.Th>Concordância</Table.Th>
          <Table.Th>Kappa</Table.Th>
        </Table.Tr>
      </Table.Thead>
      <Table.Tbody>
        {q.concordancia_maquina_humano.map((c) => (
          <Table.Tr key={c.fonte}>
            <Table.Td>
              {c.fonte === "producao"
                ? "auditores (produção)"
                : "Lab 2, conjunto de calibração do M5 (dentro da amostra)"}
              <Text size="xs" c="dimmed">
                {c.escopo}
              </Text>
            </Table.Td>
            <Table.Td>{num(c.n)}</Table.Td>
            <Table.Td>{c.matriz.rejeita_ilegivel}</Table.Td>
            <Table.Td>{c.matriz.rejeita_legivel}</Table.Td>
            <Table.Td>{c.matriz.passa_ilegivel}</Table.Td>
            <Table.Td>{c.matriz.passa_legivel}</Table.Td>
            <Table.Td>{pct(c.concordancia)}</Table.Td>
            <Table.Td>{dec(c.kappa, 3)}</Table.Td>
          </Table.Tr>
        ))}
      </Table.Tbody>
    </Table>
  );
}

function pontos(lotes: LoteDrift[], sinal: (l: LoteDrift) => SinalDrift) {
  return lotes.map((l) => {
    const s = sinal(l);
    return {
      rotulo: loteCurto(l.lote),
      valor: s.valor,
      alerta: s.alerta,
      naBaseline: l.na_baseline,
      detalhe:
        s.desvio == null
          ? undefined
          : `desvio ${s.desvio >= 0 ? "+" : ""}${(100 * s.desvio).toFixed(1)} p.p.` +
            (s.z == null ? "" : ` · z ${s.z >= 0 ? "+" : ""}${s.z.toFixed(1)}`),
    };
  });
}

function Drift({ d }: { d: MetricasDrift }) {
  const base = d.baseline.valores;
  const multiplos: {
    titulo: string;
    sinal: (l: LoteDrift) => SinalDrift;
    base: number | null;
    fmt?: (v: number) => string;
  }[] = [
    {
      titulo: "Taxa de auto-rejeição",
      sinal: (l) => l.sinais.taxa_auto_rejeicao,
      base: base?.taxa_auto_rejeicao ?? null,
    },
    {
      titulo: "Confiança média",
      sinal: (l) => l.sinais.confianca_media,
      base: base?.confianca_media ?? null,
      fmt: (v) => dec(v, 3),
    },
    {
      titulo: "Discordância humano × modelo",
      sinal: (l) => l.sinais.discordancia,
      base: base?.discordancia ?? null,
    },
    {
      titulo: "Zona cinzenta (aparência nova)",
      sinal: (l) => l.sinais.zona_cinzenta,
      base: base?.zona_cinzenta ?? null,
    },
    ...CLASSES.filter(([c]) => d.lotes.every((l) => c in l.sinais.classes)).map(([c, r]) => ({
      titulo: `Classe ativa: ${r}`,
      sinal: (l: LoteDrift) => l.sinais.classes[c],
      base: base?.classes[c] ?? null,
    })),
  ];
  const c = d.criterio;
  return (
    <Stack gap="sm">
      <Text size="sm" c="dimmed">
        {d.politica} sobre {d.detector ?? "nenhum detector"}. Baseline:{" "}
        {d.baseline.lotes.map(loteCurto).join(", ") || "nenhum lote"} ({num(d.baseline.n_fotos_com_score)}{" "}
        fotos). Coluna clara = lote da baseline; ⚠ = alerta.
      </Text>
      <SimpleGrid cols={{ base: 1, sm: 2, lg: 3 }} spacing="sm">
        {multiplos.map((m) => (
          <Card withBorder key={m.titulo} padding="xs">
            <Text size="sm" fw={600}>
              {m.titulo}
            </Text>
            <SerieLotes
              titulo={m.titulo}
              pontos={pontos(d.lotes, m.sinal)}
              baseline={m.base}
              formato={m.fmt}
            />
          </Card>
        ))}
      </SimpleGrid>
      <Table striped data-testid="tabela-drift">
        <Table.Thead>
          <Table.Tr>
            <Table.Th>Lote</Table.Th>
            <Table.Th>Fotos com score</Table.Th>
            <Table.Th>Auto-rejeição</Table.Th>
            <Table.Th>Confiança</Table.Th>
            <Table.Th>Discordância (pares)</Table.Th>
            <Table.Th>Zona cinzenta</Table.Th>
            <Table.Th>Alertas</Table.Th>
          </Table.Tr>
        </Table.Thead>
        <Table.Tbody>
          {d.lotes.map((l) => (
            <Table.Tr key={l.lote}>
              <Table.Td ff="monospace">
                {loteCurto(l.lote)}{" "}
                {l.na_baseline && (
                  <Badge size="xs" variant="light">
                    baseline
                  </Badge>
                )}
              </Table.Td>
              <Table.Td>{num(l.n_fotos_com_score)}</Table.Td>
              <Table.Td>{pct(l.sinais.taxa_auto_rejeicao.valor, 2)}</Table.Td>
              <Table.Td>{dec(l.sinais.confianca_media.valor, 3)}</Table.Td>
              <Table.Td>
                {pct(l.sinais.discordancia.valor)} ({l.sinais.discordancia.n})
              </Table.Td>
              <Table.Td>{pct(l.sinais.zona_cinzenta.valor, 2)}</Table.Td>
              <Table.Td>
                {l.amostra_insuficiente ? (
                  <Text size="xs" c="dimmed">
                    amostra insuficiente
                  </Text>
                ) : l.alertas.length ? (
                  <Stack gap={0}>
                    {l.alertas.map((a) => (
                      <Text key={a} size="xs" c="red">
                        ⚠ {a}
                      </Text>
                    ))}
                  </Stack>
                ) : (
                  <Text size="xs" c="dimmed">
                    ✓ nenhum
                  </Text>
                )}
              </Table.Td>
            </Table.Tr>
          ))}
        </Table.Tbody>
      </Table>
      <Text size="xs" c="dimmed">
        Critério de alerta (desvio contra a baseline): classe ativa (score ≥ {dec(c.classe_ativa, 1)}) com
        |desvio| &gt; {pct(c.desvio_classe, 0)}; auto-rejeição com |desvio| &gt; {pct(c.desvio_rejeicao, 0)}{" "}
        em {c.lotes_seguidos_rejeicao} lotes seguidos; confiança média caindo mais de {dec(c.queda_confianca)}{" "}
        em {c.lotes_seguidos_confianca} lotes seguidos; discordância subindo mais de{" "}
        {pct(c.subida_discordancia, 0)} (com ≥ {c.min_pares_discordancia} pares); zona cinzenta (
        {dec(c.inicio_zona_cinzenta, 1)} ≤ p_ruim &lt; limiar de rejeição) subindo mais de{" "}
        {pct(c.subida_zona_cinzenta, 0)}. Lote com menos de {c.min_fotos} fotos não alerta.
      </Text>
    </Stack>
  );
}

/** Erro da maquina medido pelo segundo revisor: a taxa nunca sem o limite superior de 95%,
 * e "sustentado" so quando o limite cai abaixo do alvo. */
function blocoAutomatico(
  b: ConcordanciaAuditoria["auto_rejeitadas"],
  minPares: number,
  erro: string,
  alvo: string,
): string {
  if (b.suprimido) return `menos de ${minPares} auditadas, oculto.`;
  if (!b.n) return `nenhuma auditada ainda; ${num(b.necessarias ?? 0)} sem erro sustentam o alvo (${alvo}).`;
  const situacao = b.alvo_atingido
    ? `Alvo (${alvo}) sustentado com 95%.`
    : `Alvo (${alvo}) ainda não sustentado: são precisas ${num(b.necessarias ?? 0)} auditorias com ${num(
        b.erros ?? 0,
      )} erro(s).`;
  return `${num(b.n)} auditadas, ${erro} ${pct(b.taxa_erro)} (até ${pct(b.limite_superior_erro)} com 95%). ${situacao}`;
}

export function PainelAuditoria({ a }: { a: ConcordanciaAuditoria }) {
  return (
    <Stack gap="sm" data-testid="painel-auditoria">
      <SimpleGrid cols={{ base: 2, md: 6 }} spacing="sm">
        <Cartao
          titulo="Taxa configurada"
          valor={pct(a.taxa_configurada, 0)}
          sub={a.detalhe ? `observada ${pct(a.taxa_observada)}` : undefined}
        />
        {a.detalhe && (
          <>
            <Cartao
              titulo="Sorteadas"
              valor={num(a.sorteadas ?? 0)}
              sub={`de ${num(a.decisoes_na_fila ?? 0)} decisões`}
            />
            <Cartao titulo="Pendentes" valor={num(a.pendentes ?? 0)} />
            <Cartao titulo="Decididas" valor={num(a.decididas ?? 0)} />
          </>
        )}
        <Cartao titulo="Concordância" valor={pct(a.total.concordancia_decisao)} sub="aprovar × reprovar" />
        <Cartao
          titulo="Kappa de Cohen"
          valor={dec(a.total.kappa_decisao, 3)}
          sub={`motivo: ${dec(a.total.kappa_motivo, 3)}`}
        />
      </SimpleGrid>
      {a.total.suprimido && (
        <Text size="sm" c="dimmed" data-testid="auditoria-suprimida">
          Menos de {a.min_pares} auditorias decididas: a concordância fica oculta para não revelar quem
          discordou de quem. Contagens, série e detalhe por lote são só do admin.
        </Text>
      )}
      {!a.detalhe && !a.total.suprimido && (
        <Text size="xs" c="dimmed">
          Contagens, série e detalhe por lote são só do admin.
        </Text>
      )}
      {a.exclusao_incompleta.length > 0 && (
        <Alert color="orange" title="⚠ Exclusão da calibração incompleta" data-testid="exclusao-incompleta">
          <Text size="sm">
            Nenhum rótulo importado em {a.exclusao_incompleta.join(", ")}: o falso positivo das auto-rejeições
            ainda inclui fotos de calibração. Rode <code>make rotulos-importar</code> e{" "}
            <code>make rotulos-importar-inspecao</code>.
          </Text>
        </Alert>
      )}
      <Stack gap={2} data-testid="auditoria-auto">
        <Text size="xs" c="dimmed">
          Auto-rejeitadas de {a.auto_rejeitadas.detector} · {a.auto_rejeitadas.politica} ·{" "}
          {a.auto_rejeitadas.etapa}, estrato da última decisão automática (auditoria de{" "}
          {pct(a.taxa_auto_rejeitada, 0)}; uma leitura por estrato):{" "}
          {blocoAutomatico(a.auto_rejeitadas, a.min_pares, "falso positivo", "precisão ≥ 99%")}
        </Text>
        <Text size="xs" c="dimmed">
          Auto-aprovadas: {blocoAutomatico(a.auto_aprovadas, a.min_pares, "erro", "erro < 0,5%")}
        </Text>
      </Stack>
      {a.serie.length > 0 ? (
        <Card withBorder padding="xs">
          <Text size="sm" fw={600}>
            Concordância acumulada (decisão)
          </Text>
          <LinhaAcumulada
            titulo="concordância acumulada por dia"
            pontos={a.serie.map((p) => ({
              rotulo: new Date(`${p.dia}T12:00:00`).toLocaleDateString("pt-BR"),
              valor: p.concordancia_decisao,
              n: p.n ?? 0,
            }))}
          />
        </Card>
      ) : (
        a.detalhe && (
          <Text size="sm" c="dimmed">
            Nenhuma auditoria decidida ainda: a concordância aparece quando o segundo revisor decidir.
          </Text>
        )
      )}
      {a.por_lote.length > 0 && (
        <Table striped>
          <Table.Thead>
            <Table.Tr>
              <Table.Th>Lote</Table.Th>
              <Table.Th>Auditorias</Table.Th>
              <Table.Th>Concordância (decisão)</Table.Th>
              <Table.Th>Kappa (decisão)</Table.Th>
              <Table.Th>Concordância (motivo)</Table.Th>
              <Table.Th>Kappa (motivo)</Table.Th>
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {a.por_lote.map((l) => (
              <Table.Tr key={l.lote}>
                <Table.Td ff="monospace">{loteCurto(l.lote)}</Table.Td>
                <Table.Td>{l.n ?? "—"}</Table.Td>
                <Table.Td>{pct(l.concordancia_decisao)}</Table.Td>
                <Table.Td>{dec(l.kappa_decisao, 3)}</Table.Td>
                <Table.Td>{pct(l.concordancia_motivo)}</Table.Td>
                <Table.Td>{dec(l.kappa_motivo, 3)}</Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      )}
    </Stack>
  );
}

export function Metricas() {
  const q = useQuery({ queryKey: ["metricas", "qualidade"], queryFn: metricas.qualidade });
  const d = useQuery({ queryKey: ["metricas", "drift"], queryFn: metricas.drift });
  const e = useQuery({ queryKey: ["metricas", "auto-aprovacao"], queryFn: metricas.autoAprovacao });
  const a = useQuery({ queryKey: ["metricas", "auditoria"], queryFn: metricas.auditoria });
  // Sem politica: o geral e a lista de politicas (por_politica). Com politica: so ela.
  const [politica, setPolitica] = useState<string | null>(null);
  // Periodo da concordancia com a sugestao (dias de Recife); vazio: todas as decisoes.
  const [de, setDe] = useState("");
  const [ate, setAte] = useState("");
  const periodoInvalido = Boolean(de && ate && de > ate);
  const periodo = { de: de || undefined, ate: ate || undefined };
  const sgGeral = useQuery({
    queryKey: ["metricas", "sugestao", null, de, ate],
    queryFn: () => metricas.sugestao(undefined, periodo),
    enabled: !periodoInvalido,
  });
  const sgPolitica = useQuery({
    queryKey: ["metricas", "sugestao", politica, de, ate],
    queryFn: () => metricas.sugestao(politica ?? undefined, periodo),
    enabled: politica !== null && !periodoInvalido,
  });
  const sg = politica ? sgPolitica : sgGeral;
  // Sem politica (503) a API nao tem topo: a mensagem dela vai no lugar do painel.
  const semVigente =
    politica === null && axios.isAxiosError(sgGeral.error) && sgGeral.error.response?.status === 503;
  const politicas = ((sg.data ?? sgGeral.data)?.por_politica ?? [])
    .map((pp) => pp.politica)
    .filter((x): x is string => x != null);
  // No 503 a API lista (aditivo) as politicas com decisao: a consulta historica continua.
  const historicas =
    axios.isAxiosError(sgGeral.error) && sgGeral.error.response?.status === 503
      ? ((sgGeral.error.response.data as { politicas?: string[] } | undefined)?.politicas ?? [])
      : [];
  const m = q.data;

  return (
    <Stack>
      <div>
        <Title order={2} className="k-titulo">
          Técnico
        </Title>
        <Text size="sm" c="dimmed">
          Medidas do modelo e da auditoria amostral, para a equipe técnica.
        </Text>
      </div>
      <Group align="flex-end" gap="sm" data-testid="periodo-tecnico">
        <TextInput type="date" label="Decisões de" value={de} onChange={(ev) => setDe(ev.currentTarget.value)} />
        <TextInput type="date" label="até" value={ate} onChange={(ev) => setAte(ev.currentTarget.value)} />
        <Text size="xs" c="dimmed">
          Vale para a concordância com a sugestão. Vazio: todas as decisões.
        </Text>
      </Group>
      {periodoInvalido && (
        <Alert color="yellow">O início do período vem depois do fim.</Alert>
      )}
      {(q.isError || d.isError || e.isError || a.isError || (sg.isError && !semVigente)) && (
        <Alert color="red" role="alert">
          Não foi possível carregar parte das métricas.
        </Alert>
      )}
      {sg.data ? (
        <PainelSugestao s={sg.data} politicas={politicas} politica={politica} onPolitica={setPolitica} />
      ) : semVigente ? (
        <Card withBorder data-testid="sugestao-sem-vigente">
          <Group justify="space-between" wrap="wrap">
            <Title order={5}>Concordância com a sugestão</Title>
            {historicas.length > 0 && (
              <Select
                aria-label="política da sugestão"
                data={historicas}
                value={null}
                placeholder="consultar política histórica"
                onChange={(v) => v && setPolitica(v)}
                size="xs"
                w={240}
                data-testid="seletor-politica"
              />
            )}
          </Group>
          <Text size="sm" c="dimmed" mt={4}>
            Sem política vigente da sugestão: {mensagemDeErro(sgGeral.error, "detector não configurado")}.
            {historicas.length > 0 && " Escolha uma política histórica para ver a concordância dela."}
          </Text>
        </Card>
      ) : (
        !sg.isError && (
          <Card withBorder>
            <Text c="dimmed">carregando a concordância com a sugestão…</Text>
          </Card>
        )
      )}
      {m && (
        <Card withBorder>
          <Title order={5}>Baseline sobre os lotes reais</Title>
          <Text size="xs" c="dimmed">
            Taxas sobre as leituras com foto, a medida que o processo anterior não tinha. Período{" "}
            {m.periodo.de ?? "—"} a {m.periodo.ate ?? "—"}.
          </Text>
          <SimpleGrid cols={{ base: 2, md: 5 }} spacing="sm" mt="sm">
            <Cartao
              titulo="Leituras com foto"
              valor={num(m.baseline.com_foto)}
              sub={`${num(m.sem_foto)} sem foto`}
            />
            {BUCKETS.slice(0, 4).map(([k, r]) => (
              <Cartao
                key={k}
                titulo={r}
                valor={pct(m.baseline.taxas[k], 2)}
                sub={`${num(m.baseline.contagens[k] ?? 0)} leituras`}
              />
            ))}
          </SimpleGrid>
          {m.decididas_conta_teste > 0 && (
            <Text size="xs" c="dimmed" mt="xs" data-testid="contas-teste">
              {num(m.decididas_conta_teste)} leituras decididas por contas de teste (E2E e demo) ficam fora de
              aprovada e reprovada e de todas as medidas humanas.
            </Text>
          )}
          <TabelaDecisoes q={m} />
          <Title order={6} mt="md">
            Por detector e política
          </Title>
          <Table mt="xs">
            <Table.Thead>
              <Table.Tr>
                <Table.Th>Detector</Table.Th>
                <Table.Th>Política</Table.Th>
                <Table.Th>Com foto</Table.Th>
                {BUCKETS.slice(0, 4).map(([k, r]) => (
                  <Table.Th key={k}>{r}</Table.Th>
                ))}
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {m.por_detector.map((g) => (
                <Table.Tr key={`${g.detector}-${g.politica}`}>
                  <Table.Td ff="monospace">{g.detector}</Table.Td>
                  <Table.Td ff="monospace">{g.politica}</Table.Td>
                  <Table.Td>{num(g.com_foto)}</Table.Td>
                  {BUCKETS.slice(0, 4).map(([k]) => (
                    <Table.Td key={k}>{pct(g.taxas[k], 2)}</Table.Td>
                  ))}
                </Table.Tr>
              ))}
            </Table.Tbody>
          </Table>
          <Title order={6} mt="md">
            Concordância máquina × humano
          </Title>
          <Text size="xs" c="dimmed">
            Máquina diz ilegível quando p_ruim ≥ limiar de rejeição. Só fotos com score e rótulo humano.
          </Text>
          <Concordancia q={m} />
        </Card>
      )}

      <Card withBorder>
        <Title order={5} mb="xs">
          Drift por lote
        </Title>
        {d.data ? <Drift d={d.data} /> : <Text c="dimmed">carregando…</Text>}
      </Card>

      <Card withBorder>
        <Title order={5} mb="xs">
          Auditoria amostral (segundo revisor)
        </Title>
        {a.data ? <PainelAuditoria a={a.data} /> : <Text c="dimmed">carregando…</Text>}
      </Card>

      {e.data && (
        <Stack gap="xs" data-testid="secao-legado">
          <Group gap="xs">
            <Title order={5}>Auto-aprovação</Title>
            <Badge color="gray" variant="outline">
              legado
            </Badge>
          </Group>
          <Text size="xs" c="dimmed">
            Da política anterior à solução v2. Hoje a máquina não aprova nem reprova nada sozinha: só sugere a
            fila. Mantido para histórico.
          </Text>
          <PainelAutoAprovacao e={e.data} />
        </Stack>
      )}

      {m && (
        <Grid>
          <Grid.Col span={{ base: 12, md: 4 }}>
            <Card withBorder>
              <Title order={5}>Leituras por status</Title>
              <BarrasHorizontais dados={m.por_status} />
            </Card>
          </Grid.Col>
          <Grid.Col span={{ base: 12, md: 4 }}>
            <Card withBorder>
              <Title order={5}>Quarentena por tipo</Title>
              <BarrasHorizontais dados={m.quarentena_por_tipo} />
            </Card>
          </Grid.Col>
          <Grid.Col span={{ base: 12, md: 4 }}>
            <Card withBorder>
              <Title order={5}>Motivos de reprovação</Title>
              {Object.keys(m.defeitos_qualidade).length ? (
                <BarrasHorizontais dados={m.defeitos_qualidade} />
              ) : (
                <Text c="dimmed" size="sm">
                  nenhuma reprovação registrada
                </Text>
              )}
            </Card>
          </Grid.Col>
        </Grid>
      )}
    </Stack>
  );
}
