import { Badge, Group, Progress, Stack, Table, Text, Title } from "@mantine/core";

import {
  FILAS,
  ROTULO_CENA,
  rotuloFila,
  rotuloMotivo,
  type LeituraOut,
  type LeituraResumoOut,
  type MotivoSugerido,
  motivoComSignificado,
  previstaSemDisplay,
} from "../api/servicos";
import { sugestaoLegada, usePoliticaVigente } from "./politicaVigente";

const CLASSES = ["fora_de_foco", "glare", "tampa_suja", "enquadramento_incorreto", "display_apagado"];

function Barra({ rotulo, valor, cor }: { rotulo: string; valor?: number; cor: string }) {
  const v = (valor ?? 0) * 100;
  return (
    <div>
      <Group justify="space-between" gap={4}>
        <Text size="xs">{rotulo}</Text>
        <Text size="xs" c="dimmed">
          {v.toFixed(0)}%
        </Text>
      </Group>
      <Progress value={v} size="sm" color={cor} />
    </div>
  );
}

export const pctInteiro = (p: number) => `${Math.round(p * 100)}%`;

/** Motivo provavel (top-2) da maquina, em texto: "Foco 62% · Reflexo 21%". */
export function MotivosSugeridos({ motivos, size = "sm" }: { motivos: MotivoSugerido[]; size?: string }) {
  return (
    <Group gap={6} wrap="wrap">
      {motivos.map((m, i) => (
        <Badge
          key={m.motivo}
          size={size}
          variant={i === 0 ? "filled" : "light"}
          color="violet"
          tt="none"
        >
          {rotuloMotivo(m.motivo)} {pctInteiro(m.p)}
        </Badge>
      ))}
    </Group>
  );
}


/** Sugestao da maquina na solucao v2: fila, chance de reprovar, cena e motivo provavel. */
export function SugestaoModelo({ leitura }: { leitura: LeituraResumoOut }) {
  const cor = FILAS.find((f) => f.valor === leitura.fila_sugerida)?.cor ?? "gray";
  const motivos = leitura.motivo_sugerido ?? [];
  const legada = sugestaoLegada(leitura, usePoliticaVigente());
  return (
    <Stack gap={6} data-testid="sugestao-modelo">
      <Group gap={6}>
        <Badge color={cor} variant="light" data-testid="fila-sugerida">
          {rotuloFila(leitura.fila_sugerida)}
        </Badge>
        {legada && (
          <Badge color="gray" variant="outline" size="sm" data-testid="sugestao-legada">
            legado
          </Badge>
        )}
        <Text size="xs" c="dimmed">
          só sugere: quem decide é você
        </Text>
      </Group>
      {leitura.politica_sugestao && (
        <Text size="xs" c="dimmed" ff="monospace" data-testid="politica-sugestao">
          {leitura.politica_sugestao}
          {leitura.rodada_sugestao ? ` · ${leitura.rodada_sugestao}` : ""}
          {legada && " · política anterior à vigente: chance e cena não se comparam com a atual"}
        </Text>
      )}
      {leitura.p_reprovar != null && (
        <Barra rotulo="chance de reprovar" valor={leitura.p_reprovar} cor={cor} />
      )}
      <Text size="sm">
        <Text span c="dimmed" size="sm">
          Cena prevista:{" "}
        </Text>
        {leitura.cena_prevista ? (ROTULO_CENA[leitura.cena_prevista] ?? leitura.cena_prevista) : "—"}
      </Text>
      {previstaSemDisplay(leitura) ? (
        // sem display o motivo sugerido nao tem significado: nao e mostrado
        <div>
          <Text size="sm" c="dimmed" mb={2}>
            Motivo provável
          </Text>
          <Badge color="gray" variant="light" tt="none" data-testid="motivo-sem-display">
            Sem display
          </Badge>
        </div>
      ) : (
        // motivo sem significado (na v3, "Confirmar leitura"): o bloco e omitido
        motivoComSignificado(leitura) &&
        motivos.length > 0 && (
          <div>
            <Text size="sm" c="dimmed" mb={2}>
              Motivo provável
            </Text>
            <MotivosSugeridos motivos={motivos} />
          </div>
        )
      )}
    </Stack>
  );
}

/** Leitura sem sugestao v2: o painel antigo, com as classes do modelo v1. */
function SinaisLegado({ leitura }: { leitura: LeituraOut }) {
  const ultimaInferencia = leitura.inferencias.at(-1);
  const scores = (ultimaInferencia?.saida ?? {}) as Record<string, number>;
  // Modelo treinado (M7): decide so por `ilegivel`; os defeitos dele sao informativos.
  const modeloTreinado = ultimaInferencia?.modelo.startsWith("qualidade@") ?? false;
  return (
    <>
      <Title order={5}>Sinais do modelo</Title>
      <Text size="xs" c="dimmed" data-testid="sinais-legado">
        leitura sem sugestão da solução v2 (legado)
      </Text>
      {ultimaInferencia && Object.keys(scores).length > 0 ? (
        <Stack gap={6} mt={4}>
          <Text size="xs" c="dimmed">
            {ultimaInferencia.modelo}
          </Text>
          {modeloTreinado && <Barra rotulo="ilegível (decide)" valor={scores.ilegivel} cor="red" />}
          {modeloTreinado && (
            <Text size="xs" c="dimmed" data-testid="defeitos-informativos">
              Defeitos abaixo: informativos, treinados com degradação sintética; não decidem.
            </Text>
          )}
          {CLASSES.map((c) => (
            <Barra key={c} rotulo={c} valor={scores[c]} cor={modeloTreinado ? "gray" : "orange"} />
          ))}
        </Stack>
      ) : (
        <Text size="sm" c="dimmed" mt={4}>
          {ultimaInferencia
            ? `${ultimaInferencia.modelo}: sem sinal de qualidade (detector nulo)`
            : "nenhuma inferência registrada"}
        </Text>
      )}
    </>
  );
}

/** Dados declarados pelo leiturista, ao lado da foto, mais a sugestao do modelo (v2) ou,
 * para leitura anterior a solucao v2, os sinais do modelo v1 (legado). */
export function PainelLeitura({ leitura }: { leitura: LeituraOut }) {
  const v2 = leitura.fila_sugerida != null;
  // A ultima entrada na fila: re-decisoes (recalcular_decisao, troca de detector)
  // fazem a leitura entrar mais de uma vez, e o motivo que vale e o mais recente.
  const motivoFila = [...leitura.historico].reverse().find((h) => h.status === "fila_humana")
    ?.detalhe as
    | Record<string, unknown>
    | null
    | undefined;

  return (
    <Stack gap="md">
      <div>
        <Title order={4}>Dados declarados</Title>
        <Table withRowBorders={false} verticalSpacing={4} mt="xs">
          <Table.Tbody>
            <Table.Tr>
              <Table.Td c="dimmed">Medidor{leitura.medidores.length > 1 ? "es" : ""}</Table.Td>
              <Table.Td>
                <Group gap={6}>
                  {leitura.medidores.map((m) => (
                    <Badge key={m} variant="light" color="gray" size="lg" ff="monospace">
                      {m}
                    </Badge>
                  ))}
                  {leitura.medidores.length > 1 && (
                    <Badge color="orange" variant="outline">
                      múltiplos
                    </Badge>
                  )}
                </Group>
              </Table.Td>
            </Table.Tr>
            <Table.Tr>
              <Table.Td c="dimmed">Leitura declarada</Table.Td>
              <Table.Td>
                <Text ff="monospace" fw={700} size="xl" data-testid="posicao-lida">
                  {leitura.posicao_lida ?? "—"}
                </Text>
              </Table.Td>
            </Table.Tr>
            <Table.Tr>
              <Table.Td c="dimmed">Nota de ocorrência</Table.Td>
              <Table.Td>
                {leitura.nota ? (
                  <Stack gap={2}>
                    <Group gap={6}>
                      <Badge color="blue">{leitura.nota.codigo}</Badge>
                      <Badge variant="light" color={leitura.nota.exige_foto ? "green" : "gray"}>
                        {leitura.nota.exige_foto ? "exige foto" : "não exige foto"}
                      </Badge>
                    </Group>
                    <Text size="sm">{leitura.nota.descricao}</Text>
                  </Stack>
                ) : leitura.nota_codigo ? (
                  <Badge color="red">{leitura.nota_codigo} · código não mapeado</Badge>
                ) : (
                  <Text c="dimmed">sem nota</Text>
                )}
              </Table.Td>
            </Table.Tr>
            <Table.Tr>
              <Table.Td c="dimmed">Lote · linha</Table.Td>
              <Table.Td>
                <Text size="sm" ff="monospace">
                  {leitura.lote.replace("PSP_EXTRATLEITIMPL_", "")} · {leitura.linha_csv}
                </Text>
              </Table.Td>
            </Table.Tr>
          </Table.Tbody>
        </Table>
      </div>

      {leitura.quarentena.length > 0 && (
        <div>
          <Title order={5}>Inconsistências</Title>
          <Group gap={6} mt={4}>
            {leitura.quarentena.map((q) => (
              <Badge
                key={q.id}
                color={q.severidade === "bloqueante" ? "red" : "yellow"}
                variant="light"
              >
                {q.tipo}
              </Badge>
            ))}
          </Group>
        </div>
      )}

      <div>
        {v2 ? (
          <>
            <Title order={5} mb={4}>
              Sugestão do modelo
            </Title>
            <SugestaoModelo leitura={leitura} />
          </>
        ) : (
          <SinaisLegado leitura={leitura} />
        )}
        {motivoFila && (
          <Text size="xs" c="dimmed" mt={4}>
            Na fila por: {String(motivoFila.decisao ?? motivoFila.motivo ?? "regra")}
            {motivoFila.politica ? ` · ${String(motivoFila.politica)}` : ""}
          </Text>
        )}
      </div>
    </Stack>
  );
}
