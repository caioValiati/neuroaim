import * as THREE from 'three';
import { JOGO } from './config';
import { brilho, caixaMadeira, concreto, conteiner, grade, painelMetal, zebrado } from './texturas';

/**
 * Hangar industrial (estilo dos mapas de aim trainer/FPS): concreto, painéis metálicos, passarelas com
 * grade vermelha, vigas no teto, luminárias, caixas, barris e um contêiner.
 *
 * Regra do mapa: nada fica na faixa onde os alvos nascem (até 45° para cada lado, 10 a 18 m à frente),
 * para nenhum objeto esconder um alvo. Tudo vai num grupo "mapa" (usado pelo gerador de dataset do YOLO).
 */
export function criarArena(cena: THREE.Scene): THREE.Group {
  const { largura: L, profundidade: P, altura: H } = JOGO.arena;
  const mapa = new THREE.Group();
  mapa.name = 'mapa';
  cena.add(mapa);
  cena.background = new THREE.Color(0x15181e);
  cena.fog = new THREE.Fog(0x15181e, 34, 85);

  // ---------------------------------------------------------------- materiais
  const aco = new THREE.MeshStandardMaterial({ color: 0x2b3038, metalness: 0.6, roughness: 0.55 });
  const acoClaro = new THREE.MeshStandardMaterial({ color: 0x5a6270, metalness: 0.5, roughness: 0.5 });
  const vermelho = new THREE.MeshStandardMaterial({ color: 0xb8432f, metalness: 0.4, roughness: 0.45, emissive: 0x2a0800, emissiveIntensity: 0.4 });
  const piso = new THREE.MeshStandardMaterial({ map: concreto(11, 11), roughness: 0.82, metalness: 0.05 });
  const parede = new THREE.MeshStandardMaterial({ map: painelMetal(11, 2), roughness: 0.7, metalness: 0.35 });
  const rodape = new THREE.MeshStandardMaterial({ map: painelMetal(11, 1, '#23272f'), roughness: 0.75, metalness: 0.3 });
  const teto = new THREE.MeshStandardMaterial({ color: 0x1a1d23, roughness: 0.9 });
  const passarela = new THREE.MeshStandardMaterial({ map: grade(8, 1), roughness: 0.6, metalness: 0.6 });
  // sobreposições no mesmo plano usam polygonOffset para não "piscar" (z-fighting)
  const faixa = new THREE.MeshStandardMaterial({ map: zebrado(1, 1), roughness: 0.6, polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -2 });

  const caixa = (w: number, h: number, d: number, m: THREE.Material, x: number, y: number, z: number, sombra = true) => {
    const mesh = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), m);
    mesh.position.set(x, y, z);
    mesh.castShadow = sombra;
    mesh.receiveShadow = true;
    mapa.add(mesh);
    return mesh;
  };

  // ---------------------------------------------------------------- piso, teto e paredes
  const chao = new THREE.Mesh(new THREE.PlaneGeometry(L, P), piso);
  chao.rotation.x = -Math.PI / 2;
  chao.receiveShadow = true;
  mapa.add(chao);

  const forro = new THREE.Mesh(new THREE.PlaneGeometry(L, P), teto);
  forro.rotation.x = Math.PI / 2;
  forro.position.y = H;
  mapa.add(forro);

  const paredes: [number, number, number, number][] = [
    [0, -P / 2, 0, L], [0, P / 2, Math.PI, L], [-L / 2, 0, Math.PI / 2, P], [L / 2, 0, -Math.PI / 2, P],
  ];
  for (const [x, z, rot, comp] of paredes) {
    const p = new THREE.Mesh(new THREE.PlaneGeometry(comp, H), parede);
    p.position.set(x, H / 2, z);
    p.rotation.y = rot;
    p.receiveShadow = true;
    mapa.add(p);
    // rodapé mais escuro, 2,5 m, um pouco à frente da parede
    const r = new THREE.Mesh(new THREE.PlaneGeometry(comp, 2.5), rodape);
    const n = new THREE.Vector3(-Math.sin(rot), 0, -Math.cos(rot)).multiplyScalar(-0.06);
    r.position.set(x + n.x, 1.25, z + n.z);
    r.rotation.y = rot;
    mapa.add(r);
  }

  // Colunas de aço junto às paredes
  for (let i = -3; i <= 3; i++) {
    const t = i * (L / 7);
    caixa(0.7, H, 0.7, aco, t, H / 2, -P / 2 + 0.45);
    caixa(0.7, H, 0.7, aco, t, H / 2, P / 2 - 0.45);
    caixa(0.7, H, 0.7, aco, -L / 2 + 0.45, H / 2, t);
    caixa(0.7, H, 0.7, aco, L / 2 - 0.45, H / 2, t);
  }

  // ---------------------------------------------------------------- passarelas com guarda-corpo vermelho
  const hP = 6.5, largP = 2.6;
  const trechos: { x: number; z: number; w: number; d: number; eixo: 'x' | 'z'; borda: number }[] = [
    { x: 0, z: -P / 2 + largP / 2, w: L, d: largP, eixo: 'x', borda: -P / 2 + largP },        // frente
    { x: -L / 2 + largP / 2, z: 0, w: largP, d: P - 2 * largP, eixo: 'z', borda: -L / 2 + largP }, // esquerda
    { x: L / 2 - largP / 2, z: 0, w: largP, d: P - 2 * largP, eixo: 'z', borda: L / 2 - largP },   // direita
  ];
  for (const t of trechos) {
    caixa(t.w, 0.25, t.d, passarela, t.x, hP, t.z);
    caixa(t.eixo === 'x' ? t.w : 0.25, 0.4, t.eixo === 'x' ? 0.25 : t.d, aco, t.eixo === 'x' ? t.x : t.borda, hP - 0.3, t.eixo === 'x' ? t.borda : t.z);
    const comp = t.eixo === 'x' ? t.w : t.d;
    // corrimão superior e intermediário
    for (const y of [hP + 1.1, hP + 0.6]) {
      caixa(t.eixo === 'x' ? comp : 0.08, 0.08, t.eixo === 'x' ? 0.08 : comp, vermelho, t.eixo === 'x' ? t.x : t.borda, y, t.eixo === 'x' ? t.borda : t.z, false);
    }
    for (let s = -comp / 2; s <= comp / 2 + 0.01; s += 2.2) {
      const x = t.eixo === 'x' ? t.x + s : t.borda, z = t.eixo === 'x' ? t.borda : t.z + s;
      caixa(0.1, 1.15, 0.1, vermelho, x, hP + 0.6, z, false);
    }
    // pilares de sustentação a cada ~7 m
    for (let s = -comp / 2 + 3; s <= comp / 2 - 3; s += 7.3) {
      const x = t.eixo === 'x' ? t.x + s : t.borda - Math.sign(t.borda) * 0.2, z = t.eixo === 'x' ? t.borda - Math.sign(t.borda) * 0.2 : t.z + s;
      caixa(0.35, hP, 0.35, aco, x, hP / 2, z);
    }
  }

  // ---------------------------------------------------------------- teto: treliças e luminárias
  for (let z = -P / 2 + 4; z < P / 2; z += 6) caixa(L, 0.5, 0.35, aco, 0, H - 1, z, false);
  for (const x of [-L / 4, 0, L / 4]) caixa(0.35, 0.4, P, acoClaro, x, H - 1.45, 0, false);

  const halo = new THREE.SpriteMaterial({ map: brilho('255,236,200'), color: 0xffffff, transparent: true, depthWrite: false, blending: THREE.AdditiveBlending });
  const lampadaMat = new THREE.MeshStandardMaterial({ color: 0xffffff, emissive: 0xfff1d6, emissiveIntensity: 3 });
  for (const x of [-12, 0, 12]) {
    for (const z of [-12, 0, 12]) {
      const g = new THREE.Group();
      const fio = new THREE.Mesh(new THREE.CylinderGeometry(0.02, 0.02, 2.2), aco);
      fio.position.y = 1.1;
      const cupula = new THREE.Mesh(new THREE.ConeGeometry(0.75, 0.5, 20, 1, true), new THREE.MeshStandardMaterial({ color: 0x30353d, metalness: 0.7, roughness: 0.4, side: THREE.DoubleSide }));
      const lampada = new THREE.Mesh(new THREE.SphereGeometry(0.22, 16, 8), lampadaMat);
      lampada.position.y = -0.15;
      const s = new THREE.Sprite(halo);
      s.scale.set(3, 3, 1);
      s.position.y = -0.2;
      g.add(fio, cupula, lampada, s);
      g.position.set(x, H - 3.4, z);
      mapa.add(g);
    }
  }

  // ---------------------------------------------------------------- janelas altas (parede esquerda clara, como na referência)
  const janelaMat = new THREE.MeshStandardMaterial({ color: 0xdfe8f5, emissive: 0xc8d8f0, emissiveIntensity: 1.1 });
  for (let z = -15; z <= 15; z += 7.5) {
    const j = new THREE.Mesh(new THREE.PlaneGeometry(5.5, 4), janelaMat);
    j.position.set(-L / 2 + 0.08, 11.5, z);
    j.rotation.y = Math.PI / 2;
    mapa.add(j);
  }

  // Faixas de luz laranja na base da parede da frente
  const faixaLuz = new THREE.MeshStandardMaterial({ color: 0xff8a3d, emissive: 0xff6a1a, emissiveIntensity: 2.2 });
  for (let x = -18; x <= 18; x += 6) caixa(3.2, 0.12, 0.12, faixaLuz, x, 0.35, -P / 2 + 0.2, false);

  // ---------------------------------------------------------------- área do jogador (zebrado no chão)
  const area = JOGO.movimento.area;
  const bordas: [number, number, number, number][] = [
    [(area.xMin + area.xMax) / 2, area.zMin - 0.2, area.xMax - area.xMin + 0.8, 0.4],
    [(area.xMin + area.xMax) / 2, area.zMax + 0.2, area.xMax - area.xMin + 0.8, 0.4],
    [area.xMin - 0.2, (area.zMin + area.zMax) / 2, 0.4, area.zMax - area.zMin],
    [area.xMax + 0.2, (area.zMin + area.zMax) / 2, 0.4, area.zMax - area.zMin],
  ];
  for (const [x, z, w, d] of bordas) {
    const m = faixa.clone();
    m.map = zebrado(Math.max(w, d) / 1.2, 1);
    m.map.rotation = w >= d ? 0 : Math.PI / 2;
    const f = new THREE.Mesh(new THREE.PlaneGeometry(w, d), m);
    f.rotation.x = -Math.PI / 2;
    f.position.set(x, 0.01, z);
    f.receiveShadow = true;
    mapa.add(f);
  }

  // ---------------------------------------------------------------- objetos (fora da faixa dos alvos)
  const madeira = new THREE.MeshStandardMaterial({ map: caixaMadeira(), roughness: 0.85 });
  const pilhas: [number, number, number][] = [[-17, 0, -12], [-16, 0, -14.4], [17.5, 0, -13], [-15, 0, 9], [-12.5, 0, 11], [9, 0, 12], [15, 0, 15]];
  for (const [x, , z] of pilhas) {
    caixa(1.6, 1.6, 1.6, madeira, x, 0.8, z);
    if ((x + z) % 2 === 0) caixa(1.6, 1.6, 1.6, madeira, x + 0.2, 2.4, z - 0.1);
  }
  const barrilMat = [0xa8342a, 0x2f5fa8, 0x3c7a3a].map((c) => new THREE.MeshStandardMaterial({ color: c, metalness: 0.4, roughness: 0.5 }));
  const barris: [number, number][] = [[18.5, -9], [19.4, -10.2], [18.2, -10.8], [-19, 4], [-18.2, 5.1], [6, 16], [7, 16.6]];
  barris.forEach(([x, z], i) => {
    const b = new THREE.Mesh(new THREE.CylinderGeometry(0.45, 0.45, 1.25, 20), barrilMat[i % 3]);
    b.position.set(x, 0.625, z);
    b.castShadow = b.receiveShadow = true;
    mapa.add(b);
  });
  // contêiner na parede direita, atrás do jogador
  const cont = new THREE.Mesh(new THREE.BoxGeometry(2.6, 2.7, 9),
    [conteiner('#8c2f24'), conteiner('#8c2f24'), conteiner('#6e251c', 3, 1), conteiner('#6e251c', 3, 1), conteiner('#8c2f24'), conteiner('#8c2f24')]
      .map((t) => new THREE.MeshStandardMaterial({ map: t, metalness: 0.45, roughness: 0.55 })));
  cont.position.set(L / 2 - 4.5, 1.35, 9);
  cont.castShadow = cont.receiveShadow = true;
  mapa.add(cont);
  // tubulações na parede da frente, acima da passarela
  for (const [y, r] of [[9.5, 0.25], [10.3, 0.18]] as const) {
    const tubo = new THREE.Mesh(new THREE.CylinderGeometry(r, r, L, 16), acoClaro);
    tubo.rotation.z = Math.PI / 2;
    tubo.position.set(0, y, -P / 2 + 0.5);
    mapa.add(tubo);
  }

  // ---------------------------------------------------------------- iluminação
  cena.add(new THREE.HemisphereLight(0xbfcbe0, 0x3a342e, 1.3));
  const sol = new THREE.DirectionalLight(0xfff2e0, 1.6);
  sol.position.set(-10, 20, 6);
  sol.castShadow = true;
  sol.shadow.mapSize.set(2048, 2048);
  Object.assign(sol.shadow.camera, { left: -24, right: 24, top: 24, bottom: -24, near: 1, far: 60 });
  sol.shadow.bias = -0.0005;
  cena.add(sol);
  for (const [x, z] of [[-12, -12], [12, -12], [0, 0], [0, 12]] as const) {
    const p = new THREE.PointLight(0xffe7c4, 90, 28, 2);
    p.position.set(x, H - 3.8, z);
    cena.add(p);
  }
  const vermelha = new THREE.PointLight(0xff3a20, 45, 22, 2);
  vermelha.position.set(-15, 4, -18);
  cena.add(vermelha);
  const vermelha2 = vermelha.clone();
  vermelha2.position.set(16, 8, -19);
  cena.add(vermelha2);
  return mapa;
}
