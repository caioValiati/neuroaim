import * as THREE from 'three';
import { Alvos } from './alvos';
import { Arma } from './arma';
import { BotVisao } from './bot';
import { DEG } from './angulos';
import { api, ErroApi, online, type Jogador } from './api';
import { criarArena } from './arena';
import { som } from './audio';
import { JOGO, type Modo } from './config';
import { Jogador as Movimento } from './jogador';
import { Mira } from './mira';
import { gerarQuadro } from './dataset';
import { Partida, type ResultadoPartida } from './partida';
import { Tutorial, type PassoUI } from './tutorial';

// ------------------------------------------------------------------ cena 3D
const palco = document.getElementById('palco')!;
// ?qualidade=baixa: sem antialias e com meia resolução (máquinas fracas e testes automatizados)
const qualidadeBaixa = new URLSearchParams(location.search).get('qualidade') === 'baixa';
const renderer = new THREE.WebGLRenderer({ antialias: !qualidadeBaixa, powerPreference: 'high-performance' });
renderer.setPixelRatio(qualidadeBaixa ? 0.5 : Math.min(window.devicePixelRatio, 1.5));
renderer.setSize(window.innerWidth, window.innerHeight);
renderer.toneMapping = THREE.NeutralToneMapping;   // cores chapadas do blockout sem "lavar"
renderer.toneMappingExposure = 1.0;
renderer.outputColorSpace = THREE.SRGBColorSpace;
renderer.shadowMap.enabled = !qualidadeBaixa;
renderer.shadowMap.type = THREE.PCFSoftShadowMap;
renderer.autoClear = false;                      // o mapa e a arma são desenhados em duas passadas
palco.appendChild(renderer.domElement);

const cena = new THREE.Scene();
const camera = new THREE.PerspectiveCamera(fovVertical(JOGO.fov), window.innerWidth / window.innerHeight, 0.1, 120);   // near/far justos = menos z-fighting
const olho = new THREE.Vector3(0, JOGO.alturaOlhos, 0);
camera.position.copy(olho);
camera.rotation.order = 'YXZ';
criarArena(cena);

const arma = new Arma(cena, camera);
arma.redimensionar(window.innerWidth / window.innerHeight);
const movimento = new Movimento(olho);
const alvos = new Alvos(cena, olho);
void alvos.carregarModelos();
const mira = new Mira(renderer.domElement);
const partida = new Partida(camera, mira, alvos);
partida.aoDisparo = () => arma.disparar();
const bot = new BotVisao(renderer.domElement, document.getElementById('visao-bot') as HTMLCanvasElement, mira, partida);
void bot.carregar().then((ok) => {
  document.querySelectorAll<HTMLButtonElement>('.btn-bot').forEach((b) => { b.disabled = !ok; });
  document.getElementById('nota-bot')!.textContent = ok
    ? 'O bot joga a ranqueada vendo só a tela. No fim, veja se o anti-cheat percebeu.'
    : 'Modelo YOLO não encontrado (game/public/models/yolo_alvos.onnx).';
});
const tutorial = new Tutorial(camera, mira, alvos, movimento);
tutorial.aoDisparo = () => arma.disparar();

/** FOV horizontal (padrão dos jogos) -> FOV vertical do Three.js, conforme a proporção da tela. */
function fovVertical(fovH: number): number {
  const aspecto = window.innerWidth / window.innerHeight;
  return (2 * Math.atan(Math.tan((fovH * DEG) / 2) / aspecto)) / DEG;
}

window.addEventListener('resize', () => {
  renderer.setSize(window.innerWidth, window.innerHeight);
  camera.aspect = window.innerWidth / window.innerHeight;
  camera.fov = fovVertical(JOGO.fov);
  camera.updateProjectionMatrix();
  arma.redimensionar(window.innerWidth / window.innerHeight);
});

let ultimoQuadro = performance.now();
function loop(agora: number): void {
  const dt = Math.min(0.05, (agora - ultimoQuadro) / 1000);
  ultimoQuadro = agora;
  movimento.atualizar(dt, mira.yaw);
  camera.position.copy(olho);
  partida.tick(agora);
  tutorial.tick();
  atualizarTeclas();
  camera.rotation.set(mira.pitch * DEG, mira.yaw * DEG, 0);
  arma.atualizar(dt, mira.yaw, mira.pitch, movimento.velocidade);
  renderer.clear();
  renderer.render(cena, camera);
  arma.desenhar(renderer);
  bot.aposRender();
  requestAnimationFrame(loop);
}

// ?dataset: modo de geração do dataset do YOLO (sem loop de jogo; cada quadro é gerado sob demanda)
const modoDataset = new URLSearchParams(location.search).has('dataset');
if (modoDataset) {
  document.body.classList.add('modo-dataset');
  const pronto = alvos.carregarModelos();
  (window as unknown as { neuroaimDataset: unknown }).neuroaimDataset = {
    quadro: async (seed: number) => {
      await pronto;
      return gerarQuadro({ seed, renderer, cena, camera, alvos, fovH: JOGO.fov, arma });
    },
  };
} else {
  requestAnimationFrame(loop);
}

// ------------------------------------------------------------------ UI
const $ = <T extends HTMLElement = HTMLElement>(id: string) => document.getElementById(id) as T;
const telas = ['menu', 'cadastro', 'pronto', 'contagem', 'pausa', 'resultado', 'tutorial-fim'];
function mostrar(id: string | null): void {
  for (const t of telas) $(t).classList.toggle('oculto', t !== id);
}
function toast(msg: string): void {
  const el = $('toast');
  el.textContent = msg;
  el.classList.remove('oculto');
  window.setTimeout(() => el.classList.add('oculto'), 4000);
}

interface Drill { modo: Modo; tamanho_alvo: number; duracao_s: number }
interface Pendente { modo: Modo; ranqueado: boolean; jogador?: Jogador; drill?: Drill; bot?: 'rage' | 'humanizado' }
let pendente: Pendente | null = null;
let servidorOnline = false;
let drillSugerido: Drill | null = null;

async function checarServidor(): Promise<void> {
  servidorOnline = await online();
  $('status-servidor').textContent = servidorOnline
    ? 'IA conectada: as partidas são analisadas e contam para o ranking.'
    : 'Backend offline: treino local, sem ranking e sem análises.';
}
void checarServidor();

document.body.addEventListener('click', (e) => {
  const acao = (e.target as HTMLElement).closest<HTMLElement>('[data-acao]')?.dataset.acao;
  if (!acao) return;
  switch (acao) {
    case 'ranqueado':
      if (!servidorOnline) return toast('A ranqueada precisa do backend ligado.');
      mostrar('cadastro');
      break;
    case 'treino-flick': prepararTreino('flick'); break;
    case 'treino-refem': prepararTreino('refem'); break;
    case 'voltar': case 'menu': mostrar('menu'); void checarServidor(); break;
    case 'de-novo': prepararTreino(pendente?.modo === 'flick' ? 'flick' : 'refem'); break;
    case 'bot-rage': case 'bot-humanizado': {
      const perfil = acao === 'bot-rage' ? 'rage' : 'humanizado';
      pendente = { modo: 'refem', ranqueado: false, bot: perfil };
      $('pronto-titulo').textContent = `Aimbot YOLO (${perfil}) · mesmo cenário da ranqueada`;
      $('regra-refem').classList.remove('oculto');
      mostrar('pronto');
      break;
    }
    case 'tutorial': void iniciarTutorial(); break;
    case 'sair-tutorial': tutorial.cancelar(); break;
    case 'treino-coach':
      if (drillSugerido) prepararTreino(drillSugerido.modo, drillSugerido);
      break;
    case 'comecar': void comecar(); break;
    case 'voltar-jogo': void mira.travar(); break;
  }
});

$('sens').addEventListener('change', (e) => {
  const v = parseFloat((e.target as HTMLInputElement).value);
  if (v > 0) mira.sens = v;
});

$('form-cadastro').addEventListener('submit', async (e) => {
  e.preventDefault();
  const f = new FormData(e.target as HTMLFormElement);
  const dados = {
    apelido: String(f.get('apelido')).trim(),
    nome: String(f.get('nome')).trim(),
    contato: String(f.get('contato')).trim(),
    rank_declarado: String(f.get('rank_declarado')),
    consentimento: f.get('consentimento') === 'on',
  };
  try {
    const jogador = await api.cadastrar(dados);
    pendente = { modo: 'refem', ranqueado: true, jogador };
  } catch (err) {
    const d = err instanceof ErroApi ? (err.detalhe as Record<string, unknown>) : null;
    if (d?.erro === 'contato_ja_cadastrado') {
      if (!d.ranqueado_disponivel) return toast(`${d.apelido} já usou a tentativa ranqueada.`);
      pendente = { modo: 'refem', ranqueado: true, jogador: { player_id: String(d.player_id), apelido: String(d.apelido), ranqueado_disponivel: true } };
    } else {
      return toast('Não foi possível cadastrar. Confira os dados.');
    }
  }
  $('pronto-titulo').textContent = `Ranqueada · ${pendente.jogador!.apelido}`;
  $('regra-refem').classList.remove('oculto');
  mostrar('pronto');
});

function prepararTreino(modo: Modo, drill?: Drill): void {
  pendente = { modo, ranqueado: false, drill };
  $('pronto-titulo').textContent = (modo === 'flick' ? 'Treino · Flick' : 'Treino · Refém') + (drill ? ' · sugerido pelo coach' : '');
  $('regra-refem').classList.toggle('oculto', modo !== 'refem');
  mostrar('pronto');
}

async function comecar(): Promise<void> {
  if (!pendente) return;
  if (!pendente.bot) await mira.travar();
  let sessionId: string | null = null;
  let seed = Math.floor(Math.random() * 2 ** 31);
  let duracaoS = pendente.drill?.duracao_s ?? 30;
  let modo = pendente.modo;
  if (servidorOnline) {
    try {
      const s = await api.novaSessao({ player_id: pendente.jogador?.player_id, modo, ranqueado: pendente.ranqueado, duracao_s: pendente.drill?.duracao_s, bot: !!pendente.bot });
      ({ session_id: sessionId, seed, duracao_s: duracaoS, modo } = s);
    } catch (err) {
      document.exitPointerLock();
      mostrar('menu');
      return toast(err instanceof ErroApi && err.status === 409 ? 'Tentativa ranqueada já usada.' : 'Erro ao criar a partida.');
    }
  }
  await contagem();
  mostrar(null);
  $('hud').classList.remove('oculto');
  $('mira-centro').classList.remove('oculto');
  $('hud-modo').textContent = pendente.bot ? `Aimbot YOLO · ${pendente.bot}` : pendente.ranqueado ? `Ranqueada · ${pendente.jogador!.apelido}` : `Treino · ${modo}`;
  if (pendente.bot) { bot.perfil = pendente.bot; bot.ligar(); }
  movimento.reiniciar();
  movimento.livre = !pendente.ranqueado && !pendente.bot;   // ranqueada e bot: todos do mesmo lugar
  mostrarTeclas(movimento.livre ? 'dica' : null);
  drillSugerido = null;
  $('btn-coach').classList.add('oculto');
  const res = await partida.iniciar({ sessionId, modo, seed, duracaoS, ranqueado: pendente.ranqueado, escalaAlvo: pendente.drill?.tamanho_alvo,
                                     extraInicio: pendente.bot ? { bot_perfil: pendente.bot } : undefined });
  bot.desligar();
  mostrarTeclas(null);
  $('hud').classList.add('oculto');
  $('mira-centro').classList.add('oculto');
  document.exitPointerLock();
  await mostrarResultado(res);
}

function contagem(): Promise<void> {
  mostrar('contagem');
  return new Promise((ok) => {
    let n = 3;
    const passo = () => {
      if (n === 0) { som.largada(); ok(); return; }
      $('contagem-num').textContent = String(n--);
      som.contagem();
      window.setTimeout(passo, 600);
    };
    passo();
  });
}

partida.aoCoach = (c) => {
  const cartoes = $('res-ia').querySelectorAll('.ia');
  const ultimo = cartoes[cartoes.length - 1];
  if (!ultimo) return;
  ultimo.querySelector('span')!.textContent = c.fonte === 'slm' ? 'Coach (SLM)' : 'Coach (regras, SLM indisponível)';
  ultimo.querySelector('b')!.textContent = String(c.texto ?? '');
  const d = c.drill as Drill | undefined;
  if (d) {
    drillSugerido = d;
    const b = $('btn-coach');
    b.textContent = `Treino sugerido: ${d.modo === 'flick' ? 'flick' : 'refém'}, alvo ${d.tamanho_alvo}×, ${d.duracao_s} s`;
    b.classList.remove('oculto');
  }
};

// ------------------------------------------------------------------ tutorial e teclas na tela
function hitmarker(refem: boolean): void {
  const h = $('hitmarker');
  h.classList.toggle('refem', refem);
  h.classList.add('ativo');
  window.setTimeout(() => h.classList.remove('ativo'), 60);
}

function mostrarTeclas(modo: 'dica' | 'grande' | null): void {
  $('teclas').classList.toggle('oculto', modo === null);
  $('teclas').classList.toggle('grande', modo === 'grande');
}

const kbds = [...document.querySelectorAll<HTMLElement>('#teclas kbd')];
function atualizarTeclas(): void {
  if ($('teclas').classList.contains('oculto')) return;
  for (const k of kbds) {
    const ativa = movimento.pressionadas.has(k.dataset.tecla!);
    k.classList.toggle('ativa', ativa);
    if (ativa && tutorial.ativo && $('teclas').classList.contains('grande')) k.classList.add('feita');
  }
}

tutorial.aoAcerto = (classe) => hitmarker(classe === 'refem');
tutorial.aoMudar = (ui: PassoUI) => {
  $('tut-passo').textContent = `${ui.numero}/${ui.total}`;
  $('tut-titulo').textContent = ui.titulo;
  $('tut-texto').textContent = ui.texto;
  $('tut-progresso').style.width = `${Math.round(ui.progresso * 100)}%`;
  $('tut-aviso').textContent = ui.aviso ?? '';
  $('tut-aviso').classList.toggle('oculto', !ui.aviso);
  mostrarTeclas(ui.teclas ? 'grande' : 'dica');
};

async function iniciarTutorial(): Promise<void> {
  pendente = null;
  await mira.travar();
  mostrar(null);
  kbds.forEach((k) => k.classList.remove('feita'));
  $('tutorial').classList.remove('oculto');
  $('mira-centro').classList.remove('oculto');
  movimento.reiniciar();
  movimento.livre = true;
  await tutorial.iniciar();
  $('tutorial').classList.add('oculto');
  $('mira-centro').classList.add('oculto');
  mostrarTeclas(null);
  document.exitPointerLock();
  mostrar(tutorial.concluido ? 'tutorial-fim' : 'menu');
}

partida.ouvinte = (ev, p, restante) => {
  if (ev === 'tick') {
    $('hud-tempo').textContent = (restante / 1000).toFixed(1);
    $('hud-score').textContent = String(p.score);
    $('hud-prec').textContent = p.tiros ? `${Math.round(p.precisao * 100)}%` : '—';
  } else if (ev === 'acerto' || ev === 'refem') {
    hitmarker(ev === 'refem');
  }
  if (ev === 'refem') {
    const f = $('flash');
    f.classList.add('refem');
    window.setTimeout(() => f.classList.remove('refem'), 30);
  }
};

document.addEventListener('pointerlockchange', () => {
  $('pausa-nota').classList.toggle('oculto', tutorial.ativo);
  $('btn-sair-tutorial').classList.toggle('oculto', !tutorial.ativo);
  if (tutorial.ativo) { mostrar(mira.travado ? null : 'pausa'); return; }
  if (!partida.ativa || pendente?.bot) return;
  if (mira.travado) mostrar(null);
  else mostrar('pausa');
});

/** O anti-cheat nunca acusa: abaixo do limiar, só sinaliza para a equipe revisar o replay. */
function rotuloAntiCheat(p: number): string {
  const pct = `${Math.round(p * 100)}% humano`;
  if (p >= 0.5) return `Humano · ${pct}`;
  if (p >= 0.2) return `Inconclusivo · ${pct} · a equipe revisa`;
  return `Movimento atípico · ${pct} · a equipe revisa`;
}

async function mostrarResultado(res: ResultadoPartida): Promise<void> {
  const srv = res.servidor as { score: number; stats: Record<string, number | null>; analises: Record<string, unknown> } | null;
  const score = srv?.score ?? res.local.score;
  const st = srv?.stats;
  $('res-titulo').textContent = pendente?.bot ? `Resultado do aimbot YOLO (${pendente.bot})` : pendente?.ranqueado ? 'Resultado da ranqueada' : 'Resultado do treino';
  mostrarVeredito(srv?.analises as Record<string, Record<string, unknown> | null> | undefined);
  $('res-score').textContent = String(score);
  const prec = st?.precisao ?? res.local.precisao;
  const reacao = st?.reacao_media_ms ?? res.local.reacaoMediaMs;
  const itens: [string, string][] = [
    ['Acertos', String(st?.acertos ?? res.local.acertos)],
    ['Precisão', `${Math.round((prec ?? 0) * 100)}%`],
    ['Reação média', reacao ? `${Math.round(reacao)} ms` : '—'],
    ['Reféns atingidos', String(st?.acertos_refem ?? res.local.acertosRefem)],
  ];
  if (st) {
    itens.push(
      ['Erro médio', st.erro_medio_graus != null ? `${st.erro_medio_graus.toFixed(2)}°` : '—'],
      ['Overshoot', st.overshoot_taxa != null ? `${Math.round(st.overshoot_taxa * 100)}%` : '—'],
      ['Vel. de pico', st.vel_pico_media != null ? `${Math.round(st.vel_pico_media)}°/s` : '—'],
      ['Alvos perdidos', String(st.timeouts ?? 0)],
    );
  }
  $('res-stats').innerHTML = itens.map(([k, v]) => `<div class="stat"><b>${v}</b><span>${k}</span></div>`).join('');

  const an = (srv?.analises ?? {}) as Record<string, Record<string, unknown> | null>;
  const ia: [string, string][] = [
    ['Rank estimado (MLP)', an.rank ? String(an.rank.faixa) : 'em treinamento'],
    ['Anti-cheat (LSTM)', an.anticheat ? rotuloAntiCheat(Number(an.anticheat.p_humano)) : 'em treinamento'],
    ['Diagnóstico da mira (CNN)', an.mira ? String(an.mira.rotulo ?? an.mira.padrao) : 'em treinamento'],
    ['Coach', servidorOnline && res.servidor ? 'analisando a rodada…' : 'disponível com o backend ligado'],
  ];
  $('res-ia').innerHTML = ia.map(([k]) => `<div class="ia"><span>${k}</span><b></b></div>`).join('');
  $('res-ia').querySelectorAll('b').forEach((b, i) => { b.textContent = ia[i][1]; });

  $('res-ranking').textContent = '';
  if (pendente?.ranqueado && servidorOnline) {
    try {
      const top = await api.ranking(100);
      const sid = (srv as unknown as { session_id?: string })?.session_id;
      const linha = top.find((l) => l.apelido === pendente!.jogador!.apelido && (!sid || l.session_id === sid));
      $('res-ranking').textContent = linha ? `Posição no ranking: ${linha.pos}º (validação pela equipe pendente)` : '';
    } catch { /* sem ranking */ }
  }
  mostrar('resultado');
}

/** No modo aimbot, o destaque do resultado é a resposta do anti-cheat. */
function mostrarVeredito(an: Record<string, Record<string, unknown> | null> | undefined): void {
  const el = $('res-veredito');
  el.classList.toggle('oculto', !pendente?.bot);
  el.classList.remove('passou');
  if (!pendente?.bot) return;
  const ac = an?.anticheat;
  if (!ac) {
    el.innerHTML = '<b>Anti-cheat sem resposta</b>Ligue o backend para a LSTM analisar o movimento do bot.';
    return;
  }
  const p = Number(ac.p_humano), pct = Math.round(p * 100);
  if (p < 0.5) {
    el.innerHTML = `<b>O anti-cheat percebeu: ${pct}% humano</b>A LSTM olhou o movimento da mira em volta de cada tiro e marcou como ${p < 0.2 ? 'movimento atípico' : 'inconclusivo'}. Num campeonato, a equipe revisaria o replay.`;
  } else {
    el.classList.add('passou');
    el.innerHTML = `<b>Passou como humano: ${pct}%</b>Este perfil imitou bem o movimento de uma pessoa. É por isso que o anti-cheat nunca decide sozinho: a equipe revisa os casos.`;
  }
}

// Controle virtual: usado pelo bot de visão e pelos testes automatizados.
declare global { interface Window { neuroaim: unknown } }
window.neuroaim = {
  girar: (dx: number, dy: number) => mira.girar(dx, dy),
  atirar: () => (mira.aoAtirar ? mira.aoAtirar() : partida.atirar()),   // partida ou tutorial, o que estiver ativo
  tutorial: () => iniciarTutorial(),
  estado: () => ({ yaw: mira.yaw, pitch: mira.pitch, ativa: partida.ativa, alvos: alvos.lista().map(({ id, classe, yaw, pitch }) => ({ id, classe, yaw, pitch })) }),
  iniciarTreino: (modo: Modo = 'refem', seed = 1, duracaoS = 30) => {
    mostrar(null);
    $('hud').classList.remove('oculto');
    $('mira-centro').classList.remove('oculto');
    return partida.iniciar({ sessionId: null, modo, seed, duracaoS, ranqueado: false });
  },
};
