// Teste ponta a ponta: cadastro -> ranqueada (3 fases) jogada por um 'jogador de teste' -> resultado -> telão.
// Uso (com backend e jogo rodando): node tests/e2e.mjs <pasta_dos_prints> [url_jogo] [url_api]
// Requer: npm i -g playwright && npx playwright install chromium
// ATENÇÃO: cria um jogador 'BotDeTeste' no ranking; rode com um NEUROAIM_DATA de teste.
import { createRequire } from 'module';
const { chromium } = createRequire(import.meta.url)('playwright');

const OUT = process.argv[2] ?? '.';
const URL_JOGO = process.argv[3] ?? 'http://localhost:5173';
const URL_API = process.argv[4] ?? 'http://localhost:8000';
const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 960, height: 540 } });
const logs = [];
page.on('console', (m) => logs.push(`${m.type()}: ${m.text()}`));
page.on('pageerror', (e) => logs.push(`pageerror: ${e.message}`));

await page.goto(`${URL_JOGO}/?qualidade=baixa&teste=1`);
await page.waitForFunction(() => document.getElementById('status-servidor').textContent.includes('IA conectada'), null, { timeout: 10000 });
await page.screenshot({ path: `${OUT}/1-menu.png` });

// Ranqueada
await page.click('[data-acao="ranqueado"]');
await page.fill('input[name="apelido"]', 'BotDeTeste');
await page.fill('input[name="nome"]', 'Teste Automatizado');
await page.fill('input[name="contato"]', 'teste@neuroaim.dev');
await page.selectOption('select[name="rank_declarado"]', 'ouro');
await page.check('input[name="consentimento"]');
await page.click('#form-cadastro button[type="submit"]');
await page.waitForSelector('#pronto:not(.oculto)');
await page.click('[data-acao="comecar"]', { noWaitAfter: true });
await page.waitForSelector('#briefing:not(.oculto)', { timeout: 10000 });
await page.screenshot({ path: `${OUT}/1b-briefing.png` });
// passa sozinho pelas telas de explicação e de resumo entre as fases
await page.evaluate(() => {
  window.__telas = setInterval(() => {
    const visivel = (id) => !document.getElementById(id).classList.contains('oculto');
    if (visivel('briefing') || visivel('resumo-fase')) window.neuroaim.continuar();
  }, 1200);
});
try { await page.waitForSelector('#hud:not(.oculto)', { timeout: 30000 }); } catch (e) { await page.screenshot({ path: `${OUT}/erro.png` }); console.log(logs.slice(-15).join('\n')); console.log(await page.evaluate(() => [...document.querySelectorAll('section')].filter(s => !s.classList.contains('oculto')).map(s => s.id).join(',') + ' toast=' + document.getElementById('toast').textContent)); process.exit(1); }

// "Jogador de teste": usa o estado do jogo (oráculo) para mirar com atraso e ruído.
await page.evaluate(() => {
  const k = 0.07;
  const wrap = (a) => ((((a + 180) % 360) + 360) % 360) - 180;
  let visto = null, desde = 0;
  window.__bot = setInterval(() => {
    const st = window.neuroaim.estado();
    if (!st.ativa) return;
    const alvo = st.alvos.find((a) => a.classe === 'inimigo');
    if (!alvo) { visto = null; return; }
    if (st.fase === 'rastreio') {                              // acompanha o alvo, sem clicar
      window.neuroaim.girar(-(wrap(alvo.yaw - st.yaw) * 0.5) / k, -((alvo.pitch - st.pitch) * 0.5) / k);
      return;
    }
    if (visto !== alvo.id) { visto = alvo.id; desde = performance.now(); }
    if (performance.now() - desde < 180) return;            // tempo de reação
    const dy = wrap(alvo.yaw - st.yaw), dp = alvo.pitch - st.pitch;
    const d = Math.hypot(dy, dp);
    if (d < alvo.raioGraus * 0.5) { window.neuroaim.atirar(); return; }
    const frac = d > 8 ? 0.45 : 0.6;
    const ruido = () => (Math.random() - 0.5) * 0.3;
    window.neuroaim.girar(-(dy * frac + ruido()) / k, -(dp * frac + ruido()) / k);
  }, 16);
});
await page.waitForTimeout(9000);
await page.screenshot({ path: `${OUT}/2-jogo.png` });
await page.waitForSelector('#resultado:not(.oculto)', { timeout: 150000 });
await page.waitForTimeout(500);
await page.screenshot({ path: `${OUT}/3-resultado.png` });
const score = await page.textContent('#res-score');
const ranking = await page.textContent('#res-ranking');

const telao = await browser.newPage({ viewport: { width: 960, height: 540 } });
await telao.goto(`${URL_API}/telao/`);
await telao.waitForSelector('#ranking tbody tr', { timeout: 5000 });
await telao.screenshot({ path: `${OUT}/4-telao.png` });

console.log(JSON.stringify({ score, ranking, erros: logs.filter((l) => l.startsWith('pageerror') || l.startsWith('error')) }, null, 1));
await browser.close();
