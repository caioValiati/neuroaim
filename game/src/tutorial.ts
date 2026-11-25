import * as THREE from 'three';
import type { Alvo, Alvos } from './alvos';
import { DEG } from './angulos';
import { som } from './audio';
import { JOGO, type Classe } from './config';
import type { Jogador } from './jogador';
import type { Mira } from './mira';

/**
 * Tutorial interativo (~1 min) para quem nunca jogou FPS: olhar com o mouse, andar com WASD,
 * atirar, não atirar no refém e acertar alvos que somem rápido. Roda só no navegador (não vai
 * para o backend nem para o ranking). Cada passo avança sozinho quando a pessoa faz a ação.
 */
export interface PassoUI {
  numero: number;
  total: number;
  titulo: string;
  texto: string;
  progresso: number;          // 0 a 1
  aviso?: string;             // mensagem curta e temporária (ex.: atirou no refém)
  teclas?: boolean;           // mostrar as teclas WASD grandes
}

type Id = 'olhar' | 'andar' | 'atirar' | 'refem' | 'rapido';
const PASSOS: { id: Id; titulo: string; texto: string }[] = [
  { id: 'olhar', titulo: 'Olhe ao redor', texto: 'Mexa o mouse para virar a câmera. A mira é sempre o centro da tela.' },
  { id: 'andar', titulo: 'Ande com W A S D', texto: 'W frente · S trás · A esquerda · D direita. Aperte as quatro. Você anda dentro do quadrado branco no chão.' },
  { id: 'atirar', titulo: 'Atire no alvo vermelho', texto: 'Coloque a mira em cima do alvo e clique com o botão esquerdo.' },
  { id: 'refem', titulo: 'Azul é refém: não atire', texto: 'Acerte só o vermelho. Na partida, atirar no refém custa −300 pontos.' },
  { id: 'rapido', titulo: 'Agora com pressa', texto: 'Na partida os alvos somem em 1,6 s. Acerte 3 antes que eles sumam.' },
];
const META: Record<Id, number> = { olhar: 270, andar: 4, atirar: 4, refem: 2, rapido: 3 };

export class Tutorial {
  private passo = 0;
  private progresso = 0;
  private girado = 0;
  private teclasFeitas = new Set<string>();
  private inicio = 0;
  private aviso = '';
  private avisoAte = 0;
  private alvosAtivos: Alvo[] = [];
  private proximoSpawn = 0;
  private raycaster = new THREE.Raycaster();
  private fim: (() => void) | null = null;
  ativo = false;
  concluido = false;
  aoMudar: ((ui: PassoUI) => void) | null = null;
  aoAcerto: ((classe: Classe) => void) | null = null;
  aoDisparo: (() => void) | null = null;

  constructor(private camera: THREE.PerspectiveCamera, private mira: Mira, private alvos: Alvos, private jogador: Jogador) {}

  iniciar(): Promise<void> {
    this.ativo = true;
    this.concluido = false;
    this.passo = 0;
    this.girado = 0;
    this.teclasFeitas.clear();
    this.alvos.limpar();
    this.alvosAtivos = [];
    this.inicio = performance.now();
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
      teclas: p.id === 'andar',
    });
  }

  private avisar(msg: string): void {
    this.aviso = msg;
    this.avisoAte = this.t + 2200;
  }

  /** Chamado a cada quadro. */
  tick(): void {
    if (!this.ativo) return;
    const t = this.t;
    switch (this.id) {
      case 'olhar':
        this.progresso = this.girado;
        break;
      case 'andar':
        for (const k of ['KeyW', 'KeyA', 'KeyS', 'KeyD']) if (this.jogador.pressionadas.has(k)) this.teclasFeitas.add(k);
        this.progresso = this.teclasFeitas.size;
        break;
      case 'atirar':
        if (!this.alvosAtivos.length && t >= this.proximoSpawn) this.criar('inimigo', 15 + Math.random() * 18, 12);
        break;
      case 'refem':
        if (!this.alvosAtivos.length && t >= this.proximoSpawn) {
          const lado = Math.random() < 0.5 ? -1 : 1;
          const base = (Math.random() - 0.5) * 30;
          this.criar('inimigo', 0, 13, base + lado * 7);
          this.criar('refem', 0, 13, base - lado * 7);
        }
        break;
      case 'rapido':
        for (const a of [...this.alvosAtivos]) {
          if (t - a.nasceu > JOGO.alvo.vidaMs) { this.remover(a); this.avisar('Sumiu! Tente mais rápido.'); this.proximoSpawn = t + 400; }
        }
        if (!this.alvosAtivos.length && t >= this.proximoSpawn) this.criar('inimigo', 20 + Math.random() * 25, 14);
        break;
    }
    this.alvos.atualizar(t);
    if (this.progresso >= META[this.id]) this.avancar();
    else this.publicar();
  }

  /** Cria um alvo em relação para onde a pessoa está olhando: desvio para um lado sorteado, ou um desvio fixo. */
  private criar(classe: Classe, desvio: number, dist: number, fixo?: number): void {
    const yaw = this.mira.yaw + (fixo ?? (Math.random() < 0.5 ? -1 : 1) * desvio);
    const pitch = Math.max(-3, Math.min(10, 2 + (Math.random() - 0.5) * 10));
    this.alvosAtivos.push(this.alvos.criar(classe, yaw, pitch, dist, this.t));
  }

  private remover(a: Alvo): void {
    this.alvos.remover(a.id);
    this.alvosAtivos = this.alvosAtivos.filter((x) => x.id !== a.id);
  }

  private atirar(): void {
    if (!this.ativo) return;
    som.tiro();
    this.aoDisparo?.();
    this.camera.rotation.set(this.mira.pitch * DEG, this.mira.yaw * DEG, 0);
    this.camera.updateMatrixWorld();
    this.raycaster.setFromCamera(new THREE.Vector2(0, 0), this.camera);
    const hit = this.alvos.atingido(this.raycaster);
    if (!hit) return;
    this.aoAcerto?.(hit.classe);
    if (hit.classe === 'refem') {
      som.refem();
      this.avisar('Esse era um refém! Na partida: −300 pontos.');
      for (const a of [...this.alvosAtivos]) this.remover(a);
    } else {
      this.progresso++;
      if (this.id === 'refem') for (const a of [...this.alvosAtivos]) this.remover(a);
      else this.remover(hit);
    }
    this.proximoSpawn = this.t + 350;
  }
}
