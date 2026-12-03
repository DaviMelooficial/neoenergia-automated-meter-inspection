import { Navigate, Route, Routes } from "react-router-dom";

import { RotaProtegida } from "./auth/RotaProtegida";
import { Ajuda } from "./pages/Ajuda";
import { Auditoria } from "./pages/Auditoria";
import { CodigosOcorrencia } from "./pages/CodigosOcorrencia";
import { Consulta } from "./pages/Consulta";
import { Divergencias } from "./pages/Divergencias";
import { Fila } from "./pages/Fila";
import { ImportarLote } from "./pages/ImportarLote";
import { Layout } from "./pages/Layout";
import { Login } from "./pages/Login";
import { LoteDetalhe } from "./pages/LoteDetalhe";
import { Lotes } from "./pages/Lotes";
import { Metricas } from "./pages/Metricas";
import { MinhaConta } from "./pages/MinhaConta";
import { Operacao } from "./pages/Operacao";
import { Processamento } from "./pages/Processamento";
import { Quarentena } from "./pages/Quarentena";
import { RegistroAtividades } from "./pages/RegistroAtividades";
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
          <Route path="/ajuda" element={<Ajuda />} />
          <Route path="/minha-conta" element={<MinhaConta />} />
          <Route element={<RotaProtegida minimo="supervisor" />}>
            <Route path="/operacao" element={<Operacao />} />
            <Route path="/quarentena" element={<Quarentena />} />
            <Route path="/lotes" element={<Lotes />} />
            <Route path="/lotes/importar" element={<ImportarLote />} />
            <Route path="/lotes/:id" element={<LoteDetalhe />} />
            <Route path="/consulta" element={<Consulta />} />
            <Route path="/divergencias" element={<Divergencias />} />
            {/* endereco antigo do dashboard: o painel de operacao o substitui */}
            <Route path="/metricas" element={<Navigate to="/operacao" replace />} />
          </Route>
          <Route element={<RotaProtegida minimo="admin" />}>
            <Route path="/usuarios" element={<Usuarios />} />
            <Route path="/codigos-ocorrencia" element={<CodigosOcorrencia />} />
            <Route path="/processamento" element={<Processamento />} />
            <Route path="/registro-atividades" element={<RegistroAtividades />} />
            {/* metricas tecnicas do modelo (concordancia, drift, auditoria): so admin */}
            <Route path="/tecnico" element={<Metricas />} />
          </Route>
        </Route>
      </Route>

      <Route path="*" element={<Navigate to="/fila" replace />} />
    </Routes>
  );
}
