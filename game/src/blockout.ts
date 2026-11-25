import * as THREE from 'three';

/**
 * Material de "blockout" (protótipo de mapa, como nos editores de jogos): cor chapada com uma grade
 * desenhada no shader a partir da posição no MUNDO. Linhas finas a cada 1 m e mais fortes a cada 4 m,
 * alinhadas em qualquer superfície e tamanho, sem textura nenhuma.
 */
export interface OpcoesBlockout {
  linha?: number;          // cor das linhas (padrão: a própria cor, mais escura)
  forca?: number;          // 0 = sem grade, 1 = grade bem marcada
  rugosidade?: number;
}

export function materialBlockout(cor: number, o: OpcoesBlockout = {}): THREE.MeshStandardMaterial {
  const base = new THREE.Color(cor);
  const linha = o.linha !== undefined ? new THREE.Color(o.linha) : base.clone().multiplyScalar(0.72);
  const m = new THREE.MeshStandardMaterial({ color: base, roughness: o.rugosidade ?? 0.92, metalness: 0 });
  const forca = o.forca ?? 1;
  m.onBeforeCompile = (sh) => {
    sh.uniforms.uLinha = { value: linha };
    sh.uniforms.uForca = { value: forca };
    sh.vertexShader = sh.vertexShader
      .replace('#include <common>', '#include <common>\nvarying vec3 vMundo;\nvarying vec3 vNormalMundo;')
      .replace('#include <project_vertex>', `#include <project_vertex>
        vMundo = (modelMatrix * vec4(transformed, 1.0)).xyz;
        vNormalMundo = normalize(mat3(modelMatrix) * objectNormal);`);
    sh.fragmentShader = sh.fragmentShader
      .replace('#include <common>', `#include <common>
        varying vec3 vMundo;
        varying vec3 vNormalMundo;
        uniform vec3 uLinha;
        uniform float uForca;
        float linhaGrade(vec2 p, float largura) {
          vec2 d = fwidth(p);
          vec2 g = abs(fract(p - 0.5) - 0.5) / max(d, vec2(1e-4));
          return 1.0 - min(min(g.x, g.y) / largura, 1.0);
        }`)
      .replace('#include <color_fragment>', `#include <color_fragment>
        vec3 an = abs(vNormalMundo);
        vec2 uv = an.y > max(an.x, an.z) ? vMundo.xz : (an.x > an.z ? vMundo.zy : vMundo.xy);
        float fina = linhaGrade(uv, 1.0) * 0.35;
        float grossa = linhaGrade(uv / 4.0, 1.6) * 0.8;
        diffuseColor.rgb = mix(diffuseColor.rgb, uLinha, max(fina, grossa) * uForca);`);
  };
  m.customProgramCacheKey = () => `blockout-${forca}`;
  return m;
}

/** Material chapado sem grade (detalhes pequenos, alvos e arma). */
export function chapado(cor: number, o: { emissivo?: number; rugosidade?: number; plano?: boolean } = {}): THREE.MeshStandardMaterial {
  return new THREE.MeshStandardMaterial({
    color: cor, roughness: o.rugosidade ?? 0.8, metalness: 0, flatShading: o.plano ?? false,
    emissive: o.emissivo ?? 0x000000, emissiveIntensity: o.emissivo ? 0.35 : 0,
  });
}

/** Halo radial para o clarão do tiro (único sprite do jogo). */
export function brilho(cor = '255,200,120'): THREE.CanvasTexture {
  const c = document.createElement('canvas');
  c.width = c.height = 128;
  const g = c.getContext('2d')!;
  const grad = g.createRadialGradient(64, 64, 0, 64, 64, 64);
  grad.addColorStop(0, `rgba(${cor},1)`);
  grad.addColorStop(0.25, `rgba(${cor},.55)`);
  grad.addColorStop(1, `rgba(${cor},0)`);
  g.fillStyle = grad;
  g.fillRect(0, 0, 128, 128);
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  return t;
}
