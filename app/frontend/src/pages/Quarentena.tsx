import {
  Alert,
  Badge,
  Button,
  Card,
  Checkbox,
  Group,
  Modal,
  Select,
  Stack,
  Tabs,
  Text,
  Textarea,
  TextInput,
  Title,
} from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import axios from "axios";
import { useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";

import { mensagemDeErro } from "../api/client";
import {
  LIMITE_QUARENTENA_FILTRO,
  operacao,
  quarentena,
  rotuloInconsistencia,
  type QuarentenaOut,
  type ResolverLoteQuarentenaIn,
  type ResolverLoteQuarentenaOut,
} from "../api/servicos";
import { useFoto, useRevogarFotos } from "../components/fotos";
import { dataHora, loteCurto } from "../components/formato";
import { TabelaDados, type Coluna } from "../components/TabelaDados";
import { VisualizadorFoto } from "../components/VisualizadorFoto";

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

/** Nomes dos campos do detalhe da inconsistencia, para a tela. */
const CAMPO_DETALHE: Record<string, string> = {
  quantidade: "medidores",
  medidores: "medidores",
  codigo: "código",
  nota: "nota",
  valor: "valor",
  posicao: "leitura declarada",
  arquivo: "arquivo",
  foto: "foto",
  fotos: "fotos",
  linha: "linha",
  linha_csv: "linha do CSV",
  resolucao: "observação",
};

/** O detalhe em texto ("medidores: 2 · observação: conferido"), sem JSON. */
export function detalheEmTexto(detalhe: Record<string, unknown> | null | undefined): string {
  if (!detalhe) return "";
  const partes: string[] = [];
  for (const [k, v] of Object.entries(detalhe)) {
    if (k === "resolucao_em_lote") {
      if (v) partes.push("resolvido em lote");
      continue;
    }
    const valor = Array.isArray(v) ? v.join(", ") : typeof v === "object" && v !== null ? JSON.stringify(v) : String(v);
    partes.push(`${CAMPO_DETALHE[k] ?? k.replace(/_/g, " ")}: ${valor}`);
  }
  return partes.join(" · ");
}

function FotoOrfa({ id, aoFechar }: { id: number; aoFechar: () => void }) {
  const foto = useFoto(`/api/fotos/${id}/arquivo`);
  return (
    <Modal opened onClose={aoFechar} title="Foto sem registro" size="lg" centered>
      {foto.isError ? (
        <Text c="dimmed">A foto não está mais disponível.</Text>
      ) : (
        <VisualizadorFoto src={foto.data ?? null} carregando={foto.isLoading} ativo={false} />
      )}
    </Modal>
  );
}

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
  useRevogarFotos();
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
  const [medidor, setMedidor] = useState("");
  const [leituraBusca, setLeituraBusca] = useState("");
  const [busca2, setBusca2] = useState<{ medidor?: string; leitura?: number }>({});
  const [fotoAberta, setFotoAberta] = useState<number | null>(null);
  const [exportando, setExportando] = useState(false);
  const lotes = useQuery({ queryKey: ["lotes"], queryFn: operacao.lotes });

  const severidade: Severidade | undefined =
    aba === "resolvidas" ? undefined : aba === "bloqueantes" ? "bloqueante" : "informativo";
  const params = {
    tipo: tipo ?? undefined,
    severidade,
    resolvido: aba === "resolvidas",
    lote,
    ...busca2,
    pagina,
    por_pagina: POR_PAGINA,
  };
  // o lote por filtro da API nao filtra por medidor nem por leitura
  const comBusca = busca2.medidor !== undefined || busca2.leitura !== undefined;
  const filtrarLote = (v: string | null) => {
    const novo = new URLSearchParams(busca);
    if (v) novo.set("lote", v);
    else novo.delete("lote");
    setBusca(novo);
    setPagina(1);
    limparSelecao();
  };
  const buscar = () => {
    const n = Number(leituraBusca.trim());
    setBusca2({
      medidor: medidor.trim() || undefined,
      leitura: leituraBusca.trim() && Number.isInteger(n) ? n : undefined,
    });
    setPagina(1);
    limparSelecao();
  };
  const exportar = async () => {
    setExportando(true);
    try {
      const nome = await quarentena.exportar({
        tipo: params.tipo,
        severidade: params.severidade,
        resolvido: params.resolvido,
        lote: params.lote,
        medidor: params.medidor,
        leitura: params.leitura,
      });
      notifications.show({ color: "green", message: `Arquivo ${nome} baixado.` });
    } catch (e) {
      notifications.show({ color: "red", message: mensagemDeErro(e, "falha na exportação") });
    } finally {
      setExportando(false);
    }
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

  const colunas: Coluna<QuarentenaOut>[] = [
    ...(pendentes
      ? [
          {
            chave: "sel",
            rotulo: "",
            largura: 40,
            render: (q: QuarentenaOut) => (
              <Checkbox
                aria-label={`selecionar registro ${q.id}`}
                checked={todosDoFiltro || selecionados.has(q.id)}
                disabled={todosDoFiltro || q.resolvido}
                onChange={() => alternar(q.id)}
                data-testid={`sel-${q.id}`}
              />
            ),
          },
        ]
      : []),
    { chave: "id", rotulo: "#", render: (q) => q.id },
    {
      chave: "tipo",
      rotulo: "Tipo",
      render: (q) => (
        <Badge variant="light" color="gray" tt="none">
          {rotuloInconsistencia(q.tipo)}
        </Badge>
      ),
    },
    {
      chave: "severidade",
      rotulo: "Severidade",
      render: (q) => (
        <Badge color={q.severidade === "bloqueante" ? "red" : "yellow"} variant="light">
          {q.severidade}
        </Badge>
      ),
    },
    {
      chave: "leitura",
      rotulo: "Leitura",
      render: (q) =>
        q.leitura_id ? (
          <Link to={`/consulta?leitura=${q.leitura_id}`} data-testid={`link-leitura-${q.leitura_id}`}>
            {q.leitura_id}
            {q.medidores?.length ? ` · ${q.medidores.join(" / ")}` : ""}
          </Link>
        ) : q.foto_id ? (
          <Button size="compact-xs" variant="subtle" onClick={() => setFotoAberta(q.foto_id!)}>
            Ver foto
          </Button>
        ) : (
          "—"
        ),
    },
    {
      chave: "detalhe",
      rotulo: "Detalhe",
      render: (q) => (
        <Text size="xs" lineClamp={2}>
          {detalheEmTexto(q.detalhe)}
        </Text>
      ),
    },
    { chave: "criado", rotulo: "Registrado em", render: (q) => dataHora(q.criado_em) },
    {
      chave: "acao",
      rotulo: "",
      render: (q) =>
        q.resolvido ? (
          <Text size="xs" c="dimmed">
            {q.resolvido_por_nome ?? "resolvido"}
            {q.resolvido_em ? `, ${dataHora(q.resolvido_em)}` : ""}
          </Text>
        ) : (
          <Button size="xs" variant="light" onClick={() => setResolvendo(q)}>
            Resolver
          </Button>
        ),
    },
  ];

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
        <Select
          placeholder="todos os lotes"
          aria-label="lote"
          clearable
          searchable
          data={[
            ...(lotes.data ?? []).map((l) => ({ value: l.nome, label: loteCurto(l.nome) })),
            ...(lote && !(lotes.data ?? []).some((l) => l.nome === lote) ? [{ value: lote, label: loteCurto(lote) }] : []),
          ]}
          value={lote ?? null}
          onChange={filtrarLote}
          w={200}
          data-testid="filtro-lote"
        />
        <Text size="sm" c="dimmed" data-testid="total-quarentena">
          {lista.data ? registros(total) : "…"}
        </Text>
      </Group>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          buscar();
        }}
      >
        <Group align="flex-end" gap="sm">
          <TextInput
            label="Medidor"
            placeholder="número do medidor"
            value={medidor}
            onChange={(e) => setMedidor(e.currentTarget.value)}
            w={200}
            data-testid="busca-medidor"
          />
          <TextInput
            label="Leitura"
            placeholder="nº da leitura"
            value={leituraBusca}
            onChange={(e) => setLeituraBusca(e.currentTarget.value)}
            w={140}
            data-testid="busca-leitura"
          />
          <Button type="submit" variant="default">
            Buscar
          </Button>
          {comBusca && (
            <Button
              variant="subtle"
              onClick={() => {
                setMedidor("");
                setLeituraBusca("");
                setBusca2({});
                setPagina(1);
              }}
            >
              Limpar busca
            </Button>
          )}
          <Button variant="default" ml="auto" loading={exportando} onClick={() => void exportar()} data-testid="exportar-quarentena">
            Exportar CSV
          </Button>
        </Group>
      </form>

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
              disabled={total === 0 || comBusca}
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
        <TabelaDados
          testid="tabela-quarentena"
          colunas={colunas}
          linhas={lista.data?.itens}
          chave={(q) => q.id}
          carregando={lista.isLoading}
          erro={lista.error}
          aoTentarDeNovo={() => void lista.refetch()}
          vazio={
            aba === "resolvidas"
              ? "Nenhum registro resolvido com esses filtros."
              : "Nenhuma inconsistência pendente com esses filtros."
          }
          pagina={pagina}
          porPagina={POR_PAGINA}
          total={total}
          aoPaginar={(n) => {
            setPagina(n);
            // "todos do filtro" vale em qualquer pagina; a selecao manual e so da pagina vista
            setSelecionados(new Set());
          }}
        />
      </Card>
      {fotoAberta !== null && <FotoOrfa id={fotoAberta} aoFechar={() => setFotoAberta(null)} />}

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
