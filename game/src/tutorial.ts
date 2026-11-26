import * as THREE from 'three';
import type { Alvo, Alvos } from './alvos';
import { DEG } from './angulos';
import { som } from './audio';
import { JOGO } from './config';
import type { Mira } from './mira';
import { angulo } from './partida';

/**
 * Tutorial interativo (~45 s) para quem nunca jogou FPS: olhar com o mouse, atirar em esferas
 * e acompanhar um alvo que anda (as três coisas da ranqueada). Roda só no navegador (não vai
 * para o backend nem para o ranking). Cada passo avança sozinho quando a pessoa faz a ação.
 */
export interface PassoUI {
  numero: number;
  total: number;
  titulo: string;
  texto: string;
  progresso: number;          // 0 a 1
  aviso?: string;             // mensagem curta e temporária
}

type Id = 'olhar' | 'atirar' | 'rastrear';
const PASSOS: { id: Id; titulo: string; texto: string }[] = [
  { id: 'olhar', titulo: 'Olhe ao redor', texto: 'Mexa o mouse para virar a câmera. A mira é sempre o centro da tela.' },
  { id: 'atirar', titulo: 'Quebre as esferas', texto: 'Coloque a mira em cima da esfera e clique com o botão esquerdo. Quebre 5.' },
  { id: 'rastrear', titulo: 'Acompanhe o alvo', texto: 'Agora a esfera anda. Mantenha a mira em cima dela: ela acende. Não precisa clicar.' },
];
const META: Record<Id, number> = { olhar: 270, atirar: 5, rastrear: 2500 };

export class Tutorial {
  private passo = 0;
  private progresso = 0;
  private girado = 0;
  private inicio = 0;
  private ultimo = 0;
  private aviso = '';
  private avisoAte = 0;
  private alvosAtivos: Alvo[] = [];
  private proximoSpawn = 0;
  private raycaster = new THREE.Raycaster();
  private fim: (() => void) | null = null;
  ativo = false;
  concluido = false;
  naMira = false;
  aoMudar: ((ui: PassoUI) => void) | null = null;
  aoAcerto: (() => void) | null = null;
  aoDisparo: (() => void) | null = null;

  constructor(private camera: THREE.PerspectiveCamera, private mira: Mira, private alvos: Alvos) {}

  iniciar(): Promise<void> {
    this.ativo = true;
    this.concluido = false;
    this.passo = 0;
    this.girado = 0;
    this.alvos.limpar();
    this.alvosAtivos = [];
    this.inicio = performance.now();
    this.ultimo = 0;
    this.mira.yaw = 0;
    this.mira.pitch = 0;
    this.mira.aoMover = (dx, dy) => {
      if (PASSOS[this.passo]?.id !== 'olhar') return;
      this.girado += (Math.abs(dx) + Math.abs(dy)) * JOGO.grausPorContagem * this.mira.sens;
    };
    this.mira.aoAtirar = () => this.atirar();
    this.entrar(0);
    return new Promise((ok) => { this.fim = ok; });
  }

  cancelar(): void {
    if (!this.ativo) return;
    this.encerrar();
  }

  private encerrar(): void {
    this.ativo = false;
    this.naMira = false;
    this.alvos.limpar();
    this.alvosAtivos = [];
    this.mira.aoMover = null;
    this.mira.aoAtirar = null;
    this.fim?.();
  }

  private get t(): number { return performance.now() - this.inicio; }
  private get id(): Id { return PASSOS[this.passo].id; }

  private entrar(i: number): void {
    this.passo = i;
    this.progresso = 0;
    this.naMira = false;
    this.alvos.limpar();
    this.alvosAtivos = [];
    this.proximoSpawn = this.t + 500;
    this.publicar();
  }

  private avancar(): void {
    som.acerto();
    if (this.passo + 1 >= PASSOS.length) { this.concluido = true; this.encerrar(); return; }
    this.entrar(this.passo + 1);
  }

  private publicar(): void {
    const p = PASSOS[this.passo];
    this.aoMudar?.({
      numero: this.passo + 1, total: PASSOS.length, titulo: p.titulo, texto: p.texto,
      progresso: Math.min(1, this.progresso / META[p.id]),
      aviso: this.t < this.avisoAte ? this.aviso : undefined,
    });
  }

  /** Chamado a cada quadro. */
  tick(): void {
    if (!this.ativo) return;
    const t = this.t;
    const dt = t - this.ultimo;
    this.ultimo = t;
    switch (this.id) {
      case 'olhar':
        this.progresso = this.girado;
        break;
      case 'atirar':
        if (!this.alvosAtivos.length && t >= this.proximoSpawn) {
          const lado = Math.random() < 0.5 ? -1 : 1;
          this.criar(this.mira.yaw + lado * (8 + Math.random() * 22), 2 + (Math.random() - 0.5) * 10, 12);
        }
        break;
      case 'rastrear': {
        if (!this.alvosAtivos.length && t >= this.proximoSpawn) this.criar(this.mira.yaw + 6, 4, 12, 0.5);
        const a = this.alvosAtivos[0];
        if (a) {
          // vai e volta devagar em volta de onde nasceu
          this.alvos.mover(a, a.yaw + Math.cos((t - a.nasceu) / 700) * 0.035 * dt, 4);
          this.naMira = angulo(this.mira.yaw, this.mira.pitch, a.yaw, a.pitch) <= a.raioGraus;
          this.alvos.acender(a, this.naMira);
          if (this.naMira) this.progresso += dt;
        }
        break;
      }
    }
    this.alvos.atualizar(t);
    if (this.progresso >= META[this.id]) this.avancar();
    else this.publicar();
  }

  private criar(yaw: number, pitch: number, dist: number, raio = 0.4): void {
    this.alvosAtivos.push(this.alvos.criar('inimigo', yaw, Math.max(-4, Math.min(12, pitch)), dist, this.t, { raio, vidaMs: Infinity }));
  }

  private atirar(): void {
    if (!this.ativo) return;
    som.tiro();
    this.aoDisparo?.();
    if (this.id !== 'atirar') return;
    this.camera.rotation.set(this.mira.pitch * DEG, this.mira.yaw * DEG, 0);
    this.camera.updateMatrixWorld();
    this.alvos.atualizar(this.t);
    this.alvos.grupo.updateMatrixWorld(true);
    this.raycaster.setFromCamera(new THREE.Vector2(0, 0), this.camera);
    const hit = this.alvos.atingido(this.raycaster);
    if (!hit) { this.aviso = 'Quase! Coloque a mira bem em cima da esfera.'; this.avisoAte = this.t + 1500; return; }
    som.acerto();
    this.aoAcerto?.();
    this.alvos.estourar(hit.id);
    this.alvosAtivos = this.alvosAtivos.filter((x) => x.id !== hit.id);
    this.progresso++;
    this.proximoSpawn = this.t + 250;
  }
}
