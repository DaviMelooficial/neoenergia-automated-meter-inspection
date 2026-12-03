/** Senha temporaria da redefinicao pelo admin: 16 caracteres sem os ambiguos (0/O, 1/l/I),
 * do gerador criptografico do navegador. O usuario troca no proximo acesso. */
const ALFABETO = "ABCDEFGHJKMNPQRSTUVWXYZabcdefghijkmnpqrstuvwxyz23456789";

export function gerarSenhaTemporaria(tamanho = 16): string {
  const bytes = new Uint32Array(tamanho);
  crypto.getRandomValues(bytes);
  return Array.from(bytes, (b) => ALFABETO[b % ALFABETO.length]).join("");
}
