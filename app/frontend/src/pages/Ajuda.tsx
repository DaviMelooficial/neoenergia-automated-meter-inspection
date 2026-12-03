/** Ajuda curta para o analista: as filas, os motivos de reprovacao e os atalhos. */
import { Card, List, Stack, Text, Title } from "@mantine/core";

import { FILAS } from "../api/servicos";
import { TabelaAtalhos } from "../components/Atalhos";

/** Definicoes dos motivos (vocabulario v2.2), em linguagem de quem confere a foto. */
const DEFINICOES: { motivo: string; texto: string }[] = [
  { motivo: "Foco", texto: "A foto está tremida ou embaçada e os números do display não dão para ler." },
  { motivo: "Reflexo", texto: "Um brilho de luz (sol, flash) cobre os números do display." },
  {
    motivo: "Obstrução (tampa suja, objeto)",
    texto: "Sujeira, vidro embaçado, dedo ou outro objeto na frente do display.",
  },
  {
    motivo: "Distância ou enquadramento",
    texto: "O medidor está longe demais, cortado ou fora do quadro: o display não aparece inteiro.",
  },
  { motivo: "Display apagado", texto: "O display do medidor digital está apagado ou sem números." },
  {
    motivo: "Outro (descrever)",
    texto: "Qualquer outro problema, por exemplo a leitura declarada não bate com o display. Escreva o que viu.",
  },
];

export function Ajuda() {
  return (
    <Stack maw={900}>
      <Title order={2} className="k-titulo">
        Ajuda
      </Title>
      <Card withBorder className="k-card">
        <Text className="k-kicker" mb="xs">
          Como funciona
        </Text>
        <Text size="sm">
          O sistema separa as fotos em filas e sugere o que olhar primeiro. A sugestão só organiza o
          trabalho: nenhuma foto é aprovada ou reprovada sem o seu clique. Se errar, use Desfazer
          logo depois de decidir; depois disso, peça ao supervisor para reabrir a decisão.
        </Text>
      </Card>
      <Card withBorder>
        <Text className="k-kicker" mb="xs">
          As filas
        </Text>
        <List spacing="xs" size="sm">
          {FILAS.map((f) => (
            <List.Item key={f.valor}>
              <b>{f.rotulo}:</b> {f.descricao}
            </List.Item>
          ))}
        </List>
      </Card>
      <Card withBorder>
        <Text className="k-kicker" mb="xs">
          Motivos de reprovação
        </Text>
        <List spacing="xs" size="sm" data-testid="definicoes-motivos">
          {DEFINICOES.map((d) => (
            <List.Item key={d.motivo}>
              <b>{d.motivo}:</b> {d.texto}
            </List.Item>
          ))}
        </List>
      </Card>
      <Card withBorder>
        <Text className="k-kicker" mb="xs">
          Atalhos de teclado
        </Text>
        <Text size="sm" c="dimmed" mb="xs">
          Aperte <b>?</b> em qualquer tela para ver esta lista.
        </Text>
        <TabelaAtalhos />
      </Card>
    </Stack>
  );
}
