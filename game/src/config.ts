/** Configuração do jogo. Valores de rede podem vir do .env do Vite (VITE_API). */
export const API = (import.meta.env.VITE_API as string | undefined) ?? 'http://localhost:8000';
export const WS = API.replace(/^http/, 'ws');

export const JOGO = {
  fov: 103,                    // FOV horizontal estilo Valorant/CS
  grausPorContagem: 0.07,      // graus de rotação por contagem do mouse com sens 1.0
  alturaOlhos: 1.7,            // metros (o jogador fica parado: só o mouse mexe)
  arena: { largura: 44, profundidade: 44, altura: 9 },     // sem teto: altura das paredes
  alvo: {                      // modo refém (treino) e tamanhos padrão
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

/** Cada fase da partida usa um cenário. A ranqueada é grade → aranha → rastreio. */
export type Cenario = 'grade' | 'aranha' | 'rastreio' | 'refem';
/** Modo pedido ao backend: um cenário (treino) ou a ranqueada (3 fases). */
export type Modo = Cenario | 'ranqueada';
export type Classe = 'inimigo' | 'refem';

export interface InfoCenario {
  nome: string;
  referencia: string | null;   // cenário famoso em que a fase se inspira (Aim Lab / KovaaK's)
  resumo: string;              // uma linha (menu e resumo)
  regras: string[];            // tela de explicação antes da fase
  pontos: string;              // como a fase pontua
  estatistica: 'precisao' | 'no_alvo' | 'refem';
}

export const INFO: Record<Cenario, InfoCenario> = {
  grade: {
    nome: 'Grade',
    referencia: 'Gridshot · Sixshot',
    resumo: 'Flick curto entre 3 alvos',
    regras: ['Três esferas ficam paradas na parede.', 'Quebrou uma, outra aparece na hora em outro lugar.', 'Seja rápido, mas mire: errar derruba a precisão.'],
    pontos: '100 × acertos × precisão',
    estatistica: 'precisao',
  },
  aranha: {
    nome: 'Ida e volta',
    referencia: 'Spidershot',
    resumo: 'Flick longo: centro e borda',
    regras: ['Um alvo por vez: um no centro, o próximo longe, de novo o centro…', 'Os alvos longe variam de distância e de tamanho.', 'O alvo longe some em 2,5 s.'],
    pontos: '150 × acertos × precisão',
    estatistica: 'precisao',
  },
  rastreio: {
    nome: 'Rastreio',
    referencia: 'Strafetrack',
    resumo: 'Acompanhe o alvo que se move',
    regras: ['Uma esfera anda de um lado para o outro e muda de direção.', 'Mantenha a mira em cima dela: não precisa clicar.', 'A esfera acende enquanto você está nela.'],
    pontos: '5000 × % do tempo na mira',
    estatistica: 'no_alvo',
  },
  refem: {
    nome: 'Refém',
    referencia: null,
    resumo: 'Decida antes de atirar',
    regras: ['Esfera: atire o mais rápido possível (+100).', 'Boneco azul é refém: não atire (−300).', 'Os alvos somem em 1,6 s.'],
    pontos: '100 × acertos − 300 × reféns + 2000 × precisão',
    estatistica: 'refem',
  },
};

/** Fases da ranqueada quando o backend não diz (o backend é a fonte da verdade: config.RANKED). */
export const FASES_RANQUEADA: { cenario: Cenario; duracaoS: number }[] = [
  { cenario: 'grade', duracaoS: 20 },
  { cenario: 'aranha', duracaoS: 20 },
  { cenario: 'rastreio', duracaoS: 20 },
];
export const DURACAO_TREINO_S = 30;
