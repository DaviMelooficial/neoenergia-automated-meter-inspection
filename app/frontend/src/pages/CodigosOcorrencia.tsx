import { Alert, Badge, Button, Card, Group, List, Modal, Stack, Table, Text, TextInput, Title } from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useMemo, useRef, useState } from "react";

import { mensagemDeErro } from "../api/client";
import { notas, type PreviaPlanilhaNotas } from "../api/servicos";

const MOSTRAR = 8;

/** Lista curta com "e mais N". */
function Resumida({ itens }: { itens: string[] }) {
  if (itens.length === 0) return null;
  return (
    <List size="sm">
      {itens.slice(0, MOSTRAR).map((x) => (
        <List.Item key={x}>{x}</List.Item>
      ))}
      {itens.length > MOSTRAR && <List.Item>e mais {itens.length - MOSTRAR}</List.Item>}
    </List>
  );
}

/**
 * Admin: os codigos de ocorrencia (notas do leiturista) que a importacao usa, e a troca da
 * planilha com previa: o que entra, o que muda e o que nao esta mais na planilha (continua
 * cadastrado). So grava depois de confirmar.
 */
export function CodigosOcorrencia() {
  const qc = useQueryClient();
  const lista = useQuery({ queryKey: ["notas"], queryFn: notas.listar });
  const entrada = useRef<HTMLInputElement>(null);
  const [busca, setBusca] = useState("");
  const [arquivo, setArquivo] = useState<File | null>(null);
  const [previa, setPrevia] = useState<PreviaPlanilhaNotas | null>(null);
  const [erro, setErro] = useState<string | null>(null);

  const ver = useMutation({
    mutationFn: (f: File) => notas.enviarPlanilha(f, false),
    onSuccess: (p) => setPrevia(p),
    onError: (e) => setErro(mensagemDeErro(e, "não foi possível ler a planilha")),
  });
  const confirmar = useMutation({
    mutationFn: (f: File) => notas.enviarPlanilha(f, true),
    onSuccess: () => {
      notifications.show({ color: "green", message: "Códigos de ocorrência atualizados." });
      setPrevia(null);
      setArquivo(null);
      void qc.invalidateQueries({ queryKey: ["notas"] });
    },
    onError: (e) => setErro(mensagemDeErro(e, "não foi possível gravar a planilha")),
  });

  const filtrados = useMemo(() => {
    const t = busca.trim().toLowerCase();
    return (lista.data ?? []).filter(
      (n) => !t || n.codigo.toLowerCase().includes(t) || n.descricao.toLowerCase().includes(t),
    );
  }, [lista.data, busca]);

  const escolher = (f: File | undefined) => {
    if (!f) return;
    setErro(null);
    setArquivo(f);
    ver.mutate(f);
  };
  const fechar = () => {
    setPrevia(null);
    setArquivo(null);
  };
  const semMudanca = previa && previa.novos.length === 0 && previa.alterados.length === 0;

  return (
    <Stack>
      <Group justify="space-between">
        <Title order={2} className="k-titulo">
          Códigos de ocorrência
        </Title>
        <Button onClick={() => entrada.current?.click()} loading={ver.isPending}>
          Enviar planilha
        </Button>
        <input
          ref={entrada}
          type="file"
          accept=".xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
          hidden
          data-testid="entrada-planilha"
          onChange={(e) => {
            escolher(e.currentTarget.files?.[0]);
            e.currentTarget.value = "";
          }}
        />
      </Group>
      <Text size="sm" c="dimmed">
        A importação dos lotes usa esta lista. A planilha tem as colunas NOTA, DESCRIÇÃO e NOTA EXIGE
        FOTO? (SIM ou NÃO).
      </Text>
      {erro && (
        <Alert color="red" role="alert" data-testid="erro-planilha">
          {erro}
        </Alert>
      )}
      {lista.isError && (
        <Alert color="red" role="alert" data-testid="erro-lista-codigos">
          {mensagemDeErro(lista.error, "não foi possível carregar os códigos")}
        </Alert>
      )}
      {lista.data && lista.data.length === 0 && (
        <Alert color="yellow" data-testid="sem-codigos">
          Nenhum código cadastrado. Envie a planilha antes de importar o primeiro lote.
        </Alert>
      )}
      <TextInput
        placeholder="buscar por código ou descrição"
        aria-label="buscar código"
        value={busca}
        onChange={(e) => setBusca(e.currentTarget.value)}
        w={320}
      />
      <Card withBorder className="k-card" p={0}>
        <Table striped verticalSpacing="xs" horizontalSpacing="md">
          <Table.Thead>
            <Table.Tr>
              <Table.Th>Código</Table.Th>
              <Table.Th>Descrição</Table.Th>
              <Table.Th>Exige foto</Table.Th>
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {filtrados.map((n) => (
              <Table.Tr key={n.codigo}>
                <Table.Td ff="monospace">{n.codigo}</Table.Td>
                <Table.Td>{n.descricao}</Table.Td>
                <Table.Td>
                  {n.exige_foto ? <Badge variant="light">sim</Badge> : <Badge variant="light" color="gray">não</Badge>}
                </Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
        {lista.data && lista.data.length > 0 && filtrados.length === 0 && (
          <Text c="dimmed" ta="center" p="lg" data-testid="busca-sem-codigos">
            Nenhum código com essa busca.
          </Text>
        )}
      </Card>

      <Modal opened={previa !== null} onClose={fechar} title={<Text fw={700}>Conferir a planilha</Text>} size="lg">
        {previa && (
          <Stack gap="sm" data-testid="previa-planilha">
            <Text size="sm">
              {previa.total_planilha} códigos na planilha: {previa.novos.length} novos,{" "}
              {previa.alterados.length} alterados e {previa.sem_mudanca} sem mudança.
            </Text>
            {previa.novos.length > 0 && (
              <div>
                <Text size="sm" fw={600}>
                  Novos
                </Text>
                <Resumida itens={previa.novos.map((n) => `${n.codigo}: ${n.descricao}`)} />
              </div>
            )}
            {previa.alterados.length > 0 && (
              <div>
                <Text size="sm" fw={600}>
                  Alterados
                </Text>
                <Resumida
                  itens={previa.alterados.map((n) => {
                    const mudou = [
                      n.descricao !== n.descricao_antes ? `descrição "${n.descricao_antes}" → "${n.descricao}"` : null,
                      n.exige_foto !== n.exige_foto_antes
                        ? `exige foto: ${n.exige_foto_antes ? "sim" : "não"} → ${n.exige_foto ? "sim" : "não"}`
                        : null,
                    ].filter(Boolean);
                    return `${n.codigo}: ${mudou.join("; ")}`;
                  })}
                />
              </div>
            )}
            {previa.ausentes_na_planilha.length > 0 && (
              <Alert color="gray" variant="light">
                {previa.ausentes_na_planilha.length} códigos cadastrados não estão na planilha e
                continuam cadastrados: {previa.ausentes_na_planilha.slice(0, MOSTRAR).join(", ")}
                {previa.ausentes_na_planilha.length > MOSTRAR ? "…" : ""}
              </Alert>
            )}
            {semMudanca && <Text size="sm">Nada muda com esta planilha.</Text>}
            <Group justify="flex-end">
              <Button variant="default" onClick={fechar}>
                Cancelar
              </Button>
              <Button
                disabled={Boolean(semMudanca) || !arquivo}
                loading={confirmar.isPending}
                onClick={() => arquivo && confirmar.mutate(arquivo)}
                data-testid="confirmar-planilha"
              >
                Gravar
              </Button>
            </Group>
          </Stack>
        )}
      </Modal>
    </Stack>
  );
}
