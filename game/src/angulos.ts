import * as THREE from 'three';

export const DEG = Math.PI / 180;

/** Normaliza graus para [-180, 180). */
export const wrap180 = (a: number) => ((((a + 180) % 360) + 360) % 360) - 180;

/**
 * Direção a partir de yaw/pitch em graus, na convenção da câmera do Three.js:
 * yaw 0 olha para -Z, yaw positivo gira para a esquerda, pitch positivo olha para cima.
 */
export function direcao(yaw: number, pitch: number, alvo = new THREE.Vector3()): THREE.Vector3 {
  const y = yaw * DEG, p = pitch * DEG;
  return alvo.set(-Math.sin(y) * Math.cos(p), Math.sin(p), -Math.cos(y) * Math.cos(p));
}

/** Yaw/pitch (graus) de um ponto visto a partir da origem do olho. */
export function anguloDe(ponto: THREE.Vector3, olho: THREE.Vector3): { yaw: number; pitch: number; dist: number } {
  const d = ponto.clone().sub(olho);
  const dist = d.length();
  const pitch = Math.asin(d.y / dist) / DEG;
  const yaw = Math.atan2(-d.x, -d.z) / DEG;
  return { yaw, pitch, dist };
}
