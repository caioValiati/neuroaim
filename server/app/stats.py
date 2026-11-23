"""Estatísticas e pontuação a partir dos eventos da sessão (ver docs/CONTRATO.md).

Tudo é recalculado no backend: o placar enviado pelo cliente é ignorado.
"""
from __future__ import annotations

import math
from statistics import mean, pstdev


def wrap180(a: float) -> float:
    """Normaliza um ângulo em graus para [-180, 180)."""
    return (a + 180.0) % 360.0 - 180.0


def dist_ang(yaw1: float, pitch1: float, yaw2: float, pitch2: float) -> float:
    """Distância angular aproximada em graus (boa para ângulos pequenos)."""
    return math.hypot(wrap180(yaw1 - yaw2), pitch1 - pitch2)


def _amostras(eventos: list[dict]) -> list[list[float]]:
    out: list[list[float]] = []
    for e in eventos:
        if e.get("tipo") == "amostras":
            out.extend(e.get("dados", []))
    out.sort(key=lambda s: s[0])
    return out


def _janela(amostras: list[list[float]], t0: float, t1: float) -> list[list[float]]:
    return [s for s in amostras if t0 <= s[0] <= t1]


def calcular_stats(eventos: list[dict], duracao_s: float) -> dict:
    spawns = {e["alvo"]: e for e in eventos if e.get("tipo") == "spawn"}
    tiros = [e for e in eventos if e.get("tipo") == "tiro"]
    despawns = {e["alvo"]: e for e in eventos if e.get("tipo") == "despawn"}
    amostras = _amostras(eventos)

    acertos = [t for t in tiros if t.get("classe_acertada") == "inimigo"]
    acertos_refem = [t for t in tiros if t.get("classe_acertada") == "refem"]
    timeouts = sum(1 for d in despawns.values() if d.get("motivo") == "timeout")

    reacoes = [
        t["t"] - spawns[t["acertou"]]["t"]
        for t in acertos
        if t.get("acertou") in spawns
    ]
    erros = [
        (t["erro_yaw"], t["erro_pitch"])
        for t in tiros
        if t.get("alvo_proximo") is not None and t.get("erro_yaw") is not None
    ]

    # Overshoot e velocidade de pico por flick (só alvos inimigos que terminaram).
    overshoots, picos = 0, []
    n_flicks = 0
    for alvo, sp in spawns.items():
        if sp.get("classe") != "inimigo" or alvo not in despawns:
            continue
        jan = _janela(amostras, sp["t"], despawns[alvo]["t"])
        if len(jan) < 3:
            continue
        s0y, s0p = jan[0][3], jan[0][4]
        vy, vp = wrap180(sp["yaw"] - s0y), sp["pitch"] - s0p
        norma2 = vy * vy + vp * vp
        if norma2 < (sp.get("raio_graus", 1.0) * 2) ** 2:
            continue  # alvo já estava praticamente na mira: não é um flick
        n_flicks += 1
        limite = 1.0 + sp.get("raio_graus", 1.0) / math.sqrt(norma2)
        progresso_max = max(
            (wrap180(s[3] - s0y) * vy + (s[4] - s0p) * vp) / norma2 for s in jan
        )
        if progresso_max > limite:
            overshoots += 1
        vels = [
            dist_ang(b[3], b[4], a[3], a[4]) / ((b[0] - a[0]) / 1000.0)
            for a, b in zip(jan, jan[1:])
            if b[0] - a[0] > 0.5
        ]
        if vels:
            picos.append(max(vels))

    n_tiros = len(tiros)
    stats = {
        "tiros": n_tiros,
        "acertos": len(acertos),
        "acertos_refem": len(acertos_refem),
        "timeouts": timeouts,
        "alvos": len(spawns),
        "precisao": round(len(acertos) / n_tiros, 4) if n_tiros else 0.0,
        "reacao_media_ms": round(mean(reacoes), 1) if reacoes else None,
        "reacao_dp_ms": round(pstdev(reacoes), 1) if len(reacoes) > 1 else None,
        "erro_medio_graus": round(mean(math.hypot(a, b) for a, b in erros), 3) if erros else None,
        "vies_yaw": round(mean(a for a, _ in erros), 3) if erros else None,
        "vies_pitch": round(mean(b for _, b in erros), 3) if erros else None,
        "overshoot_taxa": round(overshoots / n_flicks, 4) if n_flicks else None,
        "vel_pico_media": round(mean(picos), 1) if picos else None,
        "cliques_por_alvo": round(n_tiros / len(spawns), 3) if spawns else None,
        "kps": round(len(acertos) / duracao_s, 3) if duracao_s else None,
        "n_amostras": len(amostras),
    }
    return stats


def calcular_score(stats: dict) -> int:
    return int(
        100 * stats["acertos"]
        - 300 * stats["acertos_refem"]
        + round(2000 * stats["precisao"])
    )


def janelas_anticheat(eventos: list[dict], passos: int = 60, antes_ms: float = 500, depois_ms: float = 250) -> list[list[list[float]]]:
    """Uma janela por tiro: (passos, 5) com dyaw, dpitch, velocidade, aceleração e distância ao alvo.

    Mesma função no treino (ml/) e na inferência (backend), para não haver divergência.
    """
    amostras = _amostras(eventos)
    if len(amostras) < 2:
        return []
    spawns = {e["alvo"]: e for e in eventos if e.get("tipo") == "spawn"}
    ts = [s[0] for s in amostras]
    janelas = []
    for tiro in (e for e in eventos if e.get("tipo") == "tiro"):
        grade = [tiro["t"] - antes_ms + i * (antes_ms + depois_ms) / (passos - 1) for i in range(passos)]
        yaw = _interp(grade, ts, [s[3] for s in amostras], angular=True)
        pitch = _interp(grade, ts, [s[4] for s in amostras])
        dt = (antes_ms + depois_ms) / (passos - 1) / 1000.0
        dyaw = [0.0] + [wrap180(b - a) for a, b in zip(yaw, yaw[1:])]
        dpitch = [0.0] + [b - a for a, b in zip(pitch, pitch[1:])]
        vel = [math.hypot(a, b) / dt for a, b in zip(dyaw, dpitch)]
        acc = [0.0] + [(b - a) / dt for a, b in zip(vel, vel[1:])]
        alvo = spawns.get(tiro.get("alvo_proximo"))
        if alvo:
            dist = [dist_ang(y, p, alvo["yaw"], alvo["pitch"]) for y, p in zip(yaw, pitch)]
        else:
            dist = [0.0] * passos
        janelas.append([[a, b, c, d, e] for a, b, c, d, e in zip(dyaw, dpitch, vel, acc, dist)])
    return janelas


def _interp(grade: list[float], xs: list[float], ys: list[float], angular: bool = False) -> list[float]:
    """Interpolação linear simples; nas bordas repete o valor extremo."""
    if angular:  # desenrola o yaw para não interpolar através de ±180
        un = [ys[0]]
        for y in ys[1:]:
            un.append(un[-1] + wrap180(y - un[-1]))
        ys = un
    out, j = [], 0
    for g in grade:
        while j < len(xs) - 2 and xs[j + 1] < g:
            j += 1
        x0, x1 = xs[j], xs[j + 1]
        if g <= x0:
            out.append(ys[j])
        elif g >= x1:
            out.append(ys[j + 1])
        else:
            w = (g - x0) / (x1 - x0)
            out.append(ys[j] + w * (ys[j + 1] - ys[j]))
    return out
