import * as THREE from 'three';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';
import { brilho, chapado } from './blockout';

/** Visual da arma (só a aparência: a mecânica do tiro é a mesma). Catálogo em public/models/armas/armas.json. */
export interface SkinArma {
  id: string;
  nome: string;
  boca?: [number, number, number];        // boca do cano no espaço do modelo (m), onde aparece o clarão
  escala?: number;
  posicao?: [number, number, number];     // ajuste fino na tela (m)
  clarear?: number;                       // multiplica as cores do modelo (padrão 2,2: o pack é bem escuro)
}
const PADRAO: SkinArma = { id: 'blocos', nome: 'Protótipo' };

/**
 * Pistola em primeira pessoa, desenhada numa cena/câmera próprias (por cima do mapa, sem atravessar paredes).
 * Recuo e clarão no tiro e balanço com o movimento da mira.
 */
export class Arma {
  readonly cena = new THREE.Scene();
  readonly camera = new THREE.PerspectiveCamera(52, 1, 0.01, 10);
  private raiz = new THREE.Group();
  private modelo = new THREE.Group();
  private blocos = new THREE.Group();
  private catalogo: SkinArma[] = [PADRAO];
  private cache = new Map<string, THREE.Object3D>();
  private skin: SkinArma = PADRAO;
  private semArma = false;
  private clarao: THREE.Sprite;
  private luzClarao: THREE.PointLight;
  private recuo = 0;
  private ultimo = { yaw: 0, pitch: 0 };
  private sway = new THREE.Vector2();
  private fase = 0;
  private tClarao = 0;
  visivel = true;

  constructor(luzNaCena: THREE.Scene, private cameraJogo: THREE.Camera) {
    this.cena.add(new THREE.HemisphereLight(0xf3f6fa, 0x7d776c, 2.4));
    const key = new THREE.DirectionalLight(0xffffff, 1.8);
    key.position.set(-1, 2, 1.5);
    this.cena.add(key);
    this.blocos.add(...pistola());
    this.modelo.add(this.blocos);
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

  /** dt em segundos. O jogador não anda: só o balanço da mira e uma respiração leve. */
  atualizar(dt: number, yaw: number, pitch: number): void {
    // balanço ao mirar: a arma "atrasa" um pouco em relação à câmera
    const dyaw = yaw - this.ultimo.yaw, dpitch = pitch - this.ultimo.pitch;
    this.ultimo = { yaw, pitch };
    this.sway.x = THREE.MathUtils.clamp(this.sway.x * 0.85 + dyaw * 0.004, -0.03, 0.03);
    this.sway.y = THREE.MathUtils.clamp(this.sway.y * 0.85 - dpitch * 0.004, -0.03, 0.03);
    // respiração
    this.fase += dt * 1.4;
    const amp = 0.003;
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

  /** Lê o catálogo de armas (public/models/armas/armas.json). Sem ele, só existe a pistola de blocos. */
  async carregarCatalogo(): Promise<SkinArma[]> {
    try {
      const r = await fetch('/models/armas/armas.json');
      if (r.ok) {
        const lista = (await r.json()) as SkinArma[];
        if (Array.isArray(lista) && lista.length) this.catalogo = lista;
      }
    } catch { /* fica só a de blocos */ }
    return this.catalogo;
  }

  /** Troca o visual da arma. Modelos carregados ficam em cache; se um falhar, volta para a de blocos. */
  async usar(id: string): Promise<SkinArma> {
    // id desconhecido (ex.: uma arma que saiu do catálogo e ficou salva no navegador) -> a primeira do catálogo
    const skin = this.catalogo.find((a) => a.id === id) ?? this.catalogo[0] ?? PADRAO;
    this.semArma = skin.id === 'nenhuma';
    if (this.semArma) {                       // só a mira: nada é desenhado por cima da cena
      this.skin = skin;
      return skin;
    }
    let obj: THREE.Object3D = this.blocos;
    if (skin.id !== 'blocos') {
      try {
        obj = await this.modeloSkin(skin.id, skin.clarear ?? 2.2);
      } catch {
        return this.usar('blocos');
      }
    }
    this.skin = skin;
    this.modelo.clear();
    this.modelo.add(obj);
    const e = skin.id === 'blocos' ? 0.85 : skin.escala ?? 1;
    const [px, py, pz] = skin.posicao ?? [0, 0, 0];
    this.modelo.scale.setScalar(e);
    this.modelo.position.set(px, py, pz);
    // o modelo está girado 180° (cano para -Z): a boca (x, y, z) do modelo fica em (-x, y, -z) na tela
    if (skin.boca) {
      const [bx, by, bz] = skin.boca;
      this.clarao.position.set(-bx * e + px, by * e + py + 0.004, -bz * e + pz - 0.03);
    } else {
      this.clarao.position.set(0.005, 0.03, -0.24);
    }
    return skin;
  }

  /** Cópia do modelo atual para a vitrine do menu (compartilha geometria e materiais). */
  copiaAtual(): { obj: THREE.Object3D; skin: SkinArma } {
    if (this.semArma) return { obj: new THREE.Group(), skin: this.skin };
    return { obj: this.modelo.children[0]?.clone(true) ?? new THREE.Group(), skin: this.skin };
  }

  private async modeloSkin(id: string, clarear: number): Promise<THREE.Object3D> {
    const pronto = this.cache.get(id);
    if (pronto) return pronto;
    const cena = (await new GLTFLoader().loadAsync(`/models/armas/${id}.glb`)).scene;
    cena.traverse((o) => {
      const m = (o as THREE.Mesh).material as THREE.MeshStandardMaterial | undefined;
      o.frustumCulled = false;
      if (m && 'metalness' in m) {
        // as cores do pack são quase pretas: clareia um pouco e dá brilho de metal para ler bem no cenário escuro
        m.color.multiplyScalar(clarear);
        m.metalness = 0.45;
        m.roughness = 0.45;
      }
    });
    this.cache.set(id, cena);
    return cena;
  }

  /** Compila o shader do clarão antes do primeiro tiro (senão o primeiro disparo engasga). */
  aquecer(renderer: THREE.WebGLRenderer): void {
    this.clarao.visible = true;
    renderer.compile(this.cena, this.camera);
    this.clarao.visible = false;
  }

  desenhar(renderer: THREE.WebGLRenderer): void {
    if (!this.visivel || this.semArma) return;
    renderer.clearDepth();
    renderer.render(this.cena, this.camera);
  }
}

/** Pistola de blockout: só caixas, cores chapadas (unidades em metros). */
function pistola(): THREE.Object3D[] {
  const corpo = chapado(0x3d434c, { rugosidade: 0.7 });
  const claro = chapado(0x7b828c, { rugosidade: 0.7 });
  const destaque = chapado(0xe2b443, { rugosidade: 0.6 });
  const mao = chapado(0x5b6169, { rugosidade: 0.9 });
  const box = (w: number, h: number, d: number, m: THREE.Material, x: number, y: number, z: number, rx = 0) => {
    const b = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), m);
    b.position.set(x, y, z);
    b.rotation.x = rx;
    return b;
  };
  return [
    box(0.034, 0.036, 0.21, corpo, 0, 0.032, 0.02),            // ferrolho
    box(0.03, 0.026, 0.17, claro, 0, 0.002, 0.03),             // armação
    box(0.03, 0.105, 0.045, corpo, 0, -0.055, -0.05, -0.28),   // empunhadura
    box(0.014, 0.014, 0.03, claro, 0, 0.032, 0.13),            // cano
    box(0.006, 0.01, 0.006, destaque, 0, 0.055, 0.105),        // massa de mira
    box(0.022, 0.01, 0.006, destaque, 0, 0.055, -0.07),        // alça de mira
    box(0.005, 0.02, 0.05, claro, 0, -0.018, 0.005),           // guarda-mato
    box(0.05, 0.06, 0.07, mao, 0.006, -0.06, -0.045, -0.28),   // mão
    box(0.055, 0.055, 0.16, mao, 0.02, -0.12, -0.12, -0.9),    // antebraço
  ];
}
