"""Espelho de game/src/cenarios.ts: posições dos alvos e trajetória do rastreio, pela seed.

O backend refaz cada fase para conferir os acertos (auditoria.py) e calcular o tempo na mira do
rastreio a partir das amostras do mouse. Mudou um número ou a ORDEM das chamadas ao PRNG no jogo?
Mude aqui também (tests/test_cenarios.py compara com valores gerados pelo jogo).
"""
from __future__ import annotations

import math

M32 = 0xFFFFFFFF

# Sal de cada cenário: a fase usa o PRNG com seed + SAL[cenario]
SAL = {"refem": 0, "grade": 101, "aranha": 202, "rastreio": 303}

GRADE = {"colunas": 5, "linhas": 4, "yaw0": -20.0, "passo_yaw": 10.0, "pitch0": -4.0, "passo_pitch": 6.0,
         "dist": 12.0, "raio": 0.42, "vivos": 3}
ARANHA = {"centro": (0.0, 4.0, 12.0), "yaw_min": 8.0, "yaw_max": 40.0, "pitch_min": -6.0, "pitch_max": 16.0,
          "dist_min": 10.0, "dist_max": 18.0, "raio": 0.35, "vida_ms": 2500.0}
RASTREIO = {"dist": 12.0, "pitch": 4.0, "yaw_max": 35.0, "raio": 0.55, "trecho_min": 600.0, "trecho_max": 1500.0,
            "vel_min": 14.0, "vel_max": 32.0, "chance_virar": 0.55}
REFEM = {"raio_inimigo": 0.35, "raio_refem": 0.45, "dist_min": 10.0, "dist_max": 18.0, "yaw_max": 45.0,
         "pitch_min": -6.0, "pitch_max": 16.0, "vida_ms": 1600.0, "vida_refem_ms": 1100.0,
         "intervalo_ms": 180.0, "chance_refem": 0.25, "primeiro_spawn_ms": 400.0}

N_CELULAS = GRADE["colunas"] * GRADE["linhas"]


def mulberry32(seed: int):
    """Mesmo PRNG de game/src/rng.ts. Aritmética de 32 bits sem sinal equivale à do JavaScript."""
    a = seed & M32

    def rng() -> float:
        nonlocal a
        a = (a + 0x6D2B79F5) & M32
        t = a
        t = ((t ^ (t >> 15)) * (t | 1)) & M32
        t ^= (t + (((t ^ (t >> 7)) * (t | 61)) & M32)) & M32
        return ((t ^ (t >> 14)) & M32) / 4294967296

    return rng


def rng_fase(seed: int, cenario: str):
    return mulberry32((seed + SAL[cenario]) & M32)


def _entre(rng, lo: float, hi: float) -> float:
    return lo + (hi - lo) * rng()


def raio_graus(raio_m: float, dist: float) -> float:
    return math.degrees(math.atan(raio_m / dist))


# ---------------------------------------------------------------- grade
def celula_grade(c: int) -> tuple[float, float, float]:
    g = GRADE
    return (g["yaw0"] + (c % g["colunas"]) * g["passo_yaw"], g["pitch0"] + (c // g["colunas"]) * g["passo_pitch"], g["dist"])


def sortear_celula(rng, ocupadas: set[int], excluir: int) -> int:
    for _ in range(1000):
        c = math.floor(rng() * N_CELULAS)
        if c not in ocupadas and c != excluir:
            return c
    for c in range(N_CELULAS):
        if c not in ocupadas and c != excluir:
            return c
    return 0


def celula_de(yaw: float, pitch: float) -> int | None:
    """Casa da grade numa posição (yaw/pitch arredondados pelo cliente), ou None se não for uma casa."""
    g = GRADE
    col = round((yaw - g["yaw0"]) / g["passo_yaw"])
    lin = round((pitch - g["pitch0"]) / g["passo_pitch"])
    if not (0 <= col < g["colunas"] and 0 <= lin < g["linhas"]):
        return None
    y, p, _ = celula_grade(lin * g["colunas"] + col)
    if abs(y - yaw) > 0.01 or abs(p - pitch) > 0.01:
        return None
    return lin * g["colunas"] + col


# ---------------------------------------------------------------- ida e volta (aranha)
def alvo_aranha(k: int, rng) -> tuple[float, float, float]:
    """Alvo k da fase: pares no centro (sem sortear), ímpares longe (lado, yaw, pitch, distância)."""
    a = ARANHA
    if k % 2 == 0:
        return a["centro"]
    lado = -1 if rng() < 0.5 else 1
    yaw = lado * _entre(rng, a["yaw_min"], a["yaw_max"])
    pitch = _entre(rng, a["pitch_min"], a["pitch_max"])
    dist = _entre(rng, a["dist_min"], a["dist_max"])
    return (yaw, pitch, dist)


# ---------------------------------------------------------------- refém
def alvo_refem(rng) -> tuple[str, float, float, float]:
    r = REFEM
    classe = "refem" if rng() < r["chance_refem"] else "inimigo"
    yaw = _entre(rng, -r["yaw_max"], r["yaw_max"])
    pitch = _entre(rng, r["pitch_min"], r["pitch_max"])
    dist = _entre(rng, r["dist_min"], r["dist_max"])
    return classe, yaw, pitch, dist


# ---------------------------------------------------------------- rastreio
class TrajetoriaRastreio:
    """Trechos de velocidade constante que trocam de direção, refletindo nas bordas (±yaw_max)."""

    def __init__(self, rng, duracao_ms: float):
        r = RASTREIO
        self.trechos: list[tuple[float, float, float, float]] = []   # (t0, dur, vel, u0)
        t = u = 0.0
        direcao = -1 if rng() < 0.5 else 1
        while t < duracao_ms + 2000:
            dur = _entre(rng, r["trecho_min"], r["trecho_max"])
            vel = direcao * _entre(rng, r["vel_min"], r["vel_max"])
            self.trechos.append((t, dur, vel, u))
            u += vel * dur / 1000
            t += dur
            if rng() < r["chance_virar"]:
                direcao = -direcao

    def yaw_em(self, t_ms: float) -> float:
        tr = self.trechos[0]
        for x in self.trechos:
            if x[0] <= t_ms:
                tr = x
            else:
                break
        t0, _, vel, u0 = tr
        return dobrar(u0 + vel * (max(0.0, t_ms) - t0) / 1000, RASTREIO["yaw_max"])


def dobrar(u: float, b: float) -> float:
    m = 4 * b
    x = ((u + b) % m + m) % m
    if x > 2 * b:
        x = m - x
    return x - b
