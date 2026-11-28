import { Badge, Group, Progress, Stack, Table, Text } from "@mantine/core";

import {
  FILAS,
  ROTULO_CENA,
  rotuloFila,
  rotuloInconsistencia,
  rotuloMotivo,
  type LeituraOut,
  type LeituraResumoOut,
  type MotivoSugerido,
  motivoComSignificado,
  previstaSemDisplay,
} from "../api/servicos";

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

/** Sugestao da maquina: fila, cena, chance de reprovar e motivo provavel. */
export function SugestaoModelo({ leitura }: { leitura: LeituraResumoOut }) {
  const cor = FILAS.find((f) => f.valor === leitura.fila_sugerida)?.cor ?? "gray";
  const motivos = leitura.motivo_sugerido ?? [];
  const chance = leitura.p_reprovar != null ? leitura.p_reprovar * 100 : null;
  return (
    <Stack gap={8} data-testid="sugestao-modelo">
      <Group gap={6}>
        <Badge color={cor} variant="light" data-testid="fila-sugerida">
          {rotuloFila(leitura.fila_sugerida)}
        </Badge>
        {leitura.cena_prevista && (
          <Badge color="gray" variant="outline" tt="none" data-testid="cena-prevista">
            {ROTULO_CENA[leitura.cena_prevista] ?? leitura.cena_prevista}
          </Badge>
        )}
      </Group>
      {chance != null && (
        <div>
          <Group justify="space-between" gap={4}>
            <Text size="xs" c="dimmed">
              Chance de reprovar
            </Text>
            <Text size="xs" fw={600}>
              {chance.toFixed(0)}%
            </Text>
          </Group>
          <Progress value={chance} size="sm" color={cor} aria-label="chance de reprovar" />
        </div>
      )}
      {previstaSemDisplay(leitura) ? (
        // sem display o motivo sugerido nao tem significado: nao e mostrado
        <div>
          <Text size="xs" c="dimmed" mb={2}>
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
            <Text size="xs" c="dimmed" mb={2}>
              Motivo provável
            </Text>
            <MotivosSugeridos motivos={motivos} />
          </div>
        )
      )}
    </Stack>
  );
}

/** Dados declarados pelo leiturista, ao lado da foto, mais a sugestao do modelo. Sem fila
 * sugerida (leitura anterior a sugestao, ou o item cego da auditoria) nao ha bloco de
 * sugestao. */
export function PainelLeitura({ leitura }: { leitura: LeituraOut }) {
  const comSugestao = leitura.fila_sugerida != null;

  return (
    <Stack gap="md">
      <div>
        <Text className="k-kicker">Dados declarados</Text>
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
                    <Badge color="yellow" variant="outline">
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
                      <Badge color="gray" variant="filled">{leitura.nota.codigo}</Badge>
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
          <Text className="k-kicker">Inconsistências</Text>
          <Group gap={6} mt={4}>
            {leitura.quarentena.map((q) => (
              <Badge
                key={q.id}
                color={q.severidade === "bloqueante" ? "red" : "yellow"}
                variant="light"
                tt="none"
              >
                {rotuloInconsistencia(q.tipo)}
              </Badge>
            ))}
          </Group>
        </div>
      )}

      {comSugestao && (
        <div>
          <Text className="k-kicker" mb={6}>
            Sugestão
          </Text>
          <SugestaoModelo leitura={leitura} />
        </div>
      )}
    </Stack>
  );
}
