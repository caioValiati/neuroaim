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


def trajetoria_suave(jan: list[list[float]], passo_ms: float = 5.0) -> tuple[list[float], list[float], list[float], list[float]]:
    """Reamostra a mira numa grade regular de `passo_ms` e devolve (t, yaw, pitch, velocidade em °/s).

    Os carimbos de tempo do mouse no navegador não são regulares; derivar amostra a amostra gera picos
    falsos de velocidade. Na grade regular a velocidade fica estável (mesmo cálculo no treino e no jogo).
    """
    if len(jan) < 2 or jan[-1][0] - jan[0][0] < 2 * passo_ms:
        return [], [], [], []
    ts = [s[0] for s in jan]
    n = int((ts[-1] - ts[0]) / passo_ms) + 1
    grade = [ts[0] + i * passo_ms for i in range(n)]
    yaw = _interp(grade, ts, [s[3] for s in jan], angular=True)
    pitch = _interp(grade, ts, [s[4] for s in jan])
    vel = [math.hypot(wrap180(y1 - y0), p1 - p0) / (passo_ms / 1000) for y0, p0, y1, p1 in zip(yaw, pitch, yaw[1:], pitch[1:])]
    return grade, yaw, pitch, vel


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
        _, _, _, vels = trajetoria_suave(jan)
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
        "hz_mouse": _hz(amostras),
    }
    return stats


def _hz(amostras: list[list[float]]) -> float | None:
    """Frequência típica com que o movimento do mouse chega ao jogo (mediana dos intervalos)."""
    dts = sorted(b[0] - a[0] for a, b in zip(amostras, amostras[1:]) if 0 < b[0] - a[0] < 100)
    return round(1000 / dts[len(dts) // 2]) if dts else None


def _arred(x: float) -> int:
    """Arredonda como o Math.round do JavaScript (meio para cima), para bater com o placar do jogo."""
    return int(math.floor(x + 0.5))


def pontuar_fase(cenario: str, s: dict) -> int:
    """Pontos de uma fase: a mesma fórmula de game/src/partida.ts (pontuarFase). Pesos em config.PONTOS."""
    from .config import PONTOS
    acertos, tiros = s.get("acertos") or 0, s.get("tiros") or 0
    prec = acertos / tiros if tiros else 0.0
    if cenario == "grade":
        return _arred(PONTOS["grade"] * acertos * prec)
    if cenario == "aranha":
        return _arred(PONTOS["aranha"] * acertos * prec)
    if cenario == "rastreio":
        return _arred(PONTOS["rastreio"] * (s.get("fracao_no_alvo") or 0.0))
    return int(100 * acertos - 300 * (s.get("acertos_refem") or 0) + _arred(2000 * prec))


def calcular_score(stats: dict) -> int:
    """Pontuação da partida: soma das fases (ou a fórmula do refém para partidas antigas sem fases)."""
    if stats.get("fases"):
        return sum(int(f.get("score") or 0) for f in stats["fases"].values())
    return int(
        100 * stats["acertos"]
        - 300 * stats["acertos_refem"]
        + _arred(2000 * stats["precisao"])
    )


def stats_rastreio(eventos: list[dict], seed: int, t0: float, duracao_s: float, escala: float = 1.0, passo_ms: float = 5.0) -> dict:
    """Tempo com a mira no alvo do rastreio, calculado pelo servidor.

    A trajetória do alvo sai da seed (cenarios.TrajetoriaRastreio) e a mira, das amostras do mouse
    (a mira fica parada entre uma amostra e a seguinte). O cliente não informa nada disso.
    """
    from . import cenarios as C
    from .auditoria import angulo

    R = C.RASTREIO
    traj = C.TrajetoriaRastreio(C.rng_fase(seed, "rastreio"), duracao_s * 1000)
    raio = C.raio_graus(R["raio"] * escala, R["dist"])
    amostras = _amostras(eventos)
    dur = duracao_s * 1000
    n = max(1, int(dur / passo_ms))
    j, yaw, pitch = 0, 0.0, 0.0
    antes = [s for s in amostras if s[0] <= t0]
    if antes:
        yaw, pitch = antes[-1][3], antes[-1][4]
        j = len(antes)
    no_alvo = 0
    erros = []
    for i in range(n):
        tau = t0 + i * passo_ms
        while j < len(amostras) and amostras[j][0] <= tau:
            yaw, pitch = amostras[j][3], amostras[j][4]
            j += 1
        ang = angulo(yaw, pitch, traj.yaw_em(tau - t0), R["pitch"])
        erros.append(ang)
        no_alvo += ang <= raio
    return {
        "tiros": 0, "acertos": 0, "precisao": 0.0,
        "fracao_no_alvo": round(no_alvo / n, 4),
        "tempo_no_alvo_ms": round(no_alvo * passo_ms),
        "erro_medio_graus": round(mean(erros), 3) if erros else None,
    }


def calcular_stats_sessao(eventos: list[dict], seed: int, fases_cfg: list[dict]) -> dict:
    """Estatísticas de cada fase (com a pontuação) e um resumo da sessão.

    O resumo no topo usa a fase de flick (ida e volta, ou o único cenário de tiro) para as métricas
    de mira que alimentam o MLP de rank e o coach; acertos, tiros e precisão são das fases de tiro somadas.
    """
    from .auditoria import eventos_da_fase, fases_da_sessao

    por_fase: dict[str, dict] = {}
    for f in fases_da_sessao(eventos, fases_cfg):
        if f["cenario"] == "rastreio":
            s = stats_rastreio(eventos, seed, f["t0"], f["duracao_s"], f["escala"])
        else:
            s = calcular_stats(eventos_da_fase(eventos, f), f["duracao_s"])
        s["score"] = pontuar_fase(f["cenario"], s)
        por_fase[f["cenario"]] = s
    principal = next((por_fase[c] for c in ("aranha", "refem", "grade") if c in por_fase), None) \
        or next(iter(por_fase.values()), {})
    stats = {k: v for k, v in principal.items() if k != "score"}
    tiros = sum(s.get("tiros") or 0 for s in por_fase.values())
    acertos = sum(s.get("acertos") or 0 for s in por_fase.values())
    stats.update({"tiros": tiros, "acertos": acertos, "precisao": round(acertos / tiros, 4) if tiros else 0.0,
                  "acertos_refem": sum(s.get("acertos_refem") or 0 for s in por_fase.values()), "fases": por_fase})
    return stats


def stats_flick(stats: dict) -> dict:
    """Métricas da fase de flick (entrada do MLP de rank): ida e volta, ou o próprio resumo."""
    fases = stats.get("fases") or {}
    return fases.get("aranha") or fases.get("refem") or stats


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


FEATURES_RANK = [
    "precisao", "reacao_media_ms", "reacao_dp_ms", "erro_medio_graus", "vies_yaw", "vies_pitch",
    "overshoot_taxa", "vel_pico_media", "cliques_por_alvo", "kps", "timeouts", "acertos_refem",
]
_PADRAO_FEATURE = {"reacao_media_ms": 1600.0, "reacao_dp_ms": 0.0, "erro_medio_graus": 3.0, "vel_pico_media": 0.0,
                   "overshoot_taxa": 0.0, "cliques_por_alvo": 0.0, "vies_yaw": 0.0, "vies_pitch": 0.0}


def vetor_rank(stats: dict) -> list[float]:
    """Vetor de entrada do MLP de rank (mesma ordem no treino e na inferência)."""
    return [float(stats.get(k) if stats.get(k) is not None else _PADRAO_FEATURE.get(k, 0.0)) for k in FEATURES_RANK]


def pontos_primario(eventos: list[dict]) -> list[tuple[float, float]]:
    """Onde a mira parou ao fim do PRIMEIRO movimento de cada flick, relativo ao alvo.

    Coordenadas alinhadas ao movimento e divididas pela distância do flick:
    x = +0.15 significa que o primeiro movimento passou 15% além do centro do alvo;
    x = -0.15, que parou 15% antes. y = desvio perpendicular.
    """
    amostras = _amostras(eventos)
    spawns = {e["alvo"]: e for e in eventos if e.get("tipo") == "spawn"}
    fins = {e["alvo"]: e["t"] for e in eventos if e.get("tipo") == "despawn"}
    pontos = []
    for alvo, sp in spawns.items():
        if sp.get("classe") != "inimigo" or alvo not in fins:
            continue
        jan = _janela(amostras, sp["t"], fins[alvo])
        antes = [s for s in amostras if s[0] <= sp["t"]]
        if len(jan) < 4:
            continue
        y0, p0 = (antes[-1][3], antes[-1][4]) if antes else (jan[0][3], jan[0][4])
        vy, vp = wrap180(sp["yaw"] - y0), sp["pitch"] - p0
        D = math.hypot(vy, vp)
        if D < 3 * sp.get("raio_graus", 1.0):
            continue                       # alvo muito perto: não é um flick
        _, gy, gp, vel = trajetoria_suave(jan)
        if not vel:
            continue
        pico = max(range(len(vel)), key=vel.__getitem__)
        fim = next((k for k in range(pico, len(vel)) if vel[k] < 0.15 * vel[pico]), len(vel) - 1)
        ey, ep = wrap180(gy[fim + 1] - sp["yaw"]), gp[fim + 1] - sp["pitch"]
        ux, uy = vy / D, vp / D
        pontos.append(((ey * ux + ep * uy) / D, (-ey * uy + ep * ux) / D))
    return pontos


def mapa_calor(eventos: list[dict], tam: int = 64, alcance: float = 0.4) -> list[list[float]]:
    """Mapa de calor dos fins de primeiro movimento (ver pontos_primario).

    Centro da imagem = centro do alvo; direita = passou do alvo; esquerda = não chegou.
    """
    grade = [[0.0] * tam for _ in range(tam)]
    sigma = tam / 28
    for ax, ay in pontos_primario(eventos):
        cx = (ax / alcance + 1) / 2 * (tam - 1)
        cy = (1 - (ay / alcance + 1) / 2) * (tam - 1)
        for gy in range(max(0, int(cy - 3 * sigma)), min(tam, int(cy + 3 * sigma) + 2)):
            for gx in range(max(0, int(cx - 3 * sigma)), min(tam, int(cx + 3 * sigma) + 2)):
                grade[gy][gx] += math.exp(-((gx - cx) ** 2 + (gy - cy) ** 2) / (2 * sigma * sigma))
    maximo = max(max(l) for l in grade) or 1.0
    return [[math.sqrt(v / maximo) for v in l] for l in grade]
