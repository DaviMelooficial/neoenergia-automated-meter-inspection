import {
  ActionIcon,
  AppShell,
  Badge,
  Button,
  Container,
  Group,
  Menu,
  Text,
  UnstyledButton,
  useComputedColorScheme,
  useMantineColorScheme,
} from "@mantine/core";
import { useQuery } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";

import { painel } from "../api/servicos";
import { useAuth } from "../auth/AuthContext";
import { ModalAtalhos } from "../components/Atalhos";
import { LogoKorvian } from "../components/Marca";
import { useAtalhos } from "../components/useAtalhos";

const PAPEL: Record<string, string> = {
  auditor: "Analista",
  supervisor: "Supervisor",
  admin: "Administrador",
};

interface Item {
  para: string;
  rotulo: string;
  aviso?: number;
}

/** Grupo do menu (Operação, Dados, Administração): um botão que abre os itens. */
function Grupo({ rotulo, itens, aviso }: { rotulo: string; itens: Item[]; aviso?: number }) {
  const { pathname } = useLocation();
  const navegar = useNavigate();
  const ativo = itens.some((i) => pathname === i.para || pathname.startsWith(`${i.para}/`));
  return (
    <Menu position="bottom-start" width={240} trigger="click-hover" openDelay={60} closeDelay={150}>
      <Menu.Target>
        <UnstyledButton className={`k-nav${ativo ? " active" : ""}`} aria-label={`menu ${rotulo}`}>
          <Group gap={6} wrap="nowrap">
            {rotulo}
            {aviso ? (
              <Badge size="xs" color="red" circle aria-label={`${aviso} lotes atrasados`}>
                {aviso}
              </Badge>
            ) : null}
            <span aria-hidden="true">▾</span>
          </Group>
        </UnstyledButton>
      </Menu.Target>
      <Menu.Dropdown>
        {itens.map((i) => (
          <Menu.Item
            key={i.para}
            onClick={() => navegar(i.para)}
            rightSection={
              i.aviso ? (
                <Badge size="sm" color="red" data-testid="aviso-atrasados">
                  {i.aviso} atrasado{i.aviso > 1 ? "s" : ""}
                </Badge>
              ) : null
            }
          >
            {i.rotulo}
          </Menu.Item>
        ))}
      </Menu.Dropdown>
    </Menu>
  );
}

/**
 * Menu por papel. Analista: Fila, Auditoria, Ajuda e Minha conta (no menu do nome). Supervisor
 * acrescenta Operação (painel, lotes, divergências) e Dados (consulta, quarentena). Admin
 * acrescenta Administração. `?` abre os atalhos em qualquer tela.
 */
export function Layout() {
  const { usuario, logout, temPapel } = useAuth();
  const navegar = useNavigate();
  const { setColorScheme } = useMantineColorScheme();
  const esquema = useComputedColorScheme("dark");
  const [atalhosAbertos, setAtalhosAbertos] = useState(false);
  const supervisor = temPapel("supervisor");

  // Aviso no item Lotes: lotes com leitura pendente que passaram do prazo.
  const prazo = useQuery({
    queryKey: ["prazo-resumo"],
    queryFn: painel.prazo,
    enabled: supervisor,
    refetchInterval: 120_000,
  });
  const atrasados = prazo.data?.lotes_atrasados ?? 0;

  const atalhos = useMemo(() => ({ "?": () => setAtalhosAbertos(true) }), []);
  useAtalhos(atalhos);

  return (
    <AppShell header={{ height: 60 }} padding="lg">
      <AppShell.Header>
        <Container fluid h="100%" px="lg">
          <Group h="100%" justify="space-between" wrap="nowrap">
            <Group gap="xl" h="100%" wrap="nowrap">
              <LogoKorvian tamanho={20} />
              <Group gap={4} h="100%" component="nav" aria-label="principal" wrap="nowrap">
                <NavLink to="/fila" className="k-nav">
                  Fila
                </NavLink>
                {/* so o papel auditor audita (M8) */}
                {usuario?.papel === "auditor" && (
                  <NavLink to="/auditoria" className="k-nav">
                    Auditoria
                  </NavLink>
                )}
                {supervisor && (
                  <>
                    <Grupo
                      rotulo="Operação"
                      aviso={atrasados}
                      itens={[
                        { para: "/operacao", rotulo: "Painel de operação" },
                        { para: "/lotes", rotulo: "Lotes", aviso: atrasados },
                        { para: "/divergencias", rotulo: "Divergências da auditoria" },
                      ]}
                    />
                    <Grupo
                      rotulo="Dados"
                      itens={[
                        { para: "/consulta", rotulo: "Consulta" },
                        { para: "/quarentena", rotulo: "Quarentena" },
                      ]}
                    />
                  </>
                )}
                {temPapel("admin") && (
                  <Grupo
                    rotulo="Administração"
                    itens={[
                      { para: "/usuarios", rotulo: "Usuários" },
                      { para: "/codigos-ocorrencia", rotulo: "Códigos de ocorrência" },
                      { para: "/processamento", rotulo: "Processamento" },
                      { para: "/registro-atividades", rotulo: "Registro de atividades" },
                      { para: "/tecnico", rotulo: "Técnico" },
                    ]}
                  />
                )}
                <NavLink to="/ajuda" className="k-nav">
                  Ajuda
                </NavLink>
              </Group>
            </Group>
            <Group gap="sm" wrap="nowrap">
              <ActionIcon
                variant="subtle"
                color="gray"
                aria-label="atalhos de teclado"
                title="atalhos de teclado (?)"
                onClick={() => setAtalhosAbertos(true)}
              >
                ?
              </ActionIcon>
              <ActionIcon
                variant="subtle"
                color="gray"
                aria-label={esquema === "dark" ? "usar tema claro" : "usar tema escuro"}
                title={esquema === "dark" ? "tema claro" : "tema escuro"}
                onClick={() => setColorScheme(esquema === "dark" ? "light" : "dark")}
              >
                {esquema === "dark" ? "☀" : "☾"}
              </ActionIcon>
              {usuario && (
                <Menu position="bottom-end" width={200}>
                  <Menu.Target>
                    <UnstyledButton aria-label="menu da conta">
                      <Group gap={8} wrap="nowrap">
                        <div style={{ textAlign: "right" }}>
                          <Text size="sm" fw={600} lh={1.2}>
                            {usuario.nome}
                          </Text>
                          <Text size="xs" c="dimmed" lh={1.2}>
                            {PAPEL[usuario.papel] ?? usuario.papel}
                          </Text>
                        </div>
                      </Group>
                    </UnstyledButton>
                  </Menu.Target>
                  <Menu.Dropdown>
                    <Menu.Item onClick={() => navegar("/minha-conta")}>Minha conta</Menu.Item>
                    <Menu.Item onClick={() => navegar("/trocar-senha")}>Trocar senha</Menu.Item>
                  </Menu.Dropdown>
                </Menu>
              )}
              {usuario && (
                <Button
                  size="xs"
                  variant="default"
                  onClick={() => void logout().then(() => navegar("/login"))}
                >
                  Sair
                </Button>
              )}
            </Group>
          </Group>
        </Container>
      </AppShell.Header>
      <AppShell.Main>
        <Container fluid px="md">
          <Outlet />
        </Container>
      </AppShell.Main>
      <ModalAtalhos aberto={atalhosAbertos} aoFechar={() => setAtalhosAbertos(false)} />
    </AppShell>
  );
}
