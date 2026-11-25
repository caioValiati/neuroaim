/** Configuração do jogo. Valores de rede podem vir do .env do Vite (VITE_API). */
export const API = (import.meta.env.VITE_API as string | undefined) ?? 'http://localhost:8000';
export const WS = API.replace(/^http/, 'ws');

export const JOGO = {
  fov: 103,                    // FOV horizontal estilo Valorant/CS
  grausPorContagem: 0.07,      // graus de rotação por contagem do mouse com sens 1.0
  alturaOlhos: 1.7,            // metros
  arena: { largura: 44, profundidade: 44, altura: 9 },     // sem teto: altura das paredes
  movimento: {
    area: { xMin: -4, xMax: 4, zMin: -2, zMax: 4 },   // área demarcada no chão (metros)
    velocidade: 5,             // m/s (Shift = andar devagar)
    aceleracao: 12,
    pulo: 5.5,                 // m/s iniciais
  },
  alvo: {
    raioInimigo: 0.35,         // metros
    raioRefem: 0.45,
    distMin: 10, distMax: 18,  // metros
    yawMax: 45,                // graus para cada lado
    pitchMin: -6, pitchMax: 16,
    vidaMs: 1600,              // timeout do alvo inimigo
    vidaRefemMs: 1100,         // refém some sozinho; atirar nele custa pontos
    intervaloMs: 180,          // pausa entre um alvo e o próximo
    chanceRefem: 0.25,
  },
  lotesAmostrasMs: 100,
};

export type Modo = 'flick' | 'refem' | 'tracking';
export type Classe = 'inimigo' | 'refem';
