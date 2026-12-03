import { Navigate, Route, Routes } from "react-router-dom";

import { RotaProtegida } from "./auth/RotaProtegida";
import { Auditoria } from "./pages/Auditoria";
import { CodigosOcorrencia } from "./pages/CodigosOcorrencia";
import { Fila } from "./pages/Fila";
import { ImportarLote } from "./pages/ImportarLote";
import { Layout } from "./pages/Layout";
import { Login } from "./pages/Login";
import { LoteDetalhe } from "./pages/LoteDetalhe";
import { Lotes } from "./pages/Lotes";
import { Metricas } from "./pages/Metricas";
import { Operacao } from "./pages/Operacao";
import { Quarentena } from "./pages/Quarentena";
import { TrocarSenha } from "./pages/TrocarSenha";
import { Usuarios } from "./pages/Usuarios";

export function App() {
  return (
    <Routes>
      <Route path="/login" element={<Login />} />

      <Route element={<RotaProtegida />}>
        <Route path="/trocar-senha" element={<TrocarSenha />} />
        <Route element={<Layout />}>
          <Route path="/fila" element={<Fila />} />
          <Route path="/auditoria" element={<Auditoria />} />
          <Route element={<RotaProtegida minimo="supervisor" />}>
            <Route path="/operacao" element={<Operacao />} />
            <Route path="/quarentena" element={<Quarentena />} />
            <Route path="/lotes" element={<Lotes />} />
            <Route path="/lotes/importar" element={<ImportarLote />} />
            <Route path="/lotes/:id" element={<LoteDetalhe />} />
            {/* endereco antigo do dashboard: o painel de operacao o substitui */}
            <Route path="/metricas" element={<Navigate to="/operacao" replace />} />
          </Route>
          <Route element={<RotaProtegida minimo="admin" />}>
            <Route path="/usuarios" element={<Usuarios />} />
            <Route path="/codigos-ocorrencia" element={<CodigosOcorrencia />} />
            {/* metricas tecnicas do modelo (concordancia, drift, auditoria): so admin */}
            <Route path="/tecnico" element={<Metricas />} />
          </Route>
        </Route>
      </Route>

      <Route path="*" element={<Navigate to="/fila" replace />} />
    </Routes>
  );
}
