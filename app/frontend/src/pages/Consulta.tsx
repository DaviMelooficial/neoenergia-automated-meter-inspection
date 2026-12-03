/**
 * Consulta de leituras (supervisor e acima): busca por medidor em destaque, filtros, tabela com
 * ordenacao e paginacao, detalhe com foto e linha do tempo, Reabrir e exportacao em CSV.
 * `?medidor=` e `?leitura=` (links da Quarentena) abrem a consulta ja filtrada.
 */
import {
  Badge,
  Button,
  Card,
  Group,
  SegmentedControl,
  Select,
  SimpleGrid,
  Stack,
  Text,
  TextInput,
  Title,
} from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useMemo, useState, type FormEvent } from "react";
import { useSearchParams } from "react-router-dom";

import { mensagemDeErro } from "../api/client";
import {
  consulta,
  FILAS,
  operacao,
  rotuloFila,
  rotuloMotivo,
  usuarios,
  type FilaSugerida,
  type FiltroConsulta,
  type LeituraConsulta,
  type OrdemConsulta,
} from "../api/servicos";
import { DetalheLeitura } from "../components/DetalheLeitura";
import { useRevogarFotos } from "../components/fotos";
import { dataHora, loteCurto } from "../components/formato";
import { SITUACAO } from "../components/rotulos";
import { TabelaDados, type Coluna, type Ordem } from "../components/TabelaDados";

const POR_PAGINA = 50;

const SITUACOES = [
  { value: "pendente", label: "Pendente" },
  { value: "aprovada", label: "Aprovada" },
  { value: "reprovada", label: "Reprovada" },
  { value: "em_processamento", label: "Em processamento" },
];

const COLUNAS: Coluna<LeituraConsulta>[] = [
  {
    chave: "medidor",
    rotulo: "Medidor",
    render: (l) => (
      <Text ff="monospace" size="sm">
        {l.medidores.join(" / ") || "—"}
      </Text>
    ),
  },
  { chave: "lote", rotulo: "Lote · linha", ordenavel: true, render: (l) => `${loteCurto(l.lote)} · ${l.linha_csv}` },
  { chave: "nota", rotulo: "Nota", ordenavel: true, render: (l) => l.nota_codigo ?? "—" },
  {
    chave: "situacao",
    rotulo: "Situação",
    ordenavel: true,
    render: (l) => (
      <Group gap={4}>
        <Badge color={SITUACAO[l.situacao].cor} variant="light">
          {SITUACAO[l.situacao].rotulo}
        </Badge>
        {l.reaberturas > 0 && (
          <Badge color="gray" variant="outline" title="vezes que a decisão foi reaberta">
            reaberta {l.reaberturas}×
          </Badge>
        )}
      </Group>
    ),
  },
  { chave: "fila", rotulo: "Fila sugerida", render: (l) => (l.fila_sugerida ? rotuloFila(l.fila_sugerida) : "—") },
  {
    chave: "analista",
    rotulo: "Decidido por",
    render: (l) =>
      l.decidido_por_nome ? (
        <Text size="sm">
          {l.decidido_por_nome}
          {l.motivo_analista && (
            <Text span c="dimmed" size="xs">
              {" "}
              · {rotuloMotivo(l.motivo_analista)}
            </Text>
          )}
        </Text>
      ) : (
        "—"
      ),
  },
  { chave: "decisao", rotulo: "Decidido em", ordenavel: true, render: (l) => dataHora(l.decidido_em) },
  { chave: "ingestao", rotulo: "Recebida em", ordenavel: true, render: (l) => dataHora(l.ingerido_em) },
];

export function Consulta() {
  useRevogarFotos();
  const [params] = useSearchParams();
  const [medidorDigitado, setMedidorDigitado] = useState(params.get("medidor") ?? "");
  const leituraInicial = params.get("leitura");
  const [filtro, setFiltro] = useState<FiltroConsulta>(() => ({
    medidor: params.get("medidor") || undefined,
    leitura: leituraInicial ? Number(leituraInicial) : undefined,
    lote: params.get("lote") || undefined,
  }));
  const [ordem, setOrdem] = useState<Ordem>({ campo: "ingestao", direcao: "desc" });
  const [pagina, setPagina] = useState(1);
  const [aberta, setAberta] = useState<number | null>(leituraInicial ? Number(leituraInicial) : null);
  const [exportando, setExportando] = useState(false);

  const lotes = useQuery({ queryKey: ["lotes"], queryFn: operacao.lotes });
  const nomes = useQuery({ queryKey: ["usuarios-nomes"], queryFn: usuarios.nomes });

  const parametros = useMemo(
    () => ({ ...filtro, ordenar: ordem.campo as OrdemConsulta, direcao: ordem.direcao }),
    [filtro, ordem],
  );
  const lista = useQuery({
    queryKey: ["consulta", parametros, pagina],
    queryFn: () => consulta.listar({ ...parametros, pagina, por_pagina: POR_PAGINA }),
    placeholderData: keepPreviousData,
  });

  const mudar = (parcial: Partial<FiltroConsulta>) => {
    setFiltro((f) => ({ ...f, ...parcial }));
    setPagina(1);
  };

  const buscarMedidor = (e: FormEvent) => {
    e.preventDefault();
    mudar({ medidor: medidorDigitado.trim() || undefined, leitura: undefined });
  };

  const exportar = async () => {
    setExportando(true);
    try {
      const nome = await consulta.exportar(parametros);
      notifications.show({ color: "green", message: `Arquivo ${nome} baixado.` });
    } catch (e) {
      notifications.show({ color: "red", message: mensagemDeErro(e, "falha na exportação") });
    } finally {
      setExportando(false);
    }
  };

  const limpar = () => {
    setMedidorDigitado("");
    setFiltro({});
    setPagina(1);
  };

  return (
    <Stack>
      <Group justify="space-between" align="flex-end">
        <Title order={2} className="k-titulo">
          Consulta
        </Title>
        <Button variant="default" onClick={() => void exportar()} loading={exportando} data-testid="exportar-consulta">
          Exportar CSV
        </Button>
      </Group>

      <Card withBorder className="k-card">
        <form onSubmit={buscarMedidor}>
          <Group align="flex-end">
            <TextInput
              label="Medidor"
              placeholder="número do medidor"
              size="md"
              value={medidorDigitado}
              onChange={(e) => setMedidorDigitado(e.currentTarget.value)}
              w={320}
              data-testid="busca-medidor"
            />
            <Button type="submit" size="md">
              Buscar
            </Button>
            <Button variant="subtle" onClick={limpar}>
              Limpar filtros
            </Button>
          </Group>
        </form>
        {filtro.leitura && (
          <Text size="sm" mt="xs" c="dimmed">
            Mostrando a leitura {filtro.leitura}.
          </Text>
        )}
        <SimpleGrid cols={{ base: 1, sm: 2, lg: 4 }} mt="md">
          <Select
            label="Lote"
            placeholder="todos"
            clearable
            searchable
            data={(lotes.data ?? []).map((l) => ({ value: l.nome, label: loteCurto(l.nome) }))}
            value={filtro.lote ?? null}
            onChange={(v) => mudar({ lote: v ?? undefined })}
          />
          <TextInput
            label="Nota"
            placeholder="código"
            value={filtro.nota ?? ""}
            onChange={(e) => mudar({ nota: e.currentTarget.value.trim() || undefined })}
          />
          <Select
            label="Situação"
            placeholder="todas"
            clearable
            data={SITUACOES}
            value={filtro.situacao ?? null}
            onChange={(v) => mudar({ situacao: (v as FiltroConsulta["situacao"]) ?? undefined })}
            data-testid="filtro-situacao"
          />
          <Select
            label="Fila sugerida"
            placeholder="todas"
            clearable
            data={FILAS.map((f) => ({ value: f.valor, label: f.rotulo }))}
            value={filtro.fila_sugerida ?? null}
            onChange={(v) => mudar({ fila_sugerida: (v as FilaSugerida) ?? undefined })}
          />
          <Select
            label="Decidido por"
            placeholder="qualquer pessoa"
            clearable
            searchable
            data={(nomes.data ?? []).map((u) => ({ value: String(u.id), label: u.nome }))}
            value={filtro.decidido_por ? String(filtro.decidido_por) : null}
            onChange={(v) => mudar({ decidido_por: v ? Number(v) : undefined })}
          />
          <TextInput
            type="date"
            label="De"
            value={filtro.de ?? ""}
            onChange={(e) => mudar({ de: e.currentTarget.value || undefined })}
          />
          <TextInput
            type="date"
            label="Até"
            value={filtro.ate ?? ""}
            onChange={(e) => mudar({ ate: e.currentTarget.value || undefined })}
          />
          <div>
            <Text size="sm" fw={500} mb={4}>
              Período pela
            </Text>
            <SegmentedControl
              value={filtro.periodo_por ?? "ingestao"}
              onChange={(v) => mudar({ periodo_por: v as "ingestao" | "decisao" })}
              data={[
                { value: "ingestao", label: "chegada" },
                { value: "decisao", label: "decisão" },
              ]}
            />
          </div>
        </SimpleGrid>
      </Card>

      <Card withBorder p={0}>
        <TabelaDados
          testid="tabela-consulta"
          colunas={COLUNAS}
          linhas={lista.data?.itens}
          chave={(l) => l.id}
          carregando={lista.isLoading}
          erro={lista.error}
          aoTentarDeNovo={() => void lista.refetch()}
          vazio="Nenhuma leitura com esses filtros."
          ordem={ordem}
          aoOrdenar={(o) => {
            setOrdem(o);
            setPagina(1);
          }}
          pagina={pagina}
          porPagina={POR_PAGINA}
          total={lista.data?.total}
          aoPaginar={setPagina}
          aoClicarLinha={(l) => setAberta(l.id)}
        />
      </Card>

      {aberta !== null && <DetalheLeitura id={aberta} aoFechar={() => setAberta(null)} />}
    </Stack>
  );
}
