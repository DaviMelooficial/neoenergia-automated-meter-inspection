import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";

import { operacao } from "../api/servicos";

/** Fotos baixadas como blob (a rota exige token), em cache do React Query por URL. */
export const CHAVE_FOTO = "foto";
export const chaveFoto = (url: string) => [CHAVE_FOTO, url] as const;
export const VIDA_FOTO_MS = 10 * 60 * 1000;

export function useFoto(url: string | null, habilitado = true) {
  return useQuery({
    queryKey: chaveFoto(url ?? ""),
    queryFn: () => operacao.fotoBlob(url!),
    enabled: url !== null && habilitado,
    staleTime: VIDA_FOTO_MS,
  });
}

export function preCarregarFoto(qc: ReturnType<typeof useQueryClient>, url: string) {
  return qc.prefetchQuery({
    queryKey: chaveFoto(url),
    queryFn: () => operacao.fotoBlob(url),
    staleTime: VIDA_FOTO_MS,
  });
}

/**
 * Object URLs precisam ser revogados: o cache do React Query descarta a string,
 * mas o blob continuaria registrado no documento pelo turno inteiro do auditor.
 * Revoga quando a foto sai do cache e quando um refetch troca o blob de uma URL;
 * ao desmontar, revoga e remove todas as fotos do cache.
 */
export function useRevogarFotos() {
  const qc = useQueryClient();
  useEffect(() => {
    const cache = qc.getQueryCache();
    const revogar = (dados: unknown) => {
      if (typeof dados === "string" && dados.startsWith("blob:")) URL.revokeObjectURL(dados);
    };
    // O ultimo object URL visto por query: o evento de atualizacao nao traz o dado anterior.
    const vistos = new Map<string, unknown>();
    for (const q of cache.findAll({ queryKey: [CHAVE_FOTO] })) vistos.set(q.queryHash, q.state.data);
    const parar = cache.subscribe((evento) => {
      const q = evento.query;
      if (q.queryKey[0] !== CHAVE_FOTO) return;
      if (evento.type === "removed") {
        revogar(q.state.data);
        vistos.delete(q.queryHash);
        return;
      }
      const anterior = vistos.get(q.queryHash);
      if (anterior !== undefined && anterior !== q.state.data) revogar(anterior);
      vistos.set(q.queryHash, q.state.data);
    });
    return () => {
      parar();
      cache.findAll({ queryKey: [CHAVE_FOTO] }).forEach((q) => {
        revogar(q.state.data);
        qc.removeQueries({ queryKey: q.queryKey, exact: true });
      });
    };
  }, [qc]);
}
