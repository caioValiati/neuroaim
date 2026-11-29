import * as THREE from 'three';
import { chapado } from './blockout';
import type { Classe } from './config';

/**
 * Modelos dos alvos: esfera lisa no estilo dos aim trainers (inimigo) e boneco de blocos (refém).
 * Cada modelo tem uma "hitbox" invisível com o raio de jogo, para o acerto ser justo
 * independentemente do visual. As partes visuais ficam em userData.visual
 * (usadas para calcular a caixa 2D do YOLO).
 */

const hitboxMat = new THREE.MeshBasicMaterial({ transparent: true, opacity: 0, depthWrite: false });

/**
 * Hitbox invisível de cada classe. Só ela conta no tiro (Alvos.atingido), e o backend refaz a
 * mesma geometria para conferir os acertos (server/app/auditoria.py). Mudou aqui? Mude lá.
 */
// Geometrias compartilhadas por raio: criar uma por alvo enchia a memória da GPU ao longo das partidas (dezenas de
// alvos por fase, nunca liberados) e cada uma tinha de ser enviada à placa no quadro em que o alvo nascia.
const geometrias = new Map<string, THREE.BufferGeometry>();
function geo(chave: string, criar: () => THREE.BufferGeometry): THREE.BufferGeometry {
  let g = geometrias.get(chave);
  if (!g) { g = criar(); geometrias.set(chave, g); }
  return g;
}

export function hitboxAlvo(classe: Classe, raio: number): THREE.Mesh {
  const g = classe === 'inimigo'
    ? geo(`hit-e-${raio}`, () => new THREE.SphereGeometry(raio, 12, 8))
    : geo(`hit-r-${raio}`, () => new THREE.CapsuleGeometry(raio * 0.75, raio * 1.6, 4, 8));
  const m = new THREE.Mesh(g, hitboxMat);
  m.userData.hitbox = true;
  return m;
}

const sombra = (o: THREE.Object3D) => { o.traverse((c) => { if ((c as THREE.Mesh).isMesh) c.castShadow = true; }); return o; };

/** Cor do alvo no estilo dos aim trainers: ciano saturado, que contrasta com o cenário cinza. */
export const COR_ALVO = 0x18cfff;
const COR_ALVO_ACESO = 0xb8f4ff;

/**
 * Inimigo: esfera lisa ciano com contorno escuro (fica visível em qualquer fundo).
 * O material é próprio de cada alvo para o rastreio poder "acender" só o alvo na mira.
 */
const matContorno = new THREE.MeshBasicMaterial({ color: 0x06222e, side: THREE.BackSide });

export function criarEsfera(raio: number): THREE.Group {
  const g = new THREE.Group();
  const visual = new THREE.Group();
  const mat = new THREE.MeshStandardMaterial({ color: COR_ALVO, emissive: 0x0b8fc4, emissiveIntensity: 0.55, roughness: 0.32, metalness: 0 });
  const corpo = new THREE.Mesh(geo(`esf-${raio}`, () => new THREE.SphereGeometry(raio * 0.97, 40, 24)), mat);
  const contorno = new THREE.Mesh(geo(`cont-${raio}`, () => new THREE.SphereGeometry(raio, 40, 24)), matContorno);
  contorno.scale.setScalar(1.05);
  visual.add(corpo, contorno);
  g.add(sombra(visual), hitboxAlvo('inimigo', raio));
  g.userData.visual = visual;
  g.userData.material = mat;          // próprio do alvo: liberado em Alvos.remover
  return g;
}

/** Acende (rastreio: mira em cima) ou apaga a esfera. */
export function acenderEsfera(obj: THREE.Object3D, aceso: boolean): void {
  const mat = obj.userData.material as THREE.MeshStandardMaterial | undefined;
  if (!mat || obj.userData.aceso === aceso) return;
  obj.userData.aceso = aceso;
  mat.color.setHex(aceso ? COR_ALVO_ACESO : COR_ALVO);
  mat.emissive.setHex(aceso ? 0x5fe3ff : 0x0b8fc4);
  mat.emissiveIntensity = aceso ? 0.9 : 0.55;
}

/** Refém: boneco de blocos azul com as mãos para cima. */
/** Refém: modelo montado uma vez por raio e clonado (clones compartilham geometria e materiais). */
const refens = new Map<number, THREE.Group>();
export function criarRefem(raio: number): THREE.Group {
  let base = refens.get(raio);
  if (!base) { base = montarRefem(raio); refens.set(raio, base); }
  const g = base.clone(true);
  g.userData.visual = g.children[0];
  return g;
}

function montarRefem(raio: number): THREE.Group {
  const g = new THREE.Group();
  const visual = new THREE.Group();
  const h = raio * 2.6;                       // altura total da figura
  const u = h / 12;                           // unidade de proporção
  const azul = chapado(0x2f86ff, { emissivo: 0x0b2f80, rugosidade: 0.75 });
  const claro = chapado(0xd9e6ff, { rugosidade: 0.8 });
  const bloco = (w: number, a: number, d: number, m: THREE.Material, x: number, y: number) => {
    const b = new THREE.Mesh(new THREE.BoxGeometry(w * u, a * u, d * u), m);
    b.position.set(x * u, y * u, 0);
    visual.add(b);
    return b;
  };
  bloco(1.9, 1.9, 1.9, claro, 0, 4.9);        // cabeça
  bloco(2.6, 3.6, 1.4, azul, 0, 2.2);         // tronco
  for (const lado of [-1, 1]) {
    const braco = bloco(0.8, 3.0, 0.8, azul, lado * 1.9, 4.9);
    braco.rotation.z = lado * -0.3;           // mãos para cima
    bloco(0.9, 0.9, 0.9, claro, lado * 2.35, 6.6);
    bloco(1.0, 3.2, 1.0, claro, lado * 0.65, -1.2);
  }
  visual.position.y = -u * 1.6;               // centraliza a figura no ponto do alvo
  g.add(sombra(visual), hitboxAlvo('refem', raio));
  return g;
}

