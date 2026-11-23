"""CNN do diagnóstico de mira: classifica o mapa de calor (fim do 1º movimento) em 4 padrões.

Transfer learning: YOLO11n-cls pré-treinado na ImageNet, com a cabeça trocada para 4 classes.
Uso: python ml/mira/treinar.py <pasta_dos_mapas (train/ e val/ com uma pasta por classe)> [epocas] [device]
"""
import json
import shutil
import sys
from pathlib import Path

from ultralytics import YOLO

dados = Path(sys.argv[1]).resolve()
epocas = int(sys.argv[2]) if len(sys.argv) > 2 else 15
device = sys.argv[3] if len(sys.argv) > 3 else "cpu"
raiz = Path(__file__).resolve().parents[1]

modelo = YOLO("yolo11n-cls.pt")
modelo.train(data=str(dados), epochs=epocas, imgsz=64, batch=64, device=device, workers=1, patience=6,
             project=str(raiz / "runs"), name="mira", exist_ok=True, plots=True, verbose=False,
             fliplr=0.0, flipud=0.0, erasing=0.0, hsv_h=0, hsv_s=0, hsv_v=0.2)   # sem espelhar: esquerda/direita têm significado
melhor = YOLO(Path(modelo.trainer.save_dir) / "weights" / "best.pt")
m = melhor.val(data=str(dados), imgsz=64, device=device, verbose=False)
nomes = melhor.names
conf = m.confusion_matrix.matrix.astype(int).tolist()
print(json.dumps({"top1": round(float(m.top1), 4), "classes": nomes}, ensure_ascii=False))
onnx = melhor.export(format="onnx", imgsz=64, simplify=True)
shutil.copy(onnx, raiz / "modelos" / "mira.onnx")
(raiz / "modelos" / "relatorios").mkdir(parents=True, exist_ok=True)
(raiz / "modelos" / "relatorios" / "metricas_mira.json").write_text(json.dumps(
    {"top1": round(float(m.top1), 4), "classes": nomes, "matriz_confusao_pred_x_real": conf,
     "fonte_dos_dados": "simulador (ml/simulador.py)"}, ensure_ascii=False, indent=1))
