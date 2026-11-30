import * as THREE from 'three';

/**
 * Vitrine do menu: mostra a arma escolhida girando devagar num canvas pequeno (renderer próprio).
 * Só desenha enquanto o canvas está visível, para não gastar GPU durante a partida.
 */
export class Vitrine {
  private renderer: THREE.WebGLRenderer;
  private cena = new THREE.Scene();
  private camera = new THREE.PerspectiveCamera(30, 1, 0.01, 20);
  private pivo = new THREE.Group();

  constructor(private canvas: HTMLCanvasElement) {
    this.renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true });
    this.renderer.setPixelRatio(Math.min(2, window.devicePixelRatio));
    this.renderer.outputColorSpace = THREE.SRGBColorSpace;
    this.renderer.toneMapping = THREE.NeutralToneMapping;
    this.cena.add(new THREE.HemisphereLight(0xf3f6fa, 0x3a3f48, 2.2));
    const luz = new THREE.DirectionalLight(0xffffff, 2.2);
    luz.position.set(1, 2, 2);
    this.cena.add(luz, this.pivo);
    const loop = () => {
      requestAnimationFrame(loop);
      if (!this.canvas.offsetParent) return;                  // menu escondido: não desenha
      this.ajustarTamanho();
      this.pivo.rotation.y += 0.008;
      this.renderer.render(this.cena, this.camera);
    };
    requestAnimationFrame(loop);
  }

  mostrar(obj: THREE.Object3D): void {
    this.pivo.clear();
    if (!obj.children.length && !(obj as THREE.Mesh).isMesh) return;      // "sem arma": vitrine vazia
    const caixa = new THREE.Box3().setFromObject(obj);
    const centro = caixa.getCenter(new THREE.Vector3());
    const tam = caixa.getSize(new THREE.Vector3());
    obj.position.sub(centro);                                 // gira em torno do centro da arma
    this.pivo.add(obj);
    this.pivo.rotation.set(0.12, -Math.PI / 2, 0);            // começa de perfil
    const maior = Math.max(tam.x, tam.y, tam.z);
    this.camera.position.set(0, maior * 0.25, maior * 2.1);
    this.camera.lookAt(0, 0, 0);
  }

  private ajustarTamanho(): void {
    const w = this.canvas.clientWidth, h = this.canvas.clientHeight;
    if (this.canvas.width !== Math.round(w * this.renderer.getPixelRatio())) {
      this.renderer.setSize(w, h, false);
      this.camera.aspect = w / h;
      this.camera.updateProjectionMatrix();
    }
  }
}
