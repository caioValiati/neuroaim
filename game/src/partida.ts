import * as THREE from 'three';
import { Alvos, type Alvo } from './alvos';
import { anguloDe, DEG, wrap180 } from './angulos';
import { som } from './audio';
import { JOGO, type Classe, type Modo } from './config';
import type { Mira } from './mira';
import { criarRng, entre } from './rng';
import { Telemetria } from './telemetria';

export interface ConfigPartida {
  sessionId: string | null;   // null = offline (sem backend)
  modo: Modo;
  seed: number;
  duracaoS: number;
  ranqueado: boolean;
  escalaAlvo?: number;        // treino sugerido pelo coach (0.6 a 1.6)
  extraInicio?: Record<string, unknown>;   // campos extras no evento "inicio" (ex.: perfil do aimbot)
}

export interface Placar {
  score: number;
  acertos: number;
  acertosRefem: number;
  tiros: number;
  precisao: number;
  reacaoMediaMs: number | null;
}

export interface ResultadoPartida {
  local: Placar;
  servidor: Record<string, unknown> | null;
}

type Evento = 'tick' | 'acerto' | 'refem' | 'fim';

/** Uma partida: gera alvos (sequência determinística pela seed), trata tiros e envia telemetria. */
export class Partida {
  private cfg!: ConfigPartida;
  private rng!: () => number;
  private telemetria = new Telemetria();
  private inicio = 0;
  private proximoSpawn = 0;
  private atual: Alvo | null = null;
  private placar: Placar = vazio();
  private reacoes: number[] = [];
  private rodando = false;
  private fimResolver: ((r: ResultadoPartida) => void) | null = null;
  private raycaster = new THREE.Raycaster();
  ouvinte: ((ev: Evento, p: Placar, restanteMs: number) => void) | null = null;
  aoDisparo: (() => void) | null = null;

  constructor(private camera: THREE.PerspectiveCamera, private mira: Mira, private alvos: Alvos) {}

  get ativa(): boolean {
    return this.rodando;
  }

  /** Recebe a dica do coach, que chega depois do resultado. */
  aoCoach: ((c: Record<string, unknown>) => void) | null = null;

  iniciar(cfg: ConfigPartida): Promise<ResultadoPartida> {
    this.cfg = cfg;
    this.rng = criarRng(cfg.seed);
    this.placar = vazio();
    this.reacoes = [];
    this.alvos.limpar();
    this.atual = null;
    this.mira.yaw = 0;
    this.mira.pitch = 0;
    this.inicio = performance.now();
    this.proximoSpawn = 400;
    this.rodando = true;

    if (cfg.sessionId) {
      this.telemetria.conectar(cfg.sessionId, (c) => this.aoCoach?.(c));
      this.telemetria.evento({
        tipo: 'inicio', modo: cfg.modo, fov: JOGO.fov, sens: this.mira.sens,
        graus_por_contagem: JOGO.grausPorContagem,
        tela: { w: window.innerWidth, h: window.innerHeight }, hz_estimado: null, ...cfg.extraInicio,
      });
    }
    this.mira.aoMover = (dx, dy, t) => {
      if (this.rodando && cfg.sessionId) this.telemetria.amostra(t - this.inicio, dx, dy, this.mira.yaw, this.mira.pitch);
    };
    this.mira.aoAtirar = () => this.atirar();
    return new Promise((resolve) => { this.fimResolver = resolve; });
  }

  /** Chamado a cada frame. */
  tick(agora: number): void {
    if (!this.rodando) return;
    const t = agora - this.inicio;
    const restante = this.cfg.duracaoS * 1000 - t;
    if (restante <= 0) {
      void this.encerrar(t);
      return;
    }
    if (this.atual && t - this.atual.nasceu > this.atual.vidaMs) {
      this.despawn(this.atual, 'timeout', t);
    }
    if (!this.atual && t >= this.proximoSpawn) this.spawn(t);
    this.alvos.atualizar(t);
    this.ouvinte?.('tick', this.placar, restante);
  }

  atirar(): void {
    if (!this.rodando) return;
    const t = performance.now() - this.inicio;
    som.tiro();
    this.aoDisparo?.();
    this.placar.tiros++;
    // Usa a mira ATUAL, não a do último frame desenhado: o mouse pode ter andado desde então.
    this.camera.rotation.set(this.mira.pitch * DEG, this.mira.yaw * DEG, 0);
    this.camera.updateMatrixWorld();
    this.raycaster.setFromCamera(new THREE.Vector2(0, 0), this.camera);
    const hit = this.alvos.atingido(this.raycaster);
    const a = this.atual;
    // erro em relação à posição ATUAL do alvo vista do olho atual (o jogador pode ter andado desde o spawn)
    const ang = a ? anguloDe(a.obj.position, this.camera.position) : null;
    this.telemetria.evento({
      tipo: 'tiro', t: r1(t), yaw: r3(this.mira.yaw), pitch: r3(this.mira.pitch),
      acertou: hit?.id ?? null, classe_acertada: hit?.classe ?? null,
      alvo_proximo: a?.id ?? null,
      erro_yaw: ang ? r3(wrap180(this.mira.yaw - ang.yaw)) : null,
      erro_pitch: ang ? r3(this.mira.pitch - ang.pitch) : null,
    });
    if (!hit) return this.atualizarPlacar();
    if (hit.classe === 'inimigo') {
      this.placar.acertos++;
      this.reacoes.push(t - hit.nasceu);
      som.acerto();
      this.ouvinte?.('acerto', this.placar, 0);
    } else {
      this.placar.acertosRefem++;
      som.refem();
      this.ouvinte?.('refem', this.placar, 0);
    }
    this.despawn(hit, 'acerto', t);
    this.atualizarPlacar();
  }

  private spawn(t: number): void {
    const classe: Classe = this.cfg.modo === 'refem' && this.rng() < JOGO.alvo.chanceRefem ? 'refem' : 'inimigo';
    const A = JOGO.alvo;
    const yaw = entre(this.rng, -A.yawMax, A.yawMax);
    const pitch = entre(this.rng, A.pitchMin, A.pitchMax);
    const dist = entre(this.rng, A.distMin, A.distMax);
    this.atual = this.alvos.criar(classe, yaw, pitch, dist, t, this.cfg.escalaAlvo ?? 1);
    this.telemetria.evento({
      tipo: 'spawn', t: r1(t), alvo: this.atual.id, classe,
      yaw: r3(yaw), pitch: r3(pitch), dist: r3(dist), raio_graus: r3(this.atual.raioGraus),
    });
  }

  private despawn(a: Alvo, motivo: 'acerto' | 'timeout', t: number): void {
    this.alvos.remover(a.id);
    this.telemetria.evento({ tipo: 'despawn', t: r1(t), alvo: a.id, motivo });
    if (this.atual?.id === a.id) this.atual = null;
    this.proximoSpawn = t + JOGO.alvo.intervaloMs;
  }

  private atualizarPlacar(): void {
    const p = this.placar;
    p.precisao = p.tiros ? p.acertos / p.tiros : 0;
    p.score = 100 * p.acertos - 300 * p.acertosRefem + Math.round(2000 * p.precisao);
    p.reacaoMediaMs = this.reacoes.length ? this.reacoes.reduce((s, v) => s + v, 0) / this.reacoes.length : null;
  }

  private async encerrar(t: number): Promise<void> {
    this.rodando = false;
    this.alvos.limpar();
    this.mira.aoMover = null;
    this.mira.aoAtirar = null;
    this.ouvinte?.('fim', this.placar, 0);
    let servidor: Record<string, unknown> | null = null;
    if (this.cfg.sessionId) {
      servidor = await this.telemetria.finalizar(t, this.placar.score);
      this.telemetria.fecharDepois(15000);   // espera a dica do coach chegar
    }
    this.fimResolver?.({ local: { ...this.placar }, servidor });
  }
}

const vazio = (): Placar => ({ score: 0, acertos: 0, acertosRefem: 0, tiros: 0, precisao: 0, reacaoMediaMs: null });
const r1 = (v: number) => Math.round(v * 10) / 10;
const r3 = (v: number) => Math.round(v * 1000) / 1000;
