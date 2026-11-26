"""Auditoria dos acertos no modo refém (uma fase, formato das partidas antigas).

As 3 fases da ranqueada atual estão em test_ranqueada.py.
"""
import copy
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from partidas import SEED_REFEM, n_inimigos, partida_simulada  # noqa: E402

from app.auditoria import auditar, deve_auditar, direcao, sequencia_alvos  # noqa: E402
from app.stats import calcular_score, calcular_stats  # noqa: E402

SEED, MODO, DUR = SEED_REFEM, "refem", 30
SESSOES_REAIS = Path(__file__).resolve().parents[2] / "data" / "sessions"


def _auditar(ev):
    return auditar(ev, SEED, MODO, DUR)


def _tiros(ev):
    return [e for e in ev if e["tipo"] == "tiro"]


def test_sequencia_igual_a_do_jogo():
    # Valores gravados pelo jogo (game/src/rng.ts) em partidas reais da ranqueada
    a = sequencia_alvos(SEED, MODO, 2)
    assert [round(a[0][k], 3) for k in ("yaw", "pitch", "dist")] == [-4.068, 4.94, 12.405]
    assert [round(a[1][k], 3) for k in ("yaw", "pitch", "dist")] == [3.732, -2.475, 13.677]
    assert round(a[0]["raio_graus"], 3) == 1.616 and a[0]["classe"] == a[1]["classe"] == "inimigo"


def test_jogador_honesto_nao_perde_nada():
    ev = partida_simulada()
    corrigidos, rel = _auditar(ev)
    assert not rel["divergente"], rel
    assert rel["acertos_validos"] == rel["acertos_cliente"] == n_inimigos()
    assert calcular_score(calcular_stats(corrigidos, DUR)) == calcular_score(calcular_stats(ev, DUR))


def _sessoes_ranqueadas_reais():
    if not SESSOES_REAIS.exists():
        return []
    primeiro = sequencia_alvos(SEED, MODO, 1)[0]
    out = []
    for arq in sorted(SESSOES_REAIS.glob("*.jsonl")):
        ev = [json.loads(l) for l in arq.read_text(encoding="utf-8").splitlines() if l.strip()]
        sp = next((e for e in ev if e.get("tipo") == "spawn"), None)
        if sp and abs(sp["yaw"] - primeiro["yaw"]) < 0.01 and abs(sp["dist"] - primeiro["dist"]) < 0.01:
            out.append(pytest.param(ev, id=arq.stem[:8]))
    return out


@pytest.mark.parametrize("ev", _sessoes_ranqueadas_reais() or [pytest.param(None, marks=pytest.mark.skip("sem partidas reais"))])
def test_partidas_reais_passam_sem_divergencia(ev):
    """Partidas jogadas de verdade (pessoas e o bot de visão) no cenário da ranqueada.

    Seed, tempos, mira e reféns têm de bater sempre. Estas partidas são de antes do visual blockout:
    o drone tinha rotores fora da hitbox e o raycast contava o visual, então um tiro no rotor
    (até ~1,8 × o raio) pode cair como "mira longe do alvo". Hoje só a hitbox conta (alvos.ts).
    """
    _, rel = _auditar(ev)
    assert rel["n_inconsistencias"] == 0, rel
    assert rel["refem_validos"] == rel["refem_cliente"], rel
    assert all(r["motivo"] == "mira longe do alvo" for r in rel["rejeitados"]), rel
    assert rel["acertos_cliente"] - rel["acertos_validos"] <= 1, rel


def test_acerto_inventado_longe_do_alvo_e_recusado():
    ev = partida_simulada()
    tiro = _tiros(ev)[0]
    # mira (e a amostra do mouse logo antes) 10° para o lado, mas o cliente continua dizendo que acertou
    for e in ev:
        if e["tipo"] == "amostras":
            e["dados"] = [[s[0], s[1], s[2], s[3] + 10, s[4]] if tiro["t"] - 5 <= s[0] <= tiro["t"] else s
                          for s in e["dados"]]
    tiro["yaw"] += 10
    corrigidos, rel = _auditar(ev)
    assert rel["divergente"] and rel["acertos_validos"] == n_inimigos() - 1
    assert rel["rejeitados"][0]["motivo"] == "mira longe do alvo"
    assert calcular_stats(corrigidos, DUR)["acertos"] == n_inimigos() - 1


def test_mira_que_nao_bate_com_o_mouse_e_recusada():
    ev = partida_simulada()
    _tiros(ev)[0]["yaw"] += 0.2   # ainda dentro do alvo, mas não é um estado real da mira
    _, rel = _auditar(ev)
    assert rel["acertos_validos"] == n_inimigos() - 1
    assert "mouse" in rel["rejeitados"][0]["motivo"]


def test_dois_acertos_no_mesmo_alvo():
    ev = partida_simulada()
    i = ev.index(_tiros(ev)[0])
    ev.insert(i + 1, {**ev[i], "t": ev[i]["t"]})          # mesmo tiro repetido antes do despawn
    _, rel = _auditar(ev)
    assert rel["acertos_cliente"] == n_inimigos() + 1 and rel["acertos_validos"] == n_inimigos()


def test_refem_escondido_conta_como_refem():
    ev = partida_simulada()
    k = next(i for i, a in enumerate(sequencia_alvos(SEED, MODO, 16)) if a["classe"] == "refem")
    sp = next(e for e in ev if e["tipo"] == "spawn" and e["alvo"] == k)
    t = sp["t"] + 400
    y, p = sp["yaw"], sp["pitch"]
    i = ev.index(sp)
    ev[i + 1:i + 1] = [{"tipo": "amostras", "dados": [[t - 5, 1, 0, y, p]]},
                       {"tipo": "tiro", "t": t, "yaw": y, "pitch": p, "acertou": None, "classe_acertada": None,
                        "alvo_proximo": k, "erro_yaw": 0, "erro_pitch": 0}]
    corrigidos, rel = _auditar(ev)
    assert rel["refem_cliente"] == 0 and rel["refem_validos"] == 1 and rel["divergente"]
    st = calcular_stats(corrigidos, DUR)
    assert st["acertos_refem"] == 1 and calcular_score(st) < calcular_score(calcular_stats(ev, DUR))


def test_classe_vem_da_seed_e_nao_do_cliente():
    ev = partida_simulada()
    for e in ev:
        if e["tipo"] == "spawn":
            e["classe"] = "inimigo"                          # cliente diz que nunca houve refém
    corrigidos, rel = _auditar(ev)
    assert rel["n_inconsistencias"] > 0
    classes = [e["classe"] for e in corrigidos if e["tipo"] == "spawn"]
    assert classes == [a["classe"] for a in sequencia_alvos(SEED, MODO, len(classes))]


def test_alvos_nascendo_rapido_demais_nao_contam():
    ev = partida_simulada()
    ev2 = copy.deepcopy(ev)
    # tudo 150 ms mais cedo a partir do segundo alvo: menos que os 180 ms entre alvos
    segundo = [e for e in ev2 if e["tipo"] == "spawn"][1]["t"]
    for e in ev2:
        if e.get("t", 0) >= segundo and e["tipo"] != "fim":
            e["t"] -= 150
        if e["tipo"] == "amostras":
            e["dados"] = [[s[0] - 150 if s[0] >= segundo else s[0], *s[1:]] for s in e["dados"]]
    _, rel = _auditar(ev2)
    assert rel["divergente"] and rel["acertos_validos"] < n_inimigos()


def test_tiro_depois_do_fim_da_vida_do_alvo():
    ev = partida_simulada()
    tiro = _tiros(ev)[0]
    sp = next(e for e in ev if e["tipo"] == "spawn" and e["alvo"] == tiro["acertou"])
    t_tiro = tiro["t"]
    atraso = sp["t"] + 1600 + 500 - t_tiro               # alvo "vivo" por 2,1 s
    for e in ev:
        if e.get("t", 0) >= t_tiro and e["tipo"] != "fim":
            e["t"] += atraso
        if e["tipo"] == "amostras":
            e["dados"] = [[s[0] + atraso if s[0] >= t_tiro - 5 - 1e-6 else s[0], *s[1:]] for s in e["dados"]]
    _, rel = _auditar(ev)
    assert rel["acertos_validos"] == n_inimigos() - 1


def test_so_audita_cenario_fixo():
    assert deve_auditar({"ranqueado": True, "bot": False})
    assert deve_auditar({"ranqueado": False, "bot": True})
    assert not deve_auditar({"ranqueado": False, "bot": False})


def test_direcao_segue_a_camera_do_jogo():
    x, y, z = direcao(0, 0)
    assert (round(x, 6), round(y, 6), round(z, 6)) == (0, 0, -1)       # yaw 0 olha para -Z
    assert direcao(90, 0)[0] < -0.99                                    # yaw positivo vira para a esquerda
    assert direcao(0, 30)[1] == pytest.approx(0.5)
