/**
 * Divergencias da auditoria (supervisor e acima): decisoes em que o segundo analista decidiu o
 * outro lado. Para cada uma, Reabrir (a leitura volta para a fila) ou Manter decisao; as duas
 * ficam registradas.
 */
import { Badge, Button, Card, Group, Modal, SegmentedControl, Stack, Text, Textarea, Title } from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { mensagemDeErro } from "../api/client";
import { divergencias, rotuloMotivo, type Divergencia, type MotivoAnalista } from "../api/servicos";
import { DetalheLeitura } from "../components/DetalheLeitura";
import { useRevogarFotos } from "../components/fotos";
import { dataHora, loteCurto } from "../components/formato";
import { TabelaDados, type Coluna } from "../components/TabelaDados";

type Situacao = "pendente" | "reaberta" | "mantida" | "todas";
const POR_PAGINA = 50;

const decisao = (d: string, motivo: MotivoAnalista | null | undefined) =>
  d === "aprovada" ? "Aprovou" : `Reprovou${motivo ? ` (${rotuloMotivo(motivo)})` : ""}`;

const SITUACAO: Record<string, string> = {
  pendente: "a tratar",
  reaberta: "reaberta",
  mantida: "mantida",
  superada: "já decidida de novo",
};

export function Divergencias() {
  useRevogarFotos();
  const qc = useQueryClient();
  const [situacao, setSituacao] = useState<Situacao>("pendente");
  const [pagina, setPagina] = useState(1);
  const [acao, setAcao] = useState<{ tipo: "reabrir" | "manter"; d: Divergencia } | null>(null);
  const [motivo, setMotivo] = useState("");
  const [aberta, setAberta] = useState<number | null>(null);

  const lista = useQuery({
    queryKey: ["divergencias", situacao, pagina],
    queryFn: () => divergencias.listar({ situacao, pagina, por_pagina: POR_PAGINA }),
    placeholderData: keepPreviousData,
  });

  const executar = useMutation({
    mutationFn: async () => {
      if (!acao) return;
      if (acao.tipo === "reabrir") await divergencias.reabrir(acao.d.auditoria, motivo.trim());
      else await divergencias.manter(acao.d.auditoria, motivo.trim());
    },
    onSuccess: () => {
      notifications.show({
        color: "green",
        message:
          acao?.tipo === "reabrir"
            ? "Decisão reaberta: a leitura voltou para a fila."
            : "Decisão do analista mantida e registrada.",
      });
      setAcao(null);
      setMotivo("");
      void qc.invalidateQueries({ queryKey: ["divergencias"] });
      void qc.invalidateQueries({ queryKey: ["consulta"] });
    },
    onError: (e) => notifications.show({ color: "red", message: mensagemDeErro(e) }),
  });

  const colunas: Coluna<Divergencia>[] = [
    {
      chave: "leitura",
      rotulo: "Medidor · lote",
      render: (d) => (
        <Button variant="subtle" size="compact-sm" onClick={() => setAberta(d.leitura_id)}>
          {d.medidores.join(" / ") || "sem medidor"} · {loteCurto(d.lote)}
        </Button>
      ),
    },
    {
      chave: "analista",
      rotulo: "Analista",
      render: (d) => (
        <Text size="sm">
          {d.analista_nome}: {decisao(d.decisao_analista, d.motivo_analista)}
          <Text c="dimmed" size="xs">
            {dataHora(d.decidida_em)}
          </Text>
        </Text>
      ),
    },
    {
      chave: "revisor",
      rotulo: "Conferência",
      render: (d) => (
        <Text size="sm">
          {d.revisor_nome}: {decisao(d.decisao_revisor, d.motivo_revisor)}
          <Text c="dimmed" size="xs">
            {dataHora(d.conferida_em)}
          </Text>
        </Text>
      ),
    },
    {
      chave: "situacao",
      rotulo: "Situação",
      render: (d) => (
        <Stack gap={2}>
          <Badge variant="light" color={d.situacao === "pendente" ? "yellow" : "gray"}>
            {SITUACAO[d.situacao]}
          </Badge>
          {d.tratada_por_nome && (
            <Text size="xs" c="dimmed">
              {d.tratada_por_nome}, {dataHora(d.tratada_em)}
            </Text>
          )}
        </Stack>
      ),
    },
    {
      chave: "acoes",
      rotulo: "",
      render: (d) =>
        d.situacao === "pendente" ? (
          <Group gap={6} wrap="nowrap">
            <Button size="xs" onClick={() => setAcao({ tipo: "reabrir", d })} data-testid={`reabrir-${d.leitura_id}`}>
              Reabrir
            </Button>
            <Button
              size="xs"
              variant="default"
              onClick={() => setAcao({ tipo: "manter", d })}
              data-testid={`manter-${d.leitura_id}`}
            >
              Manter decisão
            </Button>
          </Group>
        ) : null,
    },
  ];

  return (
    <Stack>
      <Title order={2} className="k-titulo">
        Divergências da auditoria
      </Title>
      <Text size="sm" c="dimmed">
        Decisões em que o segundo analista, na conferência, decidiu diferente de quem decidiu
        primeiro. Reabra para a leitura voltar à fila, ou mantenha a decisão original.
      </Text>
      <SegmentedControl
        w="fit-content"
        value={situacao}
        onChange={(v) => {
          setSituacao(v as Situacao);
          setPagina(1);
        }}
        data={[
          { value: "pendente", label: "A tratar" },
          { value: "reaberta", label: "Reabertas" },
          { value: "mantida", label: "Mantidas" },
          { value: "todas", label: "Todas" },
        ]}
      />
      <Card withBorder p={0}>
        <TabelaDados
          testid="tabela-divergencias"
          colunas={colunas}
          linhas={lista.data?.itens}
          chave={(d) => d.auditoria}
          carregando={lista.isLoading}
          erro={lista.error}
          aoTentarDeNovo={() => void lista.refetch()}
          vazio={situacao === "pendente" ? "Nenhuma divergência a tratar." : "Nenhuma divergência aqui."}
          pagina={pagina}
          porPagina={POR_PAGINA}
          total={lista.data?.total}
          aoPaginar={setPagina}
        />
      </Card>

      <Modal
        opened={acao !== null}
        onClose={() => setAcao(null)}
        title={acao?.tipo === "reabrir" ? "Reabrir a decisão" : "Manter a decisão do analista"}
        centered
      >
        <Stack>
          <Text size="sm">
            {acao?.tipo === "reabrir"
              ? "A leitura volta para a fila e um analista decide de novo."
              : "A decisão do analista continua valendo. Fica registrado quem manteve e quando."}
          </Text>
          <Textarea
            label={acao?.tipo === "reabrir" ? "Motivo" : "Observação (opcional)"}
            required={acao?.tipo === "reabrir"}
            minRows={3}
            value={motivo}
            onChange={(e) => setMotivo(e.currentTarget.value)}
            data-testid="motivo-divergencia"
          />
          <Group justify="flex-end">
            <Button variant="default" onClick={() => setAcao(null)}>
              Cancelar
            </Button>
            <Button
              disabled={acao?.tipo === "reabrir" && motivo.trim().length < 3}
              loading={executar.isPending}
              onClick={() => executar.mutate()}
              data-testid="confirmar-divergencia"
            >
              {acao?.tipo === "reabrir" ? "Reabrir" : "Manter decisão"}
            </Button>
          </Group>
        </Stack>
      </Modal>
      {aberta !== null && <DetalheLeitura id={aberta} aoFechar={() => setAberta(null)} />}
    </Stack>
  );
}
