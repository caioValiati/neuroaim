import * as THREE from 'three';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';
import { direcao } from './angulos';
import { JOGO, type Classe } from './config';
import { animarModelo, criarDrone, criarRefem } from './modelos';

export interface Alvo {
  id: number;
  classe: Classe;
  yaw: number;
  pitch: number;
  dist: number;
  raioGraus: number;
  nasceu: number;       // ms desde o início da sessão
  escala: number;       // multiplicador de tamanho (treino sugerido pelo coach)
  vidaMs: number;
  obj: THREE.Object3D;
}

/**
 * Cria e gerencia os alvos. Usa modelos GLB em /models/{classe}.glb quando existirem
 * (ex.: gerados numa ferramenta 3D); senão usa os modelos feitos em código (modelos.ts).
 */
export class Alvos {
  readonly grupo = new THREE.Group();
  private modelos: Partial<Record<Classe, THREE.Object3D>> = {};
  private ativos = new Map<number, Alvo>();
  private proximoId = 0;

  constructor(cena: THREE.Scene, private olho: THREE.Vector3) {
    cena.add(this.grupo);
  }

  async carregarModelos(): Promise<void> {
    const loader = new GLTFLoader();
    await Promise.all((['inimigo', 'refem'] as Classe[]).map(async (c) => {
      try {
        const gltf = await loader.loadAsync(`/models/${c}.glb`);
        this.modelos[c] = normalizarModelo(gltf.scene, c === 'inimigo' ? JOGO.alvo.raioInimigo : JOGO.alvo.raioRefem);
      } catch {
        /* sem modelo: usa o placeholder */
      }
    }));
  }

  criar(classe: Classe, yaw: number, pitch: number, dist: number, agora: number, escala = 1): Alvo {
    const raioBase = classe === 'inimigo' ? JOGO.alvo.raioInimigo : JOGO.alvo.raioRefem;
    const raio = raioBase * escala;
    const obj = this.modelos[classe]?.clone(true) ?? (classe === 'inimigo' ? criarDrone(raioBase) : criarRefem(raioBase));
    if (this.modelos[classe]) obj.userData.visual = obj.children[0];
    obj.position.copy(direcao(yaw, pitch).multiplyScalar(dist).add(this.olho));
    obj.lookAt(this.olho);
    obj.userData.alvoId = this.proximoId;
    obj.scale.setScalar(0.01);
    this.grupo.add(obj);
    const alvo: Alvo = {
      id: this.proximoId++, classe, yaw, pitch, dist,
      raioGraus: Math.atan(raio / dist) * 180 / Math.PI,
      nasceu: agora,
      escala,
      vidaMs: classe === 'inimigo' ? JOGO.alvo.vidaMs : JOGO.alvo.vidaRefemMs,
      obj,
    };
    this.ativos.set(alvo.id, alvo);
    return alvo;
  }

  remover(id: number): void {
    const a = this.ativos.get(id);
    if (!a) return;
    this.grupo.remove(a.obj);
    this.ativos.delete(id);
  }

  limpar(): void {
    for (const id of [...this.ativos.keys()]) this.remover(id);
  }

  lista(): Alvo[] {
    return [...this.ativos.values()];
  }

  /** Animação de entrada (pop) e leve pulsação do inimigo. */
  atualizar(agora: number): void {
    for (const a of this.ativos.values()) {
      const idade = agora - a.nasceu;
      const pop = Math.min(1, idade / 80);
      const pulso = a.classe === 'inimigo' ? 1 + 0.04 * Math.sin(idade / 70) : 1;
      a.obj.scale.setScalar(pop * pulso * a.escala);
      animarModelo(a.obj, idade);
    }
  }

  /**
   * Caixa 2D (pixels) de cada alvo visível na tela, para anotar o dataset do YOLO.
   * `vis` = fração da caixa que ficou dentro da tela.
   */
  caixas2D(camera: THREE.Camera, w: number, h: number): { id: number; classe: Classe; x1: number; y1: number; x2: number; y2: number; vis: number }[] {
    const out = [];
    const caixa = new THREE.Box3();
    const p = new THREE.Vector3();
    for (const a of this.ativos.values()) {
      const visual = (a.obj.userData.visual as THREE.Object3D | undefined) ?? a.obj;
      a.obj.updateMatrixWorld(true);
      caixa.setFromObject(visual);
      let x1 = Infinity, y1 = Infinity, x2 = -Infinity, y2 = -Infinity, atras = false;
      for (let i = 0; i < 8; i++) {
        p.set(i & 1 ? caixa.max.x : caixa.min.x, i & 2 ? caixa.max.y : caixa.min.y, i & 4 ? caixa.max.z : caixa.min.z).project(camera);
        if (p.z > 1) atras = true;
        const sx = (p.x + 1) / 2 * w, sy = (1 - p.y) / 2 * h;
        x1 = Math.min(x1, sx); y1 = Math.min(y1, sy); x2 = Math.max(x2, sx); y2 = Math.max(y2, sy);
      }
      if (atras) continue;
      const area = (x2 - x1) * (y2 - y1);
      const cx1 = Math.max(0, x1), cy1 = Math.max(0, y1), cx2 = Math.min(w, x2), cy2 = Math.min(h, y2);
      if (cx2 <= cx1 || cy2 <= cy1 || area <= 0) continue;
      out.push({ id: a.id, classe: a.classe, x1: cx1, y1: cy1, x2: cx2, y2: cy2, vis: ((cx2 - cx1) * (cy2 - cy1)) / area });
    }
    return out;
  }

  /** Raycast pelo centro da tela: devolve o alvo atingido (se houver). */
  atingido(raycaster: THREE.Raycaster): Alvo | null {
    const hits = raycaster.intersectObjects(this.grupo.children, true);
    for (const h of hits) {
      let o: THREE.Object3D | null = h.object;
      while (o && o.userData.alvoId === undefined) o = o.parent;
      if (o) return this.ativos.get(o.userData.alvoId) ?? null;
    }
    return null;
  }
}

/** Centraliza o modelo e escala para caber no raio desejado. */
function normalizarModelo(obj: THREE.Object3D, raio: number): THREE.Object3D {
  const caixa = new THREE.Box3().setFromObject(obj);
  const tam = caixa.getSize(new THREE.Vector3());
  const centro = caixa.getCenter(new THREE.Vector3());
  const escala = (raio * 2) / Math.max(tam.x, tam.y, tam.z);
  const raiz = new THREE.Group();
  obj.position.sub(centro);
  raiz.add(obj);
  raiz.children[0].scale.multiplyScalar(escala);
  raiz.children[0].position.multiplyScalar(escala);
  return raiz;
}
