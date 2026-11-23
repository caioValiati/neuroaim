import { JOGO } from './config';

/**
 * Controle da câmera em primeira pessoa com Pointer Lock e input bruto do mouse.
 * O mesmo controle é exposto como "controle virtual" (girar/atirar) para o bot e para testes.
 */
export class Mira {
  yaw = 0;
  pitch = 0;
  sens = 1;
  aoMover: ((dx: number, dy: number, t: number) => void) | null = null;
  aoAtirar: (() => void) | null = null;

  constructor(private alvo: HTMLElement) {
    const evento = 'onpointerrawupdate' in window ? 'pointerrawupdate' : 'pointermove';
    document.addEventListener(evento, (e) => this.onPointer(e as PointerEvent));
    document.addEventListener('mousedown', (e) => {
      if (e.button === 0 && this.travado) this.aoAtirar?.();
    });
  }

  get travado(): boolean {
    return document.pointerLockElement === this.alvo;
  }

  /** Pede o Pointer Lock sem nunca travar o fluxo: desiste após 1,5 s (ex.: navegador headless). */
  async travar(): Promise<void> {
    if (new URLSearchParams(location.search).has('teste')) return; // testes usam o controle virtual
    await Promise.race([this.pedirTrava(), new Promise((ok) => window.setTimeout(ok, 1500))]);
  }

  private async pedirTrava(): Promise<void> {
    try {
      // unadjustedMovement desliga a aceleração do SO (input bruto, como nos jogos)
      await (this.alvo.requestPointerLock as (o?: object) => Promise<void>)({ unadjustedMovement: true });
    } catch {
      try {
        await this.alvo.requestPointerLock();
      } catch {
        /* sem pointer lock (navegador headless ou bloqueado): o controle virtual ainda funciona */
      }
    }
  }

  /** Gira a mira por contagens de mouse (usado pelo mouse real e pelo controle virtual). */
  girar(dx: number, dy: number, t = performance.now()): void {
    const k = JOGO.grausPorContagem * this.sens;
    this.yaw -= dx * k;                                   // mouse para a direita -> yaw diminui
    this.pitch = Math.max(-89, Math.min(89, this.pitch - dy * k));
    this.aoMover?.(dx, dy, t);
  }

  private onPointer(e: PointerEvent): void {
    if (!this.travado) return;
    const eventos = e.getCoalescedEvents?.() ?? [];
    if (eventos.length > 1) {
      for (const c of eventos) this.girar(c.movementX, c.movementY, c.timeStamp);
    } else {
      this.girar(e.movementX, e.movementY, e.timeStamp);
    }
  }
}
