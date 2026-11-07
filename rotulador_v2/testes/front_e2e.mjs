// Teste de front do rotulador v2: teclado e mouse de verdade num Chrome headless, via CDP.
//
//   node --experimental-websocket rotulador_v2/testes/front_e2e.mjs      (Node 20/21)
//   node rotulador_v2/testes/front_e2e.mjs                               (Node 22+)
//
// Precisa de python3 e do Google Chrome (outro caminho: CHROME=/caminho/do/chrome). Monta um app
// numa pasta temporaria com 8 fotos sinteticas (PNG cinza gerado aqui; nenhum dado do cliente),
// sobe o rotulador.py, dirige a pagina e confere o CSV gravado. Sai com codigo 1 se algo falhar.
//
// Cenarios:
//   1. Leitura com o foco fora do campo (bloqueante do gate): 1, S, "0031", clique em "Certo",
//      "597" -> a leitura fica 0031597 e a cena continua digital. Letras no campo nao fazem nada.
//      (Leituras de teste inventadas, com 7 digitos, conferidas contra as reais: nao colidem.)
//   2. N antes da cena (foto sem caixa): 2 ainda escolhe a cena; Q, W e depois Y (distancia, nova na
//      v2.2) deixam um motivo so (radio), sem_quadro automatico. Os botoes de motivo seguem Q W E R T Y.
//   3. Voltar numa foto nova ja preenchida: corrige a foto 1 (cursor no fim da leitura, digito fora
//      do campo nao troca a cena, Enter regrava sem duplicar) e, ao chegar de novo na foto nova, o
//      que estava marcado e digitado volta.
//   4. Aviso de tamanho: 12 digitos -> o primeiro Enter so avisa (contagem e aviso na tela), o
//      segundo salva. X dentro do campo nao pula.
//   5. Sem display: 3, Enter.
//   6. S antes da cena e depois 2: a cena vira eletromecanico, o cursor vai para a leitura e os digitos
//      seguintes vao para ela (nao trocam a cena).
//   7. S antes da cena e depois 3: sem display com Legivel Nao automatico; depois 1 volta a digital e
//      Legivel fica em aberto; S e digitos gravam a leitura.
//   8. S antes da cena e depois 1: digital, cursor na leitura.
//   (6 a 8 usam leituras inventadas de 7 digitos significativos, acima do maximo real: dois Enter.)

import { spawn } from "node:child_process";
import { mkdtempSync, mkdirSync, writeFileSync, readFileSync, copyFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, dirname } from "node:path";
import { fileURLToPath } from "node:url";
import { deflateSync } from "node:zlib";

const APP = process.env.ROTULADOR_APP || join(dirname(fileURLToPath(import.meta.url)), "..");  // outra pasta: comparar versoes
const CHROME = process.env.CHROME || "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome";
const PORTA_APP = 18765, PORTA_CDP = 19333;
const dorme = (ms) => new Promise((r) => setTimeout(r, ms));
const foto = (i) => `PSP_EXTRATLEITIMPL_111111_0001_${String(i).padStart(7, "0")}_000.jpg`;

// ---------- PNG cinza 360x480, so com a biblioteca do Node ----------
function crc32(buf) {
  let c, crc = 0xffffffff;
  for (const b of buf) {
    c = (crc ^ b) & 0xff;
    for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
    crc = (crc >>> 8) ^ c;
  }
  return (crc ^ 0xffffffff) >>> 0;
}
function bloco(tipo, dados) {
  const t = Buffer.from(tipo), tam = Buffer.alloc(4), crc = Buffer.alloc(4);
  tam.writeUInt32BE(dados.length);
  crc.writeUInt32BE(crc32(Buffer.concat([t, dados])));
  return Buffer.concat([tam, t, dados, crc]);
}
function png(w, h) {
  const ihdr = Buffer.alloc(13);
  ihdr.writeUInt32BE(w, 0); ihdr.writeUInt32BE(h, 4); ihdr[8] = 8; ihdr[9] = 0;
  const linhas = Buffer.alloc((w + 1) * h, 128);
  for (let y = 0; y < h; y++) linhas[y * (w + 1)] = 0;
  return Buffer.concat([Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]), bloco("IHDR", ihdr),
    bloco("IDAT", deflateSync(linhas)), bloco("IEND", Buffer.alloc(0))]);
}

// ---------- pasta do app ----------
const pasta = mkdtempSync(join(tmpdir(), "rotulador_front_"));
for (const n of ["rotulador.py", "pagina.html"]) copyFileSync(join(APP, n), join(pasta, n));
mkdirSync(join(pasta, "imagens"));
const imagem = png(360, 480);
const caixas = {1: [100, 200, 260, 240], 2: null, 3: [50, 60, 150, 90], 4: [40, 40, 200, 90], 5: null,
                6: null, 7: null, 8: null};
const FOTOS = [1, 2, 3, 4, 5, 6, 7, 8];
let manifesto = "arquivo,conjunto,ordem,x0,y0,x1,y1\n";
for (const i of FOTOS) {
  writeFileSync(join(pasta, "imagens", foto(i)), imagem);
  manifesto += `${foto(i)},piloto,${i},${caixas[i] ? caixas[i].join(",") : ",,,"}\n`;
}
writeFileSync(join(pasta, "manifesto.csv"), manifesto);

const app = spawn("python3", ["rotulador.py", String(PORTA_APP), "--sem-navegador"], {cwd: pasta, stdio: "ignore"});
const chrome = spawn(CHROME, ["--headless=new", `--remote-debugging-port=${PORTA_CDP}`,
  `--user-data-dir=${join(pasta, "chrome")}`, "--no-first-run", "about:blank"], {stdio: "ignore"});

let falhas = 0;
function confere(nome, obtido, esperado) {
  const ok = JSON.stringify(obtido) === JSON.stringify(esperado);
  if (!ok) falhas++;
  console.log(`${ok ? "ok   " : "FALHA"} ${nome}: ${JSON.stringify(obtido)}${ok ? "" : " (esperado " + JSON.stringify(esperado) + ")"}`);
}

function lerCsv() {
  const [cab, ...linhas] = readFileSync(join(pasta, "rotulos_v2", "front", "piloto.csv"), "utf8").trim().split(/\r?\n/);
  const cols = cab.split(",");
  return linhas.map((l) => Object.fromEntries(l.split(",").map((v, i) => [cols[i], v])));
}

try {
  let aba;
  for (let i = 0; i < 50 && !aba; i++) {
    await dorme(200);
    try { aba = (await (await fetch(`http://127.0.0.1:${PORTA_CDP}/json`)).json()).find((t) => t.type === "page"); } catch {}
  }
  if (!aba) throw new Error("Chrome nao abriu a porta de depuracao");
  const ws = new WebSocket(aba.webSocketDebuggerUrl);
  await new Promise((r) => ws.addEventListener("open", r));
  let id = 0;
  const pend = new Map();
  ws.addEventListener("message", (ev) => {
    const m = JSON.parse(ev.data);
    if (m.id && pend.has(m.id)) { pend.get(m.id)(m); pend.delete(m.id); }
  });
  const cdp = (method, params = {}) => new Promise((r) => { const i = ++id; pend.set(i, r); ws.send(JSON.stringify({id: i, method, params})); });
  const ev = async (expr) => (await cdp("Runtime.evaluate", {expression: expr, awaitPromise: true, returnByValue: true})).result.result.value;
  const CODIGOS = {Enter: 13, Backspace: 8, Escape: 27};
  async function tecla(k) {
    const esp = k in CODIGOS;
    const base = {key: k, windowsVirtualKeyCode: esp ? CODIGOS[k] : k.toUpperCase().charCodeAt(0),
                  code: esp ? k : (/[0-9]/.test(k) ? "Digit" + k : "Key" + k.toUpperCase())};
    const texto = k === "Enter" ? {text: "\r"} : (esp ? {} : {text: k});
    await cdp("Input.dispatchKeyEvent", {type: "keyDown", ...base, ...texto});
    await cdp("Input.dispatchKeyEvent", {type: "keyUp", ...base});
    await dorme(80);
  }
  const teclas = async (s) => { for (const k of s) await tecla(k); };
  async function clicar(seletor) {  // clique de mouse de verdade (tira o foco do campo)
    const r = await ev(`(() => { const b = document.querySelector('${seletor}').getBoundingClientRect(); return [b.x + b.width / 2, b.y + b.height / 2]; })()`);
    for (const type of ["mousePressed", "mouseReleased"]) {
      await cdp("Input.dispatchMouseEvent", {type, x: r[0], y: r[1], button: "left", clickCount: 1});
    }
    await dorme(150);
  }
  const atual = () => ev(`JSON.stringify({arquivo: st.atual.arquivo, cena: st.atual.cena, legivel: st.atual.legivel, leitura: st.atual.leitura, quadro: st.atual.quadro, motivo: st.atual.motivo, foco: document.activeElement.id, pos: st.pos})`).then(JSON.parse);
  const texto = (sel) => ev(`document.querySelector('${sel}').textContent`);
  const visivel = (sel) => ev(`getComputedStyle(document.querySelector('${sel}')).display !== 'none'`);

  await cdp("Emulation.setDeviceMetricsOverride", {width: 1400, height: 900, deviceScaleFactor: 1, mobile: false});
  await cdp("Page.navigate", {url: `http://127.0.0.1:${PORTA_APP}/`});
  await dorme(1000);
  await ev(`(() => { document.querySelector('#nome').value = 'front';
    document.querySelector('#quantidade').value = '8'; document.querySelector('#form-inicio').requestSubmit(); })()`);
  await dorme(800);

  // ---- cenario 1 ----
  await teclas("1s");
  confere("S poe o cursor no campo", (await atual()).foco, "leitura");
  await teclas("0031");
  await teclas("nadq");  // letras dentro do campo: nenhum atalho
  let a = await atual();
  confere("letras no campo nao mudam nada", [a.legivel, a.quadro, a.leitura], [1, null, "0031"]);
  await clicar('[data-quadro="certo"]');
  a = await atual();
  confere("clique em Certo tira o foco", [a.quadro, a.foco === "leitura"], ["certo", false]);
  await teclas("597");
  a = await atual();
  confere("digitos fora do campo vao para a leitura", [a.cena, a.leitura, a.foco], ["digital", "0031597", "leitura"]);
  await tecla("Escape");
  await teclas("2");
  a = await atual();
  confere("depois de Esc, 2 continua indo para a leitura", [a.cena, a.leitura], ["digital", "00315972"]);
  await tecla("Escape");
  await tecla("Backspace");
  a = await atual();
  confere("Backspace fora do campo apaga digito (nao volta)", [a.leitura, a.pos], ["0031597", null]);
  await tecla("Enter");
  await dorme(400);

  // ---- cenario 2: N antes da cena, motivo unico ----
  a = await atual();
  confere("foto 2 aberta", a.arquivo, foto(2));
  await teclas("n2");
  a = await atual();
  confere("N antes da cena nao trava o 2", [a.cena, a.legivel, a.quadro], ["eletromecanico", 0, "sem_quadro"]);
  confere("botoes de motivo na ordem Q W E R T Y",
          await ev(`Array.from(document.querySelectorAll('[data-mot] kbd')).map((k) => k.textContent).join("")`), "QWERTY");
  await teclas("qw");
  a = await atual();
  confere("Q depois W: um motivo so", [a.motivo, await ev(`document.querySelectorAll('.op.mot.sel').length`)], ["foco", 1]);
  await tecla("y");
  a = await atual();
  confere("Y escolhe distancia e troca o motivo", [a.motivo, await ev(`document.querySelectorAll('.op.mot.sel').length`)], ["distancia", 1]);
  await tecla("y");
  confere("a mesma tecla nao desmarca", (await atual()).motivo, "distancia");
  await tecla("Enter");
  await dorme(400);

  // ---- cenario 3: Voltar numa foto nova preenchida ----
  confere("foto 3 aberta", (await atual()).arquivo, foto(3));
  await teclas("1as");
  await teclas("0864");
  confere("contagem de digitos", await texto("#contagem"), "4 dígitos (3 sem os zeros à esquerda)");
  await clicar("#b-voltar");
  await dorme(300);
  await clicar("#b-voltar");
  await dorme(300);
  a = await atual();
  confere("Voltar abre a foto 1 com a leitura e o cursor no campo", [a.arquivo, a.pos, a.leitura, a.foco], [foto(1), 0, "0031597", "leitura"]);
  await tecla("Backspace");
  await tecla("Escape");
  await teclas("8");
  a = await atual();
  confere("correcao: digito fora do campo nao troca a cena", [a.cena, a.leitura], ["digital", "0031598"]);
  await tecla("Enter");  // regrava a 1 e abre a 2 em correcao
  await dorme(400);
  a = await atual();
  confere("depois da 1, a correcao segue para a 2", [a.arquivo, a.pos, a.quadro, a.motivo], [foto(2), 1, "sem_quadro", "distancia"]);
  await tecla("Enter");
  await dorme(400);
  a = await atual();
  confere("de volta a foto nova, o rascunho volta", [a.arquivo, a.pos, a.cena, a.quadro, a.legivel, a.leitura, a.foco],
          [foto(3), null, "digital", "certo", 1, "0864", "leitura"]);
  await teclas("203");
  await tecla("Enter");
  await dorme(400);

  // ---- cenario 4: aviso de tamanho e X no campo ----
  confere("foto 4 aberta", (await atual()).arquivo, foto(4));
  await teclas("1as");
  await teclas("123456789012x");
  a = await atual();
  confere("X no campo nao pula", [a.arquivo, a.leitura], [foto(4), "123456789012"]);
  confere("contagem com 12", await texto("#contagem"), "12 dígitos");
  confere("sem aviso antes do Enter", await visivel("#aviso-tamanho"), false);
  await tecla("Enter");
  await dorme(300);
  a = await atual();
  confere("primeiro Enter so avisa", [a.arquivo, await visivel("#aviso-tamanho")], [foto(4), true]);
  await tecla("Backspace");
  confere("editar a leitura tira o aviso", await visivel("#aviso-tamanho"), false);
  await teclas("2");
  await tecla("Enter");
  await dorme(400);
  confere("segundo Enter com a mesma leitura salva", (await atual()).arquivo, foto(5));

  // ---- cenario 5: sem display ----
  await teclas("3");
  await tecla("Enter");
  await dorme(500);

  // ---- cenario 6: S antes da cena, depois 2 ----
  confere("foto 6 aberta", (await atual()).arquivo, foto(6));
  await tecla("s");
  a = await atual();
  confere("S sem cena: legivel Sim, campo ainda fechado", [a.cena, a.legivel, a.foco === "leitura"], [null, 1, false]);
  await tecla("2");
  a = await atual();
  confere("depois 2: eletromecanico e cursor na leitura", [a.cena, a.legivel, a.quadro, a.foco], ["eletromecanico", 1, "sem_quadro", "leitura"]);
  await teclas("7351942");
  a = await atual();
  confere("digitos vao para a leitura, cena fica", [a.cena, a.leitura], ["eletromecanico", "7351942"]);
  await tecla("Enter");
  await dorme(300);
  await tecla("Enter");
  await dorme(400);

  // ---- cenario 7: S antes da cena, depois 3 e 1 ----
  confere("foto 7 aberta", (await atual()).arquivo, foto(7));
  await teclas("s3");
  a = await atual();
  confere("depois 3: sem display, Legivel Nao automatico", [a.cena, a.legivel, a.leitura, a.foco === "leitura"], ["sem_display", 0, "", false]);
  await tecla("1");
  a = await atual();
  confere("depois 1: digital e Legivel em aberto", [a.cena, a.legivel], ["digital", null]);
  await tecla("s");
  await teclas("8264019");
  a = await atual();
  confere("S e digitos: leitura gravada no campo", [a.cena, a.legivel, a.leitura, a.foco], ["digital", 1, "8264019", "leitura"]);
  await tecla("Enter");
  await dorme(300);
  await tecla("Enter");
  await dorme(400);

  // ---- cenario 8: S antes da cena, depois 1 ----
  confere("foto 8 aberta", (await atual()).arquivo, foto(8));
  await teclas("s1");
  a = await atual();
  confere("depois 1: digital e cursor na leitura", [a.cena, a.legivel, a.foco], ["digital", 1, "leitura"]);
  await teclas("9182736");
  await tecla("Enter");
  await dorme(300);
  await tecla("Enter");
  await dorme(500);
  confere("tela final", await ev(`document.querySelector('.tela.ativa').id`), "tela-fim");

  const csv = lerCsv();
  confere("CSV: uma linha por foto, na ordem", csv.map((r) => r.nome_arquivo), FOTOS.map(foto));
  confere("CSV sem motivo_*, com motivo e esquema", Object.keys(csv[0]).filter((c) => c.startsWith("motivo")).concat([csv[0].esquema]), ["motivo", "v2.2"]);
  confere("CSV foto 1", [csv[0].cena, csv[0].legivel, csv[0].leitura, csv[0].quadro, csv[0].motivo], ["digital", "1", "0031598", "certo", ""]);
  confere("CSV foto 2", [csv[1].cena, csv[1].legivel, csv[1].motivo, csv[1].quadro], ["eletromecanico", "0", "distancia", "sem_quadro"]);
  confere("CSV foto 3", [csv[2].leitura, csv[2].quadro, csv[2].pulada], ["0864203", "certo", "0"]);
  confere("CSV foto 4", [csv[3].leitura, csv[3].pulada], ["123456789012", "0"]);
  confere("CSV foto 5", [csv[4].cena, csv[4].legivel, csv[4].motivo, csv[4].quadro], ["sem_display", "0", "", ""]);
  confere("CSV foto 6", [csv[5].cena, csv[5].legivel, csv[5].leitura, csv[5].quadro], ["eletromecanico", "1", "7351942", "sem_quadro"]);
  confere("CSV foto 7", [csv[6].cena, csv[6].legivel, csv[6].leitura, csv[6].motivo], ["digital", "1", "8264019", ""]);
  confere("CSV foto 8", [csv[7].cena, csv[7].legivel, csv[7].leitura, csv[7].esquema], ["digital", "1", "9182736", "v2.2"]);
  ws.close();
} catch (e) {
  falhas++;
  console.log("FALHA", e.message);
} finally {
  app.kill();
  chrome.kill();
  await dorme(500);
  rmSync(pasta, {recursive: true, force: true});
}
console.log(falhas ? `${falhas} falha(s)` : "front ok");
process.exit(falhas ? 1 : 0);
