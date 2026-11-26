import * as THREE from 'three';
import { materialBlockout } from './blockout';
import { JOGO } from './config';

/**
 * Mapa em estilo blockout (protótipo de nível de FPS): volumes simples, grade de 1 m / 4 m,
 * paleta escura e neutra para o alvo ciano se destacar. Sem teto, luz suave do céu e uma luz de sol com sombra.
 *
 * Regra do mapa: nada fica na faixa onde os alvos nascem (até ~50° para cada lado e 18,5 m à frente),
 * para nenhum objeto esconder um alvo. Tudo vai num grupo "mapa" (usado pelo gerador de dataset do YOLO).
 */
// Paleta escura e neutra (como nos aim trainers): o alvo ciano é a única cor forte na tela.
const COR = {
  ceu: 0x232830,
  piso: 0x353b44,
  parede: 0x434a54,
  estrutura: 0x4d5560,
  escuro: 0x1f232a,
  destaque: 0x8a7440,
};

export function criarArena(cena: THREE.Scene): THREE.Group {
  const { largura: L, profundidade: P, altura: H } = JOGO.arena;
  const mapa = new THREE.Group();
  mapa.name = 'mapa';
  cena.add(mapa);
  cena.background = new THREE.Color(COR.ceu);
  cena.fog = new THREE.Fog(COR.ceu, 40, 110);

  const piso = materialBlockout(COR.piso, { linha: 0x2a2f37, forca: 0.8 });
  const parede = materialBlockout(COR.parede, { linha: 0x383e47, forca: 0.7 });
  const estrutura = materialBlockout(COR.estrutura, { linha: 0x414852, forca: 0.7 });
  const escuro = materialBlockout(COR.escuro, { forca: 0.4, linha: 0x181b20 });
  const destaque = materialBlockout(COR.destaque, { linha: 0x6b5a32, forca: 0.5 });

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

  // ---------------------------------------------------------------- luz
  cena.add(new THREE.HemisphereLight(0xdfe6ef, 0x3a3f46, 2.2));
  const sol = new THREE.DirectionalLight(0xffffff, 1.1);   // sol fraco: sombra suave, sem brilho competindo com o alvo
  sol.position.set(-14, 26, 12);
  sol.castShadow = true;
  sol.shadow.mapSize.set(2048, 2048);
  Object.assign(sol.shadow.camera, { left: -26, right: 26, top: 26, bottom: -26, near: 1, far: 70 });
  sol.shadow.bias = -0.0004;
  sol.shadow.normalBias = 0.02;
  cena.add(sol);
  return mapa;
}
