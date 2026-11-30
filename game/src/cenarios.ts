import { JOGO, type Cenario, type Classe } from './config';
import { entre } from './rng';

/**
 * Regras determinísticas de cada cenário (posição dos alvos e trajetória do rastreio).
 * O backend refaz exatamente as mesmas contas em server/app/cenarios.py para conferir os acertos:
 * mudou um número ou a ORDEM das chamadas ao PRNG aqui? Mude lá também (os testes comparam).
 *
 * Cada fase usa o PRNG com a seed da partida + SAL[cenario].
 */
export const SAL: Record<Cenario, number> = { refem: 0, grade: 101, aranha: 202, rastreio: 303 };

export const CEN = {
  grade: { colunas: 5, linhas: 4, yaw0: -20, passoYaw: 10, pitch0: -4, passoPitch: 6, dist: 12, raio: 0.42, vivos: 3 },
  aranha: {
    centro: { yaw: 0, pitch: 4, dist: 12 },
    yawMin: 8, yawMax: 40, pitchMin: -6, pitchMax: 16, distMin: 10, distMax: 18,
    raio: 0.35, vidaMs: 2500,
  },
  rastreio: { dist: 12, pitch: 4, yawMax: 35, raio: 0.55, trechoMin: 600, trechoMax: 1500, velMin: 14, velMax: 32, chanceVirar: 0.55 },
} as const;

export interface PosAlvo { yaw: number; pitch: number; dist: number }

// ---------------------------------------------------------------- grade
export const N_CELULAS = CEN.grade.colunas * CEN.grade.linhas;

export function celulaGrade(c: number): PosAlvo {
  const g = CEN.grade;
  return { yaw: g.yaw0 + (c % g.colunas) * g.passoYaw, pitch: g.pitch0 + Math.floor(c / g.colunas) * g.passoPitch, dist: g.dist };
}

/** Sorteia uma casa livre, diferente da que acabou de ser quebrada (o alvo nunca "renasce" no mesmo lugar). */
export function sortearCelula(rng: () => number, ocupadas: Set<number>, excluir: number): number {
  for (let i = 0; i < 1000; i++) {
    const c = Math.floor(rng() * N_CELULAS);
    if (!ocupadas.has(c) && c !== excluir) return c;
  }
  for (let c = 0; c < N_CELULAS; c++) if (!ocupadas.has(c) && c !== excluir) return c;
  return 0;
}

// ---------------------------------------------------------------- ida e volta (aranha)
/** Alvo k da fase: pares no centro (sem sortear nada), ímpares longe (sorteia lado, yaw, pitch e distância). */
export function alvoAranha(k: number, rng: () => number): PosAlvo {
  const a = CEN.aranha;
  if (k % 2 === 0) return { ...a.centro };
  const lado = rng() < 0.5 ? -1 : 1;
  const yaw = lado * entre(rng, a.yawMin, a.yawMax);
  const pitch = entre(rng, a.pitchMin, a.pitchMax);
  const dist = entre(rng, a.distMin, a.distMax);
  return { yaw, pitch, dist };
}

// ---------------------------------------------------------------- refém (treino)
export function alvoRefem(rng: () => number): PosAlvo & { classe: Classe } {
  const A = JOGO.alvo;
  const classe: Classe = rng() < A.chanceRefem ? 'refem' : 'inimigo';
  const yaw = entre(rng, -A.yawMax, A.yawMax);
  const pitch = entre(rng, A.pitchMin, A.pitchMax);
  const dist = entre(rng, A.distMin, A.distMax);
  return { classe, yaw, pitch, dist };
}

// ---------------------------------------------------------------- rastreio
interface Trecho { t0: number; dur: number; vel: number; u0: number }

/**
 * Trajetória do alvo do rastreio: trechos de velocidade constante (°/s) que trocam de direção,
 * refletindo nas bordas (±yawMax). A posição é função só da seed e do tempo desde o início da fase.
 */
export class TrajetoriaRastreio {
  private trechos: Trecho[] = [];

  constructor(rng: () => number, duracaoMs: number) {
    const r = CEN.rastreio;
    let t = 0, u = 0;
    let dir = rng() < 0.5 ? -1 : 1;
    while (t < duracaoMs + 2000) {
      const dur = entre(rng, r.trechoMin, r.trechoMax);
      const vel = dir * entre(rng, r.velMin, r.velMax);
      this.trechos.push({ t0: t, dur, vel, u0: u });
      u += (vel * dur) / 1000;
      t += dur;
      if (rng() < r.chanceVirar) dir = -dir;
    }
  }

  yawEm(tMs: number): number {
    let tr = this.trechos[0];
    for (const x of this.trechos) { if (x.t0 <= tMs) tr = x; else break; }
    return dobrar(tr.u0 + (tr.vel * (Math.max(0, tMs) - tr.t0)) / 1000, CEN.rastreio.yawMax);
  }
}

/** Reflete u dentro de [-B, B] (vai e volta nas bordas). */
export function dobrar(u: number, B: number): number {
  const m = 4 * B;
  let x = (((u + B) % m) + m) % m;
  if (x > 2 * B) x = m - x;
  return x - B;
}

/** Raio angular (graus) de uma esfera de raio r a uma distância d. */
export const raioGraus = (r: number, d: number) => (Math.atan(r / d) * 180) / Math.PI;
