import * as THREE from 'three';

/**
 * Modelos 3D feitos em código (sem arquivos externos).
 * Cada modelo tem uma "hitbox" invisível com o raio de jogo, para o acerto ser justo
 * independentemente dos detalhes visuais. As partes visuais ficam em userData.visual
 * (usadas para calcular a caixa 2D do YOLO).
 */

const hitboxMat = new THREE.MeshBasicMaterial({ transparent: true, opacity: 0, depthWrite: false });

function hitbox(geo: THREE.BufferGeometry): THREE.Mesh {
  const m = new THREE.Mesh(geo, hitboxMat);
  m.userData.hitbox = true;
  return m;
}

/** Drone inimigo: blindagem vermelha, "olho" amarelo, anel de energia e dois rotores. */
export function criarDrone(raio: number): THREE.Group {
  const g = new THREE.Group();
  const visual = new THREE.Group();
  const metal = new THREE.MeshStandardMaterial({ color: 0x6b7385, metalness: 0.55, roughness: 0.4 });
  const blindagem = new THREE.MeshStandardMaterial({ color: 0xd8323a, emissive: 0x5a0808, emissiveIntensity: 0.6, metalness: 0.3, roughness: 0.45 });
  const vermelho = new THREE.MeshStandardMaterial({ color: 0xffe08a, emissive: 0xffb020, emissiveIntensity: 1.4 });
  const laranja = new THREE.MeshBasicMaterial({ color: 0xff7a1a });

  const corpo = new THREE.Mesh(new THREE.SphereGeometry(raio * 0.85, 24, 16), blindagem);
  const olho = new THREE.Mesh(new THREE.SphereGeometry(raio * 0.32, 20, 12), vermelho);
  olho.position.z = raio * 0.66;            // o grupo usa lookAt(jogador): +Z aponta para o jogador
  const aro = new THREE.Mesh(new THREE.TorusGeometry(raio * 0.36, raio * 0.05, 8, 24), metal);
  aro.position.z = raio * 0.72;
  const anel = new THREE.Mesh(new THREE.TorusGeometry(raio * 0.98, raio * 0.06, 8, 48), laranja);
  anel.rotation.x = Math.PI / 2;

  for (const lado of [-1, 1]) {
    const braco = new THREE.Mesh(new THREE.BoxGeometry(raio * 0.7, raio * 0.1, raio * 0.14), metal);
    braco.position.set(lado * raio * 1.05, raio * 0.15, 0);
    const rotor = new THREE.Mesh(new THREE.CylinderGeometry(raio * 0.42, raio * 0.42, raio * 0.05, 20), new THREE.MeshStandardMaterial({ color: 0x9aa6b8, metalness: 0.4, roughness: 0.5, transparent: true, opacity: 0.55 }));
    rotor.position.set(lado * raio * 1.4, raio * 0.25, 0);
    rotor.userData.gira = lado;
    visual.add(braco, rotor);
  }
  const antena = new THREE.Mesh(new THREE.CylinderGeometry(raio * 0.03, raio * 0.03, raio * 0.5, 6), metal);
  antena.position.y = raio * 0.95;
  const ponta = new THREE.Mesh(new THREE.SphereGeometry(raio * 0.08, 8, 6), vermelho);
  ponta.position.y = raio * 1.2;

  visual.add(corpo, olho, aro, anel, antena, ponta);
  g.add(visual, hitbox(new THREE.SphereGeometry(raio, 12, 8)));
  g.userData.visual = visual;
  return g;
}

/** Refém: figura humana em azul e branco com as mãos para cima e uma base holográfica. */
export function criarRefem(raio: number): THREE.Group {
  const g = new THREE.Group();
  const visual = new THREE.Group();
  const h = raio * 2.6;                       // altura total da figura
  const pele = new THREE.MeshStandardMaterial({ color: 0xf1c7a1, roughness: 0.8 });
  const camisa = new THREE.MeshStandardMaterial({ color: 0x2f8cff, emissive: 0x0b3a99, emissiveIntensity: 0.35, roughness: 0.6 });
  const calca = new THREE.MeshStandardMaterial({ color: 0xe9eef7, roughness: 0.7 });
  const r = h / 12;                           // unidade de proporção

  const cabeca = new THREE.Mesh(new THREE.SphereGeometry(r * 1.05, 16, 12), pele);
  cabeca.position.y = r * 4.9;
  const tronco = new THREE.Mesh(new THREE.CapsuleGeometry(r * 1.15, r * 2.2, 4, 12), camisa);
  tronco.position.y = r * 2.4;
  visual.add(cabeca, tronco);

  for (const lado of [-1, 1]) {
    const braco = new THREE.Mesh(new THREE.CapsuleGeometry(r * 0.38, r * 2.4, 4, 8), camisa);
    braco.position.set(lado * r * 1.75, r * 4.6, 0);
    braco.rotation.z = lado * -0.35;          // mãos para cima
    const mao = new THREE.Mesh(new THREE.SphereGeometry(r * 0.45, 10, 8), pele);
    mao.position.set(lado * r * 2.25, r * 6.0, 0);
    const perna = new THREE.Mesh(new THREE.CapsuleGeometry(r * 0.48, r * 2.2, 4, 8), calca);
    perna.position.set(lado * r * 0.6, r * -0.6, 0);
    visual.add(braco, mao, perna);
  }
  const base = new THREE.Mesh(
    new THREE.TorusGeometry(r * 2.2, r * 0.12, 6, 32),
    new THREE.MeshBasicMaterial({ color: 0x7fd8ff }),
  );
  base.rotation.x = Math.PI / 2;
  base.position.y = r * -2.2;
  visual.add(base);
  visual.position.y = -r * 1.6;               // centraliza a figura no ponto do alvo

  g.add(visual, hitbox(new THREE.CapsuleGeometry(raio * 0.75, raio * 1.6, 4, 8)));
  g.userData.visual = visual;
  return g;
}

/** Anima detalhes (rotores do drone). */
export function animarModelo(obj: THREE.Object3D, t: number): void {
  const visual = obj.userData.visual as THREE.Object3D | undefined;
  visual?.children.forEach((c) => {
    if (c.userData.gira) c.rotation.y = t * 0.03 * c.userData.gira;
  });
}
