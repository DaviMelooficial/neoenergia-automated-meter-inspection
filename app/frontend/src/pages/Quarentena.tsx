import {
  Alert,
  Badge,
  Button,
  Card,
  Checkbox,
  CloseButton,
  Group,
  Modal,
  Pagination,
  Select,
  Stack,
  Table,
  Tabs,
  Text,
  Textarea,
  Title,
} from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import axios from "axios";
import { useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";

import { mensagemDeErro } from "../api/client";
import {
  LIMITE_QUARENTENA_FILTRO,
  quarentena,
  rotuloInconsistencia,
  type QuarentenaOut,
  type ResolverLoteQuarentenaIn,
  type ResolverLoteQuarentenaOut,
} from "../api/servicos";

const TIPOS = [
  "nota_exige_sem_foto",
  "foto_referenciada_ausente",
  "foto_sem_exigencia",
  "codigo_nao_mapeado",
  "foto_orfa",
  "medidor_multiplo",
  "posicao_invalida",
  "posicao_ausente",
];
const POR_PAGINA = 50;

type Aba = "bloqueantes" | "informativas" | "resolvidas";
type TipoInconsistencia = NonNullable<NonNullable<ResolverLoteQuarentenaIn["filtro"]>["tipo"]>;
type Severidade = "bloqueante" | "informativo";

const RECUSA: Record<string, string> = {
  nao_encontrado: "não encontrado",
  ja_resolvido: "já estava resolvido",
};
const registros = (n: number) => `${n.toLocaleString("pt-BR")} registro${n === 1 ? "" : "s"}`;
const plural = (n: number, s: string) => `${n.toLocaleString("pt-BR")} ${s}${n === 1 ? "" : "s"}`;

/** Resultado de um lote: resolvidos e recusados (com o motivo), contagem mudada ou erro. */
type Resultado =
  | { tipo: "ok"; r: ResolverLoteQuarentenaOut }
  | { tipo: "mudou"; atual: number }
  | { tipo: "erro"; mensagem: string };

/**
 * Supervisao: inconsistencias de dados. Bloqueantes primeiro, como pede o plano. Resolve um
 * a um ou em lote: os selecionados (ate 500) ou todos os pendentes do filtro, com a
 * contagem que estava na tela (se mudou, a API recusa e nada e resolvido).
 */
export function Quarentena() {
  const qc = useQueryClient();
  // ?lote=&tipo=&severidade=: vindo do detalhe do lote, ja filtrado.
  const [busca, setBusca] = useSearchParams();
  const lote = busca.get("lote") ?? undefined;
  const [aba, setAba] = useState<Aba>(() =>
    busca.get("severidade") === "informativo" ? "informativas" : "bloqueantes",
  );
  const [tipo, setTipo] = useState<string | null>(() => {
    const t = busca.get("tipo");
    return t && TIPOS.includes(t) ? t : null;
  });
  const [pagina, setPagina] = useState(1);
  const [resolvendo, setResolvendo] = useState<QuarentenaOut | null>(null);
  const [observacao, setObservacao] = useState("");
  const [selecionados, setSelecionados] = useState<Set<number>>(new Set());
  // "todos do filtro": o lote vai pelo filtro, com a contagem que estava na tela
  const [todosDoFiltro, setTodosDoFiltro] = useState(false);
  const [dialogoLote, setDialogoLote] = useState(false);
  const [obsLote, setObsLote] = useState("");
  const [enviando, setEnviando] = useState(false);
  const enviandoRef = useRef(false);
  const [resultado, setResultado] = useState<Resultado | null>(null);

  const severidade: Severidade | undefined =
    aba === "resolvidas" ? undefined : aba === "bloqueantes" ? "bloqueante" : "informativo";
  const params = {
    tipo: tipo ?? undefined,
    severidade,
    resolvido: aba === "resolvidas",
    lote,
    pagina,
    por_pagina: POR_PAGINA,
  };
  const lista = useQuery({ queryKey: ["quarentena", params], queryFn: () => quarentena.listar(params) });
  const resumo = useQuery({ queryKey: ["quarentena", "resumo"], queryFn: quarentena.resumo });

  const limparSelecao = () => {
    setSelecionados(new Set());
    setTodosDoFiltro(false);
  };

  const resolver = useMutation({
    mutationFn: ({ id, obs }: { id: number; obs: string }) => quarentena.resolver(id, obs || undefined),
    onSuccess: () => {
      notifications.show({ color: "green", message: "Registro resolvido." });
      setResolvendo(null);
      setObservacao("");
      void qc.invalidateQueries({ queryKey: ["quarentena"] });
    },
    onError: (e) => notifications.show({ color: "red", message: mensagemDeErro(e) }),
  });

  const total = lista.data?.total ?? 0;
  const totalPaginas = Math.max(1, Math.ceil(total / POR_PAGINA));
  const pendentes = aba !== "resolvidas";
  const idsPagina = (lista.data?.itens ?? []).filter((q) => !q.resolvido).map((q) => q.id);
  const marcadosPagina = idsPagina.filter((id) => selecionados.has(id)).length;
  const paginaToda = idsPagina.length > 0 && marcadosPagina === idsPagina.length;
  const quantidade = todosDoFiltro ? total : selecionados.size;
  const acimaDoTeto = todosDoFiltro && total > LIMITE_QUARENTENA_FILTRO;

  const alternar = (id: number) => {
    setTodosDoFiltro(false);
    setSelecionados((s) => {
      const novo = new Set(s);
      if (novo.has(id)) novo.delete(id);
      else novo.add(id);
      return novo;
    });
  };
  const alternarPagina = () => {
    setTodosDoFiltro(false);
    setSelecionados(paginaToda ? new Set() : new Set(idsPagina));
  };

  const enviarLote = async () => {
    if (enviandoRef.current || quantidade === 0 || acimaDoTeto) return; // duplo clique: um lote so
    enviandoRef.current = true;
    setEnviando(true);
    const obs = obsLote.trim() || null;
    const pedido: ResolverLoteQuarentenaIn = todosDoFiltro
      ? {
          filtro: {
            tipo: (tipo as TipoInconsistencia | null) ?? null,
            severidade: severidade ?? null,
            ...(lote ? { lote } : {}),
          },
          // o recorte visto: os pendentes do filtro ate o maior id da consulta, que eram `total`
          ate_id: lista.data?.ate_id ?? null,
          esperado: total,
          observacao: obs,
        }
      : { ids: [...selecionados], observacao: obs };
    try {
      setResultado({ tipo: "ok", r: await quarentena.resolverLote(pedido) });
    } catch (err) {
      const dados = axios.isAxiosError(err) && err.response?.status === 409 ? err.response.data : undefined;
      const atual = (dados as { atual?: unknown } | undefined)?.atual;
      setResultado(
        typeof atual === "number"
          ? { tipo: "mudou", atual }
          : { tipo: "erro", mensagem: mensagemDeErro(err, "não foi possível resolver o lote") },
      );
    } finally {
      enviandoRef.current = false;
      setEnviando(false);
      setDialogoLote(false);
      setObsLote("");
      limparSelecao();
      void qc.invalidateQueries({ queryKey: ["quarentena"] });
    }
  };

  return (
    <Stack>
      <Group justify="space-between" align="end">
        <Title order={2} className="k-titulo">
          Quarentena
        </Title>
        <Group gap="xs">
          {resumo.data &&
            Object.entries(resumo.data).map(([t, n]) => (
              <Badge key={t} variant="light" tt="none" color={n.pendentes ? "yellow" : "gray"}>
                {rotuloInconsistencia(t)}: {n.pendentes.toLocaleString("pt-BR")}
              </Badge>
            ))}
        </Group>
      </Group>
      <Group>
        <Tabs
          value={aba}
          onChange={(v) => {
            setAba((v as Aba) ?? "bloqueantes");
            setPagina(1);
            limparSelecao();
          }}
        >
          <Tabs.List>
            <Tabs.Tab value="bloqueantes">Bloqueantes</Tabs.Tab>
            <Tabs.Tab value="informativas">Informativas</Tabs.Tab>
            <Tabs.Tab value="resolvidas">Resolvidas</Tabs.Tab>
          </Tabs.List>
        </Tabs>
        <Select
          placeholder="todos os tipos"
          aria-label="tipo"
          clearable
          data={TIPOS.map((t) => ({ value: t, label: rotuloInconsistencia(t) }))}
          value={tipo}
          onChange={(v) => {
            setTipo(v);
            setPagina(1);
            limparSelecao();
          }}
          w={260}
        />
        {lote && (
          <Badge
            variant="light"
            color="gray"
            size="lg"
            data-testid="filtro-lote"
            rightSection={
              <CloseButton
                size="xs"
                aria-label="remover o filtro do lote"
                onClick={() => {
                  setBusca({});
                  setPagina(1);
                  limparSelecao();
                }}
              />
            }
          >
            Lote {lote}
          </Badge>
        )}
        <Text size="sm" c="dimmed" data-testid="total-quarentena">
          {lista.data ? registros(total) : "…"}
        </Text>
      </Group>

      {pendentes && (
        <Group justify="space-between" wrap="wrap">
          <Group gap="md">
            <Checkbox
              label={`Selecionar todos da página (${idsPagina.length})`}
              checked={paginaToda && !todosDoFiltro}
              indeterminate={marcadosPagina > 0 && !paginaToda && !todosDoFiltro}
              disabled={idsPagina.length === 0}
              onChange={alternarPagina}
              data-testid="sel-pagina"
            />
            <Checkbox
              label={`Selecionar todos os ${total.toLocaleString("pt-BR")} do filtro`}
              checked={todosDoFiltro}
              disabled={total === 0}
              onChange={() => {
                setSelecionados(new Set());
                setTodosDoFiltro((t) => !t);
              }}
              data-testid="sel-filtro"
            />
            <Text size="sm" c="dimmed" role="status" aria-live="polite" data-testid="contagem-selecao">
              {plural(quantidade, "selecionado")}
            </Text>
          </Group>
          <Button disabled={quantidade === 0} onClick={() => setDialogoLote(true)} data-testid="btn-resolver-lote">
            Resolver selecionados
          </Button>
        </Group>
      )}

      {resultado?.tipo === "ok" && (
        <Alert
          color={resultado.r.recusados ? "yellow" : "green"}
          title={`${plural(resultado.r.resolvidos, "resolvido")}, ${plural(resultado.r.recusados, "recusado")}`}
          withCloseButton
          onClose={() => setResultado(null)}
          role="status"
          data-testid="resultado-lote"
        >
          {resultado.r.itens
            .filter((i) => !i.ok)
            .map((i) => (
              <Text key={i.id} size="sm">
                registro #{i.id}: {RECUSA[i.recusa ?? ""] ?? "recusado"}
              </Text>
            ))}
        </Alert>
      )}
      {resultado?.tipo === "mudou" && (
        <Alert
          color="yellow"
          title="A lista mudou; nada foi resolvido"
          withCloseButton
          onClose={() => setResultado(null)}
          role="alert"
          data-testid="resultado-mudou"
        >
          Agora são {registros(resultado.atual)} pendentes neste filtro. Confira e selecione de novo.
        </Alert>
      )}
      {resultado?.tipo === "erro" && (
        <Alert color="red" withCloseButton onClose={() => setResultado(null)} role="alert">
          {resultado.mensagem}
        </Alert>
      )}

      <Card withBorder className="k-card" p={0}>
        <Table striped highlightOnHover verticalSpacing="sm" horizontalSpacing="md">
          <Table.Thead>
            <Table.Tr>
              {pendentes && <Table.Th w={40} />}
              <Table.Th>#</Table.Th>
              <Table.Th>Tipo</Table.Th>
              <Table.Th>Severidade</Table.Th>
              <Table.Th>Leitura</Table.Th>
              <Table.Th>Detalhe</Table.Th>
              <Table.Th>Criado</Table.Th>
              <Table.Th />
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {lista.data?.itens.map((q) => (
              <Table.Tr key={q.id}>
                {pendentes && (
                  <Table.Td>
                    <Checkbox
                      aria-label={`selecionar registro ${q.id}`}
                      checked={todosDoFiltro || selecionados.has(q.id)}
                      disabled={todosDoFiltro || q.resolvido}
                      onChange={() => alternar(q.id)}
                      data-testid={`sel-${q.id}`}
                    />
                  </Table.Td>
                )}
                <Table.Td>{q.id}</Table.Td>
                <Table.Td>
                  <Badge variant="light" color="gray" tt="none">
                    {rotuloInconsistencia(q.tipo)}
                  </Badge>
                </Table.Td>
                <Table.Td>
                  <Badge color={q.severidade === "bloqueante" ? "red" : "yellow"} variant="light">
                    {q.severidade}
                  </Badge>
                </Table.Td>
                <Table.Td>{q.leitura_id ?? (q.foto_id ? `foto ${q.foto_id}` : "—")}</Table.Td>
                <Table.Td>
                  <Text size="xs" ff="monospace" lineClamp={2}>
                    {q.detalhe ? JSON.stringify(q.detalhe) : ""}
                  </Text>
                </Table.Td>
                <Table.Td>{new Date(q.criado_em).toLocaleDateString("pt-BR")}</Table.Td>
                <Table.Td>
                  {q.resolvido ? (
                    <Text size="xs" c="dimmed">
                      {q.resolvido_por}
                    </Text>
                  ) : (
                    <Button size="xs" variant="light" onClick={() => setResolvendo(q)}>
                      Resolver
                    </Button>
                  )}
                </Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      </Card>
      <Pagination
        total={totalPaginas}
        value={pagina}
        onChange={(n) => {
          setPagina(n);
          // "todos do filtro" vale em qualquer pagina; a selecao manual e so da pagina vista
          setSelecionados(new Set());
        }}
      />

      <Modal opened={resolvendo !== null} onClose={() => setResolvendo(null)} title="Resolver registro">
        <Stack>
          <Text size="sm">
            <b>{resolvendo ? rotuloInconsistencia(resolvendo.tipo) : ""}</b> · leitura{" "}
            {resolvendo?.leitura_id ?? "—"}
          </Text>
          <Textarea
            label="Observação"
            value={observacao}
            onChange={(e) => setObservacao(e.currentTarget.value)}
            autosize
            minRows={3}
          />
          <Button
            loading={resolver.isPending}
            onClick={() => resolvendo && resolver.mutate({ id: resolvendo.id, obs: observacao })}
          >
            Marcar como resolvido
          </Button>
        </Stack>
      </Modal>

      <Modal
        opened={dialogoLote}
        onClose={() => setDialogoLote(false)}
        // enviando: sem Esc, clique fora ou X; o resultado precisa chegar na tela
        closeOnEscape={!enviando}
        closeOnClickOutside={!enviando}
        withCloseButton={!enviando}
        title={<Text fw={700}>Resolver em lote</Text>}
        centered
      >
        <Stack gap="sm">
          {todosDoFiltro && (
            <Text size="sm" data-testid="aviso-filtro">
              Serão resolvidos {registros(quantidade)} do filtro
              {tipo ? ` (${rotuloInconsistencia(tipo)})` : ""}, dos quais a tela mostra só uma página.
              Se a lista mudar antes da confirmação, nada é resolvido.
            </Text>
          )}
          {acimaDoTeto && (
            <Alert color="yellow" data-testid="aviso-teto">
              O lote por filtro aceita até {registros(LIMITE_QUARENTENA_FILTRO)}. Escolha um tipo para
              dividir o filtro.
            </Alert>
          )}
          <Textarea
            label="Observação"
            placeholder="opcional"
            value={obsLote}
            onChange={(e) => setObsLote(e.currentTarget.value)}
            autosize
            minRows={2}
            disabled={enviando}
          />
          <Text fw={600} data-testid="pergunta-lote">
            Resolver {registros(quantidade)}?
          </Text>
          <Group justify="flex-end">
            <Button variant="default" onClick={() => setDialogoLote(false)} disabled={enviando}>
              Cancelar
            </Button>
            <Button
              loading={enviando}
              disabled={acimaDoTeto}
              onClick={() => void enviarLote()}
              data-testid="confirmar-lote"
            >
              Resolver {registros(quantidade)}
            </Button>
          </Group>
        </Stack>
      </Modal>
    </Stack>
  );
}
