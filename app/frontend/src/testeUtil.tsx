/** Render de tela para os testes: Mantine, React Query, rotas e um usuario do papel pedido. */
import { MantineProvider } from "@mantine/core";
import { Notifications } from "@mantine/notifications";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import type { ReactElement } from "react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { vi } from "vitest";

import { ORDEM_PAPEL, type Papel, type UsuarioOut } from "./api/servicos";
import { AuthContext, type EstadoAuth } from "./auth/AuthContext";

export function usuarioDe(papel: Papel, id = 1): UsuarioOut {
  return {
    id,
    nome: `Pessoa ${papel}`,
    email: `${papel}@teste.com.br`,
    papel,
    ativo: true,
    precisa_trocar_senha: false,
    criado_em: "2026-12-01T10:00:00Z",
  };
}

/** Mostra o caminho atual: o teste confere para onde um clique levou. */
function Onde() {
  const local = useLocation();
  return <div data-testid="caminho">{local.pathname + local.search}</div>;
}

export function renderizarTela(
  tela: ReactElement,
  { papel = "supervisor" as Papel, rota = "/", caminho = "/" } = {},
) {
  const usuario = usuarioDe(papel);
  const auth: EstadoAuth = {
    usuario,
    carregando: false,
    login: vi.fn(),
    logout: vi.fn(),
    recarregar: vi.fn(),
    temPapel: (m) => ORDEM_PAPEL[usuario.papel] >= ORDEM_PAPEL[m],
  };
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <MantineProvider>
      <Notifications />
      <QueryClientProvider client={client}>
        <AuthContext.Provider value={auth}>
          <MemoryRouter initialEntries={[rota]}>
            <Routes>
              <Route path={caminho} element={tela} />
              <Route path="*" element={<Onde />} />
            </Routes>
          </MemoryRouter>
        </AuthContext.Provider>
      </QueryClientProvider>
    </MantineProvider>,
  );
}
