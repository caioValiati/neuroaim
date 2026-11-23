"""Fine-tuning do YOLO11n (pesos COCO) no dataset gerado pelo jogo.

Uso: python ml/yolo/treinar.py <pasta_do_dataset> [epocas] [imgsz] [device] [pesos_iniciais]
pesos_iniciais: padrão yolo11n.pt (COCO); use o best.pt anterior para ajustar a um mapa novo mais rápido.
Em GPU (Colab/RTX 4060): device=0, imgsz=640, epocas=60. Em CPU: imgsz=416, epocas=20.
"""
import shutil
import sys
from pathlib import Path

from ultralytics import YOLO

dataset = Path(sys.argv[1]).resolve()
epocas = int(sys.argv[2]) if len(sys.argv) > 2 else 20
imgsz = int(sys.argv[3]) if len(sys.argv) > 3 else 416
device = sys.argv[4] if len(sys.argv) > 4 else "cpu"
pesos = sys.argv[5] if len(sys.argv) > 5 else "yolo11n.pt"
saida = Path(__file__).resolve().parents[1] / "modelos"
saida.mkdir(exist_ok=True)

modelo = YOLO(pesos)                             # transfer learning: COCO (ou o modelo anterior)
modelo.train(
    data=str(dataset / "data.yaml"), epochs=epocas, imgsz=imgsz, batch=16, device=device,
    workers=2, patience=8, project=str(Path(__file__).resolve().parents[1] / "runs"), name="yolo", exist_ok=True,
    # data augmentation (além da variedade que o próprio jogo gera)
    hsv_h=0.02, hsv_s=0.5, hsv_v=0.4, degrees=3, translate=0.1, scale=0.4, fliplr=0.5, mosaic=1.0,
    plots=True, verbose=False,
)
melhor = YOLO(Path(modelo.trainer.save_dir) / "weights" / "best.pt")
metricas = melhor.val(data=str(dataset / "data.yaml"), imgsz=imgsz, device=device, verbose=False)
print(f"mAP50={metricas.box.map50:.3f} mAP50-95={metricas.box.map:.3f}")
onnx = melhor.export(format="onnx", imgsz=imgsz, simplify=True)
shutil.copy(onnx, saida / "yolo_alvos.onnx")
jogo = Path(__file__).resolve().parents[2] / "game" / "public" / "models"
jogo.mkdir(parents=True, exist_ok=True)
shutil.copy(onnx, jogo / "yolo_alvos.onnx")   # o bot de visão roda no navegador
print("exportado:", saida / "yolo_alvos.onnx", "e", jogo / "yolo_alvos.onnx")
