"""Simulador de jogadores do NeuroAim.

Gera partidas no MESMO formato de eventos do jogo (docs/CONTRATO.md), para treinar os modelos
antes de haver dados reais suficientes. Os dados das partidas reais (colegas no estande) devem
substituir ou complementar estes dados assim que forem coletados.

Modelo de movimento humano (simplificado, baseado na literatura de controle motor):
- tempo de reação log-normal;
- submovimento primário com perfil de mínimo jerk, duração pela Lei de Fitts e erro de amplitude;
- 0 a 2 submovimentos corretivos;
- tremor fisiológico (~10 Hz) e quantização em contagens inteiras do mouse.

Bots:
- "rage": reage em 1 quadro e trava na mira em 1–3 amostras;
- "humanizado": atraso e duração quase constantes, curva suave sem correções e ruído branco.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field

GRAUS_POR_CONTAGEM = 0.07
ALVO = dict(raio_inimigo=0.35, raio_refem=0.45, dist=(10, 18), yaw_max=45, pitch=(-6, 16),
            vida_ms=1600, vida_refem_ms=1100, intervalo_ms=180, chance_refem=0.25)
RANKS = ["prata", "ouro", "diamante", "imortal", "global"]


@dataclass
class Perfil:
    tipo: str = "humano"            # humano | rage | humanizado
    habilidade: float = 0.5         # 0 (iniciante) a 1 (profissional)
    ganho: float = 1.0              # >1 passa do alvo, <1 não chega
    vies_lateral: float = 0.0       # erro perpendicular sistemático (fração da distância)
    dispersao: float = 0.06         # desvio do erro de amplitude
    sens: float = 1.0
    hz: int = 1000
    extra: dict = field(default_factory=dict)

    @property
    def rank(self) -> str:
        return RANKS[min(4, int(self.habilidade * 5))]


def perfil_humano(rng: random.Random, habilidade: float | None = None, padrao: str | None = None) -> Perfil:
    h = rng.betavariate(2, 2) if habilidade is None else habilidade
    p = Perfil(tipo="humano", habilidade=h, sens=rng.uniform(0.6, 2.0), hz=rng.choice([100, 100, 125, 250, 500, 1000]))   # 100 Hz: navegador entregando ~1 evento por quadro (visto em partidas reais)
    p.dispersao = 0.03 + 0.09 * (1 - h)
    p.ganho = rng.gauss(1.0, 0.03)
    padrao = padrao or rng.choices(["consistente", "passa_do_alvo", "nao_chega", "disperso"], [0.4, 0.22, 0.22, 0.16])[0]
    if padrao == "passa_do_alvo":
        p.ganho = rng.uniform(1.08, 1.2)
    elif padrao == "nao_chega":
        p.ganho = rng.uniform(0.8, 0.92)
    elif padrao == "disperso":
        p.dispersao = rng.uniform(0.14, 0.22)
    p.extra["padrao"] = padrao
    # rapidez do braço: jogadores reais fazem flicks de 30° em ~150–350 ms (1 = ritmo base da Lei de Fitts)
    p.extra["rapidez"] = rng.uniform(0.45, 1.6)          # 1,6 = jogador casual (partidas reais: ~1 s até acertar)
    return p


def perfil_bot(rng: random.Random, tipo: str) -> Perfil:
    p = Perfil(tipo=tipo, habilidade=1.0, sens=1.0, hz=1000)
    p.extra["padrao"] = "consistente"
    return p


def _min_jerk(f: float) -> float:
    return 10 * f**3 - 15 * f**4 + 6 * f**5


def _wrap(a: float) -> float:
    return (a + 180.0) % 360.0 - 180.0


class _Mira:
    """Converte uma trajetória contínua em contagens inteiras do mouse, como o jogo recebe."""

    def __init__(self, sens: float):
        self.k = GRAUS_POR_CONTAGEM * sens
        self.yaw = 0.0
        self.pitch = 0.0
        self.resto = [0.0, 0.0]

    def ir_para(self, yaw: float, pitch: float) -> tuple[int, int]:
        # mouse para a direita diminui o yaw; para baixo diminui o pitch (ver game/src/mira.ts)
        cx = -_wrap(yaw - self.yaw) / self.k + self.resto[0]
        cy = -(pitch - self.pitch) / self.k + self.resto[1]
        dx, dy = round(cx), round(cy)
        self.resto = [cx - dx, cy - dy]
        self.yaw = _wrap(self.yaw - dx * self.k)
        self.pitch = max(-89.0, min(89.0, self.pitch - dy * self.k))
        return dx, dy


ARANHA = dict(centro=(0.0, 4.0, 12.0), yaw=(8.0, 40.0), pitch=(-6.0, 16.0), dist=(10.0, 18.0), raio=0.35, vida_ms=2500.0)


def simular_partida(perfil: Perfil, seed: int, duracao_s: float = 30.0, modo: str = "refem") -> list[dict]:
    """Devolve a lista de eventos de uma partida, no formato do contrato.

    modo "refem"/"flick": alvos sorteados em ±45° (o modo original). modo "aranha": a fase de ida e volta da
    ranqueada (alvo no centro sem tempo limite, alternando com um alvo na borda que some em 2,5 s).
    """
    rng_alvos = random.Random(seed)        # mesma sequência de alvos para todos com a mesma seed
    rng = random.Random(seed * 7919 + {"humano": 1, "rage": 2, "humanizado": 3}[perfil.tipo] * 101 + int(perfil.habilidade * 1e6))
    mira = _Mira(perfil.sens)
    dt = 1000.0 / perfil.hz
    ev: list[dict] = [{"tipo": "inicio", "modo": modo, "fov": 103, "sens": perfil.sens,
                       "graus_por_contagem": GRAUS_POR_CONTAGEM, "tela": {"w": 1920, "h": 1080},
                       "hz_estimado": perfil.hz, "simulado": perfil.tipo}]
    amostras: list[list[float]] = []
    t = 400.0
    alvo_id = 0
    fim = duracao_s * 1000

    def mover(t0: float, t1: float, traj) -> None:
        """Amostra a trajetória traj(f) -> (yaw, pitch) entre t0 e t1."""
        n = max(1, int((t1 - t0) / dt))
        for i in range(1, n + 1):
            f = i / n
            y, p = traj(f)
            if perfil.tipo == "humano":    # tremor fisiológico ~10 Hz
                tt = t0 + f * (t1 - t0)
                amp = 0.015 + 0.03 * (1 - perfil.habilidade)
                y += amp * math.sin(tt / 1000 * 2 * math.pi * 9.5 + 1.3)
                p += amp * 0.7 * math.sin(tt / 1000 * 2 * math.pi * 11.2)
            elif perfil.tipo == "humanizado":
                y += rng.gauss(0, 0.02)
                p += rng.gauss(0, 0.02)
            dx, dy = mira.ir_para(y, p)
            if dx or dy:
                tt = t0 + f * (t1 - t0)
                if perfil.tipo == "humano":      # carimbo de tempo do navegador não é perfeitamente regular
                    tt += rng.gauss(0, dt * 0.2)
                amostras.append([round(tt, 1), dx, dy, round(mira.yaw, 3), round(mira.pitch, 3)])

    def _deriva(t0: float, t1: float, h: float) -> None:
        """Movimento lento e irregular do mouse entre os alvos (a maioria dos humanos não fica parada)."""
        if t1 <= t0 or rng.random() < 0.15:
            return
        vy_, vp_ = rng.gauss(0, 3 + 6 * (1 - h)), rng.gauss(0, 2 + 3 * (1 - h))     # graus por segundo
        ys_, ps_, dur = mira.yaw, mira.pitch, (t1 - t0) / 1000
        mover(t0, t1, lambda f: (ys_ + vy_ * f * dur + 0.3 * math.sin(f * 7), ps_ + vp_ * f * dur))

    while t < fim - 200:
        classe = "refem" if modo == "refem" and rng_alvos.random() < ALVO["chance_refem"] else "inimigo"
        if modo == "aranha":
            if alvo_id % 2 == 0:
                yaw, pitch, dist = ARANHA["centro"]
                vida = fim                                   # o alvo do centro não some
            else:
                yaw = rng_alvos.choice((-1, 1)) * rng_alvos.uniform(*ARANHA["yaw"])
                pitch = rng_alvos.uniform(*ARANHA["pitch"])
                dist = rng_alvos.uniform(*ARANHA["dist"])
                vida = ARANHA["vida_ms"]
            raio_m = ARANHA["raio"]
        else:
            yaw = rng_alvos.uniform(-ALVO["yaw_max"], ALVO["yaw_max"])
            pitch = rng_alvos.uniform(*ALVO["pitch"])
            dist = rng_alvos.uniform(*ALVO["dist"])
            raio_m = ALVO["raio_inimigo"] if classe == "inimigo" else ALVO["raio_refem"]
            vida = ALVO["vida_ms"] if classe == "inimigo" else ALVO["vida_refem_ms"]
        raio = math.degrees(math.atan(raio_m / dist))
        ev.append({"tipo": "spawn", "t": round(t, 1), "alvo": alvo_id, "classe": classe,
                   "yaw": round(yaw, 3), "pitch": round(pitch, 3), "dist": round(dist, 3), "raio_graus": round(raio, 3)})

        if classe == "refem":
            # humanos às vezes atiram no refém por reflexo; bots com classificador não
            if perfil.tipo == "humano" and rng.random() < 0.12 * (1 - perfil.habilidade) + 0.02:
                t_tiro = t + rng.uniform(220, 420)
                _tiro(ev, amostras, t_tiro, mira, alvo_id, classe, yaw, pitch, acertou=True)
                ev.append({"tipo": "despawn", "t": round(t_tiro, 1), "alvo": alvo_id, "motivo": "acerto"})
                t = t_tiro
            else:
                if perfil.tipo == "humano":
                    _deriva(t, t + vida, perfil.habilidade)
                t += vida
                ev.append({"tipo": "despawn", "t": round(t, 1), "alvo": alvo_id, "motivo": "timeout"})
            alvo_id += 1
            t += ALVO["intervalo_ms"]
            continue

        y0, p0 = mira.yaw, mira.pitch
        D = math.hypot(_wrap(yaw - y0), pitch - p0)
        if perfil.tipo == "rage":
            reacao = rng.uniform(8, 25)
            t_ini = t + reacao
            mover(t_ini, t_ini + rng.uniform(1, 3) * dt, lambda f: (y0 + _wrap(yaw - y0) * f, p0 + (pitch - p0) * f))
            t_cur = t_ini + 3 * dt + rng.uniform(5, 15)
            erro = (rng.gauss(0, 0.05), rng.gauss(0, 0.05))
        elif perfil.tipo == "humanizado":
            reacao = rng.uniform(150, 230)
            dur = rng.uniform(180, 240)
            t_ini = t + reacao
            ey, ep = rng.gauss(0, 0.08), rng.gauss(0, 0.08)
            mover(t_ini, t_ini + dur, lambda f: (y0 + (_wrap(yaw - y0) + ey) * (f * f * (3 - 2 * f)),
                                                  p0 + (pitch - p0 + ep) * (f * f * (3 - 2 * f))))
            t_cur = t_ini + dur + rng.uniform(10, 30)
            erro = (ey, ep)
        else:
            h = perfil.habilidade
            reacao = rng.lognormvariate(math.log(perfil.extra.get("reacao_base", 380 - 200 * h)), 0.2)
            _deriva(t, t + reacao, h)
            t_cur = t + reacao
            cy, cp = mira.yaw, mira.pitch
            alvo_y, alvo_p = yaw, pitch
            for sub in range(3):
                dyaw, dp = _wrap(alvo_y - cy), alvo_p - cp
                d = math.hypot(dyaw, dp)
                if d < raio * 0.6:
                    break
                ganho = (perfil.ganho if sub == 0 else 1.0) * rng.gauss(1.0, perfil.dispersao if sub == 0 else perfil.dispersao * 0.5)
                lat = rng.gauss(perfil.vies_lateral, perfil.dispersao * 0.4)
                ux, uy = dyaw / d, dp / d
                fy = cy + dyaw * ganho - uy * d * lat
                fp = cp + dp * ganho + ux * d * lat
                mt = (80 - 30 * h) + (110 - 45 * h) * math.log2(d / (2 * raio) + 1)  # Lei de Fitts
                mt *= perfil.extra.get("rapidez", 1.0) * rng.uniform(0.85, 1.15)
                ys, ps = cy, cp
                mover(t_cur, t_cur + mt, lambda f, ys=ys, ps=ps, fy=fy, fp=fp: (ys + _wrap(fy - ys) * _min_jerk(f), ps + (fp - ps) * _min_jerk(f)))
                t_cur += mt + rng.uniform(0, 45)
                cy, cp = mira.yaw, mira.pitch
                # cliques "de ansiedade": jogadores menos experientes atiram durante a correção e erram
                if math.hypot(_wrap(alvo_y - cy), alvo_p - cp) > raio and rng.random() < 0.05 + 0.3 * (1 - h):
                    _tiro(ev, amostras, t_cur - rng.uniform(0, 20), mira, alvo_id, classe, yaw, pitch, acertou=False)
                if sub == 0 and rng.random() < 0.15 + 0.3 * (1 - h):
                    break  # impulsivo: atira logo após o primeiro movimento, acertando ou não
                if math.hypot(_wrap(alvo_y - cy), alvo_p - cp) < raio * 0.9 and rng.random() < 0.55 + 0.4 * h:
                    break
            erro = (_wrap(mira.yaw - yaw), mira.pitch - pitch)

        acertou = math.hypot(*erro) <= raio
        if t_cur - t > vida:
            t += vida
            ev.append({"tipo": "despawn", "t": round(t, 1), "alvo": alvo_id, "motivo": "timeout"})
        else:
            _tiro(ev, amostras, t_cur, mira, alvo_id, classe, yaw, pitch, acertou=acertou)
            if acertou:
                ev.append({"tipo": "despawn", "t": round(t_cur, 1), "alvo": alvo_id, "motivo": "acerto"})
                t = t_cur
            else:
                # errou: tenta de novo uma vez com correção rápida
                y1, p1 = mira.yaw, mira.pitch
                t2 = t_cur + rng.uniform(90, 180)
                mover(t_cur, t2, lambda f: (y1 + _wrap(yaw - y1) * _min_jerk(f), p1 + (pitch - p1) * _min_jerk(f)))
                if t2 - t <= vida:
                    _tiro(ev, amostras, t2, mira, alvo_id, classe, yaw, pitch, acertou=True)
                    ev.append({"tipo": "despawn", "t": round(t2, 1), "alvo": alvo_id, "motivo": "acerto"})
                    t = t2
                else:
                    t += vida
                    ev.append({"tipo": "despawn", "t": round(t, 1), "alvo": alvo_id, "motivo": "timeout"})
        alvo_id += 1
        t += 0 if modo == "aranha" else ALVO["intervalo_ms"]

    # amostras em lotes de 100 ms, como o jogo envia (antes dos eventos do mesmo período)
    ev = _intercalar(ev, amostras)
    ev.append({"tipo": "fim", "t": fim, "placar_cliente": 0})
    return ev


def _tiro(ev, amostras, t, mira, alvo_id, classe, yaw, pitch, acertou):
    ev.append({"tipo": "tiro", "t": round(t, 1), "yaw": round(mira.yaw, 3), "pitch": round(mira.pitch, 3),
               "acertou": alvo_id if acertou else None, "classe_acertada": classe if acertou else None,
               "alvo_proximo": alvo_id, "erro_yaw": round(_wrap(mira.yaw - yaw), 3), "erro_pitch": round(mira.pitch - pitch, 3)})


def _intercalar(ev: list[dict], amostras: list[list[float]]) -> list[dict]:
    lotes: dict[int, list] = {}
    for a in amostras:
        lotes.setdefault(int(a[0] // 100), []).append(a)
    out = [ev[0]]
    eventos = sorted(ev[1:], key=lambda e: e["t"])
    for b in sorted(lotes):
        out.append({"tipo": "amostras", "dados": lotes[b], "_t": (b + 1) * 100})
    out.extend(eventos)
    out.sort(key=lambda e: e.get("_t", e.get("t", 0)))
    for e in out:
        e.pop("_t", None)
    return out
