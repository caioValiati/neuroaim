// Copia os binários WASM do ONNX Runtime Web para public/ort (o jogo funciona offline no estande).
import fs from 'fs';
import path from 'path';
const origem = path.resolve('node_modules/onnxruntime-web/dist');
const destino = path.resolve('public/ort');
fs.mkdirSync(destino, { recursive: true });
for (const f of fs.readdirSync(origem)) {
  if (/^ort-wasm-simd-threaded(\.jsep)?\.(wasm|mjs)$/.test(f)) fs.copyFileSync(path.join(origem, f), path.join(destino, f));
}
console.log('ONNX Runtime Web copiado para public/ort');
