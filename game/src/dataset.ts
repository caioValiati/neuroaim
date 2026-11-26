import * as THREE from 'three';
import type { Alvos } from './alvos';
import type { Arma } from './arma';
import { DEG, direcao } from './angulos';
import { JOGO, type Classe } from './config';
import { CEN, celulaGrade, N_CELULAS } from './cenarios';
import { criarRng, entre } from './rng';

export interface Quadro {
  imagem: string;                 // data URL JPEG
  rotulos: string[];              // linhas no formato YOLO: "classe cx cy w h" (normalizado)
  caixas: { classe: Classe; x1: number; y1: number; x2: number; y2: number; vis: number }[];
}

const CLASSE_ID: Record<Classe, number> = { inimigo: 0, refem: 1 };
// Limites úteis da arena (com folga para o alvo não encostar nas paredes, no piso ou no teto)
const LIM = { x: JOGO.arena.largura / 2 - 1.5, z: JOGO.arena.profundidade / 2 - 1.5, y: JOGO.arena.altura - 1 };

/**
 * Gera um quadro aleatório (determinístico pela seed) com 0 a 3 alvos (esferas, às vezes acesas, e reféns) e devolve a imagem
 * e as anotações. O jogo sabe onde está cada alvo, então as caixas são exatas.
 */
export function gerarQuadro(o: {
  seed: number; renderer: THREE.WebGLRenderer; cena: THREE.Scene;
  camera: THREE.PerspectiveCamera; alvos: Alvos; fovH: number; arma?: Arma;
}): Quadro {
  const rng = criarRng(o.seed);
  const { renderer, camera, alvos } = o;
  alvos.limpar();

  // Câmera em uma direção qualquer da área de jogo
  const yawCam = entre(rng, -70, 70);
  const pitchCam = entre(rng, -10, 18);
  camera.rotation.set(pitchCam * DEG, yawCam * DEG, 0);
  camera.updateMatrixWorld();

  // Quantidade de alvos: 10% vazio, 35% um, 25% dois, 30% três (fase da grade)
  const r = rng();
  const n = r < 0.1 ? 0 : r < 0.45 ? 1 : r < 0.7 ? 2 : 3;
  // 30% dos quadros imitam a grade: casas da parede à frente, com a câmera perto do centro
  const grade = rng() < 0.3;
  if (grade) {
    camera.rotation.set(entre(rng, -4, 12) * DEG, entre(rng, -15, 15) * DEG, 0);
    camera.updateMatrixWorld();
  }
  const meiaH = o.fovH / 2, meiaV = camera.fov / 2;
  const olho = camera.position;
  const cenario = [o.cena.getObjectByName('mapa')!];             // só o mapa bloqueia a visão (alvos e luzes ficam de fora)
  const ray = new THREE.Raycaster();
  ray.camera = camera;                                            // sprites (halos das luminárias) exigem a câmera
  for (let i = 0; i < n; i++) {
    const classe: Classe = grade || rng() < 0.8 ? 'inimigo' : 'refem';
    const raio = classe === 'inimigo' ? entre(rng, 0.33, 0.46) : undefined;   // tamanhos das 3 fases
    const aceso = rng() < 0.25;                                                 // rastreio: esfera acesa
    if (grade) {
      const p = celulaGrade(Math.floor(rng() * N_CELULAS));
      alvos.acender(alvos.criar('inimigo', p.yaw, p.pitch, p.dist, 0, { raio: CEN.grade.raio }), aceso);
      continue;
    }
    // Sorteia até achar uma posição dentro da arena e sem nada do cenário na frente
    for (let tentativa = 0; tentativa < 30; tentativa++) {
      const yaw = yawCam + entre(rng, -meiaH - 4, meiaH + 4);     // alguns ficam cortados na borda
      const pitch = pitchCam + entre(rng, -meiaV, meiaV);
      const dist = entre(rng, 6, 18);
      const dir = direcao(yaw, pitch);
      const pos = dir.clone().multiplyScalar(dist).add(olho);
      const dentro = Math.abs(pos.x) < LIM.x && Math.abs(pos.z) < LIM.z && pos.y > 0.8 && pos.y < LIM.y;
      if (!dentro) continue;
      ray.set(olho, dir);
      ray.far = dist;
      if (ray.intersectObjects(cenario, true).length) continue;   // coluna/caixa na frente
      alvos.acender(alvos.criar(classe, yaw, pitch, dist, 0, { raio }), aceso);
      break;
    }
  }
  alvos.atualizar(entre(rng, 200, 5000));                           // escala cheia (fim da animação de entrada)

  renderer.clear();
  renderer.render(o.cena, camera);
  if (o.arma && rng() < 0.85) {                                    // o bot vê a arma na tela durante o jogo
    o.arma.atualizar(entre(rng, 0, 0.3), yawCam + entre(rng, -2, 2), pitchCam + entre(rng, -2, 2));
    if (rng() < 0.15) o.arma.disparar();
    o.arma.desenhar(renderer);
  }
  const canvas = renderer.domElement;
  const imagem = canvas.toDataURL('image/jpeg', 0.9);              // mesma tarefa do render: buffer ainda válido

  const w = canvas.width, h = canvas.height;
  const caixas = alvos.caixas2D(camera, w, h).filter((c) => c.vis >= 0.3 && c.x2 - c.x1 >= 4 && c.y2 - c.y1 >= 4);
  const rotulos = caixas.map((c) => {
    const cx = (c.x1 + c.x2) / 2 / w, cy = (c.y1 + c.y2) / 2 / h;
    return `${CLASSE_ID[c.classe]} ${cx.toFixed(6)} ${cy.toFixed(6)} ${((c.x2 - c.x1) / w).toFixed(6)} ${((c.y2 - c.y1) / h).toFixed(6)}`;
  });
  return { imagem, rotulos, caixas };
}
