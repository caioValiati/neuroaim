import { JOGO, WS } from './config';

type Msg = Record<string, unknown>;

/**
 * Envia a telemetria ao backend (docs/CONTRATO.md). Amostras do mouse vão em lotes.
 * Sem backend, o jogo continua funcionando: as mensagens só ficam na fila.
 */
export class Telemetria {
  private ws: WebSocket | null = null;
  private fila: string[] = [];
  private lote: number[][] = [];
  private timer: number | undefined;
  private aoResultado: ((r: Msg) => void) | null = null;

  conectar(sessionId: string, aoCoach?: (c: Msg) => void): void {
    this.fechar();
    this.ws = new WebSocket(`${WS}/ws/jogo/${sessionId}`);
    this.ws.onopen = () => {
      for (const m of this.fila) this.ws!.send(m);
      this.fila = [];
    };
    this.ws.onmessage = (ev) => {
      const msg = JSON.parse(ev.data) as Msg;
      if (msg.tipo === 'resultado') this.aoResultado?.(msg);
      else if (msg.tipo === 'coach') aoCoach?.(msg);
    };
    this.timer = window.setInterval(() => this.descarregar(), JOGO.lotesAmostrasMs);
  }

  get conectado(): boolean {
    return this.ws?.readyState === WebSocket.OPEN;
  }

  amostra(t: number, dx: number, dy: number, yaw: number, pitch: number): void {
    this.lote.push([round(t, 1), dx, dy, round(yaw, 3), round(pitch, 3)]);
  }

  evento(msg: Msg): void {
    if (msg.tipo === 'tiro' || msg.tipo === 'fim') this.descarregar(); // amostras antes do tiro chegam primeiro
    this.enviar(msg);
  }

  /** Envia o "fim" e espera o resultado calculado pelo backend (ou desiste após o timeout). */
  finalizar(t: number, placar: number, timeoutMs = 4000): Promise<Msg | null> {
    return new Promise((resolve) => {
      const desistir = window.setTimeout(() => resolve(null), timeoutMs);
      this.aoResultado = (r) => { window.clearTimeout(desistir); resolve(r); };
      this.evento({ tipo: 'fim', t: round(t, 1), placar_cliente: placar });
    });
  }

  /** Fecha este socket depois de `ms` (tempo para a dica do coach chegar), sem afetar uma sessão nova. */
  fecharDepois(ms: number): void {
    window.clearInterval(this.timer);
    const ws = this.ws;
    window.setTimeout(() => {
      if (this.ws === ws) this.fechar();
      else ws?.close();
    }, ms);
  }

  fechar(): void {
    window.clearInterval(this.timer);
    this.ws?.close();
    this.ws = null;
    this.fila = [];
    this.lote = [];
  }

  private descarregar(): void {
    if (!this.lote.length) return;
    this.enviar({ tipo: 'amostras', dados: this.lote });
    this.lote = [];
  }

  private enviar(msg: Msg): void {
    const txt = JSON.stringify(msg);
    if (this.conectado) this.ws!.send(txt);
    else this.fila.push(txt);
  }
}

const round = (v: number, casas: number) => Math.round(v * 10 ** casas) / 10 ** casas;
