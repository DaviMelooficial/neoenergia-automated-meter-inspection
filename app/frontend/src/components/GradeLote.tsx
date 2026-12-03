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
  ROTULO_RECUSA,
  rotuloMotivo,
  type DecisaoLoteOut,
  type FilaSugerida,
  type LeituraResumoOut,
  type MotivoAnalista,
  type MotivoFiltro,
  motivoComSignificado,
  type OrdemFila,
  previstaSemDisplay,
  type ResumoCena,
  type ResumoMotivo,
} from "../api/servicos";
import { useCronometro } from "./cronometro";
import { DialogoLote, type PedidoLote } from "./DialogoLote";
import { chaveFoto, useFoto } from "./fotos";
import { MotivosSugeridos, SugestaoModelo } from "./PainelLeitura";
import { aplicarClique } from "./selecao";
import { VisualizadorFoto } from "./VisualizadorFoto";

/** Filtro pelo 1o motivo sugerido (`motivo=`) ou pela foto prevista sem display
 * (`cena=sem_display`), aplicado pela API: paginacao e total valem para o filtro escolhido.
 * Leitura sem motivo sugerido so aparece em "Todos". Na v3 o filtro por motivo ja deixa de
 * fora as fotos sem display, cujo motivo sugerido nao tem significado. */
const SEM_DISPLAY = "sem_display";
type FiltroMotivo = MotivoFiltro | typeof SEM_DISPLAY | null;

/** Uma tentativa de lote: o reenvio (resultado incerto) usa a MESMA chave de idempotencia
 * e o mesmo tempo medido. */
interface Tentativa {
  ids: number[];
  pedido: PedidoLote;
  chave: string;
  tempoMs: number | null;
}

function novaChave(): string {
  const c = globalThis.crypto;
  if (c && typeof c.randomUUID === "function") return c.randomUUID();
  return `lote-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`;
}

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
  /** Contagem da fila inteira por 1o motivo sugerido (`resumo.filas[].motivos`, so os
   * presentes). Ausente (resumo falhou): chips de todos os motivos, sem contagem. */
  motivos?: ResumoMotivo[] | null;
  /** Contagem da fila inteira por cena prevista (`resumo.filas[].cenas`): o chip "Sem
   * display". Ausente (resumo falhou): o chip aparece sem contagem. */
  cenas?: ResumoCena[] | null;
  /** So as leituras deste lote (link "Abrir na Fila" da tela Lotes). */
  lote?: string;
  /** Filtros da barra da Fila: nota, medidor e a ordem. */
  nota?: string;
  medidor?: string;
  ordenar?: OrdemFila;
  onDecidiu?: () => void;
}

const semDisplay = previstaSemDisplay;

const top1 = (l: LeituraResumoOut): MotivoAnalista | "sem_motivo" | typeof SEM_DISPLAY =>
  semDisplay(l)
    ? SEM_DISPLAY
    : motivoComSignificado(l)
      ? (l.motivo_sugerido?.[0]?.motivo ?? "sem_motivo")
      : "sem_motivo";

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
type ItemLote = DecisaoLoteOut["itens"][number];

const textoRecusa = (i: ItemLote) => (i.recusa ? ROTULO_RECUSA[i.recusa] : (i.erro ?? "recusada"));
const plural = (n: number, s: string, pl = `${s}s`) => `${n} ${n === 1 ? s : pl}`;

/** "reprovada (Foco)" ou "aprovada": a decisao que o analista ja tinha gravado no item. */
const comoGravada = (i: ItemLote) =>
  i.decisao_gravada === "reprovada"
    ? `reprovada${i.motivo_gravado ? ` (${rotuloMotivo(i.motivo_gravado)})` : ""}`
    : "aprovada";

/** Resultado de um lote: aceitas, ja decididas por voce (sucesso de reenvio) e recusadas,
 * cada recusa com o motivo em texto claro. Ja decidida por voce com OUTRA decisao (ou
 * motivo) que a deste lote aparece com a decisao gravada: nada mudou nesse item. */
function ResultadoLote({ r, onFechar }: { r: DecisaoLoteOut; onFechar: () => void }) {
  const jaMinhas = r.itens.filter((i) => !i.ok && i.recusa === "ja_decidida_por_voce");
  const divergentes = jaMinhas.filter((i) => i.difere_do_pedido);
  const recusadas = r.itens.filter((i) => !i.ok && i.recusa !== "ja_decidida_por_voce");
  const partes = [plural(r.aceitas, "aceita")];
  if (jaMinhas.length) partes.push(`${jaMinhas.length} já decidida${jaMinhas.length === 1 ? "" : "s"} por você`);
  partes.push(plural(recusadas.length, "recusada"));
  return (
    <Alert
      color={recusadas.length > 0 || divergentes.length > 0 ? "yellow" : "green"}
      title={`Lote registrado: ${partes.join(", ")}`}
      withCloseButton
      onClose={onFechar}
      role="status"
      data-testid="resultado-lote"
    >
      {recusadas.length > 0 || divergentes.length > 0 ? (
        <Stack gap={2}>
          {recusadas.length > 0 && (
            <Text size="sm">
              As recusadas continuam na grade, marcadas, até você clicar em “Atualizar lista”.
            </Text>
          )}
          {recusadas.map((i) => (
            <Text key={i.id} size="sm" ff="monospace">
              leitura #{i.id}: {textoRecusa(i)}
            </Text>
          ))}
          {divergentes.map((i) => (
            <Text key={i.id} size="sm" ff="monospace" data-testid={`ja-decidida-${i.id}`}>
              leitura #{i.id}: você já decidiu este item como {comoGravada(i)}; nada mudou nele
            </Text>
          ))}
        </Stack>
      ) : (
        <Text size="sm">Todas as selecionadas foram decididas.</Text>
      )}
    </Alert>
  );
}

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
  // Lote com resultado incerto (timeout, rede, 5xx): "Tentar de novo" reenvia com a mesma chave.
  const [incerta, setIncerta] = useState<Tentativa | null>(null);
  const [dialogo, setDialogo] = useState<"aprovada" | "reprovada" | null>(null);
  const [enviando, setEnviando] = useState(false);
  const enviandoRef = useRef(false);
  const [aberta, setAberta] = useState<LeituraResumoOut | null>(null);

  const consulta = useQuery({
    queryKey: ["fila-lote", p.fila, p.lote, p.nota, p.medidor, p.ordenar, filtro, pagina, porPagina],
    queryFn: () =>
      fila.listar({
        fila: p.fila,
        lote: p.lote,
        nota: p.nota,
        medidor: p.medidor,
        ordenar: p.ordenar,
        motivo: filtro && filtro !== SEM_DISPLAY ? filtro : undefined,
        cena: filtro === SEM_DISPLAY ? SEM_DISPLAY : undefined,
        pagina,
        por_pagina: Number(porPagina),
      }),
  });

  // Lista nova (refetch, pagina, filtro de fila): a ancora antiga nao vale mais.
  useEffect(() => setAncora(null), [consulta.data]);
  // Tempo do lote (painel de operacao): tela ativa (pausa com a aba oculta e na ociosidade)
  // desde a grade carregada e visivel ate a confirmacao; o tempo olhando as miniaturas antes
  // de selecionar conta. So recomeca com uma lista nova (troca de pagina, filtro ou tamanho)
  // e depois de um lote enviado; nunca no primeiro clique da selecao.
  const cronometro = useCronometro();
  useEffect(() => {
    if (consulta.data) cronometro.iniciar();
  }, [cronometro, consulta.data]);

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
  const visiveis = naPagina;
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
  // no 1o motivo sugerido, esse. Lote so de fotos sem display: "outro" com a observacao
  // "sem display" (os dois editaveis). Selecao mista abre sem motivo: o analista escolhe.
  const topsSelecionados = () => new Set(visiveis.filter((l) => selecionados.has(l.id)).map(top1));
  const soSemDisplay = () => {
    const tops = topsSelecionados();
    return tops.size === 1 && tops.has(SEM_DISPLAY);
  };
  const motivoInicial = (): MotivoAnalista | null => {
    if (p.motivoPadrao) return p.motivoPadrao;
    if (filtro === SEM_DISPLAY || soSemDisplay()) return "outro";
    if (filtro) return filtro;
    const motivos = topsSelecionados();
    const [unico] = [...motivos];
    return motivos.size === 1 && unico !== "sem_motivo" && unico !== SEM_DISPLAY ? unico : null;
  };
  const observacaoInicial = (): string | undefined =>
    p.observacaoPadrao ?? (filtro === SEM_DISPLAY || soSemDisplay() ? "sem display" : undefined);
  // Selecionadas cujo 1o motivo sugerido e outro: sem display so diverge de "outro" quando
  // o lote pede um motivo de display (reflexo, foco...), que nao vale para elas.
  const divergentes = (m: MotivoAnalista) =>
    visiveis.filter((l) => {
      if (!selecionados.has(l.id)) return false;
      const t = top1(l);
      if (t === SEM_DISPLAY) return m !== "outro";
      return t !== m && t !== "sem_motivo";
    }).length;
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

  const enviar = async (t: Tentativa) => {
    if (enviandoRef.current) return; // duplo clique: um lote so
    enviandoRef.current = true;
    setEnviando(true);
    setErro(null);
    setIncerta(null);
    try {
      const r = await fila.decidirLote({
        ids: t.ids,
        decisao: t.pedido.decisao,
        motivo_analista: t.pedido.motivo,
        observacao: t.pedido.observacao,
        fila: p.fila,
        chave_idempotencia: t.chave,
        tempo_lote_ms: t.tempoMs,
      });
      setResultado(r);
      // "ja decidida por voce" e sucesso (reenvio de algo que ja entrou), nao recusa
      const decididasAgora = r.itens
        .filter((i) => i.ok || i.recusa === "ja_decidida_por_voce")
        .map((i) => i.id);
      setDecididas((d) => new Set([...d, ...decididasAgora]));
      const porId = new Map(naPagina.map((l) => [l.id, l]));
      setRecusadas((rec) => {
        const novo = new Map(rec);
        for (const i of r.itens) {
          const item = porId.get(i.id);
          if (decididasAgora.includes(i.id)) novo.delete(i.id);
          else if (item) novo.set(i.id, { item, erro: textoRecusa(i) });
        }
        return novo;
      });
      limparSelecao();
      setDialogo(null);
      cronometro.iniciar(); // o proximo lote conta do zero
      // Consulta a pagina de novo: as aceitas saem e os proximos itens entram no lugar,
      // sem o deslocamento de offset que pularia itens na pagina seguinte.
      void consulta.refetch();
      if (decididasAgora.length > 0) p.onDecidiu?.();
    } catch (err) {
      if (nadaDecidido(err)) {
        setErro(`A API recusou o lote; nada foi decidido: ${mensagemDeErro(err, "erro de validação")}`);
      } else {
        setErro(
          "Resultado do lote incerto (sem resposta da API ou erro no servidor): parte das fotos pode ter " +
            "sido decidida. “Tentar de novo” reenvia o mesmo lote sem duplicar nada; ou use “Atualizar lista”.",
        );
        setIncerta(t);
      }
      setDialogo(null);
    } finally {
      enviandoRef.current = false;
      setEnviando(false);
    }
  };

  // Clique de confirmacao no dialogo: uma tentativa nova, com chave nova.
  const confirmar = (pedido: PedidoLote) =>
    enviar({
      ids: idsVisiveis.filter((id) => selecionados.has(id)),
      pedido,
      chave: novaChave(),
      tempoMs: cronometro.ler(),
    });

  const atualizar = () => {
    setRecusadas(new Map());
    setResultado(null);
    setIncerta(null);
    setErro(null);
    limparSelecao();
    void consulta.refetch();
  };

  // Chips: os motivos presentes na fila, na ordem do vocabulario, com a contagem livre da
  // fila inteira; sem resumo, todos os motivos sem contagem. O filtro ativo fica sempre.
  // "Sem display" vem primeiro; os chips de motivo contam so as fotos com display (resumo).
  const livresSemDisplay = p.cenas ? (p.cenas.find((c) => c.cena === SEM_DISPLAY)?.livres ?? 0) : null;
  const chipSemDisplay = livresSemDisplay !== 0 || filtro === SEM_DISPLAY;
  const chipsMotivo = MOTIVOS.filter(
    (m) => !p.motivos || p.motivos.some((x) => x.motivo === m.valor) || m.valor === filtro,
  ).map((m) => ({
    valor: m.valor,
    rotulo: rotuloMotivo(m.valor),
    livres: p.motivos ? (p.motivos.find((x) => x.motivo === m.valor)?.livres ?? 0) : null,
  }));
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

      {p.modo === "miniaturas" && p.acoes.reprovar && (
        <Group gap="xs" align="center">
          <Text size="sm" c="dimmed">
            Motivo sugerido:
          </Text>
          <Chip.Group
            value={filtro ?? "todos"}
            onChange={(v) => {
              setFiltro(v === "todos" ? null : (v as MotivoFiltro));
              setPagina(1);
              limparSelecao();
            }}
          >
            <Group gap={6} data-testid="filtro-motivo">
              <Chip value="todos" size="xs">
                Todos
              </Chip>
              {chipSemDisplay && (
                <Chip value={SEM_DISPLAY} size="xs" data-testid="chip-sem-display">
                  Sem display{livresSemDisplay != null && ` (${livresSemDisplay})`}
                </Chip>
              )}
              {chipsMotivo.map((m) => (
                <Chip key={m.valor} value={m.valor} size="xs">
                  {m.rotulo}
                  {m.livres != null && ` (${m.livres})`}
                </Chip>
              ))}
            </Group>
          </Chip.Group>
          <Text size="xs" c="dimmed" data-testid="total-filtro">
            {consulta.data
              ? `${total} na fila${
                  filtro === SEM_DISPLAY
                    ? " prevista sem display"
                    : filtro
                      ? ` com 1º motivo ${rotuloMotivo(filtro)}`
                      : ""
                }`
              : ""}
          </Text>
        </Group>
      )}

      {resultado && <ResultadoLote r={resultado} onFechar={() => setResultado(null)} />}
      {erro && (
        <Alert color="red" withCloseButton onClose={() => setErro(null)} role="alert">
          {erro}
          {incerta && (
            <Group mt="sm">
              <Button
                variant="light"
                color="red"
                loading={enviando}
                onClick={() => void enviar(incerta)}
                data-testid="reenviar-lote"
              >
                Tentar de novo
              </Button>
              <Button variant="subtle" onClick={atualizar}>
                Atualizar lista
              </Button>
            </Group>
          )}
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
            ? filtro === SEM_DISPLAY
              ? "Nenhuma foto prevista sem display."
              : filtro
              ? "Nenhum item com este 1º motivo sugerido."
              : "Fila vazia."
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
                  ? { outline: "2px solid var(--k-laranja)" }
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
                {semDisplay(l) ? (
                  // sem display o motivo sugerido nao tem significado: mostra a cena
                  <Badge color="gray" variant="light" tt="none" size="sm" data-testid={`sem-display-${l.id}`}>
                    Sem display
                  </Badge>
                ) : !motivoComSignificado(l) ? null : l.motivo_sugerido?.length ? (
                  // "Confirmar leitura" na v3: o modelo preve a foto legivel, sem motivo
                  <MotivosSugeridos motivos={l.motivo_sugerido} size="xs" />
                ) : (
                  <Text size="xs" c="dimmed">
                    sem motivo sugerido
                  </Text>
                )}
                <Text size="sm" ff="monospace" fw={600}>
                  {l.posicao_lida ?? "—"}
                </Text>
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
        // a observacao inicial (sem foto, ou lote so de fotos sem display) acompanha so a reprovacao
        observacaoInicial={dialogo === "reprovada" ? observacaoInicial() : undefined}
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
