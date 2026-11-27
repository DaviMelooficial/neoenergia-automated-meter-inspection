import { Alert, Button, Group, Modal, Radio, Stack, Text, Textarea } from "@mantine/core";
import { useEffect, useState } from "react";

import { MOTIVOS, rotuloMotivo, type MotivoAnalista } from "../api/servicos";

export interface PedidoLote {
  decisao: "aprovada" | "reprovada";
  motivo: MotivoAnalista | null;
  observacao: string | null;
}

interface Props {
  aberto: boolean;
  decisao: "aprovada" | "reprovada";
  quantidade: number;
  /** Motivo ja escolhido ao abrir (filtro ativo ou motivo comum da selecao); editavel. */
  motivoInicial: MotivoAnalista | null;
  observacaoInicial?: string;
  /** Quantas selecionadas tem como 1o motivo sugerido um diferente do escolhido. */
  divergentes: (motivo: MotivoAnalista) => number;
  /** Selecionadas cuja miniatura nao foi carregada: o analista nao as viu. */
  naoCarregadas?: number;
  enviando: boolean;
  onCancelar: () => void;
  onConfirmar: (pedido: PedidoLote) => void;
}

const fotos = (n: number) => `${n} foto${n === 1 ? "" : "s"}`;

/**
 * Clique final de um lote: a decisao so vai para a API daqui, com a contagem e o motivo
 * escritos na pergunta ("Reprovar 37 fotos com motivo Foco?"). Um lote leva um motivo so.
 */
export function DialogoLote(p: Props) {
  const [motivo, setMotivo] = useState<MotivoAnalista | null>(p.motivoInicial);
  const [observacao, setObservacao] = useState(p.observacaoInicial ?? "");
  useEffect(() => {
    if (p.aberto) {
      setMotivo(p.motivoInicial);
      setObservacao(p.observacaoInicial ?? "");
    }
  }, [p.aberto, p.motivoInicial, p.observacaoInicial]);

  const reprovar = p.decisao === "reprovada";
  const valido = !reprovar || (motivo !== null && (motivo !== "outro" || observacao.trim() !== ""));
  const pergunta = reprovar
    ? motivo
      ? `Reprovar ${fotos(p.quantidade)} com motivo ${rotuloMotivo(motivo)}?`
      : `Reprovar ${fotos(p.quantidade)}?`
    : `Aprovar ${fotos(p.quantidade)}?`;
  const divergentes = reprovar && motivo ? p.divergentes(motivo) : 0;

  return (
    <Modal
      opened={p.aberto}
      onClose={p.onCancelar}
      // enviando: sem Esc, clique fora ou X; o resultado do lote precisa chegar na tela
      closeOnEscape={!p.enviando}
      closeOnClickOutside={!p.enviando}
      withCloseButton={!p.enviando}
      title={<Text fw={700}>{reprovar ? "Reprovar em lote" : "Aprovar em lote"}</Text>}
      centered
    >
      <Stack gap="sm">
        {reprovar && (
          <>
            <Radio.Group
              label="Motivo (um só para o lote)"
              value={motivo ?? ""}
              onChange={(v) => setMotivo((v || null) as MotivoAnalista | null)}
            >
              <Stack gap={4} mt={6}>
                {MOTIVOS.map((m) => (
                  <Radio key={m.valor} value={m.valor} label={m.rotulo} />
                ))}
              </Stack>
            </Radio.Group>
            <Textarea
              label="Observação"
              placeholder={motivo === "outro" ? "obrigatória para 'outro'" : "opcional"}
              value={observacao}
              onChange={(e) => setObservacao(e.currentTarget.value)}
              autosize
              minRows={2}
            />
            {divergentes > 0 && (
              <Alert color="yellow" data-testid="aviso-divergentes">
                {fotos(divergentes)} da seleção têm outro motivo sugerido pelo modelo. Confira antes de
                confirmar, ou filtre por motivo para reprovar lotes do mesmo motivo.
              </Alert>
            )}
          </>
        )}
        {!reprovar && (
          <Text size="sm" c="dimmed">
            As fotos saem da fila como aprovadas pelo analista.
          </Text>
        )}
        {(p.naoCarregadas ?? 0) > 0 && (
          <Alert color="orange" data-testid="aviso-nao-carregadas">
            {fotos(p.naoCarregadas!)} da seleção ainda não tiveram a miniatura carregada: você não as
            viu. Role a grade até elas antes de confirmar.
          </Alert>
        )}
        <Text fw={600} data-testid="pergunta-lote">
          {pergunta}
        </Text>
        <Group justify="flex-end">
          <Button variant="default" onClick={p.onCancelar} disabled={p.enviando}>
            Cancelar
          </Button>
          <Button
            color={reprovar ? "red" : "green"}
            disabled={!valido}
            loading={p.enviando}
            data-testid="confirmar-lote"
            onClick={() =>
              p.onConfirmar({
                decisao: p.decisao,
                motivo: reprovar ? motivo : null,
                observacao: observacao.trim() || null,
              })
            }
          >
            {reprovar ? "Reprovar" : "Aprovar"} {fotos(p.quantidade)}
          </Button>
        </Group>
      </Stack>
    </Modal>
  );
}
