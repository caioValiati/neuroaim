import * as THREE from 'three';
import { materialBlockout } from './blockout';
import { JOGO } from './config';

/**
 * Mapa em estilo blockout (protótipo de nível de FPS): volumes simples, grade de 1 m / 4 m,
 * paleta neutra com um único destaque amarelo. Sem teto, luz suave do céu e uma luz de sol com sombra.
 *
 * Regra do mapa: nada fica na faixa onde os alvos nascem (até ~50° para cada lado e 18,5 m à frente),
 * para nenhum objeto esconder um alvo. Tudo vai num grupo "mapa" (usado pelo gerador de dataset do YOLO).
 */
const COR = {
  ceu: 0xdde2e8,
  piso: 0x9097a0,
  parede: 0xc3c8cf,
  estrutura: 0xa9afb7,
  escuro: 0x40464f,
  destaque: 0xe2b443,
};

export function criarArena(cena: THREE.Scene): THREE.Group {
  const { largura: L, profundidade: P, altura: H } = JOGO.arena;
  const mapa = new THREE.Group();
  mapa.name = 'mapa';
  cena.add(mapa);
  cena.background = new THREE.Color(COR.ceu);
  cena.fog = new THREE.Fog(COR.ceu, 48, 120);

  const piso = materialBlockout(COR.piso, { linha: 0x6f757e });
  const parede = materialBlockout(COR.parede, { linha: 0x9ea4ad });
  const estrutura = materialBlockout(COR.estrutura, { linha: 0x858b94 });
  const escuro = materialBlockout(COR.escuro, { forca: 0.4, linha: 0x2c3138 });
  const destaque = materialBlockout(COR.destaque, { linha: 0xb8902e, forca: 0.7 });

  const bloco = (w: number, h: number, d: number, m: THREE.Material, x: number, y: number, z: number) => {
    const mesh = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), m);
    mesh.position.set(x, y + h / 2, z);       // y = base do bloco
    mesh.castShadow = mesh.receiveShadow = true;
    mapa.add(mesh);
    return mesh;
  };

  // ---------------------------------------------------------------- piso e paredes
  const chao = new THREE.Mesh(new THREE.PlaneGeometry(L, P), piso);
  chao.rotation.x = -Math.PI / 2;
  chao.receiveShadow = true;
  mapa.add(chao);
  const e = 1;                                  // espessura das paredes
  bloco(L + 2 * e, H, e, parede, 0, 0, -P / 2 - e / 2);
  bloco(L + 2 * e, H, e, parede, 0, 0, P / 2 + e / 2);
  bloco(e, H, P, parede, -L / 2 - e / 2, 0, 0);
  bloco(e, H, P, parede, L / 2 + e / 2, 0, 0);
  // rodapé escuro: dá leitura de escala e separa piso de parede
  bloco(L, 0.3, 0.12, escuro, 0, 0, -P / 2 + 0.06);
  bloco(0.12, 0.3, P, escuro, -L / 2 + 0.06, 0, 0);
  bloco(0.12, 0.3, P, escuro, L / 2 - 0.06, 0, 0);
  bloco(L, 0.3, 0.12, escuro, 0, 0, P / 2 - 0.06);

  // ---------------------------------------------------------------- frente (atrás dos alvos, a mais de 20 m)
  // fachada: duas torres, uma marquise e duas portas (recuos escuros)
  bloco(6, H + 4, 3, estrutura, -16, 0, -P / 2 + 1.5);
  bloco(6, H + 4, 3, estrutura, 16, 0, -P / 2 + 1.5);
  bloco(20, 0.6, 2, estrutura, 0, 5.2, -P / 2 + 1);
  for (const x of [-7, 7]) {
    bloco(3.2, 4.2, 0.4, escuro, x, 0, -P / 2 + 0.2);
    bloco(3.8, 0.35, 0.8, destaque, x, 4.2, -P / 2 + 0.4);
  }
  bloco(1.2, 2.4, 1.2, destaque, -2.2, 0, -P / 2 + 0.9);
  bloco(1.2, 1.2, 1.2, estrutura, -0.8, 0, -P / 2 + 0.9);

  // ---------------------------------------------------------------- lado esquerdo: plataforma com escada
  const hPlat = 3;
  bloco(5, hPlat, 18, estrutura, -L / 2 + 2.5, 0, -4);
  bloco(5, 0.25, 18, destaque, -L / 2 + 2.5, hPlat, -4);   // borda amarela da plataforma
  for (let i = 0; i < 6; i++) {                             // degraus descendo para trás do jogador
    const h = hPlat - (i + 1) * (hPlat / 6);
    if (h > 0.01) bloco(5, h, 1, estrutura, -L / 2 + 2.5, 0, 5.5 + i);
  }
  bloco(0.4, 1, 18, parede, -L / 2 + 4.8, hPlat, -4);       // mureta
  for (const z of [-11, -4, 3]) bloco(1, H - hPlat, 1, estrutura, -L / 2 + 0.5, hPlat, z);

  // ---------------------------------------------------------------- lado direito: pilhas de caixas
  const caixas: [number, number, number, number, THREE.Material][] = [
    [19.5, 0, -12, 2, estrutura], [19.5, 2, -12, 2, destaque], [17.3, 0, -11.2, 2, estrutura],
    [19.8, 0, -8.6, 1.4, estrutura], [19.4, 0, 6, 2, estrutura], [17.6, 0, 7.4, 1.4, destaque],
    [19.6, 2, 6, 1.4, estrutura],
  ];
  for (const [x, y, z, t, m] of caixas) bloco(t, t, t, m, x, y, z);
  bloco(1, H, 1, estrutura, L / 2 - 0.5, 0, -2);
  bloco(1, H, 1, estrutura, L / 2 - 0.5, 14, 0);

  // ---------------------------------------------------------------- atrás do jogador: coberturas e rampa
  for (const x of [-9, -3, 3, 9]) bloco(3.4, 1.1, 0.8, estrutura, x, 0, 9);
  bloco(14, 2.5, 7, estrutura, 0, 0, P / 2 - 3.5);
  bloco(14, 0.2, 0.6, destaque, 0, 2.5, P / 2 - 6.7);
  const rampa = new THREE.Mesh(new THREE.BoxGeometry(5, 0.4, 7), estrutura);   // sobe de lado até a plataforma
  rampa.rotation.z = -Math.atan2(2.3, 5);
  rampa.position.set(9.4, 1.05, P / 2 - 3.5);
  rampa.castShadow = rampa.receiveShadow = true;
  mapa.add(rampa);

  // ---------------------------------------------------------------- área do jogador: contorno pintado no chão
  const A = JOGO.movimento.area;
  const tinta = new THREE.MeshStandardMaterial({ color: 0xf2f4f7, roughness: 0.9, polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -2 });
  const faixa = (w: number, d: number, x: number, z: number) => {
    const f = new THREE.Mesh(new THREE.PlaneGeometry(w, d), tinta);
    f.rotation.x = -Math.PI / 2;
    f.position.set(x, 0.005, z);
    f.receiveShadow = true;
    mapa.add(f);
  };
  const lw = 0.12;
  faixa(A.xMax - A.xMin + lw, lw, (A.xMin + A.xMax) / 2, A.zMin);
  faixa(A.xMax - A.xMin + lw, lw, (A.xMin + A.xMax) / 2, A.zMax);
  faixa(lw, A.zMax - A.zMin, A.xMin, (A.zMin + A.zMax) / 2);
  faixa(lw, A.zMax - A.zMin, A.xMax, (A.zMin + A.zMax) / 2);
  faixa(0.6, lw, 0, 0);                                     // cruz no ponto de partida (ranqueada)
  faixa(lw, 0.6, 0, 0);

  // ---------------------------------------------------------------- luz
  cena.add(new THREE.HemisphereLight(0xf3f6fa, 0x7d776c, 1.9));
  const sol = new THREE.DirectionalLight(0xffffff, 2.1);
  sol.position.set(-14, 26, 12);
  sol.castShadow = true;
  sol.shadow.mapSize.set(2048, 2048);
  Object.assign(sol.shadow.camera, { left: -26, right: 26, top: 26, bottom: -26, near: 1, far: 70 });
  sol.shadow.bias = -0.0004;
  sol.shadow.normalBias = 0.02;
  cena.add(sol);
  return mapa;
}
