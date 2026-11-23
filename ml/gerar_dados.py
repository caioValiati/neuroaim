"""Gera os dados de treino do anti-cheat (LSTM), do rank (MLP) e do diagnóstico de mira (CNN).

Fonte: partidas simuladas (ml/simulador.py) e, quando existirem, partidas reais do backend
(data/sessions/*.jsonl, use --reais). As features saem das MESMAS funções que o backend usa.

Uso: python ml/gerar_dados.py <pasta_saida> [--humanos 900] [--rage 150] [--humanizados 250] [--reais data/]
"""
from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path

import numpy as np
from PIL import Image

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "server"))
sys.path.insert(0, str(RAIZ / "ml"))
from app.stats import calcular_stats, janelas_anticheat, mapa_calor, vetor_rank  # noqa: E402
from simulador import RANKS, perfil_bot, perfil_humano, simular_partida  # noqa: E402

PADROES = ["consistente", "passa_do_alvo", "nao_chega", "disperso"]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("saida")
    ap.add_argument("--humanos", type=int, default=900)
    ap.add_argument("--rage", type=int, default=150)
    ap.add_argument("--humanizados", type=int, default=250)
    ap.add_argument("--reais", nargs="+", default=[], help="uma ou mais pastas data/ do backend com sessões reais (opcional)")
    a = ap.parse_args()
    out = Path(a.saida)
    out.mkdir(parents=True, exist_ok=True)
    rng = random.Random(42)

    jan_x, jan_y, jan_g, jan_t = [], [], [], []   # anti-cheat: janelas, rótulo (1 = humano), grupo (partida), tipo
    rank_x, rank_y = [], []
    n_mapas = {p: 0 for p in PADROES}
    sessao = 0

    def registrar(eventos, humano: bool, perfil=None, tipo: str = "humano"):
        nonlocal sessao
        for j in janelas_anticheat(eventos):
            jan_x.append(j); jan_y.append(1 if humano else 0); jan_g.append(sessao); jan_t.append(tipo)
        if perfil is not None:
            stats = calcular_stats(eventos, 30)
            rank_x.append(vetor_rank(stats)); rank_y.append(RANKS.index(perfil.rank))
            padrao = perfil.extra["padrao"]
            split = "val" if sessao % 6 == 0 else "train"
            pasta = out / "mapas" / split / padrao
            pasta.mkdir(parents=True, exist_ok=True)
            m = (np.array(mapa_calor(eventos)) * 255).astype(np.uint8)
            Image.fromarray(m).convert("RGB").save(pasta / f"s{sessao:05d}.png")
            n_mapas[padrao] += 1
        sessao += 1

    total = a.humanos + a.rage + a.humanizados
    for i in range(a.humanos):
        p = perfil_humano(rng)
        registrar(simular_partida(p, seed=rng.randrange(1, 2**31)), True, p, "humano")
        if (i + 1) % 100 == 0:
            print(f"{sessao}/{total} partidas", flush=True)
    for tipo, n in (("rage", a.rage), ("humanizado", a.humanizados)):
        for _ in range(n):
            registrar(simular_partida(perfil_bot(rng, tipo), seed=rng.randrange(1, 2**31)), False, None, tipo)
        print(f"{sessao}/{total} partidas", flush=True)

    reais = {"humano": 0, "bot": 0}
    for pasta in a.reais:   # partidas reais do backend: humanas, ou do bot de visão (marcadas com {"tipo": "meta", "bot": true})
        for arq in sorted(Path(pasta, "sessions").glob("*.jsonl")):
            eventos = [json.loads(l) for l in arq.read_text(encoding="utf-8").splitlines() if l.strip()]
            eh_bot = any(e.get("tipo") == "meta" and e.get("bot") for e in eventos)
            registrar(eventos, not eh_bot, None, "bot_visao" if eh_bot else "humano_real")   # bot de visão = "cheat"
            reais["bot" if eh_bot else "humano"] += 1

    np.savez_compressed(out / "anticheat.npz", x=np.array(jan_x, dtype=np.float32), y=np.array(jan_y, dtype=np.int64), g=np.array(jan_g), t=np.array(jan_t))
    np.savez_compressed(out / "rank.npz", x=np.array(rank_x, dtype=np.float32), y=np.array(rank_y, dtype=np.int64))
    resumo = {"partidas": sessao, "reais": reais, "janelas": len(jan_y), "janelas_humano": int(sum(jan_y)),
              "rank_por_classe": {r: rank_y.count(i) for i, r in enumerate(RANKS)}, "mapas": n_mapas}
    (out / "resumo.json").write_text(json.dumps(resumo, indent=1, ensure_ascii=False))
    print(json.dumps(resumo, ensure_ascii=False))


if __name__ == "__main__":
    main()
