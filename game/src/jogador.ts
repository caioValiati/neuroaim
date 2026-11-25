import * as THREE from 'three';
import { DEG } from './angulos';
import { JOGO } from './config';

/**
 * Movimentação WASD + pulo (Espaço), presa numa área demarcada no chão.
 * Na ranqueada e no bot o movimento fica desligado: todos jogam do mesmo lugar (justiça e dados limpos).
 */
export class Jogador {
  private teclas = new Set<string>();
  private vel = new THREE.Vector3();
  private vy = 0;
  private noChao = true;
  livre = true;

  constructor(private olho: THREE.Vector3) {
    window.addEventListener('keydown', (e) => {
      if (['KeyW', 'KeyA', 'KeyS', 'KeyD', 'Space', 'ShiftLeft'].includes(e.code)) {
        this.teclas.add(e.code);
        if (e.code === 'Space') e.preventDefault();
      }
    });
    window.addEventListener('keyup', (e) => this.teclas.delete(e.code));
    window.addEventListener('blur', () => this.teclas.clear());
  }

  /** Teclas de movimento apertadas agora (tutorial e dica de teclas na tela). */
  get pressionadas(): ReadonlySet<string> {
    return this.teclas;
  }

  get velocidade(): number {
    return Math.hypot(this.vel.x, this.vel.z);
  }

  /** Volta para o centro da área (início de cada partida). */
  reiniciar(): void {
    this.olho.set(0, JOGO.alturaOlhos, 0);
    this.vel.set(0, 0, 0);
    this.vy = 0;
    this.noChao = true;
  }

  atualizar(dt: number, yaw: number): void {
    const M = JOGO.movimento;
    const alvo = new THREE.Vector3();
    if (this.livre) {
      const f = (this.teclas.has('KeyW') ? 1 : 0) - (this.teclas.has('KeyS') ? 1 : 0);
      const l = (this.teclas.has('KeyD') ? 1 : 0) - (this.teclas.has('KeyA') ? 1 : 0);
      const y = yaw * DEG;
      // frente = -Z girado pelo yaw; direita = +X girado
      alvo.set(-Math.sin(y) * f + Math.cos(y) * l, 0, -Math.cos(y) * f - Math.sin(y) * l);
      if (alvo.lengthSq() > 0) alvo.normalize().multiplyScalar(this.teclas.has('ShiftLeft') ? M.velocidade * 0.5 : M.velocidade);
      if (this.teclas.has('Space') && this.noChao) {
        this.vy = M.pulo;
        this.noChao = false;
      }
    }
    // aceleração suave até a velocidade desejada
    const k = Math.min(1, dt * M.aceleracao);
    this.vel.x += (alvo.x - this.vel.x) * k;
    this.vel.z += (alvo.z - this.vel.z) * k;
    this.olho.x = THREE.MathUtils.clamp(this.olho.x + this.vel.x * dt, M.area.xMin, M.area.xMax);
    this.olho.z = THREE.MathUtils.clamp(this.olho.z + this.vel.z * dt, M.area.zMin, M.area.zMax);
    this.vy -= 18 * dt;
    this.olho.y += this.vy * dt;
    if (this.olho.y <= JOGO.alturaOlhos) {
      this.olho.y = JOGO.alturaOlhos;
      this.vy = 0;
      this.noChao = true;
    }
  }
}
