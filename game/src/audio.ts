/** Efeitos sonoros sintetizados (sem arquivos de áudio). */
let ctx: AudioContext | null = null;

function bip(freq: number, dur: number, tipo: OscillatorType = 'sine', vol = 0.15): void {
  ctx ??= new AudioContext();
  const o = ctx.createOscillator();
  const g = ctx.createGain();
  o.type = tipo;
  o.frequency.value = freq;
  g.gain.setValueAtTime(vol, ctx.currentTime);
  g.gain.exponentialRampToValueAtTime(0.0001, ctx.currentTime + dur);
  o.connect(g).connect(ctx.destination);
  o.start();
  o.stop(ctx.currentTime + dur);
}

export const som = {
  acerto: () => { bip(880, 0.08, 'triangle'); bip(1320, 0.06, 'sine', 0.08); },
  refem: () => bip(160, 0.35, 'sawtooth', 0.2),
  tiro: () => bip(220, 0.03, 'square', 0.04),
  quebra: () => { bip(740, 0.07, 'triangle'); bip(1110, 0.09, 'sine', 0.07); },
  naMira: () => bip(1500, 0.018, 'sine', 0.025),      // tique baixinho enquanto pontua no rastreio
  contagem: () => bip(660, 0.12),
  largada: () => bip(990, 0.25),
};
