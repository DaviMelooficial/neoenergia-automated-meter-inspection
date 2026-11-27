import { Badge, Button, Group, Kbd, Radio, Stack, Text, Textarea } from "@mantine/core";

import { MOTIVOS, type MotivoAnalista, type MotivoSugerido } from "../api/servicos";

interface Props {
  motivo: MotivoAnalista | null;
  observacao: string;
  ocupado: boolean;
  onMotivo: (m: MotivoAnalista | null) => void;
  onObservacao: (texto: string) => void;
  onAprovar: () => void;
  onReprovar: () => void;
  onPular: () => void;
  /** Motivos que o modelo sugere (top-2): so marcados na lista, nunca pre-selecionados. */
  sugeridos?: MotivoSugerido[] | null;
}

/** Aprovar, reprovar (motivo em lista fechada, vocabulario v2.2) e pular, com os atalhos visiveis. */
export function BotoesDecisao(p: Props) {
  const reprovarHabilitado = p.motivo !== null && (p.motivo !== "outro" || p.observacao.trim() !== "");
  const sugerido = (m: MotivoAnalista) => p.sugeridos?.find((s) => s.motivo === m);
  return (
    <Stack gap="sm">
      <Radio.Group
        label="Motivo da reprovação"
        description="obrigatório para reprovar · teclas 1 a 6"
        value={p.motivo ?? ""}
        onChange={(v) => p.onMotivo((v || null) as MotivoAnalista | null)}
      >
        <Stack gap={4} mt={6}>
          {MOTIVOS.map((m) => {
            const s = sugerido(m.valor);
            return (
              <Radio
                key={m.valor}
                value={m.valor}
                label={
                  <Group gap={6}>
                    <Kbd size="xs">{m.tecla}</Kbd>
                    <span>{m.rotulo}</span>
                    {s && (
                      <Badge size="xs" variant="light" color="violet" data-testid={`sugerido-${m.valor}`}>
                        sugerido {Math.round(s.p * 100)}%
                      </Badge>
                    )}
                  </Group>
                }
              />
            );
          })}
        </Stack>
      </Radio.Group>
      <Textarea
        label="Observação"
        placeholder={p.motivo === "outro" ? "obrigatória para 'outro'" : "opcional"}
        value={p.observacao}
        onChange={(e) => p.onObservacao(e.currentTarget.value)}
        autosize
        minRows={2}
      />
      <Group grow>
        <Button
          color="green"
          size="md"
          onClick={p.onAprovar}
          loading={p.ocupado}
          data-testid="btn-aprovar"
        >
          Aprovar <Kbd ml={8}>A</Kbd>
        </Button>
        <Button
          color="red"
          size="md"
          onClick={p.onReprovar}
          disabled={!reprovarHabilitado}
          loading={p.ocupado}
          data-testid="btn-reprovar"
        >
          Reprovar <Kbd ml={8}>R</Kbd>
        </Button>
      </Group>
      <Button variant="default" onClick={p.onPular} disabled={p.ocupado} data-testid="btn-pular">
        Pular <Kbd ml={8}>Espaço</Kbd>
      </Button>
      <Text size="xs" c="dimmed">
        Aprovar confirma que a foto é legível e coerente com o declarado. Reprovar devolve a
        leitura para revisita em campo. O motivo sugerido é só uma pista do modelo.
      </Text>
    </Stack>
  );
}
