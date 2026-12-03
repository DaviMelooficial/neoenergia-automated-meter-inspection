import { Alert, Badge, Button, Card, Grid, Group, Stack, Text, Title } from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { useQueryClient } from "@tanstack/react-query";
import axios from "axios";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { mensagemDeErro } from "../api/client";
import {
  consulta,
  fila,
  MOTIVOS,
  motivoComSignificado,
  rotuloFila,
  type FilaSugerida,
  type LeituraOut,
  type MotivoAnalista,
} from "../api/servicos";
import { BotoesDecisao } from "./BotoesDecisao";
import { useCronometro } from "./cronometro";
import { preCarregarFoto, useFoto } from "./fotos";
import { PainelLeitura } from "./PainelLeitura";
import { useAtalhos } from "./useAtalhos";
import { VisualizadorFoto } from "./VisualizadorFoto";

/**
 * Liberacoes de reserva em voo, de qualquer instancia. Ao voltar rapido para a mesma aba,
 * o `liberar(X)` da instancia anterior pode chegar depois do `proxima` da nova, que
 * receberia X ja reservado e o veria solto logo em seguida. O `proxima` espera estas.
 */
const liberacoesEmVoo = new Set<Promise<void>>();

function liberarEmSegundoPlano(id: number): void {
  const promessa: Promise<void> = fila
    .liberar(id)
    .then(
      () => undefined,
      () => undefined,
    )
    .finally(() => {
      liberacoesEmVoo.delete(promessa);
    });
  liberacoesEmVoo.add(promessa);
}

/** Quanto tempo o botao Desfazer fica na tela depois de cada decisao (a API aceita ate 15 s). */
export const JANELA_DESFAZER_MS = 10_000;
export const MOTIVO_DESFAZER = "Desfeita pelo analista logo após a decisão";

interface Props {
  /** Fila sugerida a trabalhar; nula = so leituras sem sugestao (legado, `sem_sugestao=true`). */
  fila: FilaSugerida | null;
  /** Confirmar leitura: a leitura declarada em destaque, para conferir com o display. */
  destacarLeitura?: boolean;
  /** Avisado depois de cada decisao, para a tela atualizar as contagens. */
  onDecidiu?: () => void;
  /** So as leituras deste lote (link "Abrir na Fila" da tela Lotes). */
  lote?: string;
  /** So a leitura deste medidor e desta nota (barra de filtros da Fila). */
  medidor?: string;
  nota?: string;
}

/**
 * Uma foto por vez. Meta: decisao em menos de 5 segundos por foto.
 * Reserva o item ao abrir (10 min), pre-carrega as proximas imagens da mesma fila
 * enquanto o auditor decide, e responde a A / R / Espaco / 1-6 / setas.
 */
export function FilaUmaAUma({
  fila: filaSugerida,
  destacarLeitura = false,
  onDecidiu,
  lote,
  medidor,
  nota,
}: Props) {
  const qc = useQueryClient();
  const [atual, setAtual] = useState<LeituraOut | null>(null);
  const [filaVazia, setFilaVazia] = useState(false);
  const [erro, setErro] = useState<string | null>(null);
  const [ocupado, setOcupado] = useState(false);
  const [motivo, setMotivo] = useState<MotivoAnalista | null>(null);
  const [observacao, setObservacao] = useState("");
  const [decididas, setDecididas] = useState(0);
  // A ultima decisao, desfazivel por JANELA_DESFAZER_MS (a decisao ja foi gravada).
  const [ultima, setUltima] = useState<{ id: number; decisao: string } | null>(null);
  const pulados = useRef<number[]>([]);
  const atualRef = useRef<LeituraOut | null>(null);
  atualRef.current = atual;
  const montado = useRef(true);
  const filtro = useMemo(
    () => ({
      ...(filaSugerida ? { fila: filaSugerida } : { sem_sugestao: true }),
      lote,
      medidor,
      nota,
    }),
    [filaSugerida, lote, medidor, nota],
  );

  const urlFoto = atual?.foto_principal?.url ?? null;
  const { data: srcFoto, isLoading: carregandoFoto } = useFoto(urlFoto);

  // Tempo de decisao (painel de operacao): tela ativa da foto carregada ate o clique. Item
  // novo zera; o relogio so comeca quando a foto chega (sem foto: quando o item aparece).
  const cronometro = useCronometro();
  const prontoParaDecidir = atual !== null && (urlFoto === null || Boolean(srcFoto));
  useEffect(() => {
    if (prontoParaDecidir) cronometro.iniciar();
    else cronometro.zerar();
  }, [cronometro, atual?.id, prontoParaDecidir]);

  // Ao sair da tela (ou trocar de fila), devolve a reserva em vez de prende-la por 10 minutos.
  useEffect(() => {
    montado.current = true;
    return () => {
      montado.current = false;
      const id = atualRef.current?.id;
      if (id) liberarEmSegundoPlano(id);
    };
  }, []);

  const carregarProxima = useCallback(async () => {
    setErro(null);
    setMotivo(null);
    setObservacao("");
    try {
      if (liberacoesEmVoo.size > 0) await Promise.all([...liberacoesEmVoo]);
      if (!montado.current) return;
      const proxima = await fila.proxima(pulados.current, filtro);
      // Resposta chegou depois do unmount: a reserva e de ninguem na tela, devolve.
      if (!montado.current) {
        liberarEmSegundoPlano(proxima.id);
        return;
      }
      setAtual(proxima);
      setFilaVazia(false);
    } catch (err) {
      if (!montado.current) return;
      setAtual(null);
      if (axios.isAxiosError(err) && err.response?.status === 404) {
        setFilaVazia(true);
      } else {
        setErro(mensagemDeErro(err, "não foi possível carregar o próximo item"));
      }
    }
  }, [filtro]);

  // Um unico carregamento inicial, mesmo com o duplo mount do StrictMode em dev.
  const iniciou = useRef(false);
  useEffect(() => {
    if (iniciou.current) return;
    iniciou.current = true;
    void carregarProxima();
  }, [carregarProxima]);

  // Pre-carrega as fotos dos proximos candidatos da mesma fila enquanto o auditor decide.
  useEffect(() => {
    if (!atual) return;
    fila
      .listar({ ...filtro, por_pagina: 4 })
      .then((pagina) => {
        pagina.itens
          .filter((i) => i.id !== atual.id && !pulados.current.includes(i.id) && i.foto_principal)
          .slice(0, 2)
          .forEach((i) => void preCarregarFoto(qc, i.foto_principal!.url));
      })
      .catch(() => undefined);
  }, [atual, qc, filtro]);

  const decidir = useCallback(
    async (decisao: "aprovada" | "reprovada") => {
      if (!atual || ocupado) return;
      if (decisao === "reprovada") {
        if (!motivo) {
          notifications.show({
            color: "orange",
            message: "Escolha o motivo da reprovação (teclas 1 a 6).",
          });
          return;
        }
        if (motivo === "outro" && observacao.trim() === "") {
          notifications.show({ color: "orange", message: "Descreva o motivo em 'observação'." });
          return;
        }
      }
      setOcupado(true);
      try {
        await fila.decidir(atual.id, {
          decisao,
          motivo_analista: decisao === "reprovada" ? motivo : null,
          observacao: observacao.trim() || null,
          tempo_decisao_ms: cronometro.ler(),
        });
        setDecididas((n) => n + 1);
        setUltima({ id: atual.id, decisao });
        onDecidiu?.();
        await carregarProxima();
      } catch (err) {
        const status = axios.isAxiosError(err) ? err.response?.status : undefined;
        if (status === 409) {
          notifications.show({
            color: "yellow",
            message: "Este item já foi decidido ou está reservado por outro auditor.",
          });
          await carregarProxima();
        } else {
          setErro(mensagemDeErro(err, "não foi possível registrar a decisão"));
        }
      } finally {
        setOcupado(false);
      }
    },
    [atual, ocupado, motivo, observacao, carregarProxima, onDecidiu, cronometro],
  );

  const pular = useCallback(async () => {
    if (!atual || ocupado) return;
    setOcupado(true);
    try {
      await fila.liberar(atual.id);
      pulados.current = [...pulados.current, atual.id].slice(-200);
      await carregarProxima();
    } catch (err) {
      setErro(mensagemDeErro(err, "não foi possível pular o item"));
    } finally {
      setOcupado(false);
    }
  }, [atual, ocupado, carregarProxima]);

  // O botao Desfazer some sozinho depois da janela.
  useEffect(() => {
    if (!ultima) return;
    const t = setTimeout(() => setUltima(null), JANELA_DESFAZER_MS);
    return () => clearTimeout(t);
  }, [ultima]);

  const desfazer = useCallback(async () => {
    if (!ultima || ocupado) return;
    setOcupado(true);
    try {
      await consulta.reabrir(ultima.id, MOTIVO_DESFAZER);
      setUltima(null);
      setDecididas((n) => Math.max(0, n - 1));
      notifications.show({ color: "green", message: "Decisão desfeita. A foto voltou para a fila." });
      onDecidiu?.();
      // Solta o item da tela: a foto desfeita volta na ordem da fila, normalmente a seguir.
      if (atual) await fila.liberar(atual.id).catch(() => undefined);
      await carregarProxima();
    } catch (err) {
      setUltima(null);
      notifications.show({ color: "red", message: mensagemDeErro(err, "não foi possível desfazer") });
    } finally {
      setOcupado(false);
    }
  }, [ultima, ocupado, atual, onDecidiu, carregarProxima]);

  const atalhos = useMemo(() => {
    const mapa: Record<string, () => void> = {
      a: () => void decidir("aprovada"),
      r: () => void decidir("reprovada"),
      " ": () => void pular(),
      escape: () => setMotivo(null),
    };
    for (const m of MOTIVOS) mapa[m.tecla] = () => setMotivo(m.valor);
    return mapa;
  }, [decidir, pular]);
  useAtalhos(atalhos, atual !== null);

  if (filaVazia) {
    return (
      <Alert color="green" title="Fila vazia" role="status">
        Não há itens em "{rotuloFila(filaSugerida)}" aguardando revisão.{" "}
        {decididas > 0 && `Você decidiu ${decididas} nesta sessão.`}
        <Group mt="sm">
          <Button variant="light" onClick={() => void carregarProxima()}>
            Verificar de novo
          </Button>
          {ultima && (
            <Button variant="default" onClick={() => void desfazer()} disabled={ocupado}>
              Desfazer a última decisão
            </Button>
          )}
        </Group>
      </Alert>
    );
  }

  return (
    <Stack gap="sm">
      <Group justify="space-between">
        <Group gap="xs">
          {atual && (
            <Badge variant="light" color="gray" tt="none" ff="monospace" data-testid="leitura-atual">
              leitura #{atual.id}
            </Badge>
          )}
        </Group>
        <Text size="sm" c="dimmed" role="status" aria-live="polite">
          decididas nesta sessão: <b>{decididas}</b>
        </Text>
      </Group>
      {erro && (
        <Alert color="red" withCloseButton onClose={() => setErro(null)} role="alert">
          {erro}
        </Alert>
      )}
      {ultima && (
        <Alert color="gray" variant="light" data-testid="aviso-desfazer">
          <Group justify="space-between">
            <Text size="sm">
              Foto {ultima.decisao === "aprovada" ? "aprovada" : "reprovada"}.
            </Text>
            <Button size="xs" variant="default" onClick={() => void desfazer()} disabled={ocupado}>
              Desfazer
            </Button>
          </Group>
        </Alert>
      )}
      <Grid gutter="md" align="stretch">
        <Grid.Col span={{ base: 12, md: 7 }}>
          <VisualizadorFoto
            src={srcFoto ?? null}
            carregando={carregandoFoto || atual === null}
            alt={atual ? `foto da leitura ${atual.id}, medidor ${atual.medidores.join("/")}` : ""}
            ativo={atual !== null}
          />
        </Grid.Col>
        <Grid.Col span={{ base: 12, md: 5 }}>
          <Stack gap="md">
            {destacarLeitura && atual && (
              <Card withBorder className="k-card" data-testid="leitura-destaque">
                <Text className="k-kicker">Leitura declarada</Text>
                <Title order={1} ff="monospace" lh={1.1} mt={4}>
                  {atual.posicao_lida ?? "—"}
                </Title>
                <Text size="xs" c="dimmed" mt={4}>
                  Bate com o display? <b>A</b> aprova; se não, escolha o motivo e <b>R</b>.
                </Text>
              </Card>
            )}
            <Card withBorder>
              {atual ? <PainelLeitura leitura={atual} /> : <Text c="dimmed">carregando…</Text>}
            </Card>
            <Card withBorder>
              <BotoesDecisao
                motivo={motivo}
                observacao={observacao}
                ocupado={ocupado || atual === null}
                onMotivo={setMotivo}
                onObservacao={setObservacao}
                onAprovar={() => void decidir("aprovada")}
                onReprovar={() => void decidir("reprovada")}
                onPular={() => void pular()}
                // motivo sem significado (sem display, ou "Confirmar leitura" na v3): nenhum
                // motivo marcado como sugerido
                sugeridos={atual && motivoComSignificado(atual) ? atual.motivo_sugerido : null}
              />
            </Card>
          </Stack>
        </Grid.Col>
      </Grid>
    </Stack>
  );
}
