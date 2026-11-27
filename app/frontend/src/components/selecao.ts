/**
 * Clique num item da grade de selecao: alterna o item; com Shift, aplica o novo estado do
 * item clicado a toda a faixa entre ele e o ultimo item clicado (a ancora), como num
 * gerenciador de arquivos. `ids` e a ordem visivel; devolve um Set novo.
 */
export function aplicarClique(
  selecionados: ReadonlySet<number>,
  ids: readonly number[],
  indice: number,
  ancora: number | null,
  shift: boolean,
): Set<number> {
  const novo = new Set(selecionados);
  const marcar = !selecionados.has(ids[indice]);
  const [de, ate] =
    shift && ancora !== null && ancora < ids.length
      ? [Math.min(ancora, indice), Math.max(ancora, indice)]
      : [indice, indice];
  for (let i = de; i <= ate; i++) {
    if (marcar) novo.add(ids[i]);
    else novo.delete(ids[i]);
  }
  return novo;
}
