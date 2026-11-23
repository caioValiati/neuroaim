import * as ort from 'onnxruntime-web';
import { DEG } from './angulos';
import { JOGO } from './config';
import type { Mira } from './mira';
import type { Partida } from './partida';

/**
 * Bot de visão: só enxerga a IMAGEM do jogo. A cada quadro capturado, o YOLO (ONNX, no navegador)
 * detecta inimigos e reféns; o bot gira a câmera pelo controle virtual até o inimigo mais próximo
 * do centro e atira. Ele nunca lê a posição dos alvos na memória do jogo.
 */
export interface Deteccao { classe: 'inimigo' | 'refem'; conf: number; x1: number; y1: number; x2: number; y2: number }

const CLASSES = ['inimigo', 'refem'] as const;
ort.env.wasm.wasmPaths = '/ort/';
ort.env.wasm.numThreads = self.crossOriginIsolated ? 2 : 1;

export class BotVisao {
  private sessao: ort.InferenceSession | null = null;
  private lado = 416;
  private buffer = document.createElement('canvas');
  private ocupado = false;
  private ativo = false;
  private mirandoDesde = 0;
  ultimas: Deteccao[] = [];
  msPorQuadro = 0;
  perfil: 'humanizado' | 'rage' = 'humanizado';

  constructor(private canvasJogo: HTMLCanvasElement, private overlay: HTMLCanvasElement, private mira: Mira, private partida: Partida) {}

  async carregar(url = '/models/yolo_alvos.onnx'): Promise<boolean> {
    try {
      this.sessao = await ort.InferenceSession.create(url, { executionProviders: ['wasm'] });
      const dims = this.sessao.inputMetadata?.[0] as { shape?: number[] } | undefined;
      if (dims?.shape?.[2]) this.lado = Number(dims.shape[2]) || 416;
      this.buffer.width = this.buffer.height = this.lado;
      return true;
    } catch (e) {
      console.warn('Bot de visão indisponível (modelo YOLO não encontrado):', e);
      return false;
    }
  }

  get pronto(): boolean { return this.sessao !== null; }

  ligar(): void { this.ativo = true; this.overlay.classList.remove('oculto'); }
  desligar(): void { this.ativo = false; this.ultimas = []; this.desenhar(); this.overlay.classList.add('oculto'); }

  /** Chamado logo após o render do quadro (o buffer WebGL ainda é válido nesta tarefa). */
  aposRender(): void {
    if (!this.ativo || !this.sessao || this.ocupado || !this.partida.ativa) return;
    const ctx = this.buffer.getContext('2d', { willReadFrequently: true })!;
    ctx.drawImage(this.canvasJogo, 0, 0, this.lado, this.lado);   // letterbox não é preciso: o YOLO foi treinado com quadros quadrados redimensionados
    const pixels = ctx.getImageData(0, 0, this.lado, this.lado).data;
    this.ocupado = true;
    void this.inferir(pixels).finally(() => { this.ocupado = false; });
  }

  private async inferir(pixels: Uint8ClampedArray): Promise<void> {
    const n = this.lado * this.lado;
    const x = new Float32Array(3 * n);
    for (let i = 0; i < n; i++) {
      x[i] = pixels[i * 4] / 255; x[n + i] = pixels[i * 4 + 1] / 255; x[2 * n + i] = pixels[i * 4 + 2] / 255;
    }
    const t0 = performance.now();
    const saida = await this.sessao!.run({ [this.sessao!.inputNames[0]]: new ort.Tensor('float32', x, [1, 3, this.lado, this.lado]) });
    this.msPorQuadro = performance.now() - t0;
    const out = saida[this.sessao!.outputNames[0]];
    this.ultimas = decodificar(out.data as Float32Array, out.dims as number[], this.lado, this.canvasJogo.clientWidth, this.canvasJogo.clientHeight);
    this.desenhar();
    if (this.ativo && this.partida.ativa) this.agir();
  }

  /** Gira a mira até o inimigo mais próximo do centro e atira quando estiver dentro da caixa. */
  private agir(): void {
    const w = this.canvasJogo.clientWidth, h = this.canvasJogo.clientHeight;
    const inimigos = this.ultimas.filter((d) => d.classe === 'inimigo');
    if (!inimigos.length) { this.mirandoDesde = 0; return; }
    const cx = w / 2, cy = h / 2;
    const alvo = inimigos.reduce((a, b) => (dist2(a, cx, cy) < dist2(b, cx, cy) ? a : b));
    const tx = (alvo.x1 + alvo.x2) / 2, ty = (alvo.y1 + alvo.y2) / 2;
    const tanH = Math.tan((JOGO.fov * DEG) / 2);
    const tanV = tanH * (h / w);
    const dirDireita = Math.atan(((tx - cx) / (w / 2)) * tanH) / DEG;   // graus para a direita
    const dirCima = Math.atan(((cy - ty) / (h / 2)) * tanV) / DEG;       // graus para cima
    const k = JOGO.grausPorContagem * this.mira.sens;
    // a caixa do drone inclui rotores e antena; a área de acerto é o corpo (~25% da largura, ~35% da altura)
    const dentro = Math.abs(tx - cx) < (alvo.x2 - alvo.x1) * 0.18 && Math.abs(ty - cy) < (alvo.y2 - alvo.y1) * 0.25;
    if (dentro) {
      this.partida.atirar();
      this.mirandoDesde = 0;
      return;
    }
    if (!this.mirandoDesde) this.mirandoDesde = performance.now();
    // rage: vai direto; humanizado: percorre uma fração do caminho a cada quadro, com leve ruído
    const frac = this.perfil === 'rage' ? 1 : 0.7;
    const ruido = this.perfil === 'rage' ? 0 : 0.08;
    this.mira.girar((dirDireita * frac + (Math.random() - 0.5) * ruido) / k, -(dirCima * frac + (Math.random() - 0.5) * ruido) / k);
  }

  private desenhar(): void {
    const c = this.overlay;
    const w = (c.width = this.canvasJogo.clientWidth), h = (c.height = this.canvasJogo.clientHeight);
    const ctx = c.getContext('2d')!;
    ctx.clearRect(0, 0, w, h);
    ctx.lineWidth = 2;
    ctx.font = '600 13px system-ui, sans-serif';
    for (const d of this.ultimas) {
      const cor = d.classe === 'inimigo' ? '#ff4b4b' : '#3aa0ff';
      ctx.strokeStyle = cor;
      ctx.strokeRect(d.x1, d.y1, d.x2 - d.x1, d.y2 - d.y1);
      const txt = `${d.classe} ${(d.conf * 100).toFixed(0)}%`;
      ctx.fillStyle = cor;
      ctx.fillRect(d.x1, d.y1 - 18, ctx.measureText(txt).width + 10, 18);
      ctx.fillStyle = '#04140e';
      ctx.fillText(txt, d.x1 + 5, d.y1 - 5);
    }
    ctx.fillStyle = 'rgba(0,0,0,.55)';
    ctx.fillRect(12, h - 40, 300, 28);
    ctx.fillStyle = '#00e5a0';
    ctx.fillText(`Visão do bot · YOLO11n · ${this.msPorQuadro.toFixed(0)} ms/quadro`, 22, h - 21);
  }
}

const dist2 = (d: Deteccao, cx: number, cy: number) => ((d.x1 + d.x2) / 2 - cx) ** 2 + ((d.y1 + d.y2) / 2 - cy) ** 2;

/** Saída do YOLO11 exportado: [1, 4 + nClasses, nAncoras] com (cx, cy, w, h) em pixels da entrada. */
export function decodificar(dados: Float32Array, dims: number[], lado: number, w: number, h: number, limiar = 0.35): Deteccao[] {
  const [, canais, nAnc] = dims;
  const nCls = canais - 4;
  const brutas: Deteccao[] = [];
  for (let i = 0; i < nAnc; i++) {
    let melhor = 0, cls = 0;
    for (let c = 0; c < nCls; c++) {
      const s = dados[(4 + c) * nAnc + i];
      if (s > melhor) { melhor = s; cls = c; }
    }
    if (melhor < limiar) continue;
    const cx = dados[i], cy = dados[nAnc + i], bw = dados[2 * nAnc + i], bh = dados[3 * nAnc + i];
    const sx = w / lado, sy = h / lado;
    brutas.push({ classe: CLASSES[cls], conf: melhor, x1: (cx - bw / 2) * sx, y1: (cy - bh / 2) * sy, x2: (cx + bw / 2) * sx, y2: (cy + bh / 2) * sy });
  }
  brutas.sort((a, b) => b.conf - a.conf);
  const finais: Deteccao[] = [];
  for (const d of brutas) if (finais.every((f) => iou(f, d) < 0.5)) finais.push(d);   // NMS
  return finais;
}

function iou(a: Deteccao, b: Deteccao): number {
  const ix = Math.max(0, Math.min(a.x2, b.x2) - Math.max(a.x1, b.x1));
  const iy = Math.max(0, Math.min(a.y2, b.y2) - Math.max(a.y1, b.y1));
  const inter = ix * iy;
  return inter / ((a.x2 - a.x1) * (a.y2 - a.y1) + (b.x2 - b.x1) * (b.y2 - b.y1) - inter);
}
