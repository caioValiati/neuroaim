import * as THREE from 'three';
import { Alvos } from './alvos';
import { Arma, type SkinArma } from './arma';
import { Vitrine } from './vitrine';
import { BotVisao } from './bot';
import { DEG } from './angulos';
import { api, ErroApi, online, type Jogador } from './api';
import { criarArena } from './arena';
import { som } from './audio';
import { DURACAO_TREINO_S, FASES_RANQUEADA, INFO, JOGO, type Cenario, type Modo } from './config';
import { Mira } from './mira';
import { gerarQuadro } from './dataset';
import { ilustracao } from './ilustracoes';
import { Partida, type Fase, type PlacarFase, type ResultadoPartida, type UIPartida } from './partida';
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
const olho = new THREE.Vector3(0, JOGO.alturaOlhos, 0);   // o jogador não anda: só o mouse mexe
camera.position.copy(olho);
camera.rotation.order = 'YXZ';
criarArena(cena);

const arma = new Arma(cena, camera);
arma.redimensionar(window.innerWidth / window.innerHeight);
const alvos = new Alvos(cena, olho);
void alvos.carregarModelos();
const mira = new Mira(renderer.domElement);
const partida = new Partida(camera, mira, alvos);
partida.aoDisparo = () => arma.disparar();
const bot = new BotVisao(renderer.domElement, document.getElementById('visao-bot') as HTMLCanvasElement, mira, partida);
void bot.carregar().then((ok) => {
  document.querySelectorAll<HTMLButtonElement>('.btn-bot').forEach((b) => { b.disabled = !ok; });
  document.getElementById('nota-bot')!.textContent = ok
    ? 'O bot joga as 3 fases da ranqueada vendo só a tela. No fim, veja se o anti-cheat percebeu.'
    : 'Modelo YOLO não encontrado (game/public/models/yolo_alvos.onnx).';
});
const tutorial = new Tutorial(camera, mira, alvos);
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

const miraCentro = document.getElementById('mira-centro')!;
let ultimoQuadro = performance.now();

// ?fps=1: mostra quadros por segundo e o pior quadro (para achar engasgos)
const painelFps = new URLSearchParams(location.search).has('fps') ? document.body.appendChild(document.createElement('div')) : null;
if (painelFps) painelFps.style.cssText = 'position:fixed;left:8px;bottom:8px;z-index:99;font:12px monospace;color:#9f9;background:#000a;padding:3px 6px;pointer-events:none';
let fpsQuadros = 0, fpsPior = 0, fpsDesde = performance.now();
function medirFps(agora: number, dtMs: number): void {
  fpsQuadros++;
  fpsPior = Math.max(fpsPior, dtMs);
  if (agora - fpsDesde < 500) return;
  painelFps!.textContent = `${Math.round((fpsQuadros * 1000) / (agora - fpsDesde))} fps · pior quadro ${fpsPior.toFixed(0)} ms`;
  fpsQuadros = 0; fpsPior = 0; fpsDesde = agora;
}

// Rastreio: barra de vida em cima do alvo (desce enquanto a mira está nele) e um tique baixinho enquanto pontua.
// É um elemento da página, fora do canvas: o bot de visão e o dataset do YOLO não a veem.
const barraVida = document.getElementById('barra-vida')!;
const barraVidaFill = barraVida.firstElementChild as HTMLElement;
const pontoTela = new THREE.Vector3();
let proximoTique = 0;
function atualizarBarraVida(agora: number): void {
  const a = partida.alvoRastreio;
  if (!a) { barraVida.classList.add('oculto'); return; }
  camera.updateMatrixWorld();
  pontoTela.copy(a.obj.position).add(new THREE.Vector3(0, a.raioM * 1.9, 0)).project(camera);
  if (pontoTela.z > 1) { barraVida.classList.add('oculto'); return; }          // atrás da câmera
  barraVida.classList.remove('oculto');
  barraVida.style.left = `${((pontoTela.x + 1) / 2) * window.innerWidth}px`;
  barraVida.style.top = `${((1 - pontoTela.y) / 2) * window.innerHeight}px`;
  barraVidaFill.style.transform = `scaleX(${partida.vidaRastreio})`;
  barraVida.classList.toggle('na-mira', partida.naMira);
  if (partida.naMira && agora >= proximoTique) { som.naMira(); proximoTique = agora + 180; }
}

function loop(agora: number): void {
  if (painelFps) medirFps(agora, agora - ultimoQuadro);
  const dt = Math.min(0.05, (agora - ultimoQuadro) / 1000);
  ultimoQuadro = agora;
  partida.tick(agora);
  tutorial.tick();
  miraCentro.classList.toggle('na-mira', partida.naMira || tutorial.naMira);
  camera.rotation.set(mira.pitch * DEG, mira.yaw * DEG, 0);
  atualizarBarraVida(agora);
  arma.atualizar(dt, mira.yaw, mira.pitch);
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
  // ?arma=<id>: arma que aparece nos quadros (para conferir o YOLO com cada visual)
  const idArma = new URLSearchParams(location.search).get('arma') ?? '';   // vazio = a primeira do catálogo
  const pronto = Promise.all([alvos.carregarModelos(), arma.carregarCatalogo().then(() => arma.usar(idArma))]);
  (window as unknown as { neuroaimDataset: unknown }).neuroaimDataset = {
    quadro: async (seed: number) => {
      await pronto;
      return gerarQuadro({ seed, renderer, cena, camera, alvos, fovH: JOGO.fov, arma });
    },
  };
} else {
  alvos.aquecer(renderer, camera);   // compila os shaders agora (no menu), não no primeiro alvo da fase
  arma.aquecer(renderer);
  requestAnimationFrame(loop);
}

// ------------------------------------------------------------------ UI
const $ = <T extends HTMLElement = HTMLElement>(id: string) => document.getElementById(id) as T;
const telas = ['menu', 'cadastro', 'pronto', 'briefing', 'resumo-fase', 'contagem', 'pausa', 'resultado', 'tutorial-fim'];
function mostrar(id: string | null): void {
  for (const t of telas) $(t).classList.toggle('oculto', t !== id);
}
function toast(msg: string): void {
  const el = $('toast');
  el.textContent = msg;
  el.classList.remove('oculto');
  window.setTimeout(() => el.classList.add('oculto'), 4000);
}
const esc = (s: unknown) => String(s ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]!));
const pct = (v: number | null | undefined) => (v == null ? '—' : `${Math.round(v * 100)}%`);

// ícones dos treinos no menu e etiquetas "estilo Gridshot" (cenário famoso em que cada fase se inspira)
document.querySelectorAll<HTMLElement>('.ico[data-ico]').forEach((el) => { el.innerHTML = ilustracao(el.dataset.ico as Cenario); });
document.querySelectorAll<HTMLElement>('[data-ref]').forEach((el) => { el.textContent = INFO[el.dataset.ref as Cenario].referencia ?? ''; });
const chipRef = (c: Cenario, classe = '') => (INFO[c].referencia ? `<span class="ref-chip ${classe}">${esc(INFO[c].referencia)}</span>` : '');

interface Drill { modo: Cenario; tamanho_alvo: number; duracao_s: number }
interface Pendente { modo: Modo; fases: Fase[]; ranqueado: boolean; jogador?: Jogador; drill?: Drill; bot?: 'rage' | 'humanizado' }
let pendente: Pendente | null = null;
let servidorOnline = false;
let drillSugerido: Drill | null = null;

async function checarServidor(): Promise<void> {
  servidorOnline = await online();
  const chip = $('status-servidor');
  chip.dataset.estado = servidorOnline ? 'online' : 'offline';
  chip.textContent = servidorOnline ? 'IA conectada · ranking ativo' : 'IA offline · só treino local';
  chip.title = servidorOnline ? 'As partidas são analisadas pelas IAs e contam para o ranking.' : 'Sem o backend: treino local, sem ranking e sem análises.';
  document.querySelector('[data-acao="ranqueado"]')?.classList.toggle('indisponivel', !servidorOnline);
}
void checarServidor();

document.body.addEventListener('click', (e) => {
  const el = (e.target as HTMLElement).closest<HTMLElement>('[data-acao]');
  const acao = el?.dataset.acao;
  if (!acao) return;
  switch (acao) {
    case 'ranqueado':
      if (!servidorOnline) return toast('A ranqueada precisa do backend ligado.');
      mostrar('cadastro');
      break;
    case 'treino': void prepararTreino(el!.dataset.cenario as Cenario); break;
    case 'voltar': case 'menu': mostrar('menu'); void checarServidor(); break;
    case 'de-novo': void prepararTreino(pendente && !pendente.ranqueado && !pendente.bot ? pendente.fases[0].cenario : 'grade'); break;
    case 'bot-rage': case 'bot-humanizado': {
      const perfil = acao === 'bot-rage' ? 'rage' : 'humanizado';
      pendente = { modo: 'ranqueada', fases: FASES_RANQUEADA, ranqueado: false, bot: perfil };
      mostrarPronto(`Aimbot YOLO · ${perfil}`, 'O bot joga as mesmas 3 fases da ranqueada, vendo só a imagem da tela.');
      break;
    }
    case 'tutorial': void iniciarTutorial(); break;
    case 'sair-tutorial': tutorial.cancelar(); break;
    case 'treino-coach':
      if (drillSugerido) void prepararTreino(drillSugerido.modo, drillSugerido);
      break;
    case 'comecar': void comecar(); break;
    case 'voltar-jogo': void mira.travar(); break;
    case 'sair-treino': sairDoTreino(); break;
  }
});

$('sens').addEventListener('change', (e) => {
  const v = parseFloat((e.target as HTMLInputElement).value);
  if (v > 0) mira.sens = v;
});
// botões − / + da sensibilidade
document.querySelectorAll<HTMLButtonElement>('[data-sens]').forEach((b) => b.addEventListener('click', () => {
  const campo = $<HTMLInputElement>('sens');
  const v = Math.min(5, Math.max(0.1, Math.round((parseFloat(campo.value || '1') + parseFloat(b.dataset.sens!)) * 100) / 100));
  campo.value = v.toFixed(2);
  mira.sens = v;
}));

// ------------------------------------------------------------------ escolha da arma (só visual)
const CHAVE_ARMA = 'neuroaim.arma';
let armas: SkinArma[] = [];
let vitrine: Vitrine | null = null;
async function escolherArma(id: string): Promise<void> {
  const skin = await arma.usar(id);
  arma.aquecer(renderer);
  $('arma-nome').textContent = skin.id === 'nenhuma' ? 'Sem arma · só a mira' : skin.nome;
  $('seletor-arma').classList.toggle('sem-arma', skin.id === 'nenhuma');
  try { localStorage.setItem(CHAVE_ARMA, skin.id); } catch { /* sem armazenamento: só não lembra */ }
  vitrine ??= new Vitrine($<HTMLCanvasElement>('arma-vitrine'));
  vitrine.mostrar(arma.copiaAtual().obj);
}
if (!modoDataset) {
  void arma.carregarCatalogo().then((lista) => {
    armas = lista;
    let salva = '';
    try { salva = localStorage.getItem(CHAVE_ARMA) ?? ''; } catch { /* idem */ }
    $('seletor-arma').classList.toggle('oculto', armas.length < 2);
    return escolherArma(salva);
  });
}
document.querySelectorAll<HTMLButtonElement>('[data-arma]').forEach((b) => b.addEventListener('click', () => {
  if (!armas.length) return;
  const atual = Math.max(0, armas.findIndex((a) => a.id === arma.copiaAtual().skin.id));
  void escolherArma(armas[(atual + Number(b.dataset.arma) + armas.length) % armas.length].id);
}));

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
  let jogador: Jogador;
  try {
    jogador = await api.cadastrar(dados);
  } catch (err) {
    const d = err instanceof ErroApi ? (err.detalhe as Record<string, unknown>) : null;
    if (d?.erro !== 'contato_ja_cadastrado') return toast('Não foi possível cadastrar. Confira os dados.');
    if (!d.ranqueado_disponivel) return toast(`${d.apelido} já usou a tentativa ranqueada.`);
    jogador = { player_id: String(d.player_id), apelido: String(d.apelido), ranqueado_disponivel: true };
  }
  pendente = { modo: 'ranqueada', fases: FASES_RANQUEADA, ranqueado: true, jogador };
  mostrarPronto(`Ranqueada · ${jogador.apelido}`, '');
});

/** Visão geral antes da ranqueada: as fases em ordem, quanto tempo e como a pontuação soma. */
function mostrarPronto(titulo: string, nota: string): void {
  const fases = pendente!.fases;
  const totalS = fases.reduce((s, f) => s + f.duracaoS, 0);
  $('pronto-eyebrow').textContent = `${fases.length} fases · ${totalS} s de jogo`;
  $('pronto-titulo').textContent = titulo;
  $('pronto-fases').innerHTML = fases.map((f, i) => `
    <li><span class="num">FASE ${i + 1} · ${f.duracaoS} s</span><div class="ico">${ilustracao(f.cenario)}</div>
      <b>${esc(INFO[f.cenario].nome)}</b>${chipRef(f.cenario)}<span>${esc(INFO[f.cenario].resumo)}</span></li>`).join('');
  $('pronto-nota').textContent = nota || 'Antes de cada fase aparece a explicação. Pontuação final = soma das fases. Esc libera o mouse.';
  // a ranqueada é um compromisso: o botão e o aviso dizem que a tentativa começa a contar aqui
  const ranqueada = !!pendente?.ranqueado;
  $('pronto-ok').textContent = ranqueada ? 'Começar · usar minha tentativa' : pendente?.bot ? 'Iniciar demonstração' : 'Começar';
  $('pronto-aviso').classList.toggle('oculto', !ranqueada);
  mostrar('pronto');
}

async function prepararTreino(cenario: Cenario, drill?: Drill): Promise<void> {
  pendente = { modo: cenario, fases: [{ cenario, duracaoS: drill?.duracao_s ?? DURACAO_TREINO_S }], ranqueado: false, drill };
  await comecar();
}

// ------------------------------------------------------------------ telas entre as fases
let continuarAgora: (() => void) | null = null;

/**
 * Telas entre as fases (explicação e resumo) funcionam como um modal: o mouse é solto, aparece o cursor e só o
 * botão (ou Enter/Espaço) segue. Na explicação da fase, o clique pede a trava do mouse de novo e então vem a
 * contagem; no resumo não (a próxima tela é a explicação).
 * No aimbot, segue sozinho depois de `autoMs`.
 */
function esperarClique(tela: HTMLElement, autoMs?: number, travar = true): Promise<void> {
  return new Promise((ok) => {
    const bot = !!pendente?.bot;
    const botao = tela.querySelector<HTMLButtonElement>('.btn.primario');
    let feito = false;
    let seguindo = false;
    const fim = () => {
      if (feito) return;
      feito = true;
      botao?.removeEventListener('click', seguir);
      document.removeEventListener('keydown', aoTecla, true);
      window.clearTimeout(timer);
      continuarAgora = null;
      ok();
    };
    const seguir = async () => {
      if (feito || seguindo) return;
      seguindo = true;
      if (!bot && travar) await mira.travar();
      fim();
    };
    const aoTecla = (e: KeyboardEvent) => {
      if (e.code !== 'Enter' && e.code !== 'Space' && e.code !== 'NumpadEnter') return;
      e.preventDefault();
      void seguir();
    };
    if (!bot && mira.travado) document.exitPointerLock();   // solta o mouse: o jogo fica parado atrás da tela
    botao?.addEventListener('click', seguir);
    document.addEventListener('keydown', aoTecla, true);
    window.setTimeout(() => botao?.focus(), 0);
    const timer = autoMs ? window.setTimeout(fim, autoMs) : undefined;
    continuarAgora = fim;
  });
}

function progressoFases(el: HTMLElement, fases: Fase[], atual: number, feitas: number): void {
  el.classList.toggle('oculto', fases.length < 2);
  el.innerHTML = fases.map((f, i) => `<span class="${i < feitas ? 'feita' : i === atual ? 'atual' : ''}">${i + 1}. ${esc(INFO[f.cenario].nome)}</span>`).join('');
}

let faseIndice = 0;
let totalAnterior = 0;

const ui: UIPartida = {
  async antesDaFase(i, fase) {
    const fases = pendente!.fases;
    faseIndice = i;
    if (i === 0) totalAnterior = 0;
    $('hud').classList.add('oculto');
    $('mira-centro').classList.add('oculto');
    const info = INFO[fase.cenario];
    progressoFases($('brief-prog'), fases, i, i);
    $('brief-num').textContent = fases.length > 1 ? `Fase ${i + 1} de ${fases.length} · ${fase.duracaoS} s` : `Treino · ${fase.duracaoS} s`;
    $('brief-titulo').textContent = info.nome;
    $('brief-ref').textContent = info.referencia ?? '';
    const podeSair = !pendente?.ranqueado && !pendente?.bot;
    $('brief-voltar').classList.toggle('oculto', !podeSair);
    $('brief-ilustra').innerHTML = ilustracao(fase.cenario);
    $('brief-regras').innerHTML = info.regras.map((r) => `<li>${esc(r)}</li>`).join('');
    $('brief-pontos').textContent = info.pontos;
    $('brief-ok').textContent = pendente?.bot ? 'O aimbot começa sozinho…' : 'Começar';
    $('brief-nota').textContent = pendente?.ranqueado
      ? 'Sua tentativa já começou: siga até o fim · Enter também começa · a contagem de 3 s vem depois'
      : 'Enter também começa · a contagem de 3 s vem depois · Esc volta ao menu';
    mostrar('briefing');
    await esperarClique($('briefing'), pendente?.bot ? 2500 : undefined);
    if (partida.cancelada) return;
    await contagem(info.nome);
    mostrar(null);
    progressoFases($('hud-fases'), fases, i, i);
    $('hud-fase').textContent = info.nome;
    $('hud-rot-dir').textContent = info.estatistica === 'no_alvo' ? 'Na mira' : 'Precisão';
    $('hud-score').textContent = '0';
    $('hud-prec').textContent = '—';
    $('hud-sub-dir').textContent = '';
    $('hud-total').textContent = fases.length > 1 && i > 0 ? `total ${totalAnterior}` : '';
    $('hud').classList.remove('oculto');
    $('mira-centro').classList.remove('oculto');
  },

  async depoisDaFase(i, fase, placar, total) {
    const fases = pendente!.fases;
    totalAnterior = total;
    $('hud').classList.add('oculto');
    $('mira-centro').classList.add('oculto');
    progressoFases($('resumo-prog'), fases, i + 1, i + 1);
    $('resumo-num').textContent = `Fase ${i + 1} concluída · ${INFO[fase.cenario].nome}`;
    $('resumo-score').textContent = String(placar.score);
    $('resumo-stats').innerHTML = statsFase(placar).map(([k, v]) => `<div class="stat"><b>${esc(v)}</b><span>${esc(k)}</span></div>`).join('');
    $('resumo-total').textContent = String(total);
    $('resumo-ok').textContent = `Próxima fase: ${INFO[fases[i + 1].cenario].nome}`;
    mostrar('resumo-fase');
    som.largada();
    await esperarClique($('resumo-fase'), pendente?.bot ? 3000 : undefined, false);
  },
};

/** Os 3 números que resumem uma fase (tela entre fases). */
function statsFase(p: PlacarFase): [string, string][] {
  if (p.cenario === 'rastreio') {
    return [['Na mira', pct(p.fracaoNoAlvo)], ['Tempo na mira', `${(p.noAlvoMs / 1000).toFixed(1)} s`], ['Duração', `${p.duracaoS} s`]];
  }
  return [
    ['Acertos', String(p.acertos)],
    ['Precisão', pct(p.precisao)],
    [p.cenario === 'refem' ? 'Reféns' : 'Reação média', p.cenario === 'refem' ? String(p.acertosRefem) : p.reacaoMediaMs ? `${Math.round(p.reacaoMediaMs)} ms` : '—'],
  ];
}

async function comecar(): Promise<void> {
  if (!pendente) return;
  let sessionId: string | null = null;
  let seed = Math.floor(Math.random() * 2 ** 31);
  let modo = pendente.modo;
  if (servidorOnline) {
    try {
      const s = await api.novaSessao({
        player_id: pendente.jogador?.player_id, modo: pendente.ranqueado || pendente.bot ? undefined : pendente.fases[0].cenario,
        ranqueado: pendente.ranqueado, duracao_s: pendente.drill?.duracao_s, bot: !!pendente.bot,
      });
      sessionId = s.session_id;
      seed = s.seed;
      modo = s.modo;
      pendente.fases = s.fases.map((f) => ({ cenario: f.cenario, duracaoS: f.duracao_s }));
    } catch (err) {
      document.exitPointerLock();
      mostrar('menu');
      return toast(err instanceof ErroApi && err.status === 409 ? 'Tentativa ranqueada já usada.' : 'Erro ao criar a partida.');
    }
  } else if (pendente.ranqueado || pendente.bot) {
    mostrar('menu');
    return toast('A ranqueada precisa do backend ligado.');
  }
  $('hud-modo').textContent = pendente.bot ? `Aimbot YOLO · ${pendente.bot}` : pendente.ranqueado ? `Ranqueada · ${pendente.jogador!.apelido}` : 'Treino livre';
  if (pendente.bot) { bot.perfil = pendente.bot; bot.ligar(); }
  drillSugerido = null;
  $('btn-coach').classList.add('oculto');
  const res: ResultadoPartida = await partida.iniciar({
    sessionId, modo, seed, fases: pendente.fases, ranqueado: pendente.ranqueado, escalaAlvo: pendente.drill?.tamanho_alvo,
    extraInicio: pendente.bot ? { bot_perfil: pendente.bot } : undefined,
  }, ui);
  bot.desligar();
  $('hud').classList.add('oculto');
  $('mira-centro').classList.add('oculto');
  document.exitPointerLock();
  if (res.cancelada) {
    mostrar('menu');
    void checarServidor();
    return toast('Treino encerrado. Nada foi salvo.');
  }
  await mostrarResultado(res);
}

/** Sai do treino em andamento (na tela de explicação ou na pausa) e volta ao menu. A ranqueada não sai. */
function sairDoTreino(): void {
  if (!partida.ativa || pendente?.ranqueado || pendente?.bot) return;
  partida.cancelar();
  continuarAgora?.();
}

$('brief-voltar').addEventListener('click', () => sairDoTreino());

// Esc (com o mouse livre): volta uma tela. Nas telas de jogo o próprio navegador usa o Esc para soltar o mouse.
document.addEventListener('keydown', (e) => {
  if (e.key !== 'Escape' || mira.travado) return;
  const visivel = (id: string) => !$(id).classList.contains('oculto');
  if (visivel('briefing')) sairDoTreino();
  else if (['cadastro', 'pronto', 'tutorial-fim', 'resultado'].some(visivel)) { mostrar('menu'); void checarServidor(); }
});

function contagem(nome: string): Promise<void> {
  mostrar('contagem');
  $('contagem-fase').textContent = nome;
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
  if (d && INFO[d.modo]) {
    drillSugerido = d;
    const b = $('btn-coach');
    b.textContent = `Treino sugerido pelo coach: ${INFO[d.modo].nome}, alvo ${d.tamanho_alvo}×, ${d.duracao_s} s`;
    b.classList.remove('oculto');
  }
};

// ------------------------------------------------------------------ HUD, tutorial e pausa
function hitmarker(refem: boolean): void {
  const h = $('hitmarker');
  h.classList.toggle('refem', refem);
  h.classList.add('ativo');
  window.setTimeout(() => h.classList.remove('ativo'), 60);
}

tutorial.aoAcerto = () => hitmarker(false);
tutorial.aoMudar = (u: PassoUI) => {
  $('tut-passo').textContent = `${u.numero}/${u.total}`;
  $('tut-titulo').textContent = u.titulo;
  $('tut-texto').textContent = u.texto;
  $('tut-progresso').style.width = `${Math.round(u.progresso * 100)}%`;
  $('tut-aviso').textContent = u.aviso ?? '';
  $('tut-aviso').classList.toggle('oculto', !u.aviso);
};

async function iniciarTutorial(): Promise<void> {
  pendente = null;
  await mira.travar();
  mostrar(null);
  $('tutorial').classList.remove('oculto');
  $('mira-centro').classList.remove('oculto');
  await tutorial.iniciar();
  $('tutorial').classList.add('oculto');
  $('mira-centro').classList.add('oculto');
  document.exitPointerLock();
  mostrar(tutorial.concluido ? 'tutorial-fim' : 'menu');
}

partida.ouvinte = (ev, p, restante, fase) => {
  if (ev === 'tick') {
    $('hud-tempo').textContent = (restante / 1000).toFixed(1);
    $('hud-barra').style.transform = `scaleX(${Math.max(0, restante / (fase.duracaoS * 1000))})`;
    $('hud-score').textContent = String(p.score);
    if (fase.cenario === 'rastreio') {
      $('hud-prec').textContent = pct(p.fracaoNoAlvo);
      $('hud-sub-dir').textContent = `${(p.noAlvoMs / 1000).toFixed(1)} s · ${partida.quebrasRastreio} quebrados`;
    } else {
      $('hud-prec').textContent = p.tiros ? pct(p.precisao) : '—';
      $('hud-sub-dir').textContent = `${p.acertos} acertos`;
    }
  } else if (ev === 'quebra') {
    hitmarker(false);
    som.quebra();
    const a = partida.alvoRastreio;
    if (a) alvos.faiscar(a);
    barraVida.classList.remove('quebrou');
    void barraVida.offsetWidth;                  // reinicia a animação
    barraVida.classList.add('quebrou');
  } else {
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
  $('pausa-nota').textContent = pendente?.ranqueado
    ? 'Na ranqueada o tempo continua correndo: volte para terminar sua tentativa.'
    : 'O tempo continua correndo.';
  $('btn-sair-tutorial').classList.toggle('oculto', !tutorial.ativo);
  $('btn-sair-treino').classList.toggle('oculto', tutorial.ativo || !!pendente?.ranqueado || !!pendente?.bot);
  if (tutorial.ativo) { mostrar(mira.travado ? null : 'pausa'); return; }
  if (!partida.emFase || pendente?.bot) return;   // nas telas entre as fases, o clique já pede a trava de novo
  mostrar(mira.travado ? null : 'pausa');
});

// ------------------------------------------------------------------ resultado
/** O anti-cheat nunca acusa: abaixo do limiar, só sinaliza para a equipe revisar o replay. */
function rotuloAntiCheat(p: number): string {
  const txt = `${Math.round(p * 100)}% humano`;
  if (p >= 0.5) return `Humano · ${txt}`;
  if (p >= 0.2) return `Inconclusivo · ${txt} · a equipe revisa`;
  return `Movimento atípico · ${txt} · a equipe revisa`;
}

type StatsSrv = Record<string, number | null> & { fases?: Record<string, Record<string, number | null>> };

async function mostrarResultado(res: ResultadoPartida): Promise<void> {
  const srv = res.servidor as { score: number; stats: StatsSrv; analises: Record<string, unknown>; session_id?: string } | null;
  const st = srv?.stats;
  const multi = res.fases.length > 1;
  $('res-titulo').textContent = pendente?.bot ? `Resultado do aimbot YOLO (${pendente.bot})` : pendente?.ranqueado ? 'Resultado da ranqueada' : `Treino · ${INFO[res.fases[0].cenario].nome}`;
  mostrarVeredito(srv?.analises as Record<string, Record<string, unknown> | null> | undefined);
  $('res-score').textContent = String(srv?.score ?? res.total);

  // um cartão por fase (valores do servidor quando houver; o servidor é o que vale)
  $('res-fases').classList.toggle('oculto', !multi);
  $('res-fases').innerHTML = res.fases.map((p) => {
    const s = st?.fases?.[p.cenario];
    const score = s?.score ?? p.score;
    const det = p.cenario === 'rastreio'
      ? `${pct(s?.fracao_no_alvo ?? p.fracaoNoAlvo)} na mira`
      : `${s?.acertos ?? p.acertos} acertos · ${pct(s?.precisao ?? p.precisao)}`;
    return `<div class="cartao-fase"><span class="nome">${esc(INFO[p.cenario].nome)}</span>${chipRef(p.cenario)}<b>${score}</b><span>${esc(det)}</span></div>`;
  }).join('');

  const unico = res.fases[0];
  const itens: [string, string][] = [];
  if (!multi && unico.cenario === 'rastreio') {
    const s = st?.fases?.rastreio;
    itens.push(['Na mira', pct(s?.fracao_no_alvo ?? unico.fracaoNoAlvo)], ['Tempo na mira', `${((s?.tempo_no_alvo_ms ?? unico.noAlvoMs) / 1000).toFixed(1)} s`],
      ['Erro médio', s?.erro_medio_graus != null ? `${s.erro_medio_graus.toFixed(2)}°` : '—']);
  } else {
    const reacao = st?.reacao_media_ms ?? unico.reacaoMediaMs;
    itens.push(
      [multi ? 'Reação (ida e volta)' : 'Reação média', reacao ? `${Math.round(reacao)} ms` : '—'],
      ['Erro médio', st?.erro_medio_graus != null ? `${st.erro_medio_graus.toFixed(2)}°` : '—'],
      ['Overshoot', st?.overshoot_taxa != null ? pct(st.overshoot_taxa) : '—'],
      ['Vel. de pico', st?.vel_pico_media != null ? `${Math.round(st.vel_pico_media)}°/s` : '—'],
    );
    if (!multi) itens.unshift(['Acertos', String(st?.acertos ?? unico.acertos)], ['Precisão', pct(st?.precisao ?? unico.precisao)]);
    if (unico.cenario === 'refem' && !multi) itens.push(['Reféns atingidos', String(st?.acertos_refem ?? unico.acertosRefem)]);
  }
  $('res-stats').innerHTML = itens.map(([k, v]) => `<div class="stat"><b>${esc(v)}</b><span>${esc(k)}</span></div>`).join('');

  const an = (srv?.analises ?? {}) as Record<string, Record<string, unknown> | null>;
  const semTiros = !multi && unico.cenario === 'rastreio';
  const ia: [string, string][] = [
    ['Rank estimado (MLP)', an.rank ? String(an.rank.faixa) : semTiros ? 'só nas fases de tiro' : 'em treinamento'],
    ['Anti-cheat (LSTM)', an.anticheat ? rotuloAntiCheat(Number(an.anticheat.p_humano)) : semTiros ? 'só nas fases de tiro' : 'em treinamento'],
    ['Diagnóstico da mira (CNN)', an.mira ? String(an.mira.rotulo ?? an.mira.padrao) : semTiros ? 'só nas fases de tiro' : 'em treinamento'],
    ['Coach', servidorOnline && res.servidor ? 'analisando a rodada…' : 'disponível com o backend ligado'],
  ];
  $('res-ia').innerHTML = ia.map(([k]) => `<div class="ia"><span>${esc(k)}</span><b></b></div>`).join('');
  $('res-ia').querySelectorAll('b').forEach((b, i) => { b.textContent = ia[i][1]; });

  $('res-ranking').innerHTML = '';
  if (pendente?.ranqueado && servidorOnline) {
    try {
      const top = await api.ranking(100);
      const linha = top.find((l) => l.apelido === pendente!.jogador!.apelido && (!srv?.session_id || l.session_id === srv.session_id));
      if (linha) $('res-ranking').innerHTML = `<b>${linha.pos}º</b>no ranking · validação pela equipe`;
    } catch { /* sem ranking */ }
  }
  document.querySelector<HTMLButtonElement>('[data-acao="de-novo"]')!.textContent = pendente?.ranqueado || pendente?.bot ? 'Fazer um treino' : 'Treinar de novo';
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
  const p = Number(ac.p_humano), n = Math.round(p * 100);
  if (p < 0.5) {
    el.innerHTML = `<b>O anti-cheat percebeu: ${n}% humano</b>A LSTM olhou o movimento da mira em volta de cada tiro e marcou como ${p < 0.2 ? 'movimento atípico' : 'inconclusivo'}. Num campeonato, a equipe revisaria o replay.`;
  } else {
    el.classList.add('passou');
    el.innerHTML = `<b>Passou como humano: ${n}%</b>Este perfil imitou bem o movimento de uma pessoa. É por isso que o anti-cheat nunca decide sozinho: a equipe revisa os casos.`;
  }
}

// Controle virtual: usado pelo bot de visão e pelos testes automatizados.
declare global { interface Window { neuroaim: unknown } }
window.neuroaim = {
  girar: (dx: number, dy: number) => mira.girar(dx, dy),
  atirar: () => (mira.aoAtirar ? mira.aoAtirar() : partida.atirar()),   // partida ou tutorial, o que estiver ativo
  continuar: () => continuarAgora?.(),                                  // passa a tela de explicação ou de resumo
  tutorial: () => iniciarTutorial(),
  estado: () => ({
    yaw: mira.yaw, pitch: mira.pitch, ativa: partida.emFase, fase: partida.cenarioAtual, faseIndice, naMira: partida.naMira,
    alvos: alvos.lista().map(({ id, classe, yaw, pitch, raioGraus }) => ({ id, classe, yaw, pitch, raioGraus })),
  }),
  iniciarTreino: (cenario: Cenario = 'grade', seed = 1, duracaoS = 30) => {
    pendente = { modo: cenario, fases: [{ cenario, duracaoS }], ranqueado: false };
    return partida.iniciar({ sessionId: null, modo: cenario, seed, fases: pendente.fases, ranqueado: false }, ui);   // use continuar() para passar a explicação
  },
};
