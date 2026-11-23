"""Fluxo completo: cadastro -> ranqueada -> telemetria -> resultado -> ranking -> validação."""
import math
import os
import random

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("NEUROAIM_DATA", str(tmp_path))
    monkeypatch.setenv("NEUROAIM_STAFF_PIN", "4242")
    import importlib

    from app import config, db, main
    importlib.reload(config)
    importlib.reload(db)
    importlib.reload(main)
    with TestClient(main.app) as c:
        yield c


def partida_simulada(seed=1, n_alvos=12, erro=0.3):
    """Gera eventos de um jogador simulado que faz flicks com leve overshoot."""
    rng = random.Random(seed)
    ev = [{"tipo": "inicio", "modo": "refem", "fov": 103, "sens": 1.0, "graus_por_contagem": 0.07,
           "tela": {"w": 1920, "h": 1080}, "hz_estimado": 1000}]
    t, yaw, pitch = 500.0, 0.0, 0.0
    for alvo in range(n_alvos):
        classe = "refem" if alvo % 5 == 4 else "inimigo"
        ty, tp = rng.uniform(-40, 40), rng.uniform(-10, 15)
        ev.append({"tipo": "spawn", "t": t, "alvo": alvo, "classe": classe, "yaw": ty, "pitch": tp, "dist": 12, "raio_graus": 1.5})
        if classe == "refem":
            t += 900
            ev.append({"tipo": "despawn", "t": t, "alvo": alvo, "motivo": "timeout"})
            continue
        dados, y0, p0 = [], yaw, pitch
        dur = 250 + rng.uniform(0, 150)
        for i in range(1, 60):
            f = i / 59
            amp = 0.25 if alvo % 2 == 0 else 0.0  # flicks pares passam do alvo e voltam
            if f < 0.7:
                prog = (1 + amp) * math.sin(f / 0.7 * math.pi / 2) ** 2
            else:
                prog = 1 + amp - amp * (f - 0.7) / 0.3
            yaw = y0 + (ty - y0) * prog
            pitch = p0 + (tp - p0) * prog
            dados.append([t + 180 + f * dur, 1, 0, yaw, pitch])
        ev.append({"tipo": "amostras", "dados": dados})
        t_tiro = t + 180 + dur + 20
        ey, ep = rng.gauss(0, erro), rng.gauss(0, erro)
        ev.append({"tipo": "tiro", "t": t_tiro, "yaw": ty + ey, "pitch": tp + ep, "acertou": alvo, "classe_acertada": "inimigo",
                   "alvo_proximo": alvo, "erro_yaw": ey, "erro_pitch": ep})
        ev.append({"tipo": "despawn", "t": t_tiro, "alvo": alvo, "motivo": "acerto"})
        t = t_tiro + 100
    ev.append({"tipo": "fim", "t": 30000.0, "placar_cliente": 999999})
    return ev


def test_fluxo_ranqueado(client):
    r = client.post("/api/players", json={"apelido": "Coldzinho", "nome": "Fulano", "contato": "(64) 99999-0000", "consentimento": True})
    assert r.status_code == 200, r.text
    pid = r.json()["player_id"]

    # mesmo contato com outra formatação -> duplicado
    r2 = client.post("/api/players", json={"apelido": "Outro", "nome": "Fulano", "contato": "64999990000", "consentimento": True})
    assert r2.status_code == 409

    r = client.post("/api/sessions", json={"player_id": pid, "ranqueado": True})
    assert r.status_code == 200
    s = r.json()
    assert s["seed"] == 20261130 and s["modo"] == "refem"

    # segunda ranqueada -> bloqueada
    assert client.post("/api/sessions", json={"player_id": pid, "ranqueado": True}).status_code == 409

    with client.websocket_connect("/ws/telao") as telao:
        assert telao.receive_json()["tipo"] == "ranking"
        with client.websocket_connect(f"/ws/jogo/{s['session_id']}") as ws:
            for e in partida_simulada():
                ws.send_json(e)
                if e["tipo"] == "inicio":
                    assert ws.receive_json()["tipo"] == "ack_inicio"
            res = ws.receive_json()
            assert ws.receive_json()["tipo"] == "coach"
        assert res["tipo"] == "resultado"
        st = res["stats"]
        assert st["acertos"] == 10 and st["acertos_refem"] == 0 and st["tiros"] == 10
        assert res["score"] == 100 * 10 + 2000  # placar do cliente ignorado
        assert 0.3 < st["overshoot_taxa"] < 0.7 and st["vel_pico_media"] > 0

    b = client.get("/api/bastidores/ultima").json()
    assert b["session_id"] == s["session_id"] and len(b["mapa_calor"]) == 64 and b["flicks"]
    assert b["coach"]["passos"] and client.get("/api/tco").json()["chamadas"] == 1

    top = client.get("/api/leaderboard").json()
    assert top[0]["apelido"] == "Coldzinho" and top[0]["status"] == "pendente"

    assert client.post(f"/api/sessions/{s['session_id']}/validacao", json={"status": "desclassificada"}).status_code == 401
    r = client.post(f"/api/sessions/{s['session_id']}/validacao", json={"status": "desclassificada", "motivo": "teste"},
                    headers={"X-Staff-Pin": "4242"})
    assert r.status_code == 200
    assert client.get("/api/leaderboard").json() == []

    csv_txt = client.get("/api/export/ranking.csv", headers={"X-Staff-Pin": "4242"}).text
    assert csv_txt.startswith("pos,apelido,nome,contato")


def test_janelas_anticheat():
    from app.stats import janelas_anticheat
    jan = janelas_anticheat(partida_simulada())
    assert len(jan) == 10 and len(jan[0]) == 60 and len(jan[0][0]) == 5
