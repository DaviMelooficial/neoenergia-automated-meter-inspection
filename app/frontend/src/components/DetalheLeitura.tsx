/**
 * Detalhe de uma leitura na Consulta (supervisor e acima): foto, dados declarados, sugestao,
 * a decisao e a linha do tempo (quem fez o que e quando), com o botao Reabrir. Leitura em
 * conferencia pela auditoria: a decisao fica oculta ate a conferencia terminar (regra da API).
 */
import {
  Alert,
  Badge,
  Button,
  Center,
  Grid,
  Group,
  Loader,
  Modal,
  Stack,
  Text,
  Textarea,
  Timeline,
  Title,
} from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { mensagemDeErro } from "../api/client";
import { consulta, operacao, rotuloMotivo, type LeituraOut } from "../api/servicos";
import { useFoto } from "./fotos";
import { dataHora } from "./formato";
import { PainelLeitura } from "./PainelLeitura";
import { fraseDoEvento } from "./rotulos";
import { VisualizadorFoto } from "./VisualizadorFoto";

const DECIDIDA_HUMANO = ["aprovada_humano", "reprovada_humano"];

function Decisao({ leitura }: { leitura: LeituraOut }) {
  if (leitura.status_atual === "decidida") {
    return (
      <Alert color="violet" variant="light" data-testid="decisao-oculta">
        Esta decisão está em conferência por um segundo analista. Ela aparece aqui quando a
        conferência terminar.
      </Alert>
    );
  }
  const ultima = leitura.revisoes.at(-1);
  if (!DECIDIDA_HUMANO.includes(leitura.status_atual) || !ultima) {
    return (
      <Text size="sm" c="dimmed">
        {leitura.status_atual === "fila_humana" ? "Aguardando decisão na fila." : "Ainda sem decisão."}
      </Text>
    );
  }
  return (
    <Group gap="xs" data-testid="decisao-atual">
      <Badge color={ultima.decisao === "aprovada" ? "green" : "red"} size="lg">
        {ultima.decisao === "aprovada" ? "Aprovada" : "Reprovada"}
      </Badge>
      {ultima.motivo_analista && <Badge variant="light">{rotuloMotivo(ultima.motivo_analista)}</Badge>}
      {ultima.observacao && (
        <Text size="sm" c="dimmed">
          “{ultima.observacao}”
        </Text>
      )}
    </Group>
  );
}

export function DetalheLeitura({ id, aoFechar }: { id: number; aoFechar: () => void }) {
  const qc = useQueryClient();
  const leitura = useQuery({ queryKey: ["leitura", id], queryFn: () => operacao.leitura(id) });
  const tempo = useQuery({
    queryKey: ["linha-do-tempo", id],
    queryFn: () => consulta.linhaDoTempo(id),
  });
  const foto = useFoto(leitura.data?.foto_principal?.url ?? null);
  const [reabrindo, setReabrindo] = useState(false);
  const [motivo, setMotivo] = useState("");

  const reabrir = useMutation({
    mutationFn: () => consulta.reabrir(id, motivo.trim()),
    onSuccess: () => {
      notifications.show({
        color: "green",
        message: "Decisão reaberta. A leitura voltou para a fila e um analista decide de novo.",
      });
      setReabrindo(false);
      setMotivo("");
      void qc.invalidateQueries({ queryKey: ["leitura", id] });
      void qc.invalidateQueries({ queryKey: ["linha-do-tempo", id] });
      void qc.invalidateQueries({ queryKey: ["consulta"] });
      void qc.invalidateQueries({ queryKey: ["divergencias"] });
    },
    onError: (e) => notifications.show({ color: "red", message: mensagemDeErro(e) }),
  });

  const podeReabrir = leitura.data && DECIDIDA_HUMANO.includes(leitura.data.status_atual);

  return (
    <Modal opened onClose={aoFechar} size="xl" title={`Leitura ${id}`} data-testid="detalhe-leitura">
      {leitura.isLoading && (
        <Center p="xl">
          <Loader aria-label="carregando a leitura" />
        </Center>
      )}
      {leitura.isError && (
        <Alert color="red" role="alert">
          Não foi possível abrir a leitura ({mensagemDeErro(leitura.error)}).
        </Alert>
      )}
      {leitura.data && (
        <Grid gutter="lg">
          <Grid.Col span={{ base: 12, md: 5 }}>
            {leitura.data.foto_principal ? (
              <VisualizadorFoto
                src={foto.data ?? null}
                carregando={foto.isLoading}
                ativo={false}
              />
            ) : (
              <Text c="dimmed">Registro sem foto.</Text>
            )}
          </Grid.Col>
          <Grid.Col span={{ base: 12, md: 7 }}>
            <Stack gap="md">
              <PainelLeitura leitura={leitura.data} />
              <div>
                <Text className="k-kicker" mb={6}>
                  Decisão
                </Text>
                <Decisao leitura={leitura.data} />
                {podeReabrir && (
                  <Button
                    mt="sm"
                    size="xs"
                    variant="default"
                    onClick={() => setReabrindo(true)}
                    data-testid="botao-reabrir"
                  >
                    Reabrir
                  </Button>
                )}
              </div>
            </Stack>
          </Grid.Col>
          <Grid.Col span={12}>
            <Title order={5} mb="xs">
              Linha do tempo
            </Title>
            {tempo.isLoading && <Loader size="sm" aria-label="carregando a linha do tempo" />}
            {tempo.isError && (
              <Text c="red" size="sm">
                Não foi possível carregar a linha do tempo.
              </Text>
            )}
            {tempo.data && (
              <Timeline bulletSize={14} lineWidth={2} data-testid="linha-do-tempo">
                {tempo.data.eventos.map((e, i) => (
                  <Timeline.Item key={i} title={fraseDoEvento(e)}>
                    <Text size="xs" c="dimmed">
                      {dataHora(e.quando)}
                    </Text>
                    {e.motivo_texto && <Text size="sm">Motivo: {e.motivo_texto}</Text>}
                    {e.observacao && <Text size="sm">Observação: {e.observacao}</Text>}
                  </Timeline.Item>
                ))}
              </Timeline>
            )}
          </Grid.Col>
        </Grid>
      )}

      <Modal
        opened={reabrindo}
        onClose={() => setReabrindo(false)}
        title="Reabrir a decisão"
        centered
      >
        <Stack>
          <Text size="sm">
            A leitura volta para a fila e um analista decide de novo. A decisão atual continua no
            histórico.
          </Text>
          <Textarea
            label="Motivo"
            required
            minRows={3}
            value={motivo}
            onChange={(e) => setMotivo(e.currentTarget.value)}
            data-testid="motivo-reabrir"
          />
          <Group justify="flex-end">
            <Button variant="default" onClick={() => setReabrindo(false)}>
              Cancelar
            </Button>
            <Button
              disabled={motivo.trim().length < 3}
              loading={reabrir.isPending}
              onClick={() => reabrir.mutate()}
              data-testid="confirmar-reabrir"
            >
              Reabrir
            </Button>
          </Group>
        </Stack>
      </Modal>
    </Modal>
  );
}
