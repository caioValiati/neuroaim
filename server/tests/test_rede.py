"""Fora do notebook do jogo, o backend só serve o telão (leitura)."""
from fastapi.testclient import TestClient

from app.main import app


def _cliente(host: str) -> TestClient:
    return TestClient(app, client=(host, 50000))


def test_outro_computador_so_le_o_telao():
    c = _cliente("192.168.0.20")
    assert c.get("/api/tco").status_code == 200
    assert c.get("/api/leaderboard").status_code == 200
    assert c.get("/telao/").status_code == 200
    with c.websocket_connect("/ws/telao") as ws:
        assert ws.receive_json()["tipo"]
    assert c.post("/api/players", json={"nome": "x", "contato": "x@x.com"}).status_code == 403
    assert c.post("/api/sessions", json={"modo": "aranha"}).status_code == 403
    assert c.get("/api/export/ranking.csv").status_code == 403


def test_o_proprio_notebook_continua_livre():
    c = _cliente("127.0.0.1")
    assert c.get("/api/health").status_code == 200
    assert c.post("/api/sessions", json={"modo": "aranha", "ranqueado": False}).status_code == 200
