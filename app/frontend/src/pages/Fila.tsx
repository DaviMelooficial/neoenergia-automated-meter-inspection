import {
  Alert,
  Badge,
  Button,
  Card,
  Center,
  Group,
  Loader,
  SegmentedControl,
  Select,
  Stack,
  Table,
  Tabs,
  Text,
  TextInput,
  Title,
  UnstyledButton,
} from "@mantine/core";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useRef, useState, type FormEvent } from "react";
import { useSearchParams } from "react-router-dom";

import { mensagemDeErro } from "../api/client";
import {
  fila,
  FILAS,
  operacao,
  type FilaSugerida,
  type OrdemFila,
  type ResumoFilaHumana,
} from "../api/servicos";
import { loteCurto } from "../components/formato";
import { FilaUmaAUma } from "../components/FilaUmaAUma";
import { useRevogarFotos } from "../components/fotos";
import { GradeLote } from "../components/GradeLote";

/** Leituras sem fila sugerida (anteriores a sugestao): aba "Outras". */
const OUTRAS = "outras";
type Aba = FilaSugerida | typeof OUTRAS;

/** A primeira fila (na ordem das abas) com item livre para este analista. */
function primeiraComItens(r: ResumoFilaHumana | undefined): FilaSugerida | undefined {
  return FILAS.find((f) => (r?.filas.find((x) => x.fila === f.valor)?.livres ?? 0) > 0)?.valor;
}

/**
 * Tela dos analistas na solucao v2. A maquina so sugere a fila de cada leitura; nada e
 * aprovado ou reprovado sem o clique do analista. Uma aba por fila sugerida, com a
 * contagem livre para este usuario:
 * - Sugere reprovar: grade com selecao e decisao em lote (ou uma a uma);
 * - Atencao: uma a uma, com calma;
 * - Confirmar leitura: uma a uma com a leitura declarada em destaque (ou aprovar em lote);
 * - Sem foto: lista com selecao e decisao em lote;
 * - Outras: leituras sem fila sugerida, uma a uma.
 */
export function Fila() {
  useRevogarFotos();
  const qc = useQueryClient();
  // ?lote= (link "Abrir na Fila" da tela Lotes), ?nota= e ?medidor=: a barra de filtros.
  const [busca, setBusca] = useSearchParams();
  const lote = busca.get("lote") ?? undefined;
  const nota = busca.get("nota") ?? undefined;
  const medidor = busca.get("medidor") ?? undefined;
  const [medidorDigitado, setMedidorDigitado] = useState(medidor ?? "");
  const [notaDigitada, setNotaDigitada] = useState(nota ?? "");
  const [ordenar, setOrdenar] = useState<OrdemFila | "padrao">("padrao");
  const lotes = useQuery({ queryKey: ["lotes"], queryFn: operacao.lotes });
  const filtrar = (mudanca: Record<string, string | undefined>) => {
    const novo = new URLSearchParams(busca);
    for (const [k, v] of Object.entries(mudanca)) {
      if (v) novo.set(k, v);
      else novo.delete(k);
    }
    setBusca(novo);
  };
  const aplicarBusca = (e: FormEvent) => {
    e.preventDefault();
    filtrar({ medidor: medidorDigitado.trim() || undefined, nota: notaDigitada.trim() || undefined });
  };
  const ordem = ordenar === "padrao" ? undefined : ordenar;
  const filtros = { lote, nota, medidor };
  const resumo = useQuery({
    queryKey: ["fila-resumo", lote],
    queryFn: () => fila.resumo({ lote }),
    refetchInterval: 60_000,
  });
  const [escolhida, setEscolhida] = useState<Aba | null>(null);
  // Aba inicial fixada UMA vez, na primeira carga do resumo. Recalcular a cada refetch
  // (intervalo ou depois de uma decisao) trocaria a aba sem clique e desmontaria o
  // trabalho do analista (item reservado, resultado do lote, recusas).
  const inicial = useRef<Aba | null>(null);
  const [modoReprovar, setModoReprovar] = useState("lote");
  const [modoConfirmar, setModoConfirmar] = useState("uma");

  const atualizarResumo = useCallback(() => {
    void qc.invalidateQueries({ queryKey: ["fila-resumo"] });
  }, [qc]);

  if (resumo.isLoading) {
    return (
      <Center p="xl">
        <Loader aria-label="carregando as filas" />
      </Center>
    );
  }

  if (inicial.current === null) inicial.current = primeiraComItens(resumo.data) ?? "sugere_reprovar";
  const aba: Aba = escolhida ?? inicial.current;
  const contagem = (f: FilaSugerida | null) => resumo.data?.filas.find((x) => x.fila === f);
  const outras = contagem(null);
  const descricao = FILAS.find((f) => f.valor === aba)?.descricao;

  return (
    <Stack gap="sm">
      <Group justify="space-between" align="flex-end">
        <Title order={2} className="k-titulo">
          Fila de revisão
        </Title>
        {resumo.data && (
          <Text size="sm" c="dimmed" data-testid="resumo-total">
            {resumo.data.livres.toLocaleString("pt-BR")} livres de{" "}
            {resumo.data.total.toLocaleString("pt-BR")} pendentes
          </Text>
        )}
      </Group>
      <Card withBorder p="sm">
        <form onSubmit={aplicarBusca}>
          <Group align="flex-end" gap="sm">
            <TextInput
              label="Medidor"
              placeholder="número do medidor"
              value={medidorDigitado}
              onChange={(e) => setMedidorDigitado(e.currentTarget.value)}
              w={200}
              data-testid="fila-busca-medidor"
            />
            <TextInput
              label="Nota"
              placeholder="código"
              value={notaDigitada}
              onChange={(e) => setNotaDigitada(e.currentTarget.value)}
              w={110}
            />
            <Button type="submit" variant="default">
              Filtrar
            </Button>
            <Select
              label="Lote"
              placeholder="todos"
              clearable
              searchable
              data={(lotes.data ?? [])
                .filter((l) => l.pendentes > 0 || l.nome === lote)
                .map((l) => ({ value: l.nome, label: loteCurto(l.nome) }))}
              value={lote ?? null}
              onChange={(v) => filtrar({ lote: v ?? undefined })}
              w={180}
              data-testid="fila-filtro-lote"
            />
            <Select
              label="Ordem da grade"
              data={[
                { value: "padrao", label: "Sugerida pela fila" },
                { value: "antigas", label: "Mais antigas" },
                { value: "recentes", label: "Mais recentes" },
                { value: "score", label: "Maior chance de reprovar" },
              ]}
              value={ordenar}
              onChange={(v) => setOrdenar((v as OrdemFila | "padrao") ?? "padrao")}
              allowDeselect={false}
              w={220}
            />
          </Group>
        </form>
      </Card>
      {(lote || nota || medidor) && (
        <Alert color="gray" variant="light" data-testid="filtro-lote">
          <Group justify="space-between" wrap="nowrap">
            <Text size="sm">
              Mostrando só {lote && <>o lote <b>{lote}</b> </>}
              {nota && <>a nota <b>{nota}</b> </>}
              {medidor && <>o medidor <b>{medidor}</b></>}.
            </Text>
            <Button
              size="xs"
              variant="default"
              onClick={() => {
                setMedidorDigitado("");
                setNotaDigitada("");
                setBusca({});
              }}
            >
              Limpar filtros
            </Button>
          </Group>
        </Alert>
      )}
      {resumo.isError && (
        <Alert color="yellow" role="alert">
          Não foi possível carregar as contagens das filas (
          {mensagemDeErro(resumo.error, "erro no resumo")}).
        </Alert>
      )}

      {!lote && <ResumoPorLote aoEscolher={(l) => filtrar({ lote: l })} />}

      {/* key: trocar de filtro remonta as filas (a reserva e a carga inicial sao por filtro) */}
      <Tabs
        key={`${lote ?? ""}|${nota ?? ""}|${medidor ?? ""}|${ordenar}`}
        value={aba}
        onChange={(v) => v && setEscolhida(v as Aba)}
        keepMounted={false}
      >
        <Tabs.List>
          {FILAS.map((f) => {
            const c = contagem(f.valor);
            return (
              <Tabs.Tab
                key={f.valor}
                value={f.valor}
                data-testid={`aba-${f.valor}`}
                rightSection={
                  c && (
                    <Badge
                      size="sm"
                      variant={aba === f.valor ? "filled" : "light"}
                      color={f.cor}
                      title={`${c.livres} livres de ${c.total} pendentes`}
                      aria-label={`${c.livres} livres`}
                      data-testid={`contagem-${f.valor}`}
                    >
                      {c.livres}
                    </Badge>
                  )
                }
              >
                {f.rotulo}
              </Tabs.Tab>
            );
          })}
          {outras && outras.total > 0 && (
            <Tabs.Tab
              value={OUTRAS}
              data-testid="aba-outras"
              rightSection={
                <Badge size="sm" variant="light" color="gray" aria-label={`${outras.livres} livres`}>
                  {outras.livres}
                </Badge>
              }
            >
              Outras
            </Tabs.Tab>
          )}
        </Tabs.List>

        {descricao && (
          <Text size="sm" c="dimmed" mt="sm" data-testid="descricao-fila">
            {descricao}
          </Text>
        )}

        <Tabs.Panel value="sugere_reprovar" pt="sm">
          <Stack gap="sm">
            <SegmentedControl
              value={modoReprovar}
              onChange={setModoReprovar}
              data={[
                { value: "lote", label: "Em lote (miniaturas)" },
                { value: "uma", label: "Uma a uma" },
              ]}
              w="fit-content"
            />
            {modoReprovar === "lote" ? (
              <GradeLote
                {...filtros}
                ordenar={ordem}
                fila="sugere_reprovar"
                modo="miniaturas"
                acoes={{ reprovar: true, aprovar: true }}
                motivos={contagem("sugere_reprovar")?.motivos}
                cenas={contagem("sugere_reprovar")?.cenas}
                onDecidiu={atualizarResumo}
              />
            ) : (
              <FilaUmaAUma {...filtros} fila="sugere_reprovar" onDecidiu={atualizarResumo} />
            )}
          </Stack>
        </Tabs.Panel>

        <Tabs.Panel value="atencao" pt="sm">
          <FilaUmaAUma {...filtros} fila="atencao" onDecidiu={atualizarResumo} />
        </Tabs.Panel>

        <Tabs.Panel value="confirmar_leitura" pt="sm">
          <Stack gap="sm">
            <SegmentedControl
              value={modoConfirmar}
              onChange={setModoConfirmar}
              data={[
                { value: "uma", label: "Uma a uma" },
                { value: "lote", label: "Aprovar em lote" },
              ]}
              w="fit-content"
            />
            {modoConfirmar === "uma" ? (
              <FilaUmaAUma {...filtros} fila="confirmar_leitura" destacarLeitura onDecidiu={atualizarResumo} />
            ) : (
              <GradeLote
                {...filtros}
                ordenar={ordem}
                fila="confirmar_leitura"
                modo="miniaturas"
                acoes={{ reprovar: false, aprovar: true }}
                onDecidiu={atualizarResumo}
              />
            )}
          </Stack>
        </Tabs.Panel>

        <Tabs.Panel value="sem_foto" pt="sm">
          <GradeLote
            {...filtros}
            ordenar={ordem}
            fila="sem_foto"
            modo="lista"
            acoes={{ reprovar: true, aprovar: true }}
            motivoPadrao="outro"
            observacaoPadrao="registro sem foto"
            onDecidiu={atualizarResumo}
          />
        </Tabs.Panel>

        <Tabs.Panel value={OUTRAS} pt="sm">
          <FilaUmaAUma {...filtros} fila={null} onDecidiu={atualizarResumo} />
        </Tabs.Panel>
      </Tabs>
    </Stack>
  );
}

/** Pendentes por lote (do mais antigo para o mais novo); um clique filtra a fila pelo lote. */
function ResumoPorLote({ aoEscolher }: { aoEscolher: (lote: string) => void }) {
  const lotes = useQuery({ queryKey: ["lotes"], queryFn: operacao.lotes });
  const comPendencia = (lotes.data ?? []).filter((l) => l.pendentes > 0);
  if (lotes.isError || comPendencia.length < 2) return null;
  return (
    <Card withBorder p="xs" data-testid="resumo-por-lote">
      <Text size="xs" c="dimmed" mb={4}>
        Pendentes por lote
      </Text>
      <Table withRowBorders={false} verticalSpacing={2}>
        <Table.Tbody>
          {comPendencia.map((l) => (
            <Table.Tr key={l.id}>
              <Table.Td>
                <UnstyledButton onClick={() => aoEscolher(l.nome)} fz="sm" td="underline">
                  {loteCurto(l.nome)}
                </UnstyledButton>
              </Table.Td>
              <Table.Td ta="right">
                <Text size="sm" fw={600}>
                  {l.pendentes.toLocaleString("pt-BR")}
                </Text>
              </Table.Td>
              <Table.Td>
                <Group gap={4}>
                  {FILAS.map((f) =>
                    l.pendentes_por_fila?.[f.valor] ? (
                      <Badge key={f.valor} size="xs" color={f.cor} variant="light">
                        {f.rotulo}: {l.pendentes_por_fila?.[f.valor]}
                      </Badge>
                    ) : null,
                  )}
                </Group>
              </Table.Td>
            </Table.Tr>
          ))}
        </Table.Tbody>
      </Table>
    </Card>
  );
}
