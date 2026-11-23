import * as THREE from 'three';
import { brilho } from './texturas';

/**
 * Pistola em primeira pessoa, desenhada numa cena/câmera próprias (por cima do mapa, sem atravessar paredes).
 * Recuo e clarão no tiro, balanço com o movimento da mira e ao andar.
 */
export class Arma {
  readonly cena = new THREE.Scene();
  readonly camera = new THREE.PerspectiveCamera(52, 1, 0.01, 10);
  private raiz = new THREE.Group();
  private modelo = new THREE.Group();
  private clarao: THREE.Sprite;
  private luzClarao: THREE.PointLight;
  private recuo = 0;
  private ultimo = { yaw: 0, pitch: 0 };
  private sway = new THREE.Vector2();
  private fase = 0;
  private tClarao = 0;
  visivel = true;

  constructor(luzNaCena: THREE.Scene, private cameraJogo: THREE.Camera) {
    this.cena.add(new THREE.HemisphereLight(0xdfe6f5, 0x3a332c, 2.2));
    const key = new THREE.DirectionalLight(0xffffff, 2.2);
    key.position.set(-1, 2, 1.5);
    this.cena.add(key);
    this.modelo.add(...pistola());
    this.modelo.rotation.y = Math.PI + 0.06;   // cano para -Z (frente), levemente voltado para a mira
    this.modelo.scale.setScalar(0.85);
    this.raiz.add(this.modelo);
    this.raiz.position.set(0.15, -0.15, -0.42);
    this.cena.add(this.raiz);

    this.clarao = new THREE.Sprite(new THREE.SpriteMaterial({ map: brilho('255,190,90'), transparent: true, depthWrite: false, blending: THREE.AdditiveBlending }));
    this.clarao.scale.set(0.16, 0.16, 1);
    this.clarao.position.set(0.005, 0.03, -0.24);
    this.clarao.visible = false;
    this.raiz.add(this.clarao);

    // luz do clarão no MAPA (ilumina as paredes por um instante)
    this.luzClarao = new THREE.PointLight(0xffb060, 0, 9, 2);
    luzNaCena.add(this.luzClarao);
  }

  redimensionar(aspecto: number): void {
    this.camera.aspect = aspecto;
    this.camera.updateProjectionMatrix();
  }

  disparar(): void {
    this.recuo = 1;
    this.tClarao = 0.05;
    this.clarao.material.rotation = Math.random() * Math.PI;
    this.clarao.scale.setScalar(0.13 + Math.random() * 0.07);
  }

  /** dt em segundos; velocidade horizontal do jogador em m/s (para o balanço da caminhada). */
  atualizar(dt: number, yaw: number, pitch: number, velocidade: number): void {
    // balanço ao mirar: a arma "atrasa" um pouco em relação à câmera
    const dyaw = yaw - this.ultimo.yaw, dpitch = pitch - this.ultimo.pitch;
    this.ultimo = { yaw, pitch };
    this.sway.x = THREE.MathUtils.clamp(this.sway.x * 0.85 + dyaw * 0.004, -0.03, 0.03);
    this.sway.y = THREE.MathUtils.clamp(this.sway.y * 0.85 - dpitch * 0.004, -0.03, 0.03);
    // balanço ao andar
    this.fase += dt * (velocidade > 0.2 ? 9 : 1.4);
    const amp = velocidade > 0.2 ? 0.012 : 0.003;
    const bobX = Math.sin(this.fase) * amp, bobY = Math.abs(Math.cos(this.fase)) * amp;
    // recuo amortecido
    this.recuo = Math.max(0, this.recuo - dt * 9);
    const r = this.recuo * this.recuo;
    this.raiz.position.set(0.15 + this.sway.x + bobX, -0.15 + this.sway.y - bobY + r * 0.015, -0.42 + r * 0.06);
    this.raiz.rotation.set(r * 0.28, this.sway.x * 2, 0);

    this.tClarao = Math.max(0, this.tClarao - dt);
    this.clarao.visible = this.tClarao > 0;
    this.luzClarao.intensity = this.tClarao > 0 ? 30 : 0;
    this.luzClarao.position.copy(this.cameraJogo.position);
  }

  desenhar(renderer: THREE.WebGLRenderer): void {
    if (!this.visivel) return;
    renderer.clearDepth();
    renderer.render(this.cena, this.camera);
  }
}

/** Pistola montada com primitivas (unidades em metros). */
function pistola(): THREE.Object3D[] {
  const preto = new THREE.MeshStandardMaterial({ color: 0x4a515c, metalness: 0.55, roughness: 0.38 });
  const cinza = new THREE.MeshStandardMaterial({ color: 0x6a717c, metalness: 0.5, roughness: 0.42 });
  const grip = new THREE.MeshStandardMaterial({ color: 0x33373e, metalness: 0.1, roughness: 0.85 });
  const laranja = new THREE.MeshStandardMaterial({ color: 0xffa23a, emissive: 0xff7a10, emissiveIntensity: 2 });
  const luva = new THREE.MeshStandardMaterial({ color: 0x3b3a36, roughness: 0.95 });
  const box = (w: number, h: number, d: number, m: THREE.Material, x: number, y: number, z: number, rx = 0) => {
    const b = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), m);
    b.position.set(x, y, z);
    b.rotation.x = rx;
    return b;
  };
  const partes: THREE.Object3D[] = [
    box(0.034, 0.036, 0.2, preto, 0, 0.032, 0.02),           // ferrolho
    box(0.03, 0.026, 0.17, cinza, 0, 0.002, 0.03),           // armação
    box(0.03, 0.105, 0.045, grip, 0, -0.055, -0.05, -0.28),  // empunhadura
    box(0.006, 0.01, 0.006, preto, 0, 0.055, 0.105),         // massa de mira
    box(0.022, 0.01, 0.006, preto, 0, 0.055, -0.07),         // alça de mira
    box(0.004, 0.004, 0.004, laranja, 0.006, 0.056, -0.07),
    box(0.004, 0.004, 0.004, laranja, -0.006, 0.056, -0.07),
    box(0.004, 0.004, 0.004, laranja, 0, 0.061, 0.105),
  ];
  for (let i = 0; i < 6; i++) partes.push(box(0.035, 0.022, 0.003, cinza, 0, 0.04, -0.06 + i * 0.008)); // serrilhado
  const cano = new THREE.Mesh(new THREE.CylinderGeometry(0.007, 0.007, 0.02, 12), cinza);
  cano.rotation.x = Math.PI / 2;
  cano.position.set(0, 0.032, 0.125);
  const guarda = new THREE.Mesh(new THREE.TorusGeometry(0.02, 0.004, 6, 16, Math.PI), cinza);
  guarda.rotation.set(0, Math.PI / 2, Math.PI);
  guarda.position.set(0, -0.012, 0.005);
  // mão (luva) segurando a empunhadura
  const mao = new THREE.Mesh(new THREE.CapsuleGeometry(0.028, 0.06, 4, 10), luva);
  mao.position.set(0.006, -0.06, -0.04);
  mao.rotation.x = -0.28;
  const pulso = new THREE.Mesh(new THREE.CylinderGeometry(0.03, 0.036, 0.16, 12), luva);
  pulso.position.set(0.02, -0.12, -0.12);
  pulso.rotation.x = -0.9;
  partes.push(cano, guarda, mao, pulso);
  return partes;
}
