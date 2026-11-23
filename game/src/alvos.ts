import * as THREE from 'three';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';
import { direcao } from './angulos';
import { JOGO, type Classe } from './config';

export interface Alvo {
  id: number;
  classe: Classe;
  yaw: number;
  pitch: number;
  dist: number;
  raioGraus: number;
  nasceu: number;       // ms desde o início da sessão
  vidaMs: number;
  obj: THREE.Object3D;
}

/**
 * Cria e gerencia os alvos. Usa modelos GLB em /models/{classe}.glb quando existirem
 * (ex.: gerados na Tripo); senão usa formas simples como placeholder.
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

  criar(classe: Classe, yaw: number, pitch: number, dist: number, agora: number): Alvo {
    const raio = classe === 'inimigo' ? JOGO.alvo.raioInimigo : JOGO.alvo.raioRefem;
    const obj = this.modelos[classe]?.clone(true) ?? placeholder(classe, raio);
    obj.position.copy(direcao(yaw, pitch).multiplyScalar(dist).add(this.olho));
    obj.lookAt(this.olho);
    obj.userData.alvoId = this.proximoId;
    obj.scale.setScalar(0.01);
    this.grupo.add(obj);
    const alvo: Alvo = {
      id: this.proximoId++, classe, yaw, pitch, dist,
      raioGraus: Math.atan(raio / dist) * 180 / Math.PI,
      nasceu: agora,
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
      a.obj.scale.setScalar(pop * pulso);
    }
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

function placeholder(classe: Classe, raio: number): THREE.Object3D {
  const g = new THREE.Group();
  if (classe === 'inimigo') {
    const esfera = new THREE.Mesh(
      new THREE.SphereGeometry(raio, 32, 16),
      new THREE.MeshStandardMaterial({ color: 0xff3b3b, emissive: 0xff2a00, emissiveIntensity: 0.55, roughness: 0.35 }),
    );
    const anel = new THREE.Mesh(
      new THREE.TorusGeometry(raio * 1.35, raio * 0.07, 8, 48),
      new THREE.MeshBasicMaterial({ color: 0xffb020 }),
    );
    g.add(esfera, anel);
  } else {
    const corpo = new THREE.Mesh(
      new THREE.CapsuleGeometry(raio * 0.7, raio * 1.6, 6, 16),
      new THREE.MeshStandardMaterial({ color: 0x3aa0ff, emissive: 0x0a3cff, emissiveIntensity: 0.35, roughness: 0.5 }),
    );
    const halo = new THREE.Mesh(
      new THREE.TorusGeometry(raio * 0.6, raio * 0.06, 8, 32),
      new THREE.MeshBasicMaterial({ color: 0xffffff }),
    );
    halo.position.y = raio * 1.75;
    halo.rotation.x = Math.PI / 2;
    g.add(corpo, halo);
  }
  return g;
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
