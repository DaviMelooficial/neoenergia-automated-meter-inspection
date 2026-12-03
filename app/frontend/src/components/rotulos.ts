/** Textos da leva B para quem usa a tela (sem termo tecnico). */
import { rotuloMotivo, type EventoLinhaDoTempo, type SituacaoConsulta } from "../api/servicos";

export const SITUACAO: Record<SituacaoConsulta, { rotulo: string; cor: string }> = {
  pendente: { rotulo: "Pendente", cor: "yellow" },
  aprovada: { rotulo: "Aprovada", cor: "green" },
  reprovada: { rotulo: "Reprovada", cor: "red" },
  em_processamento: { rotulo: "Em processamento", cor: "gray" },
  decidida: { rotulo: "Em conferência", cor: "violet" },
};

/** Acoes do registro de atividades. */
export const ACAO: Record<string, string> = {
  usuario_criado: "Criou usuário",
  usuario_alterado: "Alterou usuário",
  senha_redefinida: "Redefiniu senha",
  lote_importado: "Importou lote",
  lote_reprocessado: "Reprocessou lote",
  lote_descartado: "Descartou lote",
  triagem_reprocessada: "Refez a triagem do lote",
  sugestoes_recalculadas: "Recalculou sugestões",
  auditoria_sorteada: "Sorteou a conferência",
  quarentena_resolvida: "Resolveu inconsistência",
  quarentena_resolvida_em_lote: "Resolveu inconsistências em lote",
  decisao_reaberta: "Reabriu decisão",
  decisao_desfeita: "Desfez a própria decisão",
  divergencia_mantida: "Manteve decisão divergente",
  planilha_notas_aplicada: "Atualizou códigos de ocorrência",
  exportacao: "Exportou",
  configuracao_alterada: "Alterou configuração",
  retencao_aplicada: "Aplicou a retenção de dados",
  login: "Entrou",
  logout: "Saiu",
  login_falho: "Tentativa de entrada recusada",
  login_bloqueado: "Entrada bloqueada por tentativas",
  senha_alterada: "Trocou a própria senha",
};
export const rotuloAcao = (a: string) => ACAO[a] ?? a.replace(/_/g, " ");

const DECISAO: Record<string, string> = { aprovada: "aprovou", reprovada: "reprovou" };

/** Uma frase por evento da linha do tempo da leitura. */
export function fraseDoEvento(e: EventoLinhaDoTempo): string {
  const quem = e.usuario_nome ?? "O sistema";
  const motivo = e.motivo_analista ? ` (${rotuloMotivo(e.motivo_analista)})` : "";
  switch (e.tipo) {
    case "decisao":
      return `${quem} ${DECISAO[e.decisao ?? ""] ?? "decidiu"}${motivo}${e.em_lote ? " em lote" : ""}`;
    case "decisao_registrada":
      return "Decisão registrada";
    case "reaberta":
      return `${quem} reabriu a decisão`;
    case "desfeita":
      return `${quem} desfez a própria decisão`;
    case "auditoria_sorteada":
      return e.invalidada
        ? "Sorteada para conferência (cancelada: a decisão mudou)"
        : "Sorteada para conferência por um segundo analista";
    case "auditoria_decidida":
      return `${quem} conferiu e ${DECISAO[e.decisao ?? ""] ?? "decidiu"}${motivo}${
        e.concordou === false ? ": discordou da decisão" : e.concordou ? ": concordou" : ""
      }`;
    case "divergencia_mantida":
      return `${quem} manteve a decisão do analista`;
    case "divergencia_reaberta":
      return `${quem} reabriu a decisão pela divergência`;
    default:
      return STATUS_EVENTO[e.status ?? ""] ?? "Situação atualizada";
  }
}

const STATUS_EVENTO: Record<string, string> = {
  recebida: "Recebida na importação",
  triagem_qualidade: "Em análise automática",
  fila_humana: "Entrou na fila de revisão",
  validacao_leitura: "Em validação",
};
