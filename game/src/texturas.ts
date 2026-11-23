import * as THREE from 'three';
import { criarRng } from './rng';

/**
 * Texturas procedurais (desenhadas em canvas), sem arquivos externos.
 * Cada função devolve uma CanvasTexture pronta para repetir (wrap = Repeat).
 */

function canvas(w: number, h: number): [HTMLCanvasElement, CanvasRenderingContext2D] {
  const c = document.createElement('canvas');
  c.width = w;
  c.height = h;
  return [c, c.getContext('2d')!];
}

function textura(c: HTMLCanvasElement, rx: number, ry: number, cor = true): THREE.CanvasTexture {
  const t = new THREE.CanvasTexture(c);
  t.wrapS = t.wrapT = THREE.RepeatWrapping;
  t.repeat.set(rx, ry);
  t.anisotropy = 8;
  if (cor) t.colorSpace = THREE.SRGBColorSpace;
  return t;
}

/** Ruído granulado e manchas suaves: dá "sujeira" a qualquer superfície. */
function sujar(ctx: CanvasRenderingContext2D, w: number, h: number, seed: number, intensidade = 1): void {
  const rng = criarRng(seed);
  for (let i = 0; i < 40 * intensidade; i++) {
    const x = rng() * w, y = rng() * h, r = 20 + rng() * 120;
    const g = ctx.createRadialGradient(x, y, 0, x, y, r);
    const escuro = rng() < 0.7;
    g.addColorStop(0, escuro ? `rgba(0,0,0,${0.08 + rng() * 0.12})` : `rgba(255,255,255,${0.03 + rng() * 0.05})`);
    g.addColorStop(1, 'rgba(0,0,0,0)');
    ctx.fillStyle = g;
    ctx.fillRect(x - r, y - r, r * 2, r * 2);
  }
  const img = ctx.getImageData(0, 0, w, h);
  for (let i = 0; i < img.data.length; i += 4) {
    const n = (rng() - 0.5) * 18 * intensidade;
    img.data[i] += n; img.data[i + 1] += n; img.data[i + 2] += n;
  }
  ctx.putImageData(img, 0, 0);
}

/** Concreto polido em placas, com juntas e manchas. */
export function concreto(rx = 8, ry = 8): THREE.CanvasTexture {
  const [c, ctx] = canvas(512, 512);
  ctx.fillStyle = '#5d6066';
  ctx.fillRect(0, 0, 512, 512);
  sujar(ctx, 512, 512, 11, 1.4);
  ctx.strokeStyle = 'rgba(20,22,26,0.55)';
  ctx.lineWidth = 3;
  ctx.strokeRect(1.5, 1.5, 509, 509);
  ctx.beginPath(); ctx.moveTo(256, 0); ctx.lineTo(256, 512); ctx.moveTo(0, 256); ctx.lineTo(512, 256); ctx.stroke();
  return textura(c, rx, ry);
}

/** Painéis metálicos verticais com emendas, rebites e faixa inferior mais escura. */
export function painelMetal(rx = 6, ry = 1, base = '#3b4250'): THREE.CanvasTexture {
  const [c, ctx] = canvas(512, 512);
  ctx.fillStyle = base;
  ctx.fillRect(0, 0, 512, 512);
  const grad = ctx.createLinearGradient(0, 0, 0, 512);
  grad.addColorStop(0, 'rgba(255,255,255,0.06)');
  grad.addColorStop(1, 'rgba(0,0,0,0.25)');
  ctx.fillStyle = grad;
  ctx.fillRect(0, 0, 512, 512);
  sujar(ctx, 512, 512, 23, 0.8);
  for (let x = 0; x <= 512; x += 128) {
    ctx.fillStyle = 'rgba(10,12,16,0.75)';
    ctx.fillRect(x - 2, 0, 4, 512);
    ctx.fillStyle = 'rgba(255,255,255,0.08)';
    ctx.fillRect(x + 2, 0, 2, 512);
    for (let y = 16; y < 512; y += 48) {
      ctx.fillStyle = 'rgba(15,17,22,0.8)';
      ctx.beginPath(); ctx.arc(x + 10, y, 3, 0, Math.PI * 2); ctx.arc(x - 10, y, 3, 0, Math.PI * 2); ctx.fill();
    }
  }
  ctx.fillStyle = 'rgba(10,12,16,0.7)';
  ctx.fillRect(0, 254, 512, 4);
  return textura(c, rx, ry);
}

/** Grade de piso metálico (passarelas). */
export function grade(rx = 4, ry = 1): THREE.CanvasTexture {
  const [c, ctx] = canvas(256, 256);
  ctx.fillStyle = '#1c2027';
  ctx.fillRect(0, 0, 256, 256);
  ctx.strokeStyle = '#4b525e';
  ctx.lineWidth = 5;
  for (let i = 0; i <= 256; i += 32) {
    ctx.beginPath(); ctx.moveTo(i, 0); ctx.lineTo(i, 256); ctx.stroke();
    ctx.beginPath(); ctx.moveTo(0, i); ctx.lineTo(256, i); ctx.stroke();
  }
  return textura(c, rx, ry);
}

/** Faixa zebrada amarela e preta (sinalização). */
export function zebrado(rx = 10, ry = 1): THREE.CanvasTexture {
  const [c, ctx] = canvas(256, 64);
  ctx.fillStyle = '#e8b21f';
  ctx.fillRect(0, 0, 256, 64);
  ctx.fillStyle = '#141414';
  for (let x = -64; x < 320; x += 64) {
    ctx.beginPath(); ctx.moveTo(x, 64); ctx.lineTo(x + 32, 0); ctx.lineTo(x + 64, 0); ctx.lineTo(x + 32, 64); ctx.fill();
  }
  sujar(ctx, 256, 64, 5, 0.6);
  return textura(c, rx, ry);
}

/** Caixa de madeira com moldura. */
export function caixaMadeira(): THREE.CanvasTexture {
  const [c, ctx] = canvas(256, 256);
  ctx.fillStyle = '#8a6438';
  ctx.fillRect(0, 0, 256, 256);
  const rng = criarRng(77);
  for (let y = 0; y < 256; y += 32) {
    ctx.fillStyle = `rgba(0,0,0,${0.08 + rng() * 0.12})`;
    ctx.fillRect(0, y, 256, 2);
    for (let i = 0; i < 6; i++) {
      ctx.fillStyle = `rgba(60,35,15,${0.15 + rng() * 0.2})`;
      ctx.fillRect(rng() * 256, y + rng() * 30, 30 + rng() * 60, 1.5);
    }
  }
  ctx.strokeStyle = '#5a3e20';
  ctx.lineWidth = 22;
  ctx.strokeRect(11, 11, 234, 234);
  ctx.lineWidth = 16;
  ctx.beginPath(); ctx.moveTo(20, 20); ctx.lineTo(236, 236); ctx.stroke();
  sujar(ctx, 256, 256, 9, 0.7);
  return textura(c, 1, 1);
}

/** Chapa ondulada de contêiner. */
export function conteiner(cor: string, rx = 1, ry = 1): THREE.CanvasTexture {
  const [c, ctx] = canvas(512, 256);
  ctx.fillStyle = cor;
  ctx.fillRect(0, 0, 512, 256);
  for (let x = 0; x < 512; x += 24) {
    const g = ctx.createLinearGradient(x, 0, x + 24, 0);
    g.addColorStop(0, 'rgba(0,0,0,0.25)');
    g.addColorStop(0.5, 'rgba(255,255,255,0.10)');
    g.addColorStop(1, 'rgba(0,0,0,0.25)');
    ctx.fillStyle = g;
    ctx.fillRect(x, 0, 24, 256);
  }
  sujar(ctx, 512, 256, 31, 1);
  return textura(c, rx, ry);
}

/** Brilho radial (clarão do tiro, halos de luminária). */
export function brilho(cor = '255,200,120'): THREE.CanvasTexture {
  const [c, ctx] = canvas(128, 128);
  const g = ctx.createRadialGradient(64, 64, 0, 64, 64, 64);
  g.addColorStop(0, `rgba(${cor},1)`);
  g.addColorStop(0.25, `rgba(${cor},0.6)`);
  g.addColorStop(1, `rgba(${cor},0)`);
  ctx.fillStyle = g;
  ctx.fillRect(0, 0, 128, 128);
  return textura(c, 1, 1);
}
