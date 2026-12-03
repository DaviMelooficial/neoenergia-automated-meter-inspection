/** Registro de atividades (so admin): quem fez o que e quando, com entradas e saidas. */
import { Badge, Card, Group, Select, Stack, Text, TextInput, Title } from "@mantine/core";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useState } from "react";

import { atividades, usuarios, type Atividade } from "../api/servicos";
import { dataHora } from "../components/formato";
import { rotuloAcao } from "../components/rotulos";
import { TabelaDados, type Coluna } from "../components/TabelaDados";

const POR_PAGINA = 50;

/** O "sobre o que" em texto: o alvo e o essencial do detalhe. */
function alvo(a: Atividade): string {
  if (a.acao === "lote_descartado" || (a.fonte === "acesso" && a.identificador)) {
    return a.identificador ?? "";
  }
  const partes: string[] = [];
  if (a.alvo_tipo === "leitura") partes.push(`leitura ${a.alvo_id}`);
  else if (a.alvo_tipo === "lote") partes.push(`lote ${a.alvo_id}`);
  else if (a.alvo_tipo === "usuario") partes.push(`usuário ${a.alvo_id}`);
  else if (a.alvo_tipo === "quarentena") partes.push(a.alvo_id ? `inconsistência ${a.alvo_id}` : "inconsistências");
  else if (a.alvo_tipo) partes.push(a.alvo_id ? `${a.alvo_tipo} ${a.alvo_id}` : a.alvo_tipo);
  const d = a.detalhe ?? {};
  if (typeof d.motivo === "string") partes.push(`motivo: ${d.motivo}`);
  if (typeof d.resolvidos === "number") partes.push(`${d.resolvidos} resolvidas`);
  return partes.join(" · ");
}

const COLUNAS: Coluna<Atividade>[] = [
  { chave: "quando", rotulo: "Quando", render: (a) => dataHora(a.quando), largura: 160 },
  { chave: "quem", rotulo: "Quem", render: (a) => a.usuario_nome ?? (a.fonte === "acesso" ? "—" : "sistema") },
  {
    chave: "acao",
    rotulo: "O quê",
    render: (a) => (
      <Group gap={6}>
        <Text size="sm">{rotuloAcao(a.acao)}</Text>
        {a.fonte === "acesso" && (
          <Badge size="xs" variant="light" color="gray">
            acesso
          </Badge>
        )}
      </Group>
    ),
  },
  { chave: "alvo", rotulo: "Sobre", render: (a) => <Text size="sm">{alvo(a)}</Text> },
];

export function RegistroAtividades() {
  const [usuario, setUsuario] = useState<string | null>(null);
  const [acao, setAcao] = useState<string | null>(null);
  const [de, setDe] = useState("");
  const [ate, setAte] = useState("");
  const [pagina, setPagina] = useState(1);
  const nomes = useQuery({ queryKey: ["usuarios-nomes"], queryFn: usuarios.nomes });
  const acoes = useQuery({ queryKey: ["acoes-registro"], queryFn: atividades.acoes });
  const filtro = {
    usuario: usuario ? Number(usuario) : undefined,
    acao: acao ?? undefined,
    de: de || undefined,
    ate: ate || undefined,
  };
  const lista = useQuery({
    queryKey: ["atividades", filtro, pagina],
    queryFn: () => atividades.listar({ ...filtro, pagina, por_pagina: POR_PAGINA }),
    placeholderData: keepPreviousData,
  });
  const comPagina =
    <T,>(set: (v: T) => void) =>
    (v: T) => {
      set(v);
      setPagina(1);
    };

  return (
    <Stack>
      <Title order={2} className="k-titulo">
        Registro de atividades
      </Title>
      <Card withBorder>
        <Group align="flex-end">
          <Select
            label="Pessoa"
            placeholder="todas"
            clearable
            searchable
            data={(nomes.data ?? []).map((u) => ({ value: String(u.id), label: u.nome }))}
            value={usuario}
            onChange={comPagina(setUsuario)}
            w={220}
          />
          <Select
            label="Ação"
            placeholder="todas"
            clearable
            searchable
            data={(acoes.data ?? []).map((a) => ({ value: a, label: rotuloAcao(a) }))}
            value={acao}
            onChange={comPagina(setAcao)}
            w={280}
            data-testid="filtro-acao"
          />
          <TextInput type="date" label="De" value={de} onChange={(e) => comPagina(setDe)(e.currentTarget.value)} />
          <TextInput type="date" label="Até" value={ate} onChange={(e) => comPagina(setAte)(e.currentTarget.value)} />
        </Group>
      </Card>
      <Card withBorder p={0}>
        <TabelaDados
          testid="tabela-atividades"
          colunas={COLUNAS}
          linhas={lista.data?.itens}
          chave={(a) => `${a.fonte}-${a.id}`}
          carregando={lista.isLoading}
          erro={lista.error}
          aoTentarDeNovo={() => void lista.refetch()}
          vazio="Nenhuma atividade com esses filtros."
          pagina={pagina}
          porPagina={POR_PAGINA}
          total={lista.data?.total}
          aoPaginar={setPagina}
        />
      </Card>
    </Stack>
  );
}
