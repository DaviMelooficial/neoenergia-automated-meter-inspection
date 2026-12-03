import {
  Alert,
  Badge,
  Button,
  Card,
  Code,
  CopyButton,
  Group,
  Menu,
  Modal,
  PasswordInput,
  Select,
  Stack,
  Switch,
  Text,
  TextInput,
  Title,
} from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useMemo, useState, type FormEvent } from "react";

import { mensagemDeErro } from "../api/client";
import { usuarios, type Papel, type UsuarioOut, type UsuarioPatch } from "../api/servicos";
import { useAuth } from "../auth/AuthContext";
import { dataHora } from "../components/formato";
import { gerarSenhaTemporaria } from "../components/senha";
import { TabelaDados, useTabelaLocal, type Coluna } from "../components/TabelaDados";

const buscarUsuario = (u: UsuarioOut, termo: string) =>
  u.nome.toLowerCase().includes(termo) || u.email.toLowerCase().includes(termo);
const valorUsuario = (u: UsuarioOut, campo: string) =>
  campo === "email" ? u.email : campo === "acesso" ? (u.ultimo_acesso ?? "") : u.nome;

const PAPEIS: { value: Papel; label: string }[] = [
  { value: "auditor", label: "Analista" },
  { value: "supervisor", label: "Supervisor" },
  { value: "admin", label: "Administrador" },
];

/** Admin: criar, editar o nome, desativar, trocar papel e redefinir a senha (temporaria,
 * mostrada uma vez, troca obrigatoria no proximo acesso). Sem exclusao fisica. */
export function Usuarios() {
  const qc = useQueryClient();
  const { usuario: eu } = useAuth();
  const lista = useQuery({ queryKey: ["usuarios"], queryFn: usuarios.listar });
  const [aberto, setAberto] = useState(false);
  const [nome, setNome] = useState("");
  const [email, setEmail] = useState("");
  const [senha, setSenha] = useState("");
  const [papel, setPapel] = useState<Papel>("auditor");

  // Editar nome e redefinir senha (com a senha temporaria mostrada uma vez).
  const [editando, setEditando] = useState<UsuarioOut | null>(null);
  const [novoNome, setNovoNome] = useState("");
  const [redefinindo, setRedefinindo] = useState<UsuarioOut | null>(null);
  const [senhaTemporaria, setSenhaTemporaria] = useState<{ nome: string; senha: string } | null>(null);

  const invalidar = () => void qc.invalidateQueries({ queryKey: ["usuarios"] });
  const aoErro = (e: unknown) => notifications.show({ color: "red", message: mensagemDeErro(e) });

  const criar = useMutation({
    mutationFn: () => usuarios.criar({ nome, email, senha_inicial: senha, papel }),
    onSuccess: () => {
      notifications.show({ color: "green", message: "Usuário criado. Ele troca a senha no primeiro acesso." });
      setAberto(false);
      setNome("");
      setEmail("");
      setSenha("");
      invalidar();
    },
    onError: aoErro,
  });
  const atualizar = useMutation({
    mutationFn: ({ id, dados }: { id: number; dados: UsuarioPatch }) => usuarios.atualizar(id, dados),
    onSuccess: invalidar,
    onError: aoErro,
  });

  const renomear = useMutation({
    mutationFn: ({ id, nome: n }: { id: number; nome: string }) => usuarios.atualizar(id, { nome: n }),
    onSuccess: () => {
      setEditando(null);
      invalidar();
    },
    onError: aoErro,
  });
  const redefinir = useMutation({
    mutationFn: ({ u, senha: s }: { u: UsuarioOut; senha: string }) =>
      usuarios.atualizar(u.id, { resetar_senha: s }).then(() => ({ nome: u.nome, senha: s })),
    onSuccess: (r) => {
      setRedefinindo(null);
      setSenhaTemporaria(r);
      invalidar();
    },
    onError: aoErro,
  });

  const [filtroPapel, setFiltroPapel] = useState<Papel | null>(null);
  const [filtroAtivo, setFiltroAtivo] = useState<"todos" | "ativos" | "inativos">("todos");
  const filtrados = useMemo(
    () =>
      (lista.data ?? []).filter(
        (u) =>
          (!filtroPapel || u.papel === filtroPapel) &&
          (filtroAtivo === "todos" || u.ativo === (filtroAtivo === "ativos")),
      ),
    [lista.data, filtroPapel, filtroAtivo],
  );
  const tabela = useTabelaLocal(filtrados, {
    buscar: buscarUsuario,
    valor: valorUsuario,
    ordemInicial: { campo: "nome", direcao: "asc" },
  });

  const colunas: Coluna<UsuarioOut>[] = [
    { chave: "nome", rotulo: "Nome", ordenavel: true, render: (u) => u.nome },
    { chave: "email", rotulo: "E-mail", ordenavel: true, render: (u) => u.email },
    {
      chave: "papel",
      rotulo: "Papel",
      render: (u) => (
        <Select
          data={PAPEIS}
          value={u.papel}
          disabled={u.id === eu?.id}
          onChange={(v) => v && atualizar.mutate({ id: u.id, dados: { papel: v as Papel } })}
          w={140}
          size="xs"
          aria-label={`papel de ${u.nome}`}
        />
      ),
    },
    {
      chave: "acesso",
      rotulo: "Último acesso",
      ordenavel: true,
      render: (u) => (u.ultimo_acesso ? dataHora(u.ultimo_acesso) : "nunca entrou"),
    },
    {
      chave: "senha",
      rotulo: "Senha",
      render: (u) =>
        u.precisa_trocar_senha ? (
          <Badge color="yellow" variant="light">troca pendente</Badge>
        ) : (
          <Badge color="gray" variant="light">ok</Badge>
        ),
    },
    {
      chave: "ativo",
      rotulo: "Ativo",
      render: (u) => (
        <Switch
          checked={u.ativo}
          disabled={u.id === eu?.id}
          aria-label={`ativo: ${u.nome}`}
          onChange={(e) => atualizar.mutate({ id: u.id, dados: { ativo: e.currentTarget.checked } })}
        />
      ),
    },
    {
      chave: "acoes",
      rotulo: "",
      render: (u) => (
        <Menu position="bottom-end">
          <Menu.Target>
            <Button size="xs" variant="subtle" aria-label={`ações de ${u.nome}`}>
              Ações
            </Button>
          </Menu.Target>
          <Menu.Dropdown>
            <Menu.Item
              onClick={() => {
                setNovoNome(u.nome);
                setEditando(u);
              }}
            >
              Editar nome
            </Menu.Item>
            {u.id !== eu?.id && <Menu.Item onClick={() => setRedefinindo(u)}>Redefinir senha</Menu.Item>}
          </Menu.Dropdown>
        </Menu>
      ),
    },
  ];

  const enviar = (e: FormEvent) => {
    e.preventDefault();
    criar.mutate();
  };

  return (
    <Stack>
      <Group justify="space-between">
        <Title order={2} className="k-titulo">
          Usuários
        </Title>
        <Button onClick={() => setAberto(true)}>Novo usuário</Button>
      </Group>
      <Group align="flex-end">
        <TextInput
          label="Buscar"
          placeholder="nome ou e-mail"
          value={tabela.busca.valor}
          onChange={(e) => tabela.busca.aoMudar(e.currentTarget.value)}
          w={280}
          data-testid="busca-usuarios"
        />
        <Select
          label="Papel"
          placeholder="todos"
          clearable
          data={PAPEIS}
          value={filtroPapel}
          onChange={(v) => {
            setFiltroPapel(v as Papel | null);
            tabela.aoPaginar(1);
          }}
          w={180}
          data-testid="filtro-papel"
        />
        <Select
          label="Situação"
          data={[
            { value: "todos", label: "todos" },
            { value: "ativos", label: "ativos" },
            { value: "inativos", label: "inativos" },
          ]}
          value={filtroAtivo}
          onChange={(v) => {
            setFiltroAtivo((v as typeof filtroAtivo) ?? "todos");
            tabela.aoPaginar(1);
          }}
          allowDeselect={false}
          w={150}
        />
      </Group>
      <Card withBorder className="k-card" p={0}>
        <TabelaDados
          testid="tabela-usuarios"
          colunas={colunas}
          linhas={tabela.linhas}
          chave={(u) => u.id}
          carregando={lista.isLoading}
          erro={lista.error}
          aoTentarDeNovo={() => void lista.refetch()}
          vazio={lista.data?.length ? "Ninguém com esses filtros." : "Nenhum usuário cadastrado."}
          ordem={tabela.ordem}
          aoOrdenar={tabela.aoOrdenar}
          pagina={tabela.pagina}
          porPagina={tabela.porPagina}
          total={tabela.total}
          aoPaginar={tabela.aoPaginar}
        />
      </Card>

      <Modal opened={editando !== null} onClose={() => setEditando(null)} title="Editar nome">
        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (editando && novoNome.trim()) renomear.mutate({ id: editando.id, nome: novoNome.trim() });
          }}
        >
          <Stack>
            <TextInput
              label="Nome"
              value={novoNome}
              onChange={(e) => setNovoNome(e.currentTarget.value)}
              required
              maxLength={120}
              data-testid="campo-novo-nome"
            />
            <Button type="submit" loading={renomear.isPending} disabled={!novoNome.trim()}>
              Salvar
            </Button>
          </Stack>
        </form>
      </Modal>

      <Modal opened={redefinindo !== null} onClose={() => setRedefinindo(null)} title="Redefinir senha">
        <Stack>
          <Text size="sm">
            {redefinindo?.nome} recebe uma senha temporária e troca a senha no próximo acesso. As
            sessões abertas dessa pessoa são encerradas.
          </Text>
          <Group justify="flex-end">
            <Button variant="default" onClick={() => setRedefinindo(null)}>
              Cancelar
            </Button>
            <Button
              loading={redefinir.isPending}
              onClick={() => redefinindo && redefinir.mutate({ u: redefinindo, senha: gerarSenhaTemporaria() })}
              data-testid="confirmar-redefinir"
            >
              Redefinir
            </Button>
          </Group>
        </Stack>
      </Modal>

      <Modal
        opened={senhaTemporaria !== null}
        onClose={() => setSenhaTemporaria(null)}
        title="Senha temporária"
        closeOnClickOutside={false}
      >
        {senhaTemporaria && (
          <Stack>
            <Text size="sm">Senha temporária de {senhaTemporaria.nome}:</Text>
            <Group>
              <Code fz="lg" data-testid="senha-temporaria">
                {senhaTemporaria.senha}
              </Code>
              <CopyButton value={senhaTemporaria.senha}>
                {({ copied, copy }) => (
                  <Button size="xs" variant="light" onClick={copy}>
                    {copied ? "Copiada" : "Copiar"}
                  </Button>
                )}
              </CopyButton>
            </Group>
            <Alert color="yellow">
              Ela não será mostrada de novo. Passe para a pessoa por um canal seguro; no próximo
              acesso ela cria a própria senha.
            </Alert>
            <Button onClick={() => setSenhaTemporaria(null)}>Fechar</Button>
          </Stack>
        )}
      </Modal>

      <Modal opened={aberto} onClose={() => setAberto(false)} title="Novo usuário">
        <form onSubmit={enviar}>
          <Stack>
            <TextInput label="Nome" value={nome} onChange={(e) => setNome(e.currentTarget.value)} required />
            <TextInput label="E-mail" type="email" value={email} onChange={(e) => setEmail(e.currentTarget.value)} required />
            <PasswordInput
              label="Senha inicial"
              description="mínimo de 10 caracteres; o usuário troca no primeiro acesso"
              value={senha}
              onChange={(e) => setSenha(e.currentTarget.value)}
              required
              minLength={10}
            />
            <Select label="Papel" data={PAPEIS} value={papel} onChange={(v) => v && setPapel(v as Papel)} />
            <Button type="submit" loading={criar.isPending}>
              Criar
            </Button>
          </Stack>
        </form>
      </Modal>
    </Stack>
  );
}
