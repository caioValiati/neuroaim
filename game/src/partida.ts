import * as THREE from 'three';
import { Alvos, type Alvo } from './alvos';
import { anguloDe, DEG, direcao, wrap180 } from './angulos';
import { som } from './audio';
import { alvoAranha, alvoRefem, CEN, celulaGrade, SAL, sortearCelula, TrajetoriaRastreio } from './cenarios';
import { JOGO, type Cenario, type Modo } from './config';
import type { Mira } from './mira';
import { criarRng } from './rng';
import { Telemetria } from './telemetria';

export interface Fase { cenario: Cenario; duracaoS: number }

export interface ConfigPartida {
  sessionId: string | null;   // null = offline (sem backend)
  modo: Modo;
  seed: number;
  fases: Fase[];
  ranqueado: boolean;
  escalaAlvo?: number;        // treino sugerido pelo coach (0.6 a 1.6)
  extraInicio?: Record<string, unknown>;   // campos extras no evento "inicio" (ex.: perfil do aimbot)
}

/** Placar de uma fase, calculado no navegador (o backend recalcula e é o que vale). */
export interface PlacarFase {
  cenario: Cenario;
  score: number;
  acertos: number;
  acertosRefem: number;
  tiros: number;
  precisao: number;
  reacaoMediaMs: number | null;
  noAlvoMs: number;
  fracaoNoAlvo: number;
  duracaoS: number;
}

export interface ResultadoPartida {
  fases: PlacarFase[];
  total: number;
  servidor: Record<string, unknown> | null;
  cancelada?: boolean;        // a pessoa saiu do treino no meio (nada é enviado como resultado)
}

/** Telas entre as fases (main.ts): explicação antes e resumo depois. */
export interface UIPartida {
  antesDaFase(i: number, fase: Fase): Promise<void>;
  depoisDaFase(i: number, fase: Fase, placar: PlacarFase, total: number): Promise<void>;
}

/** Tempo na mira para "quebrar" o alvo do rastreio (só visual). */
const VIDA_RASTREIO_MS = 1000;

type Evento = 'tick' | 'acerto' | 'refem' | 'quebra';

/** Pontuação de cada fase: a mesma fórmula do backend (server/app/stats.py → pontuar_fase). */
export function pontuarFase(p: Omit<PlacarFase, 'score'>): number {
  switch (p.cenario) {
    case 'grade': return Math.round(100 * p.acertos * p.precisao);
    case 'aranha': return Math.round(150 * p.acertos * p.precisao);
    case 'rastreio': return Math.round(5000 * p.fracaoNoAlvo);
    case 'refem': return 100 * p.acertos - 300 * p.acertosRefem + Math.round(2000 * p.precisao);
  }
}

/**
 * Uma partida: uma ou mais fases seguidas (a ranqueada tem 3). Cada fase gera os alvos do seu cenário
 * (sequência determinística pela seed), trata os tiros e envia a telemetria. O tempo `t` da telemetria
 * corre desde o início da partida, inclusive nas telas entre as fases (sem amostras do mouse nelas).
 */
export class Partida {
  private cfg!: ConfigPartida;
  private rng!: () => number;
  private telemetria = new Telemetria();
  private inicio = 0;
  private faseAtual: Fase | null = null;
  private faseIni = 0;
  private ultimoTick = 0;
  private vivos = new Map<number, Alvo>();
  private k = 0;                         // alvos já criados na fase (ordem do cenário)
  private proximoSpawn = 0;              // refém: próximo alvo
  private ocupadas = new Set<number>();  // grade: casas com alvo
  private trajetoria: TrajetoriaRastreio | null = null;
  private placar = vazio('grade', 0);
  private reacoes: number[] = [];
  private fimFase: ((p: PlacarFase) => void) | null = null;
  private emAndamento = false;
  private _cancelada = false;
  private raycaster = new THREE.Raycaster();
  ouvinte: ((ev: Evento, p: PlacarFase, restanteMs: number, fase: Fase) => void) | null = null;
  aoDisparo: (() => void) | null = null;
  /** Recebe a dica do coach, que chega depois do resultado. */
  aoCoach: ((c: Record<string, unknown>) => void) | null = null;
  /** Rastreio: mira em cima do alvo neste quadro? (HUD e mira mudam de cor) */
  naMira = false;
  /**
   * Rastreio: "vida" do alvo, só visual (1 = cheia). Desce enquanto a mira está em cima; ao zerar, o alvo "quebra"
   * (fagulhas e som) e a vida volta. A pontuação continua sendo o tempo na mira.
   */
  vidaRastreio = 1;
  quebrasRastreio = 0;

  constructor(private camera: THREE.PerspectiveCamera, private mira: Mira, private alvos: Alvos) {}

  /** Partida em andamento (inclui as telas entre as fases). */
  get ativa(): boolean { return this.emAndamento; }
  /** Uma fase está rodando agora (alvos na tela, mouse gravado). */
  get emFase(): boolean { return this.faseAtual !== null; }
  get cenarioAtual(): Cenario | null { return this.faseAtual?.cenario ?? null; }
  /** Alvo que anda no rastreio (para a barra de vida na tela). */
  get alvoRastreio(): Alvo | undefined { return this.faseAtual?.cenario === 'rastreio' ? this.vivos.values().next().value : undefined; }
  get cancelada(): boolean { return this._cancelada; }

  /**
   * Sai da partida no meio (só treino: a ranqueada não pode ser abandonada pela interface).
   * Encerra a fase atual; o laço de fases para e nenhum resultado é pedido ao backend.
   */
  cancelar(): void {
    if (!this.emAndamento || this.cfg.ranqueado) return;
    this._cancelada = true;
    if (this.faseAtual) this.encerrarFase(this.t);
  }

  private get t(): number { return performance.now() - this.inicio; }

  async iniciar(cfg: ConfigPartida, ui: UIPartida): Promise<ResultadoPartida> {
    this.cfg = cfg;
    this._cancelada = false;
    this.alvos.limpar();
    this.inicio = performance.now();
    this.emAndamento = true;
    if (cfg.sessionId) {
      this.telemetria.conectar(cfg.sessionId, (c) => this.aoCoach?.(c));
      this.telemetria.evento({
        tipo: 'inicio', modo: cfg.modo, fov: JOGO.fov, sens: this.mira.sens,
        graus_por_contagem: JOGO.grausPorContagem,
        tela: { w: window.innerWidth, h: window.innerHeight }, hz_estimado: null,
        fases: cfg.fases.map((f) => ({ cenario: f.cenario, duracao_s: f.duracaoS })), ...cfg.extraInicio,
      });
    }
    this.mira.aoMover = (dx, dy, t) => {
      if (this.faseAtual && cfg.sessionId) this.telemetria.amostra(t - this.inicio, dx, dy, this.mira.yaw, this.mira.pitch);
    };
    this.mira.aoAtirar = () => this.atirar();

    const placares: PlacarFase[] = [];
    let total = 0;
    for (let i = 0; i < cfg.fases.length; i++) {
      const fase = cfg.fases[i];
      await ui.antesDaFase(i, fase);
      if (this._cancelada) break;
      const p = await this.jogarFase(i, fase);
      if (this._cancelada) break;
      placares.push(p);
      total += p.score;
      if (i < cfg.fases.length - 1) await ui.depoisDaFase(i, fase, p, total);
      if (this._cancelada) break;
    }

    this.emAndamento = false;
    this.mira.aoMover = null;
    this.mira.aoAtirar = null;
    if (this._cancelada) {
      this.telemetria.fechar();
      return { fases: placares, total, servidor: null, cancelada: true };
    }
    let servidor: Record<string, unknown> | null = null;
    if (cfg.sessionId) {
      servidor = await this.telemetria.finalizar(this.t, total);
      this.telemetria.fecharDepois(15000);   // espera a dica do coach chegar
    }
    return { fases: placares, total, servidor };
  }

  /** Começa uma fase: mira no centro, alvos iniciais do cenário. Resolve quando o tempo da fase acaba. */
  private jogarFase(i: number, fase: Fase): Promise<PlacarFase> {
    const t = this.t;
    this.faseAtual = fase;
    this.faseIni = t;
    this.ultimoTick = t;
    this.rng = criarRng((this.cfg.seed + SAL[fase.cenario]) >>> 0);
    this.placar = vazio(fase.cenario, fase.duracaoS);
    this.reacoes = [];
    this.vivos.clear();
    this.ocupadas.clear();
    this.k = 0;
    this.trajetoria = null;
    this.naMira = false;
    this.alvos.limpar();
    this.mira.yaw = 0;
    this.mira.pitch = 0;
    this.telemetria.evento({ tipo: 'fase', fase: fase.cenario, indice: i, t: r1(t), duracao_s: fase.duracaoS, escala: this.escala });
    this.telemetria.amostra(t, 0, 0, 0, 0);   // a mira volta ao centro no começo de cada fase

    switch (fase.cenario) {
      case 'grade':
        for (let n = 0; n < CEN.grade.vivos; n++) this.spawnGrade(t, -1);
        break;
      case 'aranha':
        this.spawnAranha(t);
        break;
      case 'rastreio': {
        this.trajetoria = new TrajetoriaRastreio(this.rng, fase.duracaoS * 1000);
        this.vidaRastreio = 1;
        this.quebrasRastreio = 0;
        const r = CEN.rastreio;
        this.criarAlvo('inimigo', this.trajetoria.yawEm(0), r.pitch, r.dist, t, r.raio, Infinity);
        break;
      }
      case 'refem':
        this.proximoSpawn = t + 400;
        break;
    }
    return new Promise((ok) => { this.fimFase = ok; });
  }

  private get escala(): number { return this.cfg.ranqueado ? 1 : this.cfg.escalaAlvo ?? 1; }

  /** Chamado a cada quadro. */
  tick(agora: number): void {
    const fase = this.faseAtual;
    if (!fase) return;
    const t = agora - this.inicio;
    const tFase = t - this.faseIni;
    const restante = fase.duracaoS * 1000 - tFase;
    if (restante <= 0) { this.encerrarFase(this.faseIni + fase.duracaoS * 1000); return; }
    const dt = Math.max(0, t - this.ultimoTick);
    this.ultimoTick = t;

    switch (fase.cenario) {
      case 'aranha':
        for (const a of [...this.vivos.values()]) {
          if (t - a.nasceu > a.vidaMs) { this.despawn(a, 'timeout', t); this.spawnAranha(t); }
        }
        break;
      case 'refem':
        for (const a of [...this.vivos.values()]) {
          if (t - a.nasceu > a.vidaMs) { this.despawn(a, 'timeout', t); this.proximoSpawn = t + JOGO.alvo.intervaloMs; }
        }
        if (!this.vivos.size && t >= this.proximoSpawn) {
          const p = alvoRefem(this.rng);
          this.criarAlvo(p.classe, p.yaw, p.pitch, p.dist, t, undefined, p.classe === 'inimigo' ? JOGO.alvo.vidaMs : JOGO.alvo.vidaRefemMs);
        }
        break;
      case 'rastreio': {
        const a = [...this.vivos.values()][0];
        if (a && this.trajetoria) {
          this.alvos.mover(a, this.trajetoria.yawEm(tFase), CEN.rastreio.pitch);
          this.naMira = angulo(this.mira.yaw, this.mira.pitch, a.yaw, a.pitch) <= a.raioGraus;
          this.alvos.acender(a, this.naMira);
          if (this.naMira) {
            this.placar.noAlvoMs += dt;
            this.vidaRastreio -= dt / VIDA_RASTREIO_MS;
            if (this.vidaRastreio <= 0) {
              this.vidaRastreio = 1;
              this.quebrasRastreio++;
              this.ouvinte?.('quebra', this.placar, 0, fase);
            }
          }
          this.placar.fracaoNoAlvo = this.placar.noAlvoMs / Math.max(1, tFase);
          this.atualizarPlacar();
        }
        break;
      }
    }
    this.alvos.atualizar(t);
    this.ouvinte?.('tick', this.placar, restante, fase);
  }

  atirar(): void {
    const fase = this.faseAtual;
    if (!fase) return;
    som.tiro();
    this.aoDisparo?.();
    if (fase.cenario === 'rastreio') return;   // no rastreio só a mira conta; o clique não muda nada
    const t = this.t;
    this.placar.tiros++;
    // Usa a mira e os alvos de AGORA, não os do último quadro desenhado: o mouse pode ter andado e um
    // alvo recém-criado ainda não passou por um quadro (o tamanho da animação de entrada depende da idade).
    this.camera.rotation.set(this.mira.pitch * DEG, this.mira.yaw * DEG, 0);
    this.camera.updateMatrixWorld();
    this.alvos.atualizar(t);
    this.alvos.grupo.updateMatrixWorld(true);
    this.raycaster.setFromCamera(new THREE.Vector2(0, 0), this.camera);
    const hit = this.alvos.atingido(this.raycaster);
    // erro em relação ao alvo vivo mais próximo da mira
    let perto: Alvo | null = null, menor = Infinity;
    for (const a of this.vivos.values()) {
      const d = angulo(this.mira.yaw, this.mira.pitch, a.yaw, a.pitch);
      if (d < menor) { menor = d; perto = a; }
    }
    const ang = perto ? anguloDe(perto.obj.position, this.camera.position) : null;
    this.telemetria.evento({
      tipo: 'tiro', fase: fase.cenario, t: r1(t), yaw: r3(this.mira.yaw), pitch: r3(this.mira.pitch),
      acertou: hit?.id ?? null, classe_acertada: hit?.classe ?? null,
      alvo_proximo: perto?.id ?? null,
      erro_yaw: ang ? r3(wrap180(this.mira.yaw - ang.yaw)) : null,
      erro_pitch: ang ? r3(this.mira.pitch - ang.pitch) : null,
    });
    if (!hit || !this.vivos.has(hit.id)) { this.atualizarPlacar(); return; }
    if (hit.classe === 'inimigo') {
      this.placar.acertos++;
      this.reacoes.push(t - hit.nasceu);
      som.acerto();
      this.ouvinte?.('acerto', this.placar, 0, fase);
    } else {
      this.placar.acertosRefem++;
      som.refem();
      this.ouvinte?.('refem', this.placar, 0, fase);
    }
    this.despawn(hit, 'acerto', t, true);
    if (fase.cenario === 'grade') this.spawnGrade(t, hit.celula ?? -1);
    else if (fase.cenario === 'aranha') this.spawnAranha(t);
    else if (fase.cenario === 'refem') this.proximoSpawn = t + JOGO.alvo.intervaloMs;
    this.atualizarPlacar();
  }

  private spawnGrade(t: number, excluir: number): void {
    const c = sortearCelula(this.rng, this.ocupadas, excluir);
    this.ocupadas.add(c);
    const p = celulaGrade(c);
    const a = this.criarAlvo('inimigo', p.yaw, p.pitch, p.dist, t, CEN.grade.raio, Infinity);
    a.celula = c;
  }

  private spawnAranha(t: number): void {
    const p = alvoAranha(this.k, this.rng);
    this.criarAlvo('inimigo', p.yaw, p.pitch, p.dist, t, CEN.aranha.raio, this.k % 2 === 0 ? Infinity : CEN.aranha.vidaMs);
  }

  private criarAlvo(classe: 'inimigo' | 'refem', yaw: number, pitch: number, dist: number, t: number, raio: number | undefined, vidaMs: number): Alvo {
    const a = this.alvos.criar(classe, yaw, pitch, dist, t, { raio, escala: this.escala, vidaMs });
    this.vivos.set(a.id, a);
    this.k++;
    this.telemetria.evento({
      tipo: 'spawn', fase: this.faseAtual!.cenario, t: r1(t), alvo: a.id, classe,
      yaw: r3(yaw), pitch: r3(pitch), dist: r3(dist), raio_graus: r3(a.raioGraus),
    });
    return a;
  }

  private despawn(a: Alvo, motivo: 'acerto' | 'timeout' | 'fim', t: number, estourar = false): void {
    if (estourar) this.alvos.estourar(a.id);
    else this.alvos.remover(a.id);
    this.vivos.delete(a.id);
    if (a.celula !== undefined) this.ocupadas.delete(a.celula);
    this.telemetria.evento({ tipo: 'despawn', fase: this.faseAtual!.cenario, t: r1(t), alvo: a.id, motivo });
  }

  private encerrarFase(t: number): void {
    const fase = this.faseAtual!;
    for (const a of [...this.vivos.values()]) this.despawn(a, 'fim', t);
    if (fase.cenario === 'rastreio') this.placar.fracaoNoAlvo = this.placar.noAlvoMs / (fase.duracaoS * 1000);
    this.atualizarPlacar();
    this.telemetria.evento({ tipo: 'fase_fim', fase: fase.cenario, t: r1(t) });
    this.faseAtual = null;
    this.naMira = false;
    this.alvos.limpar();
    const p = { ...this.placar };
    this.fimFase?.(p);
  }

  private atualizarPlacar(): void {
    const p = this.placar;
    p.precisao = p.tiros ? p.acertos / p.tiros : 0;
    p.reacaoMediaMs = this.reacoes.length ? this.reacoes.reduce((s, v) => s + v, 0) / this.reacoes.length : null;
    p.score = pontuarFase(p);
  }
}

/** Distância angular de verdade (graus) entre duas direções yaw/pitch. */
export function angulo(yaw1: number, pitch1: number, yaw2: number, pitch2: number): number {
  const a = direcao(yaw1, pitch1), b = direcao(yaw2, pitch2);
  return Math.acos(Math.min(1, Math.max(-1, a.dot(b)))) / DEG;
}

const vazio = (cenario: Cenario, duracaoS: number): PlacarFase => ({
  cenario, score: 0, acertos: 0, acertosRefem: 0, tiros: 0, precisao: 0, reacaoMediaMs: null, noAlvoMs: 0, fracaoNoAlvo: 0, duracaoS,
});
const r1 = (v: number) => Math.round(v * 10) / 10;
const r3 = (v: number) => Math.round(v * 1000) / 1000;
