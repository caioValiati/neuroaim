import * as THREE from 'three';
import { JOGO } from './config';

/** Monta a arena: piso com grade, paredes, colunas para dar profundidade e iluminação. */
export function criarArena(cena: THREE.Scene): void {
  const { largura: L, profundidade: P, altura: H } = JOGO.arena;
  cena.background = new THREE.Color(0x121a28);
  cena.fog = new THREE.Fog(0x121a28, 30, 70);

  cena.add(new THREE.HemisphereLight(0xc4d4ff, 0x2a3242, 1.6));
  cena.add(new THREE.AmbientLight(0xffffff, 0.35));
  const sol = new THREE.DirectionalLight(0xffffff, 2.0);
  sol.position.set(6, 14, 4);
  cena.add(sol);

  // Piso
  const piso = new THREE.Mesh(
    new THREE.PlaneGeometry(L, P),
    new THREE.MeshStandardMaterial({ color: 0x252e40, roughness: 0.95 }),
  );
  piso.rotation.x = -Math.PI / 2;
  cena.add(piso);
  const grade = new THREE.GridHelper(L, L, 0x3b4d6b, 0x2c3a52);
  grade.position.y = 0.01;
  cena.add(grade);

  // Paredes (caixa vista por dentro)
  const paredes = new THREE.Mesh(
    new THREE.BoxGeometry(L, H, P),
    new THREE.MeshStandardMaterial({ color: 0x2f3b55, roughness: 0.9, side: THREE.BackSide }),
  );
  paredes.position.y = H / 2;
  cena.add(paredes);

  // Faixa de luz na base das paredes (referência visual de horizonte)
  const faixaMat = new THREE.MeshBasicMaterial({ color: 0x00e5a0 });
  for (const [x, z, rot, comp] of [
    [0, -P / 2 + 0.02, 0, L], [0, P / 2 - 0.02, Math.PI, L],
    [-L / 2 + 0.02, 0, Math.PI / 2, P], [L / 2 - 0.02, 0, -Math.PI / 2, P],
  ] as const) {
    const faixa = new THREE.Mesh(new THREE.PlaneGeometry(comp, 0.06), faixaMat);
    faixa.position.set(x, 0.5, z);
    faixa.rotation.y = rot;
    cena.add(faixa);
  }

  // Colunas e caixas: dão noção de distância sem bloquear os alvos (ficam fora da área de spawn)
  const colMat = new THREE.MeshStandardMaterial({ color: 0x3a4762, roughness: 0.7, metalness: 0.2 });
  for (const [x, z] of [[-14, -14], [14, -14], [-14, 10], [14, 10]] as const) {
    const col = new THREE.Mesh(new THREE.BoxGeometry(1.2, H, 1.2), colMat);
    col.position.set(x, H / 2, z);
    cena.add(col);
  }
  const caixaMat = new THREE.MeshStandardMaterial({ color: 0x4a5873, roughness: 0.8 });
  for (const [x, z, s] of [[-6, 6, 1.4], [7, 5, 1.1], [-17, -3, 1.6], [17, -6, 1.3]] as const) {
    const caixa = new THREE.Mesh(new THREE.BoxGeometry(s, s, s), caixaMat);
    caixa.position.set(x, s / 2, z);
    cena.add(caixa);
  }
}
