"""Fluxo completo: cadastro -> ranqueada -> telemetria -> resultado -> ranking -> validação."""
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent))
from partidas import n_inimigos, partida_ranqueada, partida_simulada  # noqa: E402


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
    assert s["seed"] == 20261130 and s["modo"] == "ranqueada"
    assert [f["cenario"] for f in s["fases"]] == ["grade", "aranha", "rastreio"] and s["duracao_s"] == 60

    # segunda ranqueada -> bloqueada
    assert client.post("/api/sessions", json={"player_id": pid, "ranqueado": True}).status_code == 409

    with client.websocket_connect("/ws/telao") as telao:
        assert telao.receive_json()["tipo"] == "ranking"
        with client.websocket_connect(f"/ws/jogo/{s['session_id']}") as ws:
            for e in partida_ranqueada():
                ws.send_json(e)
                if e["tipo"] == "inicio":
                    assert ws.receive_json()["tipo"] == "ack_inicio"
            res = ws.receive_json()
            assert ws.receive_json()["tipo"] == "coach"
        assert res["tipo"] == "resultado"
        st, f = res["stats"], res["stats"]["fases"]
        assert set(f) == {"grade", "aranha", "rastreio"} and st["acertos_refem"] == 0
        assert st["acertos"] == st["tiros"] == f["grade"]["acertos"] + f["aranha"]["acertos"]
        assert res["score"] == sum(x["score"] for x in f.values()) and res["score"] != 999999   # placar do cliente ignorado
        assert f["rastreio"]["fracao_no_alvo"] > 0.6
        assert 0.3 < st["overshoot_taxa"] < 0.7 and st["vel_pico_media"] > 0                  # métricas da ida e volta
        aud = res["analises"]["auditoria"]
        assert aud["aplicada"] and not aud["divergente"] and aud["acertos_validos"] == st["acertos"]

    b = client.get("/api/bastidores/ultima").json()
    assert b["session_id"] == s["session_id"] and len(b["mapa_calor"]) == 64 and b["flicks"]
    assert b["coach"]["passos"] and client.get("/api/tco").json()["chamadas"] == 1

    top = client.get("/api/leaderboard").json()
    assert top[0]["apelido"] == "Coldzinho" and top[0]["status"] == "pendente"

    csv_txt = client.get("/api/export/ranking.csv", headers={"X-Staff-Pin": "4242"}).text
    assert ",ok," in csv_txt.splitlines()[1]   # coluna da auditoria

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
    assert len(jan) == n_inimigos() and len(jan[0]) == 60 and len(jan[0][0]) == 5


def test_treino_de_um_cenario(client):
    r = client.post("/api/sessions", json={"modo": "rastreio", "ranqueado": False})
    assert r.status_code == 200
    s = r.json()
    assert s["modo"] == "rastreio" and s["fases"] == [{"cenario": "rastreio", "duracao_s": 30}]
    assert client.post("/api/sessions", json={"modo": "flick"}).json()["modo"] == "aranha"   # nome antigo do coach
