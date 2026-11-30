import * as THREE from 'three';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';
import { direcao } from './angulos';
import { JOGO, type Classe } from './config';
import { acenderEsfera, COR_ALVO, criarEsfera, criarRefem, hitboxAlvo } from './modelos';

export interface Alvo {
  id: number;
  classe: Classe;
  yaw: number;
  pitch: number;
  dist: number;
  raioM: number;        // raio da hitbox em metros (já com a escala)
  raioGraus: number;
  nasceu: number;       // ms desde o início da sessão
  escala: number;       // multiplicador de tamanho (treino sugerido pelo coach)
  vidaMs: number;
  obj: THREE.Object3D;
  celula?: number;      // grade: casa da parede
}

interface Fagulha { obj: THREE.Mesh; vel: THREE.Vector3; ate: number }

const POP_MS = 80;

/**
 * Cria e gerencia os alvos. Usa modelos GLB em /models/{classe}.glb quando existirem;
 * senão usa os modelos feitos em código (modelos.ts). O acerto vale só pela hitbox.
 */
export class Alvos {
  readonly grupo = new THREE.Group();
  private modelos: Partial<Record<Classe, THREE.Object3D>> = {};
  private ativos = new Map<number, Alvo>();
  private proximoId = 0;
  private fagulhas: Fagulha[] = [];
  private geoFagulha = new THREE.SphereGeometry(0.05, 6, 4);

  constructor(private cena: THREE.Scene, private olho: THREE.Vector3) {
    cena.add(this.grupo);
  }

  async carregarModelos(): Promise<void> {
    const loader = new GLTFLoader();
    await Promise.all((['inimigo', 'refem'] as Classe[]).map(async (c) => {
      try {
        const gltf = await loader.loadAsync(`/models/${c}.glb`);
        this.modelos[c] = normalizarModelo(gltf.scene, c === 'inimigo' ? JOGO.alvo.raioInimigo : JOGO.alvo.raioRefem);
      } catch {
        /* sem modelo: usa o feito em código */
      }
    }));
  }

  /**
   * Cria um alvo. `raio` em metros (padrão: o da classe); `escala` multiplica tudo (treino do coach).
   * O objeto é criado no tamanho `raio` e a escala vai no transform, igual para visual e hitbox.
   */
  criar(classe: Classe, yaw: number, pitch: number, dist: number, agora: number, o: { raio?: number; escala?: number; vidaMs?: number } = {}): Alvo {
    const raioBase = o.raio ?? (classe === 'inimigo' ? JOGO.alvo.raioInimigo : JOGO.alvo.raioRefem);
    const escala = o.escala ?? 1;
    let obj: THREE.Object3D;
    if (this.modelos[classe]) {
      obj = this.modelos[classe]!.clone(true);
      obj.userData.visual = obj.children[0];
      obj.children[0].scale.multiplyScalar(raioBase / (classe === 'inimigo' ? JOGO.alvo.raioInimigo : JOGO.alvo.raioRefem));
      obj.add(hitboxAlvo(classe, raioBase));   // modelo externo também acerta só pela hitbox padrão
    } else {
      obj = classe === 'inimigo' ? criarEsfera(raioBase) : criarRefem(raioBase);
    }
    obj.position.copy(direcao(yaw, pitch).multiplyScalar(dist).add(this.olho));
    obj.lookAt(this.olho);
    obj.userData.alvoId = this.proximoId;
    obj.scale.setScalar(0.01);
    this.grupo.add(obj);
    const raioM = raioBase * escala;
    const alvo: Alvo = {
      id: this.proximoId++, classe, yaw, pitch, dist, raioM,
      raioGraus: (Math.atan(raioM / dist) * 180) / Math.PI,
      nasceu: agora,
      escala,
      vidaMs: o.vidaMs ?? (classe === 'inimigo' ? JOGO.alvo.vidaMs : JOGO.alvo.vidaRefemMs),
      obj,
    };
    this.ativos.set(alvo.id, alvo);
    return alvo;
  }

  /** Move o alvo (rastreio) para outro ângulo, na mesma distância. */
  mover(a: Alvo, yaw: number, pitch: number): void {
    a.yaw = yaw;
    a.pitch = pitch;
    a.obj.position.copy(direcao(yaw, pitch).multiplyScalar(a.dist).add(this.olho));
    a.obj.lookAt(this.olho);
  }

  acender(a: Alvo, aceso: boolean): void {
    acenderEsfera(a.obj, aceso);
  }

  remover(id: number): void {
    const a = this.ativos.get(id);
    if (!a) return;
    this.grupo.remove(a.obj);
    (a.obj.userData.material as THREE.Material | undefined)?.dispose();   // material próprio do alvo (as geometrias são compartilhadas)
    this.ativos.delete(id);
  }

  /**
   * Compila os shaders de alvo, refém e fagulha antes da primeira partida. Sem isso, o navegador compila tudo no
   * quadro em que o primeiro alvo aparece e o jogo engasga bem no começo da fase.
   */
  aquecer(renderer: THREE.WebGLRenderer, camera: THREE.Camera): void {
    const id = this.proximoId;
    const temp = [this.criar('inimigo', 0, 0, 12, 0), this.criar('refem', 8, 0, 12, 0)];
    for (const a of temp) a.obj.scale.setScalar(1);
    const fagulha = new THREE.Mesh(this.geoFagulha, new THREE.MeshBasicMaterial({ color: COR_ALVO, transparent: true }));
    fagulha.position.copy(temp[0].obj.position);
    this.cena.add(fagulha);
    renderer.compile(this.cena, camera);
    renderer.render(this.cena, camera);
    this.cena.remove(fagulha);
    fagulha.material.dispose();
    for (const a of temp) this.remover(a.id);
    this.proximoId = id;                       // os ids da partida continuam começando do mesmo ponto
  }

  /** Remove o alvo com um estouro de fagulhas (feedback do acerto). */
  estourar(id: number): void {
    const a = this.ativos.get(id);
    if (!a) return;
    this.faiscar(a);
    this.remover(id);
  }

  /** Só as fagulhas, sem remover o alvo (rastreio: o alvo "quebra" e continua andando). */
  faiscar(a: Alvo): void {
    const centro = a.obj.position.clone();
    const cor = a.classe === 'inimigo' ? COR_ALVO : 0x3aa0ff;
    const ate = performance.now() + 260;
    for (let i = 0; i < 10; i++) {
      const m = new THREE.Mesh(this.geoFagulha, new THREE.MeshBasicMaterial({ color: cor, transparent: true }));
      m.position.copy(centro);
      const vel = new THREE.Vector3(Math.random() - 0.5, Math.random() - 0.5, Math.random() - 0.5).normalize().multiplyScalar(3 + Math.random() * 3);
      this.cena.add(m);
      this.fagulhas.push({ obj: m, vel, ate });
    }
  }

  limpar(): void {
    for (const id of [...this.ativos.keys()]) this.remover(id);
  }

  lista(): Alvo[] {
    return [...this.ativos.values()];
  }

  /** Animação de entrada (pop) e fagulhas dos estouros. */
  atualizar(agora: number): void {
    for (const a of this.ativos.values()) {
      const pop = Math.min(1, (agora - a.nasceu) / POP_MS);
      a.obj.scale.setScalar(Math.max(0.01, pop) * a.escala);
    }
    if (!this.fagulhas.length) return;
    const t = performance.now();
    this.fagulhas = this.fagulhas.filter((f) => {
      if (t >= f.ate) {
        this.cena.remove(f.obj);
        (f.obj.material as THREE.Material).dispose();
        return false;
      }
      f.obj.position.addScaledVector(f.vel, 1 / 60);
      const resta = (f.ate - t) / 260;
      (f.obj.material as THREE.MeshBasicMaterial).opacity = resta;
      f.obj.scale.setScalar(resta);
      return true;
    });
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

  /**
   * Raycast pelo centro da tela: devolve o alvo atingido (se houver).
   * Só a hitbox conta (o visual pode ter partes para fora): é a mesma geometria que o backend confere.
   */
  atingido(raycaster: THREE.Raycaster): Alvo | null {
    const hits = raycaster.intersectObjects(this.grupo.children, true);
    for (const h of hits) {
      if (!h.object.userData.hitbox) continue;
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
