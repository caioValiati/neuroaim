"""Ponto único onde as IAs analisam uma sessão finalizada.

Cada modelo entra aqui quando estiver treinado (ml/). Enquanto não existir,
o campo volta como None e o jogo/telão mostram "em treinamento".
"""
from __future__ import annotations


def analisar(eventos: list[dict], stats: dict) -> dict:
    return {
        "rank": None,        # MLP de rank       -> {"faixa": "Ouro", "probs": {...}}
        "anticheat": None,   # LSTM anti-cheat   -> {"p_humano": 0.97, "suspeitos": [...]}
        "mira": None,        # CNN mapa de calor -> {"padrao": "passa_do_alvo", "confianca": 0.8}
        "coach": None,       # SLM coach         -> {"texto": "...", "drill": {...}}
    }
