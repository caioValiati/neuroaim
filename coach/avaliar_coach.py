"""Avalia o coach SLM pelo mesmo caminho do backend (app.coach.treinar) e compara modelos.

Uso (com o Ollama aberto):
    python coach/avaliar_coach.py                              # neuroaim-coach x qwen3:4b, 8 partidas
    python coach/avaliar_coach.py --modelos neuroaim-coach --n 4 --timeout 60

Para cada partida (simuladas + coach/exemplo_ranqueada.json, no formato novo de 3 fases) mede:
  - fonte: respondeu pelo SLM ou caiu no coach por regras (e por quê)
  - tempo total, chamadas ao LLM, ferramentas usadas
  - português (sem raciocínio em inglês vazando), tamanho, números inventados (mesma regra da curadoria)
Grava o detalhe em coach/avaliacao_coach.json.
"""
from __future__ import annotations

import argparse
import json
import random
import re
import statistics as st
import sys
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "server"))
sys.path.insert(0, str(RAIZ / "ml"))
sys.path.insert(0, str(RAIZ / "coach"))
from app import coach  # noqa: E402
from gerar_dataset import cenario, numeros_permitidos  # noqa: E402

INGLES = re.compile(r"\b(the|user|okay|need|their|should|let me|first)\b", re.I)


def avaliar_texto(texto: str, stats: dict, analises: dict) -> dict:
    permitidos = numeros_permitidos(stats, analises)
    inventados = [n for n in re.findall(r"\d+(?:[.,]\d+)?", texto)
                  if not any(abs(float(n.replace(",", ".")) - p) <= 1 for p in permitidos)]
    return {"ingles": len(INGLES.findall(texto)), "chars": len(texto), "inventados": inventados}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--modelos", nargs="+", default=["neuroaim-coach", "qwen3:4b"])
    ap.add_argument("--n", type=int, default=8, help="partidas simuladas (mais 1 ranqueada de 3 fases)")
    ap.add_argument("--timeout", type=float, default=90, help="limite por resposta só para medir (o backend usa 6 s)")
    a = ap.parse_args()

    rng = random.Random(2026)
    casos = [("simulada", *cenario(rng)) for _ in range(a.n)]
    ex = json.loads((RAIZ / "coach" / "exemplo_ranqueada.json").read_text(encoding="utf-8"))
    casos.append(("ranqueada 3 fases", ex["stats"], ex["analises"]))

    coach.TIMEOUT_S = a.timeout
    saida = {}
    for modelo in a.modelos:
        coach.MODELO = modelo
        print(f"\n==> {modelo}", flush=True)
        coach.treinar(casos[0][1], casos[0][2])          # aquecimento: carrega o modelo na memória
        linhas = []
        for i, (tipo, stats, analises) in enumerate(casos):
            r = coach.treinar(stats, analises)
            m = avaliar_texto(r["texto"], stats, analises)
            linha = {"caso": i, "tipo": tipo, "fonte": r.get("fonte"), "motivo": r.get("motivo_fallback"),
                     "ms": r.get("ms"), "chamadas_llm": r.get("uso", {}).get("chamadas_llm"),
                     "ferramentas": r.get("ferramentas", []), "drill": r.get("drill"), "texto": r["texto"], **m}
            linhas.append(linha)
            print(f"[{i}] {tipo:17s} {linha['fonte']:6s} {linha['ms']:>6} ms  llm={linha['chamadas_llm']}  "
                  f"ferr={','.join(linha['ferramentas']) or '-'}  ingles={m['ingles']}  inventados={m['inventados']}", flush=True)
            print(f"     {r['texto'][:260]!r}" + (f"  (fallback: {linha['motivo']})" if linha["motivo"] else ""), flush=True)
        slm = [l for l in linhas if l["fonte"] == "slm"]
        resumo = {
            "respostas_slm": f"{len(slm)}/{len(linhas)}",
            "ms_mediana": round(st.median(l["ms"] for l in slm)) if slm else None,
            "ms_max": max((l["ms"] for l in slm), default=None),
            "abaixo_de_6s": sum(l["ms"] <= 6000 for l in slm),
            "com_ingles": sum(l["ingles"] >= 2 for l in slm),
            "com_numero_inventado": sum(bool(l["inventados"]) for l in slm),
            "usou_ferramenta": sum(bool(l["ferramentas"]) for l in slm),
        }
        print("resumo:", json.dumps(resumo, ensure_ascii=False), flush=True)
        saida[modelo] = {"resumo": resumo, "casos": linhas}
    destino = RAIZ / "coach" / "avaliacao_coach.json"
    destino.write_text(json.dumps(saida, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\ndetalhes em {destino}")


if __name__ == "__main__":
    main()
