/** Minha conta: nome, papel, acesso anterior, decisoes de hoje e trocar senha. */
import { Alert, Button, Card, Group, SimpleGrid, Stack, Text, Title } from "@mantine/core";
import { useQuery } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";

import { mensagemDeErro } from "../api/client";
import { auth } from "../api/servicos";
import { dataHora } from "../components/formato";

const PAPEL: Record<string, string> = {
  auditor: "Analista",
  supervisor: "Supervisor",
  admin: "Administrador",
};

function Numero({ rotulo, valor }: { rotulo: string; valor: number }) {
  return (
    <Card withBorder>
      <Text className="k-kicker">{rotulo}</Text>
      <Text fz={28} fw={800} className="k-titulo">
        {valor.toLocaleString("pt-BR")}
      </Text>
    </Card>
  );
}

export function MinhaConta() {
  const navegar = useNavigate();
  const conta = useQuery({ queryKey: ["minha-conta"], queryFn: auth.conta });

  return (
    <Stack maw={900}>
      <Title order={2} className="k-titulo">
        Minha conta
      </Title>
      {conta.isError && (
        <Alert color="red" role="alert">
          Não foi possível carregar a sua conta ({mensagemDeErro(conta.error)}).
        </Alert>
      )}
      {conta.isLoading && <Text c="dimmed">Carregando…</Text>}
      {conta.data && (
        <>
          <Card withBorder className="k-card" data-testid="dados-conta">
            <Text fw={700} size="lg">
              {conta.data.usuario.nome}
            </Text>
            <Text size="sm" c="dimmed">
              {conta.data.usuario.email} · {PAPEL[conta.data.usuario.papel] ?? conta.data.usuario.papel}
            </Text>
            <Text size="sm" mt="xs">
              Acesso anterior: {conta.data.acesso_anterior ? dataHora(conta.data.acesso_anterior) : "este é o primeiro"}
            </Text>
            <Group mt="md">
              <Button variant="default" onClick={() => navegar("/trocar-senha")}>
                Trocar senha
              </Button>
            </Group>
          </Card>
          <Text className="k-kicker">Minhas decisões de hoje</Text>
          <SimpleGrid cols={{ base: 2, sm: 4 }} data-testid="decisoes-hoje">
            <Numero rotulo="Total" valor={conta.data.decisoes_hoje.total} />
            <Numero rotulo="Aprovadas" valor={conta.data.decisoes_hoje.aprovadas} />
            <Numero rotulo="Reprovadas" valor={conta.data.decisoes_hoje.reprovadas} />
            <Numero rotulo="Em lote" valor={conta.data.decisoes_hoje.em_lote} />
          </SimpleGrid>
        </>
      )}
    </Stack>
  );
}
