/** Lotes ficticios para os testes das telas de lote. */
import type { LoteDetalheOut, LoteOut } from "../api/servicos";

export function loteFicticio(id: number, extra: Partial<LoteOut> = {}): LoteOut {
  return {
    id,
    nome: `PSP_EXTRATLEITIMPL_0${id}0199_0000`,
    data_extracao: `2099-01-0${id}T00:00:00`,
    hora_extracao: "0000",
    csv_nome: "BaseExtracao.csv",
    total_linhas: 100,
    total_fotos_disco: 90,
    ingerido_em: "2099-01-01T10:00:00Z",
    por_status: {},
    status_processamento: "concluido",
    erro_resumido: null,
    contagens: { leituras: 100, fotos: 90, fotos_orfas: 2, sem_foto: 10, quarentena_por_severidade: { bloqueante: 3, informativo: 7 } },
    importado_por_nome: "Pessoa supervisor",
    importado_em: "2099-01-01T10:00:00Z",
    total_leituras: 100,
    pendentes: 40,
    pendentes_por_fila: { atencao: 30, sem_foto: 10 },
    em_processamento: 0,
    decididas: 60,
    pct_concluido: 0.6,
    prazo: { status: "ok", prazo_em: "2099-01-03T03:00:00Z" },
    ...extra,
  };
}

export function detalheFicticio(extra: Partial<LoteDetalheOut> = {}): LoteDetalheOut {
  return {
    ...loteFicticio(1),
    quarentena: [
      { tipo: "nota_exige_sem_foto", severidade: "bloqueante", pendentes: 3, resolvidos: 1 },
      { tipo: "foto_orfa", severidade: "informativo", pendentes: 7, resolvidos: 0 },
    ],
    perdas_reprocessamento: { revisoes: 0, auditorias: 0, rotulos: 0, quarentena_resolvida: 0 },
    pode_reprocessar: true,
    arquivos_no_servidor: true,
    ultimo_job: null,
    ...extra,
  };
}
