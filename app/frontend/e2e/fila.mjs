/**
 * Fila da solucao v2, ponta a ponta no Chrome real:
 *   login -> abas com contagem -> decisoes uma a uma SO pelo teclado (Atencao ou
 *   Confirmar leitura) -> lote em "Sugere reprovar" (selecao com Shift+clique, dialogo
 *   de confirmacao, resultado; o front manda `fila` e `chave_idempotencia`) -> recarregar
 *   /fila sem 404 -> conferir no banco via API.
 *
 * Pre-requisitos: stack no ar (make up) com itens em fila_humana ja com fila sugerida, e
 * um usuario auditor com senha ja trocada. Nao roda no `make test`: e um roteiro
 * operacional e DECIDE itens de verdade (use base de desenvolvimento).
 *
 *   E2E_URL=http://localhost:5173 E2E_EMAIL=... E2E_SENHA=... npm run e2e
 *   E2E_DECISOES=10 (uma a uma)  E2E_LOTE=3 (itens do lote; 0 pula o lote)
 */
import { existsSync } from "node:fs";

import puppeteer from "puppeteer-core";

const URL = process.env.E2E_URL ?? "http://localhost:5173";
const EMAIL = process.env.E2E_EMAIL ?? "auditor.e2e@exemplo.com.br";
const SENHA = process.env.E2E_SENHA ?? "senha-e2e-forte-123";
const CANDIDATOS_CHROME = [
  process.env.E2E_CHROME,
  "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  "/usr/bin/google-chrome",
  "/usr/bin/chromium",
  "/usr/bin/chromium-browser",
].filter(Boolean);
const CHROME = CANDIDATOS_CHROME.find((c) => existsSync(c));
if (!CHROME) throw new Error("Chrome nao encontrado; defina E2E_CHROME");
const DECISOES = Number(process.env.E2E_DECISOES ?? 10);
const LOTE = Number(process.env.E2E_LOTE ?? 3);

const dormir = (ms) => new Promise((r) => setTimeout(r, ms));

/** Texto do badge "leitura #N" (ou "" se a fila esvaziou), quando mudar de `anterior`. */
async function esperarLeitura(page, anterior) {
  await page.waitForFunction(
    (ant) => {
      const vazia = [...document.querySelectorAll("*")].some((e) => e.textContent?.trim() === "Fila vazia");
      const el = document.querySelector('[data-testid="leitura-atual"]');
      return vazia || (el && el.textContent.trim() !== ant);
    },
    { timeout: 15000 },
    anterior,
  );
  return page.evaluate(() => document.querySelector('[data-testid="leitura-atual"]')?.textContent.trim() ?? "");
}

async function apiLogada() {
  const login = await fetch(`${URL}/api/auth/login`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ email: EMAIL, senha: SENHA }),
  });
  if (!login.ok) throw new Error(`login via API falhou: ${login.status}`);
  const cab = { authorization: `Bearer ${(await login.json()).access_token}` };
  return (caminho) => fetch(`${URL}/api${caminho}`, { headers: cab }).then((r) => r.json());
}

const navegador = await puppeteer.launch({ executablePath: CHROME, headless: true });
const page = await navegador.newPage();
await page.setViewport({ width: 1400, height: 900 });
const erros = [];
page.on("pageerror", (e) => erros.push(String(e)));
page.on("response", (r) => {
  if (r.status() >= 500) erros.push(`${r.status()} ${r.url()}`);
});

try {
  // 1. login e abas com contagem
  await page.goto(`${URL}/login`, { waitUntil: "networkidle0" });
  await page.type('input[type="email"]', EMAIL);
  await page.type('input[type="password"]', SENHA);
  await page.keyboard.press("Enter");
  await page.waitForFunction(() => location.pathname === "/fila", { timeout: 15000 });
  await page.waitForSelector('[data-testid="contagem-sugere_reprovar"]', { timeout: 15000 });
  const get = await apiLogada();
  const resumo = await get("/fila-humana/resumo");
  const livres = Object.fromEntries(resumo.filas.map((f) => [f.fila ?? "legado", f.livres]));
  for (const f of ["sugere_reprovar", "atencao", "confirmar_leitura", "sem_foto"]) {
    const naTela = await page.$eval(`[data-testid="contagem-${f}"]`, (e) => Number(e.textContent));
    if (naTela !== livres[f]) throw new Error(`aba ${f}: tela ${naTela}, API ${livres[f]}`);
  }
  console.log("login ok, contagens das abas batem com /fila-humana/resumo", livres);

  // 2. uma a uma, so teclado, na fila Atencao (ou Confirmar leitura se Atencao estiver vazia)
  const decididas = [];
  const abaUma = livres.atencao > 0 ? "atencao" : "confirmar_leitura";
  if (livres[abaUma] > 0 && DECISOES > 0) {
    await page.click(`[data-testid="aba-${abaUma}"]`);
    let atual = await esperarLeitura(page, "");
    const roteiro = ["a", "r1", "a", "r2", "pular"];
    for (let i = 0; atual && decididas.length < DECISOES; i++) {
      const passo = roteiro[i % roteiro.length];
      const id = Number(atual.replace("leitura #", ""));
      if (passo === "pular") {
        await page.keyboard.press("Space");
      } else if (passo === "a") {
        await page.keyboard.press("a");
        decididas.push({ id, decisao: "aprovada", em_lote: false });
      } else {
        await page.keyboard.press(passo[1]); // 1-6 marca o motivo v2.2
        await dormir(50);
        await page.keyboard.press("r");
        decididas.push({ id, decisao: "reprovada", em_lote: false });
      }
      atual = await esperarLeitura(page, atual);
    }
    console.log(`${abaUma}: ${decididas.length} decisoes uma a uma pelo teclado`);
  } else {
    console.log("uma a uma: atencao e confirmar_leitura vazias, passo pulado");
  }

  // 3. lote em "Sugere reprovar": Shift+clique, dialogo com a contagem, resultado
  if (LOTE > 0 && livres.sugere_reprovar > 0) {
    await page.click('[data-testid="aba-sugere_reprovar"]');
    await page.waitForSelector('[data-testid="grade-lote"]', { timeout: 15000 });
    const ids = await page.$$eval('[data-testid^="sel-"]:not([data-testid="sel-todas"])', (els) =>
      els.map((e) => Number(e.getAttribute("data-testid").replace("sel-", ""))),
    );
    const alvo = ids.slice(0, Math.min(LOTE, ids.length));
    await page.click(`[data-testid="sel-${alvo[0]}"]`);
    if (alvo.length > 1) {
      await page.keyboard.down("Shift");
      await page.click(`[data-testid="sel-${alvo.at(-1)}"]`);
      await page.keyboard.up("Shift");
    }
    const n = await page.$eval('[data-testid="contagem-selecao"]', (e) => parseInt(e.textContent, 10));
    if (n !== alvo.length) throw new Error(`Shift+clique selecionou ${n}, esperado ${alvo.length}`);
    await page.click('[data-testid="btn-reprovar-lote"]');
    await page.waitForSelector('[data-testid="pergunta-lote"]');
    // selecao mista abre sem motivo: escolhe "foco" no dialogo
    const desabilitado = await page.$eval('[data-testid="confirmar-lote"]', (b) => b.disabled);
    if (desabilitado) await page.click('.mantine-Modal-content input[value="foco"]');
    const pergunta = await page.$eval('[data-testid="pergunta-lote"]', (e) => e.textContent);
    if (!pergunta.includes(`Reprovar ${alvo.length} foto`)) throw new Error(`pergunta: ${pergunta}`);
    await page.click('[data-testid="confirmar-lote"]');
    await page.waitForSelector('[data-testid="resultado-lote"]', { timeout: 15000 });
    const resultado = await page.$eval('[data-testid="resultado-lote"]', (e) => e.textContent);
    console.log(`lote: "${pergunta}" -> ${resultado.split("As recusadas")[0]}`);
    // recusadas ficam marcadas na grade; "ja decidida por voce" conta como decidida
    for (const id of alvo) {
      const recusada = await page.$(`[data-testid="recusada-${id}"]`);
      if (!recusada) decididas.push({ id, decisao: "reprovada", em_lote: true });
    }
    const lote = decididas.filter((d) => d.em_lote);
    if (lote.length) {
      const r = await get(`/leituras/${lote[0].id}`);
      if (r.revisoes.at(-1)?.fila_sugerida !== "sugere_reprovar") {
        throw new Error(`leitura ${lote[0].id}: revisao do lote sem a fila sugerida`);
      }
    }
  } else {
    console.log("lote: sugere_reprovar vazia ou E2E_LOTE=0, passo pulado");
  }
  if (decididas.length === 0) throw new Error("nenhuma decisao feita: fila sem itens livres?");

  // 4. recarregar /fila direto no servidor: SPA fallback do nginx
  const resposta = await page.goto(`${URL}/fila`, { waitUntil: "networkidle0" });
  if (resposta.status() !== 200) throw new Error(`GET /fila devolveu ${resposta.status()}`);
  await page.waitForSelector('[data-testid="contagem-sugere_reprovar"]', { timeout: 15000 });
  console.log("recarregar /fila: 200 e sessao restaurada pelo refresh cookie");

  if (erros.length) throw new Error("erros no navegador: " + erros.join("; "));

  // 5. as decisoes existem no banco: revisoes_humanas (com em_lote) e historico_status
  for (const d of decididas) {
    const leitura = await get(`/leituras/${d.id}`);
    const revisao = leitura.revisoes.at(-1);
    const ultimo = leitura.historico.at(-1);
    const esperado = d.decisao === "aprovada" ? "aprovada_humano" : "reprovada_humano";
    if (!revisao || revisao.decisao !== d.decisao) throw new Error(`leitura ${d.id}: revisao ausente`);
    if (Boolean(revisao.em_lote) !== d.em_lote) throw new Error(`leitura ${d.id}: em_lote ${revisao.em_lote}`);
    if (d.decisao === "reprovada" && !revisao.motivo_analista) {
      throw new Error(`leitura ${d.id}: reprovada sem motivo`);
    }
    if (ultimo.status !== esperado || !ultimo.ator.startsWith("usuario:")) {
      throw new Error(`leitura ${d.id}: historico ${ultimo.status} por ${ultimo.ator}`);
    }
    if (leitura.status_atual !== esperado) throw new Error(`leitura ${d.id}: status ${leitura.status_atual}`);
  }
  console.log(`${decididas.length} decisoes confirmadas em revisoes_humanas e historico_status`);
  console.log(JSON.stringify({ ok: true, decididas: decididas.length }));
} finally {
  await navegador.close();
}
