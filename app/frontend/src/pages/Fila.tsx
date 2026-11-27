import {
  Alert,
  Badge,
  Center,
  Group,
  Loader,
  SegmentedControl,
  Stack,
  Tabs,
  Text,
  Title,
} from "@mantine/core";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useRef, useState } from "react";

import { mensagemDeErro } from "../api/client";
import { fila, FILAS, type FilaSugerida, type ResumoFilaHumana } from "../api/servicos";
import { FilaUmaAUma } from "../components/FilaUmaAUma";
import { useRevogarFotos } from "../components/fotos";
import { GradeLote } from "../components/GradeLote";
import { PoliticaVigenteContext } from "../components/politicaVigente";

const LEGADO = "legado";
type Aba = FilaSugerida | typeof LEGADO;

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
 * - Sem foto: lista com selecao e decisao em lote.
 */
export function Fila() {
  useRevogarFotos();
  const qc = useQueryClient();
  const resumo = useQuery({
    queryKey: ["fila-resumo"],
    queryFn: () => fila.resumo(),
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
  const legado = contagem(null);
  const vigente = resumo.data?.politica_vigente ?? null;
  const descricao = FILAS.find((f) => f.valor === aba)?.descricao;

  return (
    <PoliticaVigenteContext.Provider value={vigente?.versao ?? null}>
      <Stack gap="sm">
        <Group justify="space-between">
          <Title order={3}>Fila de revisão</Title>
          {resumo.data && (
            <Stack gap={0} align="flex-end">
              <Text size="sm" c="dimmed" data-testid="resumo-total">
                {resumo.data.livres} livres de {resumo.data.total} pendentes
              </Text>
              <Text size="xs" c="dimmed" ff="monospace" data-testid="politica-vigente">
                {vigente
                  ? `sugestão: ${vigente.versao}${vigente.rodada ? ` · ${vigente.rodada}` : ""}`
                  : "política vigente da sugestão desconhecida: nada é marcado como legado"}
              </Text>
            </Stack>
          )}
        </Group>
        {resumo.isError && (
          <Alert color="yellow" role="alert">
            Não foi possível carregar as contagens das filas (
            {mensagemDeErro(resumo.error, "erro no resumo")}). As filas continuam funcionando.
          </Alert>
        )}

        <Tabs value={aba} onChange={(v) => v && setEscolhida(v as Aba)} keepMounted={false}>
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
            {legado && legado.total > 0 && (
              <Tabs.Tab
                value={LEGADO}
                data-testid="aba-legado"
                rightSection={
                  <Badge size="sm" variant="light" color="gray" aria-label={`${legado.livres} livres`}>
                    {legado.livres}
                  </Badge>
                }
              >
                Sem sugestão (legado)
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
                  fila="sugere_reprovar"
                  modo="miniaturas"
                  acoes={{ reprovar: true, aprovar: true }}
                  motivos={contagem("sugere_reprovar")?.motivos}
                  cenas={contagem("sugere_reprovar")?.cenas}
                  onDecidiu={atualizarResumo}
                />
              ) : (
                <FilaUmaAUma fila="sugere_reprovar" onDecidiu={atualizarResumo} />
              )}
            </Stack>
          </Tabs.Panel>

          <Tabs.Panel value="atencao" pt="sm">
            <FilaUmaAUma fila="atencao" onDecidiu={atualizarResumo} />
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
                <FilaUmaAUma fila="confirmar_leitura" destacarLeitura onDecidiu={atualizarResumo} />
              ) : (
                <GradeLote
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
              fila="sem_foto"
              modo="lista"
              acoes={{ reprovar: true, aprovar: true }}
              motivoPadrao="outro"
              observacaoPadrao="registro sem foto"
              onDecidiu={atualizarResumo}
            />
          </Tabs.Panel>

          <Tabs.Panel value={LEGADO} pt="sm">
            <Stack gap="sm">
              <Text size="sm" c="dimmed">
                Leituras que entraram na fila antes da solução v2, sem fila sugerida. Revise uma a uma.
              </Text>
              <FilaUmaAUma fila={null} onDecidiu={atualizarResumo} />
            </Stack>
          </Tabs.Panel>
        </Tabs>
      </Stack>
    </PoliticaVigenteContext.Provider>
  );
}
