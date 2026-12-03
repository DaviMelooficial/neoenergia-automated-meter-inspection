import {
  ActionIcon,
  AppShell,
  Button,
  Container,
  Group,
  Menu,
  Text,
  UnstyledButton,
  useComputedColorScheme,
  useMantineColorScheme,
} from "@mantine/core";
import { NavLink, Outlet, useNavigate } from "react-router-dom";

import { useAuth } from "../auth/AuthContext";
import { LogoKorvian } from "../components/Marca";

const PAPEL: Record<string, string> = {
  auditor: "Analista",
  supervisor: "Supervisor",
  admin: "Administrador",
};

export function Layout() {
  const { usuario, logout, temPapel } = useAuth();
  const navegar = useNavigate();
  const { setColorScheme } = useMantineColorScheme();
  const esquema = useComputedColorScheme("dark");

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
                {temPapel("supervisor") && (
                  <>
                    <NavLink to="/operacao" className="k-nav">
                      Operação
                    </NavLink>
                    <NavLink to="/quarentena" className="k-nav">
                      Quarentena
                    </NavLink>
                    <NavLink to="/lotes" className="k-nav">
                      Lotes
                    </NavLink>
                  </>
                )}
                {temPapel("admin") && (
                  <>
                    <NavLink to="/usuarios" className="k-nav">
                      Usuários
                    </NavLink>
                    <NavLink to="/codigos-ocorrencia" className="k-nav">
                      Códigos de ocorrência
                    </NavLink>
                    <NavLink to="/tecnico" className="k-nav">
                      Técnico
                    </NavLink>
                  </>
                )}
              </Group>
            </Group>
            <Group gap="sm" wrap="nowrap">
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
                    <UnstyledButton>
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
    </AppShell>
  );
}
