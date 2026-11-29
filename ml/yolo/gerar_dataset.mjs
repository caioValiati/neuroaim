// Gera o dataset do YOLO renderizando quadros do próprio jogo (anotação automática).
// Uso: node ml/yolo/gerar_dataset.mjs <pasta_saida> <n_quadros> [url_do_jogo] [parametros_extras, ex.: arma=Fuzil]
// Requer o jogo rodando (npm run dev ou npm run preview) e Playwright instalado.
// Sem o Chromium do Playwright, use um navegador instalado: PW_CANAL=msedge (ou chrome).
import { createRequire } from 'module';
import fs from 'fs';
import path from 'path';
const { chromium } = createRequire(import.meta.url)('playwright');

const [saida = 'ml/yolo/dataset', nArg = '1500', url = 'http://localhost:5173', extra = ''] = process.argv.slice(2);
const N = parseInt(nArg, 10);
const VAL = 0.15;
for (const s of ['train', 'val']) for (const t of ['images', 'labels']) fs.mkdirSync(path.join(saida, t, s), { recursive: true });

const browser = await chromium.launch(process.env.PW_CANAL ? { channel: process.env.PW_CANAL } : {});
const page = await browser.newPage({ viewport: { width: 640, height: 640 }, deviceScaleFactor: 1 });
await page.goto(`${url}/?dataset=1&teste=1${extra ? `&${extra}` : ''}`);
await page.waitForFunction(() => 'neuroaimDataset' in window);

const contagem = { inimigo: 0, refem: 0, vazios: 0 };
const t0 = Date.now();
for (let i = 0; i < N; i++) {
  const q = await page.evaluate((seed) => window.neuroaimDataset.quadro(seed), 1000 + i);
  const split = i % Math.round(1 / VAL) === 0 ? 'val' : 'train';
  const nome = `q${String(i).padStart(5, '0')}`;
  fs.writeFileSync(path.join(saida, 'images', split, `${nome}.jpg`), Buffer.from(q.imagem.split(',')[1], 'base64'));
  fs.writeFileSync(path.join(saida, 'labels', split, `${nome}.txt`), q.rotulos.join('\n') + (q.rotulos.length ? '\n' : ''));
  for (const c of q.caixas) contagem[c.classe]++;
  if (!q.caixas.length) contagem.vazios++;
  if ((i + 1) % 100 === 0) console.log(`${i + 1}/${N} quadros · ${((Date.now() - t0) / 1000).toFixed(0)} s`);
}
fs.writeFileSync(path.join(saida, 'data.yaml'),
  `path: ${path.resolve(saida)}\ntrain: images/train\nval: images/val\nnames:\n  0: inimigo\n  1: refem\n`);
console.log(JSON.stringify(contagem));
await browser.close();
