import * as THREE from 'three';
import { chapado } from './blockout';

/**
 * Modelos dos alvos em estilo blockout (formas simples e cores chapadas).
 * Cada modelo tem uma "hitbox" invisível com o raio de jogo, para o acerto ser justo
 * independentemente do visual. As partes visuais ficam em userData.visual
 * (usadas para calcular a caixa 2D do YOLO).
 */

const hitboxMat = new THREE.MeshBasicMaterial({ transparent: true, opacity: 0, depthWrite: false });

function hitbox(geo: THREE.BufferGeometry): THREE.Mesh {
  const m = new THREE.Mesh(geo, hitboxMat);
  m.userData.hitbox = true;
  return m;
}

const sombra = (o: THREE.Object3D) => { o.traverse((c) => { if ((c as THREE.Mesh).isMesh) c.castShadow = true; }); return o; };

/** Inimigo: esfera vermelha facetada com anel branco e miolo escuro virados para o jogador (+Z). */
export function criarDrone(raio: number): THREE.Group {
  const g = new THREE.Group();
  const visual = new THREE.Group();
  const corpo = new THREE.Mesh(new THREE.IcosahedronGeometry(raio * 0.92, 1), chapado(0xe8383d, { emissivo: 0x5a0a0c, plano: true, rugosidade: 0.7 }));
  const anel = new THREE.Mesh(new THREE.TorusGeometry(raio * 0.5, raio * 0.09, 6, 24), chapado(0xffffff, { rugosidade: 0.6 }));
  anel.position.z = raio * 0.78;
  const miolo = new THREE.Mesh(new THREE.CylinderGeometry(raio * 0.22, raio * 0.22, raio * 0.1, 16), chapado(0x2a2e35));
  miolo.rotation.x = Math.PI / 2;
  miolo.position.z = raio * 0.86;
  visual.add(corpo, anel, miolo);
  g.add(sombra(visual), hitbox(new THREE.SphereGeometry(raio, 12, 8)));
  g.userData.visual = visual;
  return g;
}

/** Refém: boneco de blocos azul com as mãos para cima. */
export function criarRefem(raio: number): THREE.Group {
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
  g.add(sombra(visual), hitbox(new THREE.CapsuleGeometry(raio * 0.75, raio * 1.6, 4, 8)));
  g.userData.visual = visual;
  return g;
}

/** Animação leve: o inimigo gira devagar no próprio eixo (o anel continua de frente). */
export function animarModelo(obj: THREE.Object3D, t: number): void {
  const visual = obj.userData.visual as THREE.Object3D | undefined;
  if (visual && visual.children.length === 3) visual.children[0].rotation.z = t * 0.0015;
}
