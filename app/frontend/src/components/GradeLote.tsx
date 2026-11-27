import {
  Alert,
  Badge,
  Box,
  Button,
  Card,
  Center,
  Checkbox,
  Chip,
  Grid,
  Group,
  Image,
  Loader,
  Modal,
  Pagination,
  Select,
  SimpleGrid,
  Stack,
  Table,
  Text,
  UnstyledButton,
} from "@mantine/core";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import axios from "axios";
import { useEffect, useMemo, useRef, useState } from "react";

import { mensagemDeErro, SessaoExpirada } from "../api/client";
import {
  fila,
  MOTIVOS,
  type DecisaoLoteOut,
  type FilaSugerida,
  type LeituraResumoOut,
  type MotivoAnalista,
} from "../api/servicos";
import { DialogoLote, type PedidoLote } from "./DialogoLote";
import { chaveFoto, useFoto } from "./fotos";
import { MotivosSugeridos, SugestaoModelo } from "./PainelLeitura";
import { aplicarClique } from "./selecao";
import { VisualizadorFoto } from "./VisualizadorFoto";

/** Filtro por 1o motivo sugerido; "sem_motivo" = leitura sem motivo (sem display, por ex.). */
type FiltroMotivo = MotivoAnalista | "sem_motivo" | null;

const TAMANHOS = ["48", "96", "192"]; // por_pagina; a API aceita ate 200 por lote

interface Props {
  fila: FilaSugerida;
  /** Miniaturas (com foto) ou lista (sem foto). */
  modo: "miniaturas" | "lista";
  /** Quais decisoes em lote esta fila oferece. */
  acoes: { reprovar: boolean; aprovar: boolean };
  /** Motivo e observacao ja preenchidos ao abrir o dialogo de reprovar (sem foto: "outro"). */
  motivoPadrao?: MotivoAnalista;
  observacaoPadrao?: string;
  onDecidiu?: () => void;
}

const top1 = (l: LeituraResumoOut): MotivoAnalista | "sem_motivo" =>
  l.motivo_sugerido?.[0]?.motivo ?? "sem_motivo";

const pDiscreto = (p: number | null | undefined) =>
  p == null ? "" : `p ${p.toFixed(2).replace(".", ",")}`;

/** Carrega a miniatura so quando ela entra na tela (sem IntersectionObserver, carrega ja). */
function useVisivel<T extends Element>() {
  const ref = useRef<T>(null);
  const [visivel, setVisivel] = useState(typeof IntersectionObserver === "undefined");
  useEffect(() => {
    if (visivel || !ref.current) return;
    const obs = new IntersectionObserver(
      (entradas) => {
        if (entradas.some((e) => e.isIntersecting)) setVisivel(true);
      },
      { rootMargin: "200px" },
    );
    obs.observe(ref.current);
    return () => obs.disconnect();
  }, [visivel]);
  return [ref, visivel] as const;
}

function Miniatura({ url, alt }: { url: string | null; alt: string }) {
  const [ref, visivel] = useVisivel<HTMLDivElement>();
  const { data: src, isLoading, isError } = useFoto(url, visivel);
  return (
    <Box ref={ref} h={160} bg="var(--mantine-color-default-hover)" style={{ borderRadius: 4 }}>
      {src ? (
        <Image src={src} alt={alt} h={160} fit="contain" />
      ) : (
        <Center h={160}>
          {isError ? (
            <Text size="xs" c="red">
              foto indisponível
            </Text>
          ) : url === null ? (
            <Text size="xs" c="dimmed">
              sem foto
            </Text>
          ) : isLoading || !visivel ? (
            <Loader size="sm" />
          ) : null}
        </Center>
      )}
    </Box>
  );
}

function FotoGrande({ leitura }: { leitura: LeituraResumoOut }) {
  const { data: src, isLoading } = useFoto(leitura.foto_principal?.url ?? null);
  return (
    <VisualizadorFoto
      src={src ?? null}
      carregando={isLoading}
      alt={`foto da leitura ${leitura.id}, medidor ${leitura.medidores.join("/")}`}
    />
  );
}

/**
 * Decisao em lote de uma fila sugerida: grade de miniaturas (ou lista, sem foto) com
 * selecao por checkbox, "todas da pagina" e Shift+clique para faixa; filtro pelo motivo
 * sugerido para reprovar lotes homogeneos. Nada e decidido sem o clique de confirmacao no
 * dialogo. Depois do lote a pagina e consultada de novo (as aceitas saem e os proximos
 * itens entram, sem pular ninguem) e as recusadas ficam visiveis, com o motivo, ate o
 * analista clicar em "Atualizar lista".
 */
/** Erro em que a API com certeza nao gravou nada: recusa de validacao (4xx) ou sessao
 * perdida antes da requisicao. Timeout, rede ou 5xx deixam o resultado incerto. */
function nadaDecidido(err: unknown): boolean {
  if (err instanceof SessaoExpirada) return true;
  const status = axios.isAxiosError(err) ? err.response?.status : undefined;
  return status !== undefined && status >= 400 && status < 500;
}

export function GradeLote(p: Props) {
  const qc = useQueryClient();
  const [pagina, setPagina] = useState(1);
  const [porPagina, setPorPagina] = useState(TAMANHOS[0]);
  const [filtro, setFiltro] = useState<FiltroMotivo>(null);
  const [selecionados, setSelecionados] = useState<Set<number>>(new Set());
  // Ancora do Shift+clique: o id do ultimo item clicado (o indice muda quando a lista muda).
  const [ancora, setAncora] = useState<number | null>(null);
  const [decididas, setDecididas] = useState<Set<number>>(new Set());
  // Recusadas do ultimo lote, com o item: continuam na grade mesmo se a nova consulta nao
  // as trouxer mais (decididas ou reservadas por outro analista).
  const [recusadas, setRecusadas] = useState<Map<number, { item: LeituraResumoOut; erro: string }>>(
    new Map(),
  );
  const [resultado, setResultado] = useState<DecisaoLoteOut | null>(null);
  const [erro, setErro] = useState<string | null>(null);
  const [dialogo, setDialogo] = useState<"aprovada" | "reprovada" | null>(null);
  const [enviando, setEnviando] = useState(false);
  const enviandoRef = useRef(false);
  const [aberta, setAberta] = useState<LeituraResumoOut | null>(null);

  const consulta = useQuery({
    queryKey: ["fila-lote", p.fila, pagina, porPagina],
    queryFn: () => fila.listar({ fila: p.fila, pagina, por_pagina: Number(porPagina) }),
  });

  // Lista nova (refetch, pagina, filtro de fila): a ancora antiga nao vale mais.
  useEffect(() => setAncora(null), [consulta.data]);

  const naConsulta = useMemo(
    () => (consulta.data?.itens ?? []).filter((l) => !decididas.has(l.id)),
    [consulta.data, decididas],
  );
  // Recusadas que a consulta nao traz mais: so informativas, sem checkbox habilitado.
  const ausentes = useMemo(() => {
    const presentes = new Set(naConsulta.map((l) => l.id));
    return [...recusadas.values()].map((r) => r.item).filter((l) => !presentes.has(l.id));
  }, [naConsulta, recusadas]);
  const idsAusentes = useMemo(() => new Set(ausentes.map((l) => l.id)), [ausentes]);
  const naPagina = useMemo(() => [...naConsulta, ...ausentes], [naConsulta, ausentes]);
  const contagemMotivo = useMemo(() => {
    const c = new Map<MotivoAnalista | "sem_motivo", number>();
    for (const l of naPagina) c.set(top1(l), (c.get(top1(l)) ?? 0) + 1);
    return c;
  }, [naPagina]);
  const visiveis = useMemo(
    () => (filtro ? naPagina.filter((l) => top1(l) === filtro) : naPagina),
    [naPagina, filtro],
  );
  const idsVisiveis = useMemo(
    () => visiveis.filter((l) => !idsAusentes.has(l.id)).map((l) => l.id),
    [visiveis, idsAusentes],
  );
  const selecionadosVisiveis = idsVisiveis.filter((id) => selecionados.has(id));
  const todas = idsVisiveis.length > 0 && selecionadosVisiveis.length === idsVisiveis.length;
  const algumas = selecionadosVisiveis.length > 0 && !todas;

  // Selecao so do que esta na tela: trocar de filtro ou de pagina limpa, para o lote
  // nunca levar item que o analista nao esta vendo.
  const limparSelecao = () => {
    setSelecionados(new Set());
    setAncora(null);
  };

  const clicar = (id: number, shift: boolean) => {
    const indice = idsVisiveis.indexOf(id);
    if (indice < 0) return;
    const indiceAncora = ancora === null ? -1 : idsVisiveis.indexOf(ancora);
    setSelecionados((s) =>
      aplicarClique(s, idsVisiveis, indice, indiceAncora < 0 ? null : indiceAncora, shift),
    );
    setAncora(id);
  };

  const selecionarTodas = () => {
    setSelecionados(todas ? new Set() : new Set(idsVisiveis));
    setAncora(null);
  };

  // Motivo que o dialogo de reprovar ja traz: o do filtro ou, se toda a selecao concorda
  // no 1o motivo sugerido, esse. Selecao mista abre sem motivo: o analista escolhe.
  const motivoInicial = (): MotivoAnalista | null => {
    if (p.motivoPadrao) return p.motivoPadrao;
    if (filtro && filtro !== "sem_motivo") return filtro;
    const motivos = new Set(visiveis.filter((l) => selecionados.has(l.id)).map(top1));
    const [unico] = [...motivos];
    return motivos.size === 1 && unico !== "sem_motivo" ? unico : null;
  };
  const divergentes = (m: MotivoAnalista) =>
    visiveis.filter((l) => selecionados.has(l.id) && top1(l) !== m && top1(l) !== "sem_motivo").length;
  // Selecionadas com foto cuja miniatura ainda nao chegou ao cache: o analista nao as viu
  // (com "todas da pagina", as que estao abaixo da dobra).
  const naoCarregadas =
    p.modo === "miniaturas"
      ? visiveis.filter(
          (l) =>
            selecionados.has(l.id) &&
            l.foto_principal &&
            typeof qc.getQueryData(chaveFoto(l.foto_principal.url)) !== "string",
        ).length
      : 0;

  const confirmar = async (pedido: PedidoLote) => {
    if (enviandoRef.current) return; // duplo clique: um lote so
    enviandoRef.current = true;
    const ids = idsVisiveis.filter((id) => selecionados.has(id));
    setEnviando(true);
    setErro(null);
    try {
      const r = await fila.decidirLote({
        ids,
        decisao: pedido.decisao,
        motivo_analista: pedido.motivo,
        observacao: pedido.observacao,
      });
      setResultado(r);
      const aceitas = r.itens.filter((i) => i.ok).map((i) => i.id);
      setDecididas((d) => new Set([...d, ...aceitas]));
      const porId = new Map(naPagina.map((l) => [l.id, l]));
      setRecusadas((rec) => {
        const novo = new Map(rec);
        for (const i of r.itens) {
          const item = porId.get(i.id);
          if (i.ok) novo.delete(i.id);
          else if (item) novo.set(i.id, { item, erro: i.erro ?? "recusada" });
        }
        return novo;
      });
      limparSelecao();
      setDialogo(null);
      // Consulta a pagina de novo: as aceitas saem e os proximos itens entram no lugar,
      // sem o deslocamento de offset que pularia itens na pagina seguinte.
      void consulta.refetch();
      if (r.aceitas > 0) p.onDecidiu?.();
    } catch (err) {
      setErro(
        nadaDecidido(err)
          ? `A API recusou o lote; nada foi decidido: ${mensagemDeErro(err, "erro de validação")}`
          : "Resultado do lote incerto (sem resposta da API ou erro no servidor): parte das fotos pode " +
              "ter sido decidida. Use “Atualizar lista” antes de tentar de novo.",
      );
      setDialogo(null);
    } finally {
      enviandoRef.current = false;
      setEnviando(false);
    }
  };

  const atualizar = () => {
    setRecusadas(new Map());
    setResultado(null);
    limparSelecao();
    void consulta.refetch();
  };

  const total = consulta.data?.total ?? 0;
  const paginas = Math.max(1, Math.ceil(total / Number(porPagina)));
  const nSel = selecionadosVisiveis.length;
  const caixaSelecao = (l: LeituraResumoOut) => (
    <Checkbox
      aria-label={`selecionar leitura ${l.id}`}
      checked={selecionados.has(l.id)}
      disabled={idsAusentes.has(l.id)}
      onChange={() => undefined}
      onClick={(e) => clicar(l.id, e.shiftKey)}
      data-testid={`sel-${l.id}`}
    />
  );
  const marcaRecusa = (l: LeituraResumoOut) =>
    recusadas.has(l.id) && (
      <Badge color="red" variant="light" tt="none" data-testid={`recusada-${l.id}`}>
        recusada: {recusadas.get(l.id)!.erro}
      </Badge>
    );

  return (
    <Stack gap="sm">
      <Group justify="space-between" wrap="wrap">
        <Group gap="xs">
          <Checkbox
            label={`Selecionar todas da página (${idsVisiveis.length})`}
            checked={todas}
            indeterminate={algumas}
            onChange={selecionarTodas}
            disabled={idsVisiveis.length === 0}
            data-testid="sel-todas"
          />
          <Text size="sm" c="dimmed" role="status" aria-live="polite" data-testid="contagem-selecao">
            {nSel} selecionada{nSel === 1 ? "" : "s"}
          </Text>
        </Group>
        <Group gap="xs">
          {p.acoes.aprovar && (
            <Button
              color="green"
              variant={p.acoes.reprovar ? "light" : "filled"}
              disabled={nSel === 0}
              onClick={() => setDialogo("aprovada")}
              data-testid="btn-aprovar-lote"
            >
              Aprovar selecionadas
            </Button>
          )}
          {p.acoes.reprovar && (
            <Button
              color="red"
              disabled={nSel === 0}
              onClick={() => setDialogo("reprovada")}
              data-testid="btn-reprovar-lote"
            >
              Reprovar selecionadas
            </Button>
          )}
        </Group>
      </Group>

      {p.modo === "miniaturas" && contagemMotivo.size > 0 && (
        <Group gap="xs" align="center">
          <Text size="sm" c="dimmed">
            Motivo sugerido:
          </Text>
          <Chip.Group
            value={filtro ?? "todos"}
            onChange={(v) => {
              setFiltro(v === "todos" ? null : (v as FiltroMotivo));
              limparSelecao();
            }}
          >
            <Group gap={6} data-testid="filtro-motivo">
              <Chip value="todos" size="xs">
                Todos ({naPagina.length})
              </Chip>
              {MOTIVOS.filter((m) => contagemMotivo.has(m.valor)).map((m) => (
                <Chip key={m.valor} value={m.valor} size="xs">
                  {m.rotulo} ({contagemMotivo.get(m.valor)})
                </Chip>
              ))}
              {contagemMotivo.has("sem_motivo") && (
                <Chip value="sem_motivo" size="xs">
                  sem motivo sugerido ({contagemMotivo.get("sem_motivo")})
                </Chip>
              )}
            </Group>
          </Chip.Group>
        </Group>
      )}

      {resultado && (
        <Alert
          color={resultado.recusadas > 0 ? "yellow" : "green"}
          title={`Lote registrado: ${resultado.aceitas} aceita${resultado.aceitas === 1 ? "" : "s"}, ${
            resultado.recusadas
          } recusada${resultado.recusadas === 1 ? "" : "s"}`}
          withCloseButton
          onClose={() => setResultado(null)}
          role="status"
          data-testid="resultado-lote"
        >
          {resultado.recusadas > 0 ? (
            <Stack gap={2}>
              <Text size="sm">
                As recusadas continuam na grade, marcadas. Em geral foram decididas ou reservadas por
                outro analista; use “Atualizar lista” para tirá-las.
              </Text>
              {resultado.itens
                .filter((i) => !i.ok)
                .map((i) => (
                  <Text key={i.id} size="sm" ff="monospace">
                    leitura #{i.id}: {i.erro ?? "recusada"}
                  </Text>
                ))}
            </Stack>
          ) : (
            <Text size="sm">Todas as selecionadas foram decididas.</Text>
          )}
        </Alert>
      )}
      {erro && (
        <Alert color="red" withCloseButton onClose={() => setErro(null)} role="alert">
          {erro}
        </Alert>
      )}

      {consulta.isLoading ? (
        <Center p="xl">
          <Loader aria-label="carregando a fila" />
        </Center>
      ) : consulta.isError ? (
        <Alert color="red" role="alert" title="Não foi possível carregar a fila">
          {mensagemDeErro(consulta.error, "erro ao listar os itens")}
          <Group mt="sm">
            <Button variant="light" onClick={() => void consulta.refetch()}>
              Tentar de novo
            </Button>
          </Group>
        </Alert>
      ) : visiveis.length === 0 ? (
        <Alert color="green" role="status" title="Nada para decidir aqui">
          {naPagina.length === 0 && total === 0
            ? "Fila vazia."
            : filtro
              ? "Nenhum item com este motivo sugerido nesta página."
              : "Todos os itens desta página foram decididos."}
          <Group mt="sm">
            <Button variant="light" onClick={atualizar}>
              Atualizar lista
            </Button>
          </Group>
        </Alert>
      ) : p.modo === "miniaturas" ? (
        <SimpleGrid cols={{ base: 2, sm: 3, md: 4, lg: 6 }} spacing="sm" data-testid="grade-lote">
          {visiveis.map((l) => (
            <Card
              key={l.id}
              withBorder
              padding={6}
              data-testid={`item-${l.id}`}
              style={
                selecionados.has(l.id)
                  ? { outline: "2px solid var(--mantine-color-blue-filled)" }
                  : undefined
              }
            >
              <Stack gap={4}>
                <Group justify="space-between" gap={4}>
                  {caixaSelecao(l)}
                  <Text size="xs" c="dimmed" ff="monospace">
                    #{l.id}
                  </Text>
                </Group>
                <UnstyledButton
                  onClick={() => setAberta(l)}
                  aria-label={`abrir foto da leitura ${l.id} em tamanho grande`}
                >
                  <Miniatura url={l.foto_principal?.url ?? null} alt={`miniatura da leitura ${l.id}`} />
                </UnstyledButton>
                {l.motivo_sugerido?.length ? (
                  <MotivosSugeridos motivos={l.motivo_sugerido} size="xs" />
                ) : (
                  <Text size="xs" c="dimmed">
                    sem motivo sugerido
                  </Text>
                )}
                <Group justify="space-between" gap={4}>
                  <Text size="sm" ff="monospace" fw={600}>
                    {l.posicao_lida ?? "—"}
                  </Text>
                  <Text size="xs" c="dimmed">
                    {pDiscreto(l.p_reprovar)}
                  </Text>
                </Group>
                {marcaRecusa(l)}
              </Stack>
            </Card>
          ))}
        </SimpleGrid>
      ) : (
        <Table striped data-testid="lista-lote">
          <Table.Thead>
            <Table.Tr>
              <Table.Th w={40} />
              <Table.Th>Leitura</Table.Th>
              <Table.Th>Medidor</Table.Th>
              <Table.Th>Leitura declarada</Table.Th>
              <Table.Th>Nota</Table.Th>
              <Table.Th>Lote · linha</Table.Th>
              <Table.Th />
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {visiveis.map((l) => (
              <Table.Tr key={l.id} data-testid={`item-${l.id}`}>
                <Table.Td>{caixaSelecao(l)}</Table.Td>
                <Table.Td ff="monospace">#{l.id}</Table.Td>
                <Table.Td ff="monospace">{l.medidores.join(" / ")}</Table.Td>
                <Table.Td ff="monospace">{l.posicao_lida ?? "—"}</Table.Td>
                <Table.Td>{l.nota_codigo ?? "—"}</Table.Td>
                <Table.Td ff="monospace" fz="xs">
                  {l.lote.replace("PSP_EXTRATLEITIMPL_", "")} · {l.linha_csv}
                </Table.Td>
                <Table.Td>{marcaRecusa(l)}</Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      )}

      <Group justify="space-between">
        <Group gap="xs">
          <Text size="sm" c="dimmed">
            {total} na fila
          </Text>
          <Button variant="subtle" size="xs" onClick={atualizar}>
            Atualizar lista
          </Button>
        </Group>
        <Group gap="xs">
          <Select
            aria-label="itens por página"
            data={TAMANHOS}
            value={porPagina}
            onChange={(v) => {
              if (!v) return;
              setPorPagina(v);
              setPagina(1);
              limparSelecao();
            }}
            w={90}
            size="xs"
            allowDeselect={false}
          />
          <Pagination
            total={paginas}
            value={pagina}
            onChange={(n) => {
              setPagina(n);
              limparSelecao();
            }}
            size="sm"
          />
        </Group>
      </Group>

      <DialogoLote
        aberto={dialogo !== null}
        decisao={dialogo ?? "reprovada"}
        quantidade={nSel}
        motivoInicial={dialogo === "reprovada" ? motivoInicial() : null}
        // a observacao padrao (sem foto) acompanha so a reprovacao
        observacaoInicial={dialogo === "reprovada" ? p.observacaoPadrao : undefined}
        naoCarregadas={naoCarregadas}
        divergentes={divergentes}
        enviando={enviando}
        onCancelar={() => setDialogo(null)}
        onConfirmar={(pedido) => void confirmar(pedido)}
      />

      <Modal
        opened={aberta !== null}
        onClose={() => setAberta(null)}
        size="xl"
        title={aberta ? `Leitura #${aberta.id}` : ""}
      >
        {aberta && (
          <Grid>
            <Grid.Col span={{ base: 12, md: 8 }}>
              <FotoGrande leitura={aberta} />
            </Grid.Col>
            <Grid.Col span={{ base: 12, md: 4 }}>
              <Stack gap="sm">
                <Text size="sm" c="dimmed">
                  Medidor {aberta.medidores.join(" / ")}
                </Text>
                <Text ff="monospace" fw={700} size="xl">
                  {aberta.posicao_lida ?? "—"}
                </Text>
                <SugestaoModelo leitura={aberta} />
                <Checkbox
                  label="Selecionada para o lote"
                  checked={selecionados.has(aberta.id)}
                  disabled={!idsVisiveis.includes(aberta.id)}
                  onChange={() => clicar(aberta.id, false)}
                />
              </Stack>
            </Grid.Col>
          </Grid>
        )}
      </Modal>
    </Stack>
  );
}
