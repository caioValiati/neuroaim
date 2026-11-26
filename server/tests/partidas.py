"""Partidas simuladas para os testes, com os mesmos cenários do jogo (app/cenarios.py)."""
import math
import random

from app import cenarios as C
from app.auditoria import sequencia_alvos
from app.config import RANKED

SEED_REFEM = 20261130    # partidas antigas da ranqueada (modo refém, sem eventos de fase)
INICIO = {"tipo": "inicio", "modo": "refem", "fov": 103, "sens": 1.0, "graus_por_contagem": 0.07,
          "tela": {"w": 1920, "h": 1080}, "hz_estimado": 1000}


def partida_simulada(seed=1, n_alvos=16, erro=0.3):
    """Refém, uma fase só, no formato antigo (sem eventos de fase): jogador honesto que deixa os reféns sumirem.

    Os alvos seguem a seed e o tempo segue as regras do jogo (primeiro alvo aos 400 ms,
    180 ms entre um alvo e outro), então a auditoria do backend precisa aceitar todos os acertos.
    """
    rng = random.Random(seed)
    ev = [dict(INICIO)]
    t, yaw, pitch = 400.0, 0.0, 0.0
    n_inimigo = 0
    for alvo, a in enumerate(sequencia_alvos(SEED_REFEM, "refem", n_alvos)):
        ty, tp = a["yaw"], a["pitch"]
        ev.append({"tipo": "spawn", "t": t, "alvo": alvo, "classe": a["classe"], "yaw": round(ty, 3),
                   "pitch": round(tp, 3), "dist": round(a["dist"], 3), "raio_graus": round(a["raio_graus"], 3)})
        if a["classe"] == "refem":
            t += a["vida_ms"] + 16
            ev.append({"tipo": "despawn", "t": t, "alvo": alvo, "motivo": "timeout"})
            t += 196
            continue
        dados = []
        t_tiro, yaw, pitch = _flick(dados, rng, t + 180, yaw, pitch, ty, tp, a["raio_graus"], 0.25 if n_inimigo % 2 == 0 else 0.0, erro)
        n_inimigo += 1
        ev.append({"tipo": "amostras", "dados": dados})
        ev.append({"tipo": "tiro", "t": t_tiro, "yaw": yaw, "pitch": pitch, "acertou": alvo, "classe_acertada": "inimigo",
                   "alvo_proximo": alvo, "erro_yaw": round(yaw - ty, 3), "erro_pitch": round(pitch - tp, 3)})
        ev.append({"tipo": "despawn", "t": t_tiro, "alvo": alvo, "motivo": "acerto"})
        t = t_tiro + 196
    ev.append({"tipo": "fim", "t": 30000.0, "placar_cliente": 999999})
    return ev


def n_inimigos(n_alvos=16):
    return sum(a["classe"] == "inimigo" for a in sequencia_alvos(SEED_REFEM, "refem", n_alvos))


def _flick(dados, rng, t_ini, y0, p0, ty, tp, raio_graus, amp, erro):
    """Flick com leve overshoot (amp) até o alvo e ajuste fino; devolve (t do tiro, yaw, pitch) do tiro."""
    dur = 250 + rng.uniform(0, 150)
    for i in range(1, 60):
        f = i / 59
        prog = (1 + amp) * math.sin(f / 0.7 * math.pi / 2) ** 2 if f < 0.7 else 1 + amp - amp * (f - 0.7) / 0.3
        dados.append([round(t_ini + f * dur, 1), 1, 0, round(y0 + (ty - y0) * prog, 3), round(p0 + (tp - p0) * prog, 3)])
    t_tiro = round(t_ini + dur + 20, 1)
    ey, ep = rng.gauss(0, erro), rng.gauss(0, erro)
    k = min(1.0, 0.5 * raio_graus / (math.hypot(ey, ep) or 1))   # sempre dentro do alvo
    yaw, pitch = round(ty + ey * k, 3), round(tp + ep * k, 3)
    dados.append([round(t_tiro - 5, 1), 1, 0, yaw, pitch])
    return t_tiro, yaw, pitch


class _Cliente:
    """Imita game/src/partida.ts: ids de alvo sequenciais, eventos com `fase` e tempos arredondados."""

    def __init__(self, seed_jogador: int):
        self.rng = random.Random(seed_jogador)
        self.ev = [{**INICIO, "modo": "ranqueada", "fases": RANKED["fases"]}]
        self.proximo_id = 0
        self.yaw = self.pitch = 0.0

    def spawn(self, fase, t, classe, yaw, pitch, dist, raio_m):
        i = self.proximo_id
        self.proximo_id += 1
        self.ev.append({"tipo": "spawn", "fase": fase, "t": round(t, 1), "alvo": i, "classe": classe, "yaw": round(yaw, 3),
                        "pitch": round(pitch, 3), "dist": round(dist, 3), "raio_graus": round(C.raio_graus(raio_m, dist), 3)})
        return i

    def despawn(self, fase, t, alvo, motivo):
        self.ev.append({"tipo": "despawn", "fase": fase, "t": round(t, 1), "alvo": alvo, "motivo": motivo})

    def tiro(self, fase, t, alvo, ty, tp, dados):
        self.ev.append({"tipo": "amostras", "dados": dados})
        self.ev.append({"tipo": "tiro", "fase": fase, "t": t, "yaw": self.yaw, "pitch": self.pitch, "acertou": alvo,
                        "classe_acertada": "inimigo" if alvo is not None else None, "alvo_proximo": alvo,
                        "erro_yaw": round(self.yaw - ty, 3), "erro_pitch": round(self.pitch - tp, 3)})

    def mirar(self, fase, t_ini, ty, tp, raio_graus, amp, erro=0.3):
        dados = []
        t, self.yaw, self.pitch = _flick(dados, self.rng, t_ini, self.yaw, self.pitch, ty, tp, raio_graus, amp, erro)
        return t, dados


def partida_ranqueada(seed_jogador=1, intervalo_telas_ms=4000.0, seed=None):
    """Ranqueada inteira (grade → ida e volta → rastreio) jogada por um jogador honesto, como o jogo manda os eventos."""
    seed = RANKED["seed"] if seed is None else seed
    cli = _Cliente(seed_jogador)
    t = 0.0
    for i, f in enumerate(RANKED["fases"]):
        cen, dur = f["cenario"], f["duracao_s"] * 1000.0
        t0 = round(t + intervalo_telas_ms, 1)
        t1 = t0 + dur
        cli.ev.append({"tipo": "fase", "fase": cen, "indice": i, "t": t0, "duracao_s": f["duracao_s"], "escala": 1})
        cli.ev.append({"tipo": "amostras", "dados": [[t0, 0, 0, 0, 0]]})
        cli.yaw = cli.pitch = 0.0
        rng = C.rng_fase(seed, cen)
        vivos: dict[int, tuple] = {}
        if cen == "grade":
            G = C.GRADE
            ocupadas: set[int] = set()

            def nova(tn, excluir):
                c = C.sortear_celula(rng, ocupadas, excluir)
                ocupadas.add(c)
                y, p, d = C.celula_grade(c)
                vivos[cli.spawn(cen, tn, "inimigo", y, p, d, G["raio"])] = (y, p, d, c)

            for _ in range(G["vivos"]):
                nova(t0, -1)
            tc = t0
            while True:
                alvo, (y, p, d, c) = next(iter(vivos.items()))
                t_tiro, dados = cli.mirar(cen, tc + 120, y, p, C.raio_graus(G["raio"], d), 0.0)
                if t_tiro >= t1:
                    break
                cli.tiro(cen, t_tiro, alvo, y, p, dados)
                cli.despawn(cen, t_tiro, alvo, "acerto")
                del vivos[alvo]
                ocupadas.discard(c)
                nova(t_tiro, c)
                tc = t_tiro
        elif cen == "aranha":
            A = C.ARANHA
            k, tc = 0, t0
            while True:
                y, p, d = C.alvo_aranha(k, rng)
                alvo = cli.spawn(cen, tc, "inimigo", y, p, d, A["raio"])
                vivos = {alvo: (y, p, d)}
                k += 1
                t_tiro, dados = cli.mirar(cen, tc + 180, y, p, C.raio_graus(A["raio"], d), 0.25 if k % 2 else 0.0)
                if t_tiro >= t1:
                    break
                cli.tiro(cen, t_tiro, alvo, y, p, dados)
                cli.despawn(cen, t_tiro, alvo, "acerto")
                vivos = {}
                tc = t_tiro
        else:   # rastreio: acompanha o alvo com 60 ms de atraso, sem clicar
            R = C.RASTREIO
            traj = C.TrajetoriaRastreio(rng, dur)
            alvo = cli.spawn(cen, t0, "inimigo", traj.yaw_em(0), R["pitch"], R["dist"], R["raio"])
            vivos = {alvo: None}
            dados, tau = [], t0 + 8
            while tau < t1:
                cli.yaw, cli.pitch = round(traj.yaw_em(tau - t0 - 60), 3), R["pitch"]
                dados.append([round(tau, 1), 1, 0, cli.yaw, cli.pitch])
                tau += 8
            cli.ev.append({"tipo": "amostras", "dados": dados})
        for alvo in list(vivos):
            cli.despawn(cen, t1, alvo, "fim")
        cli.ev.append({"tipo": "fase_fim", "fase": cen, "t": round(t1, 1)})
        t = t1
    cli.ev.append({"tipo": "fim", "t": round(t + 10, 1), "placar_cliente": 999999})
    return cli.ev
