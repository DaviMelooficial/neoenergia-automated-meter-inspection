import { createContext, useContext } from "react";

import type { LeituraResumoOut } from "../api/servicos";

/**
 * Versao da politica que sugere agora (`resumo.politica_vigente.versao`), fornecida pela
 * tela da fila. Nula quando a API nao a resolve ou fora da fila: ai nada e marcado como
 * legado, porque nao ha contra o que comparar.
 */
export const PoliticaVigenteContext = createContext<string | null>(null);

export const usePoliticaVigente = () => useContext(PoliticaVigenteContext);

/** Sugestao de politica diferente da vigente: p_reprovar e cena nao se comparam com a atual. */
export const sugestaoLegada = (l: LeituraResumoOut, vigente: string | null) =>
  vigente != null && l.politica_sugestao != null && l.politica_sugestao !== vigente;
