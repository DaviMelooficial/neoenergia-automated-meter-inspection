/**
 * Atalhos de teclado e ajuda curta. `?` abre a lista de atalhos em qualquer tela (o Layout
 * registra); a pagina Ajuda explica as filas e os motivos na linguagem de quem decide.
 */
import { Kbd, Modal, Stack, Table, Text } from "@mantine/core";

import { MOTIVOS } from "../api/servicos";

export const ATALHOS: { teclas: string[]; acao: string }[] = [
  { teclas: ["A"], acao: "Aprovar a foto" },
  { teclas: ["R"], acao: "Reprovar (depois de escolher o motivo)" },
  ...MOTIVOS.map((m) => ({ teclas: [m.tecla], acao: `Motivo: ${m.rotulo}` })),
  { teclas: ["Espaço"], acao: "Pular a foto (ela fica para outra pessoa)" },
  { teclas: ["Esc"], acao: "Limpar o motivo escolhido" },
  { teclas: ["+", "−"], acao: "Aproximar e afastar a foto" },
  { teclas: ["←", "↑", "→", "↓"], acao: "Mover a foto aproximada" },
  { teclas: ["0"], acao: "Voltar a foto ao tamanho original" },
  { teclas: ["?"], acao: "Mostrar esta lista" },
];

export function TabelaAtalhos() {
  return (
    <Table withRowBorders={false} verticalSpacing={4}>
      <Table.Tbody>
        {ATALHOS.map((a) => (
          <Table.Tr key={a.acao}>
            <Table.Td w={140}>
              {a.teclas.map((t) => (
                <Kbd key={t} mr={4}>
                  {t}
                </Kbd>
              ))}
            </Table.Td>
            <Table.Td>
              <Text size="sm">{a.acao}</Text>
            </Table.Td>
          </Table.Tr>
        ))}
      </Table.Tbody>
    </Table>
  );
}

export function ModalAtalhos({ aberto, aoFechar }: { aberto: boolean; aoFechar: () => void }) {
  return (
    <Modal opened={aberto} onClose={aoFechar} title="Atalhos de teclado" centered>
      <Stack gap="xs" data-testid="modal-atalhos">
        <Text size="sm" c="dimmed">
          Valem na fila e na auditoria, com a foto na tela.
        </Text>
        <TabelaAtalhos />
      </Stack>
    </Modal>
  );
}
