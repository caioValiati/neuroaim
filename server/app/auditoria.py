"""Auditoria dos acertos: o backend confere cada tiro em vez de confiar no que o jogo diz.

O navegador decide o acerto com um raycast e manda `acertou`/`classe_acertada`. Na ranqueada (e no
bot) o cenário é fixo pela seed e o jogador não sai do lugar, então o backend refaz cada fase
(cenarios.py, espelho de game/src/cenarios.ts) e checa a geometria e o tempo de cada tiro:

- posição e classe de cada alvo vêm da seed, não do cliente;
- refém e ida e volta: um alvo por vez, com o tempo de vida e o intervalo do jogo;
- grade: 3 alvos vivos, e cada alvo novo só nasce depois de um acerto conferido, na casa que o
  PRNG sorteia a partir daquele acerto;
- a mira do tiro precisa bater com o fluxo de amostras do mouse;
- tiro de inimigo longe demais do alvo é recusado; tiro dentro do refém conta como refém,
  mesmo que o cliente diga que errou.
- rastreio: não há tiro; o tempo na mira é calculado pelo servidor (stats.stats_rastreio).

Há uma faixa de dúvida na borda do alvo (hitbox poligonal e animação de entrada): ali vale a palavra
do cliente, para nunca tirar ponto de quem jogou limpo. Quem decide a premiação continua sendo a
equipe; a auditoria só deixa a pontuação honesta e aponta divergências.
"""
from __future__ import annotations

import math

from . import cenarios as C
from .cenarios import mulberry32, rng_fase   # noqa: F401  (mulberry32 é reexportado para os testes)

TOL_QUADRO_MS = 250.0     # atraso de quadro (ou engasgo): o timeout só é checado no próximo frame
TOL_ARRED_MS = 1.0        # tempos chegam arredondados a 0,1 ms
TOL_ANGULO = 0.01         # graus (yaw/pitch chegam com 3 casas)
TOL_POSICAO = 0.01        # graus/metros entre o alvo da seed e o que o cliente diz
FOLGA_ERRO = 1.2          # além de 1,2 × o raio máximo do inimigo é erro certo
FOLGA_REFEM = 0.85        # dentro de 0,85 × a cápsula do refém é acerto certo
POP_MS = 80.0             # animação de entrada do alvo (alvos.ts)
PULSO = 0.04              # folga extra de escala


# ---------------------------------------------------------------- fases da sessão
def fases_da_sessao(eventos: list[dict], fases_cfg: list[dict]) -> list[dict]:
    """Fases como o cliente jogou: [{cenario, indice, t0, t1, duracao_s, escala}].

    Sem eventos "fase" (partidas antigas), a sessão inteira é uma fase do primeiro cenário, a partir de t=0.
    """
    marcas = [e for e in eventos if e.get("tipo") == "fase"]
    if not marcas:
        f = fases_cfg[0]
        return [{"cenario": f["cenario"], "indice": 0, "t0": 0.0, "t1": f["duracao_s"] * 1000.0,
                 "duracao_s": f["duracao_s"], "escala": 1.0}]
    out = []
    for m in marcas:
        dur = float(m.get("duracao_s") or 0)
        t0 = float(m.get("t", 0))
        out.append({"cenario": m.get("fase"), "indice": m.get("indice"), "t0": t0, "t1": t0 + dur * 1000.0,
                    "duracao_s": dur, "escala": float(m.get("escala") or 1.0)})
    return out


def eventos_da_fase(eventos: list[dict], fase: dict) -> list[dict]:
    """Eventos de alvo e tiro de uma fase (pelo campo `fase` e pelo tempo) e todas as amostras do mouse."""
    out = []
    for e in eventos:
        tipo = e.get("tipo")
        if tipo == "amostras":
            out.append(e)
        elif tipo in ("spawn", "despawn", "tiro"):
            if e.get("fase", fase["cenario"]) != fase["cenario"]:
                continue
            t = float(e.get("t", 0))
            if fase["t0"] - TOL_ARRED_MS <= t <= fase["t1"] + TOL_QUADRO_MS:
                out.append(e)
    return out


# ---------------------------------------------------------------- geometria (convenção do Three.js, ver angulos.ts)
def direcao(yaw: float, pitch: float) -> tuple[float, float, float]:
    y, p = math.radians(yaw), math.radians(pitch)
    return (-math.sin(y) * math.cos(p), math.sin(p), -math.cos(y) * math.cos(p))


def angulo(yaw1: float, pitch1: float, yaw2: float, pitch2: float) -> float:
    """Distância angular de verdade (graus) entre duas direções."""
    a, b = direcao(yaw1, pitch1), direcao(yaw2, pitch2)
    return math.degrees(math.acos(max(-1.0, min(1.0, _dot(a, b)))))


def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _norm(a):
    n = math.sqrt(_dot(a, a)) or 1.0
    return (a[0] / n, a[1] / n, a[2] / n)


def dist_raio_ponto(dir_mira, centro) -> float:
    """Distância (m) do centro do alvo ao raio da mira que sai do olho. Alvo atrás do olho = infinito."""
    proj = _dot(centro, dir_mira)
    if proj <= 0:
        return math.inf
    perp = _sub(centro, (dir_mira[0] * proj, dir_mira[1] * proj, dir_mira[2] * proj))
    return math.sqrt(_dot(perp, perp))


def dentro_capsula(dir_mira, centro, raio: float, meio: float) -> bool:
    """O raio da mira cruza a cápsula vertical do refém (CapsuleGeometry em modelos.ts, virada para o olho)?"""
    z = _norm((-centro[0], -centro[1], -centro[2]))                  # do alvo para o olho
    x = _norm(_cross((0.0, 1.0, 0.0), z))
    eixo = _cross(z, x)                                               # y local
    a = (centro[0] - eixo[0] * meio, centro[1] - eixo[1] * meio, centro[2] - eixo[2] * meio)
    b = (centro[0] + eixo[0] * meio, centro[1] + eixo[1] * meio, centro[2] + eixo[2] * meio)
    return _dist_raio_segmento(dir_mira, a, b) <= raio


def _dist_raio_segmento(d, a, b) -> float:
    """Menor distância entre o raio (origem, direção unitária d, t ≥ 0) e o segmento a–b."""
    u = _sub(b, a)
    uu, ud = _dot(u, u), _dot(u, d)
    ad, au = _dot(a, d), _dot(a, u)
    den = uu - ud * ud
    s = (ud * ad - au) / den if den > 1e-12 else 0.0
    melhor = math.inf
    for s in (min(1.0, max(0.0, s)), 0.0, 1.0):
        p = (a[0] + u[0] * s, a[1] + u[1] * s, a[2] + u[2] * s)
        t = max(0.0, _dot(p, d))
        q = _sub(p, (d[0] * t, d[1] * t, d[2] * t))
        melhor = min(melhor, math.sqrt(_dot(q, q)))
    return melhor


def _escala_max(idade_ms: float) -> float:
    return min(1.0, max(0.0, idade_ms) / POP_MS) * (1 + PULSO)


def _escala_min(idade_ms: float) -> float:
    return min(1.0, max(0.0, idade_ms - 50.0) / POP_MS) * (1 - PULSO)


def _wrap180(a: float) -> float:
    return (a + 180.0) % 360.0 - 180.0


# ---------------------------------------------------------------- mira do tiro
def _mira_real(amostras: list[list[float]], t: float, yaw: float, pitch: float) -> tuple[float, float] | None:
    """A mira do tiro tem de ser um estado real da mira: o de alguma amostra perto do tiro, o das
    últimas amostras antes dele (mouse parado; um evento do mouse pode ser processado logo depois
    do clique) ou o início (0, 0) se o mouse não mexeu. Devolve esse estado, ou None se não bater."""
    antes = [s for s in amostras if s[0] <= t]
    candidatos = [(s[3], s[4]) for s in amostras if t - 100 <= s[0] <= t + 100]
    candidatos += [(s[3], s[4]) for s in antes[-3:]]
    if len(antes) < 3:
        candidatos.append((0.0, 0.0))
    for y, p in candidatos:
        if abs(_wrap180(yaw - y)) <= TOL_ANGULO and abs(pitch - p) <= TOL_ANGULO:
            return (yaw, pitch)
    return None


def _mira_do_mouse(amostras: list[list[float]], t: float) -> tuple[float, float]:
    antes = [s for s in amostras if s[0] <= t]
    return (antes[-1][3], antes[-1][4]) if antes else (0.0, 0.0)


# ---------------------------------------------------------------- auditoria
class _Relatorio:
    def __init__(self) -> None:
        self.rejeitados: list[dict] = []
        self.inconsistencias: list[dict] = []
        self.acertos_cli = self.refem_cli = self.acertos_ok = self.refem_ok = 0

    def recusar(self, t: float, motivo: str, fase: str) -> None:
        self.rejeitados.append({"t": t, "motivo": motivo, "fase": fase})

    def inconsistente(self, t: float, motivo: str, fase: str) -> None:
        self.inconsistencias.append({"t": t, "motivo": motivo, "fase": fase})


def auditar(eventos: list[dict], seed: int, fases_cfg: list[dict] | str, duracao_s: float | None = None) -> tuple[list[dict], dict]:
    """Devolve (eventos corrigidos, relatório).

    `fases_cfg`: lista [{cenario, duracao_s}] do cenário oficial. Por compatibilidade, aceita um cenário
    (str) + `duracao_s` para uma fase só. Nos eventos corrigidos, spawns usam a posição e a classe da
    seed e cada tiro traz o veredito do backend em `acertou`/`classe_acertada`. O JSONL bruto não muda.
    """
    if isinstance(fases_cfg, str):
        fases_cfg = [{"cenario": fases_cfg, "duracao_s": duracao_s or 30}]
    rel = _Relatorio()
    fases = fases_da_sessao(eventos, fases_cfg)
    amostras = sorted((s for e in eventos if e.get("tipo") == "amostras" for s in e.get("dados", [])), key=lambda s: s[0])

    # a ordem e a duração das fases têm de ser as do cenário oficial, sem alvo aumentado
    if [(f["cenario"], float(f["duracao_s"])) for f in fases] != [(f["cenario"], float(f["duracao_s"])) for f in fases_cfg]:
        rel.inconsistente(0.0, "fases diferentes do cenário oficial", "")
    for f in fases:
        if abs(f["escala"] - 1.0) > 1e-6:
            rel.inconsistente(f["t0"], "tamanho de alvo diferente do oficial", f["cenario"])

    novos: dict[int, dict] = {}   # id(evento original) -> evento corrigido
    vistos: set[int] = set()
    for f in fases:
        evs = eventos_da_fase(eventos, f)
        for e in evs:
            if e.get("tipo") != "amostras":
                vistos.add(id(e))
        if f["cenario"] == "grade":
            novos.update(_auditar_grade(evs, seed, f, amostras, rel))
        elif f["cenario"] in ("refem", "aranha"):
            novos.update(_auditar_sequencial(evs, seed, f, amostras, rel))
        # rastreio: sem tiro; o tempo na mira é calculado pelo servidor (stats.stats_rastreio)

    corrigidos = []
    for e in eventos:
        if e.get("tipo") == "tiro":
            rel.acertos_cli += e.get("classe_acertada") == "inimigo"
            rel.refem_cli += e.get("classe_acertada") == "refem"
        if id(e) in novos:
            corrigidos.append(novos[id(e)])
        elif e.get("tipo") == "tiro" and id(e) not in vistos:
            if e.get("acertou") is not None:
                rel.recusar(float(e.get("t", 0)), "tiro fora do tempo das fases", e.get("fase", ""))
            corrigidos.append({**e, "acertou": None, "classe_acertada": None})
        elif e.get("tipo") == "tiro" and e.get("fase") == "rastreio":
            corrigidos.append({**e, "acertou": None, "classe_acertada": None})   # no rastreio o clique não vale
        else:
            corrigidos.append(e)

    relatorio = {
        "aplicada": True,
        "acertos_cliente": rel.acertos_cli, "acertos_validos": rel.acertos_ok,
        "refem_cliente": rel.refem_cli, "refem_validos": rel.refem_ok,
        "rejeitados": rel.rejeitados[:20], "n_rejeitados": len(rel.rejeitados),
        "inconsistencias": rel.inconsistencias[:20], "n_inconsistencias": len(rel.inconsistencias),
    }
    relatorio["divergente"] = bool(rel.rejeitados or rel.inconsistencias
                                   or rel.acertos_cli != rel.acertos_ok or rel.refem_cli != rel.refem_ok)
    return corrigidos, relatorio


def _alvo(classe: str, yaw: float, pitch: float, dist: float, raio_m: float, vida_ms: float) -> dict:
    return {"classe": classe, "yaw": yaw, "pitch": pitch, "dist": dist, "raio_m": raio_m,
            "raio_graus": C.raio_graus(raio_m, dist), "vida_ms": vida_ms}


def _spawn_corrigido(e: dict, a: dict) -> dict:
    return {**e, "classe": a["classe"], "yaw": round(a["yaw"], 3), "pitch": round(a["pitch"], 3),
            "dist": round(a["dist"], 3), "raio_graus": round(a["raio_graus"], 3)}


def _confere_posicao(sp: dict, a: dict) -> bool:
    return (sp.get("classe") == a["classe"]
            and abs(_wrap180(float(sp.get("yaw", 0)) - a["yaw"])) <= TOL_POSICAO
            and abs(float(sp.get("pitch", 0)) - a["pitch"]) <= TOL_POSICAO
            and abs(float(sp.get("dist", 0)) - a["dist"]) <= TOL_POSICAO)


def _julgar_tiro(e: dict, vivos: list[dict], amostras, rel: _Relatorio, fase: dict) -> tuple[dict | None, str | None, str | None]:
    """Veredito de um tiro diante dos alvos vivos: (janela atingida, classe, motivo da recusa)."""
    t = float(e.get("t", 0))
    yaw, pitch = float(e.get("yaw", 0)), float(e.get("pitch", 0))
    reivindicado = e.get("acertou")
    mira_real = _mira_real(amostras, t, yaw, pitch)
    motivo = None
    if mira_real is None:
        motivo = "mira do tiro não bate com o movimento do mouse"
        d = direcao(*_mira_do_mouse(amostras, t))   # no refém, vale a posição real do mouse
    else:
        d = direcao(yaw, pitch)

    # refém dentro da mira conta, mesmo que o cliente diga que errou
    for j in vivos:
        a, idade = j["alvo"], t - j["t0"]
        if a["classe"] != "refem" or j["atingido"]:
            continue
        centro = tuple(c * a["dist"] for c in direcao(a["yaw"], a["pitch"]))
        certo = _escala_min(idade) > 0 and dentro_capsula(
            d, centro, 0.75 * a["raio_m"] * _escala_min(idade) * FOLGA_REFEM, 0.8 * a["raio_m"] * _escala_min(idade))
        if certo or (reivindicado == j["id"] and mira_real is not None):
            return j, "refem", motivo

    if reivindicado is None or motivo:
        return None, None, motivo if reivindicado is not None else None
    j = next((x for x in vivos if x["id"] == reivindicado), None)
    if j is None:
        ja = any(x["id"] == reivindicado and x["atingido"] for x in fase.get("_todas", []))
        return None, None, "alvo já tinha sido atingido" if ja else "acerto num alvo que não estava vivo"
    if j["atingido"]:
        return None, None, "alvo já tinha sido atingido"
    if not j["valido"]:
        return None, None, j["motivo_invalido"]
    a, idade = j["alvo"], t - j["t0"]
    centro = tuple(c * a["dist"] for c in direcao(a["yaw"], a["pitch"]))
    if dist_raio_ponto(d, centro) > a["raio_m"] * _escala_max(idade) * FOLGA_ERRO:
        return None, None, "mira longe do alvo"
    return j, a["classe"], None


def _tiro_corrigido(e: dict, j: dict | None, classe: str | None, vivos: list[dict]) -> dict:
    yaw, pitch = float(e.get("yaw", 0)), float(e.get("pitch", 0))
    perto = min(vivos, key=lambda x: angulo(yaw, pitch, x["alvo"]["yaw"], x["alvo"]["pitch"]), default=None)
    novo = {**e, "acertou": j["id"] if j else None, "classe_acertada": classe,
            "alvo_proximo": perto["id"] if perto else None}
    if perto:
        novo["erro_yaw"] = round(_wrap180(yaw - perto["alvo"]["yaw"]), 3)
        novo["erro_pitch"] = round(pitch - perto["alvo"]["pitch"], 3)
    else:
        novo["erro_yaw"] = novo["erro_pitch"] = None
    return novo


def _registrar(veredito: str | None, rel: _Relatorio) -> None:
    rel.acertos_ok += veredito == "inimigo"
    rel.refem_ok += veredito == "refem"


def _auditar_sequencial(evs: list[dict], seed: int, fase: dict, amostras, rel: _Relatorio) -> dict[int, dict]:
    """Refém e ida e volta: um alvo por vez, na ordem que a seed manda."""
    cen = fase["cenario"]
    rng = C.rng_fase(seed, cen)
    spawns = [e for e in evs if e.get("tipo") == "spawn"]
    despawn = {}
    for e in evs:
        if e.get("tipo") == "despawn" and e.get("alvo") not in despawn:
            despawn[e.get("alvo")] = e

    if cen == "refem":
        R = C.REFEM
        primeiro, intervalo = R["primeiro_spawn_ms"], R["intervalo_ms"]
    else:
        primeiro, intervalo = 0.0, 0.0
    fim_ms = fase["t1"] + TOL_QUADRO_MS

    janelas = []
    fim_anterior = None
    for k, sp in enumerate(spawns):
        if cen == "refem":
            classe, y, p, d = C.alvo_refem(rng)
            R = C.REFEM
            a = _alvo(classe, y, p, d, R["raio_inimigo"] if classe == "inimigo" else R["raio_refem"],
                      R["vida_ms"] if classe == "inimigo" else R["vida_refem_ms"])
        else:
            y, p, d = C.alvo_aranha(k, rng)
            a = _alvo("inimigo", y, p, d, C.ARANHA["raio"], math.inf if k % 2 == 0 else C.ARANHA["vida_ms"])
        t0 = float(sp.get("t", 0))
        minimo = fase["t0"] + primeiro if fim_anterior is None else fim_anterior + intervalo
        valido, motivo = True, None
        if t0 < minimo - TOL_ARRED_MS:
            valido, motivo = False, "alvo nasceu antes do tempo do jogo"
            rel.inconsistente(t0, motivo, cen)
        if not _confere_posicao(sp, a):
            rel.inconsistente(t0, f"alvo {k + 1} diferente do cenário da seed", cen)
        vida_max = t0 + a["vida_ms"] + TOL_QUADRO_MS
        dp = despawn.get(sp.get("alvo"))
        t1 = min(float(dp["t"]) if dp else fim_ms, vida_max, fim_ms)
        janelas.append({"id": sp.get("alvo"), "t0": t0, "t1": max(t0, t1), "alvo": a, "valido": valido,
                        "motivo_invalido": motivo, "atingido": False, "evento": sp})
        fim_anterior = max(t0, t1)
    fase["_todas"] = janelas

    novos: dict[int, dict] = {id(j["evento"]): _spawn_corrigido(j["evento"], j["alvo"]) for j in janelas}
    for e in evs:
        if e.get("tipo") != "tiro":
            continue
        t = float(e.get("t", 0))
        vivos = [j for j in janelas if j["t0"] - TOL_ARRED_MS <= t <= j["t1"] + TOL_ARRED_MS]
        if t > fim_ms:
            j, classe, motivo = None, None, "tiro fora do tempo da partida" if e.get("acertou") is not None else None
        elif not vivos:
            j, classe, motivo = None, None, "nenhum alvo vivo nesse instante" if e.get("acertou") is not None else None
        else:
            j, classe, motivo = _julgar_tiro(e, vivos, amostras, rel, fase)
        if j:
            j["atingido"] = True
            j["t1"] = min(j["t1"], t)
        _registrar(classe, rel)
        if motivo:
            rel.recusar(t, motivo, cen)
        novos[id(e)] = _tiro_corrigido(e, j, classe, vivos)
    return novos


def _auditar_grade(evs: list[dict], seed: int, fase: dict, amostras, rel: _Relatorio) -> dict[int, dict]:
    """Grade: 3 alvos vivos; cada alvo novo nasce na casa que o PRNG sorteia a partir de um acerto conferido."""
    cen = "grade"
    G = C.GRADE
    rng = C.rng_fase(seed, cen)
    ocupadas: set[int] = set()
    fila: list[int] = []
    for _ in range(G["vivos"]):
        c = C.sortear_celula(rng, ocupadas, -1)
        ocupadas.add(c)
        fila.append(c)
    fim_ms = fase["t1"] + TOL_QUADRO_MS
    despawn = {}
    for e in evs:
        if e.get("tipo") == "despawn" and e.get("alvo") not in despawn:
            despawn[e.get("alvo")] = e

    janelas: list[dict] = []
    fase["_todas"] = janelas
    novos: dict[int, dict] = {}
    for e in evs:
        tipo = e.get("tipo")
        t = float(e.get("t", 0))
        if tipo == "spawn":
            esperado = fila.pop(0) if fila else None
            cel = C.celula_de(float(e.get("yaw", 0)), float(e.get("pitch", 0)))
            valido, motivo = True, None
            if esperado is None:
                valido, motivo = False, "alvo nasceu sem acerto antes"
            elif cel != esperado or abs(float(e.get("dist", 0)) - G["dist"]) > TOL_POSICAO or e.get("classe") != "inimigo":
                valido, motivo = False, "alvo fora da casa sorteada pela seed"
            if t < fase["t0"] - TOL_ARRED_MS:
                valido, motivo = False, "alvo nasceu antes da fase"
            if not valido:
                rel.inconsistente(t, motivo, cen)
            celula = esperado if esperado is not None else (cel if cel is not None else 0)
            y, p, d = C.celula_grade(celula)
            a = _alvo("inimigo", y, p, d, G["raio"], math.inf)
            dp = despawn.get(e.get("alvo"))
            t1 = min(float(dp["t"]) if dp else fim_ms, fim_ms)
            janelas.append({"id": e.get("alvo"), "t0": t, "t1": max(t, t1), "alvo": a, "celula": celula, "valido": valido,
                            "motivo_invalido": motivo, "atingido": False})
            novos[id(e)] = _spawn_corrigido(e, a)
        elif tipo == "tiro":
            vivos = [j for j in janelas if j["t0"] - TOL_ARRED_MS <= t <= j["t1"] + TOL_ARRED_MS and not j["atingido"]]
            if t > fim_ms:
                j, classe, motivo = None, None, "tiro fora do tempo da partida" if e.get("acertou") is not None else None
            else:
                j, classe, motivo = _julgar_tiro(e, vivos, amostras, rel, fase)
            if j:
                j["atingido"] = True
                j["t1"] = min(j["t1"], t)
                # o acerto conferido libera a casa e sorteia a próxima (igual ao jogo)
                ocupadas.discard(j["celula"])
                c = C.sortear_celula(rng, ocupadas, j["celula"])
                ocupadas.add(c)
                fila.append(c)
            _registrar(classe, rel)
            if motivo:
                rel.recusar(t, motivo, cen)
            novos[id(e)] = _tiro_corrigido(e, j, classe, vivos)
    return novos


def deve_auditar(sessao: dict) -> bool:
    """Ranqueada e bot usam o cenário fixo e alvo em tamanho normal: dá para conferir.
    No treino a seed é aleatória, o coach muda o tamanho do alvo e a pontuação não vale prêmio."""
    return bool(sessao.get("ranqueado") or sessao.get("bot"))


def sequencia_alvos(seed: int, modo: str, n: int) -> list[dict]:
    """Os n primeiros alvos de uma fase de refém (ou de ida e volta), na ordem em que nascem."""
    rng = C.rng_fase(seed, modo)
    out = []
    for k in range(n):
        if modo == "refem":
            classe, y, p, d = C.alvo_refem(rng)
            R = C.REFEM
            out.append(_alvo(classe, y, p, d, R["raio_inimigo"] if classe == "inimigo" else R["raio_refem"],
                             R["vida_ms"] if classe == "inimigo" else R["vida_refem_ms"]))
        else:
            y, p, d = C.alvo_aranha(k, rng)
            out.append(_alvo("inimigo", y, p, d, C.ARANHA["raio"], math.inf if k % 2 == 0 else C.ARANHA["vida_ms"]))
    return out
