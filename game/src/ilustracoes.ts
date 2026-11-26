import type { Cenario } from './config';

/**
 * Ilustração animada (SVG) de cada fase: mostra a mecânica em 2 s, antes de a pessoa jogar.
 * Mesma linguagem visual do jogo: esferas ciano, mira verde, fundo escuro.
 */
const mira = (x: number, y: number, cls = '', estilo = '') =>
  `<g class="${cls}" style="${estilo}"><g transform="translate(${x} ${y})"><circle class="il-mira" r="7"/><path class="il-mira" d="M-12 0h5M7 0h5M0 -12v5M0 7v5"/></g></g>`;

const ILUSTRACOES: Record<Cenario, string> = {
  grade: (() => {
    let s = '';
    for (let l = 0; l < 4; l++) for (let c = 0; c < 5; c++) s += `<circle class="il-grade" cx="${50 + c * 30}" cy="${30 + l * 30}" r="9"/>`;
    return `${s}
      <circle class="il-alvo il-anim-pisca" cx="110" cy="60" r="11"/>
      <circle class="il-alvo" cx="50" cy="120" r="11"/>
      <circle class="il-alvo" cx="170" cy="30" r="11"/>
      <circle class="il-alvo il-anim-surge" cx="140" cy="90" r="11"/>
      ${mira(110, 60)}`;
  })(),
  aranha: `
      <circle class="il-grade" cx="110" cy="80" r="40" fill="none" stroke="#262b33" stroke-width="1"/>
      <circle class="il-alvo" cx="110" cy="80" r="11"/>
      <circle class="il-alvo il-anim-surge" cx="182" cy="34" r="8"/>
      <line class="il-linha" x1="110" y1="80" x2="182" y2="34"/>
      ${mira(110, 80, 'il-anim-flick', '--dx:72px;--dy:-46px')}`,
  rastreio: `
      <line x1="30" y1="80" x2="190" y2="80" stroke="#262b33" stroke-width="2" stroke-dasharray="4 4"/>
      <g class="il-anim-vaivem"><circle class="il-alvo" cx="110" cy="80" r="13"/></g>
      ${mira(110, 80, 'il-anim-mira-vaivem')}`,
  refem: `
      <circle class="il-alvo" cx="80" cy="76" r="13"/>
      <g class="il-refem"><rect x="141" y="52" width="16" height="16" rx="2"/><rect x="138" y="70" width="22" height="30" rx="2"/>
        <rect x="128" y="44" width="7" height="24" rx="2"/><rect x="163" y="44" width="7" height="24" rx="2"/></g>
      <path d="M128 112 L170 40" stroke="#ff4b4b" stroke-width="3"/>
      ${mira(80, 76)}`,
};

export function ilustracao(c: Cenario): string {
  return `<svg viewBox="0 0 220 150" xmlns="http://www.w3.org/2000/svg"><rect class="il-fundo" width="220" height="150"/>${ILUSTRACOES[c]}</svg>`;
}
