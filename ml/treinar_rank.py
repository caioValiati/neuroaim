"""Retreina só o MLP de rank para a fase de ida e volta da ranqueada (a entrada que o backend usa).

Por que existe: o MLP original foi treinado com o modo antigo (alvos em ±45° que somem em 1,6 s). Na ranqueada nova
o rank é estimado na fase de ida e volta, onde o alvo da borda dura 2,5 s e o do centro não some: quase ninguém perde
alvo por tempo e a precisão sobe. Além disso, no simulador antigo a velocidade do braço não dependia da habilidade,
e jogadores reais casuais (~1 a 1,4 s até acertar) ficavam mais lentos que qualquer "Prata" simulado. Resultado: um
jogador fraco, porém cuidadoso, saía como Diamante.

Aqui os jogadores são simulados na geometria real da fase (ml/simulador.py, modo "aranha", 20 s) e a velocidade
(reação e duração do movimento) passa a acompanhar a habilidade. As faixas continuam sendo quintis de habilidade.

Uso: python ml/treinar_rank.py [--n 3000] [--reais pasta/data ...]
Saída: ml/modelos/rank.onnx (substitui) e ml/modelos/relatorios/rank_aranha.json
"""
from __future__ import annotations

import argparse
import json
import math
import random
import sys
import tempfile
from pathlib import Path

import numpy as np

RAIZ = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(RAIZ / "ml"), str(RAIZ / "server")]
from app.stats import calcular_stats, vetor_rank  # noqa: E402
from simulador import RANKS, perfil_humano, simular_partida  # noqa: E402
import treinar_comportamento as tc  # noqa: E402

DURACAO_S = 20


def perfil_ranqueada(rng: random.Random, h: float):
    p = perfil_humano(rng, habilidade=h)
    # velocidade acompanha a habilidade (com variação individual): iniciante ~2,4× o ritmo base, profissional ~0,55×
    p.extra["rapidez"] = rng.lognormvariate(math.log(2.4 - 1.85 * h), 0.18)
    p.extra["reacao_base"] = 520 - 330 * h
    return p


def gerar(n: int, seed: int = 7) -> tuple[np.ndarray, np.ndarray, list[dict]]:
    rng = random.Random(seed)
    x, y, amostra = [], [], []
    for i in range(n):
        h = (i + rng.random()) / n                          # habilidade uniforme: faixas equilibradas
        p = perfil_ranqueada(rng, h)
        st = calcular_stats(simular_partida(p, seed=rng.randrange(1, 2**31), duracao_s=DURACAO_S, modo="aranha"), DURACAO_S)
        x.append(vetor_rank(st))
        y.append(RANKS.index(p.rank))
        if i % (n // 50 or 1) == 0:
            amostra.append({"rank": p.rank, "reacao_media_ms": st.get("reacao_media_ms"), "precisao": st.get("precisao"),
                            "acertos": st.get("acertos")})
        if (i + 1) % 500 == 0:
            print(f"{i + 1}/{n} partidas simuladas", flush=True)
    return np.array(x, dtype=np.float32), np.array(y, dtype=np.int64), amostra


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=3000)
    a = ap.parse_args()
    x, y, amostra = gerar(a.n)
    with tempfile.TemporaryDirectory() as pasta:
        np.savez_compressed(Path(pasta) / "rank.npz", x=x, y=y)
        torch_seed = 0
        tc.torch.manual_seed(torch_seed)
        metricas = tc.treinar_rank(Path(pasta))
    # referência para conferir com partidas reais: mediana das métricas por faixa
    por_faixa = {}
    for i, r in enumerate(RANKS):
        sel = x[y == i]
        por_faixa[r] = {"reacao_media_ms": round(float(np.median(sel[:, 1]))), "precisao": round(float(np.median(sel[:, 0])), 3),
                        "erro_medio_graus": round(float(np.median(sel[:, 3])), 2)}
    rel = {"cenario": "aranha (ida e volta, 20 s)", "n": a.n, **metricas, "mediana_por_faixa": por_faixa}
    (tc.REL / "rank_aranha.json").write_text(json.dumps(rel, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: rel[k] for k in ("acuracia", "acuracia_mais_menos_1_faixa", "mediana_por_faixa")}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
