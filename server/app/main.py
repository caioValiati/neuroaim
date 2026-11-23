"""Backend do NeuroAim: sessões, telemetria, pontuação, ranking e telão.

Rodar (na pasta server/):  uvicorn app.main:app --reload --port 8000
"""
from __future__ import annotations

import asyncio
import csv
import io
import json
import random
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI, Header, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import analises, coach, config, db
from .stats import calcular_score, calcular_stats


@asynccontextmanager
async def lifespan(_: FastAPI):
    db.init()
    yield


app = FastAPI(title="NeuroAim", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=config.CORS_ORIGINS, allow_methods=["*"], allow_headers=["*"])


# ---------------------------------------------------------------- telão (broadcast)
class Telao:
    def __init__(self) -> None:
        self.conexoes: set[WebSocket] = set()

    async def enviar(self, msg: dict) -> None:
        mortas = []
        for ws in list(self.conexoes):
            try:
                await ws.send_json(msg)
            except Exception:
                mortas.append(ws)
        for ws in mortas:
            self.conexoes.discard(ws)

    async def ranking(self) -> None:
        await self.enviar({"tipo": "ranking", "top": db.ranking(10)})


telao = Telao()


# ---------------------------------------------------------------- REST
class NovoPlayer(BaseModel):
    apelido: str = Field(min_length=2, max_length=20)
    nome: str = Field(min_length=2, max_length=80)
    contato: str = Field(min_length=5, max_length=120)
    rank_declarado: str | None = Field(default=None, max_length=40)
    consentimento: bool


class NovaSessao(BaseModel):
    player_id: str | None = None
    modo: Literal["flick", "refem", "tracking"] = "flick"
    ranqueado: bool = False
    duracao_s: int | None = Field(default=None, ge=15, le=60)   # treino sugerido pelo coach
    bot: bool = False                                           # bot de visão: joga o cenário da ranqueada, sem contar


class Validacao(BaseModel):
    status: Literal["validada", "desclassificada", "pendente"]
    motivo: str | None = None


def _exigir_staff(pin: str | None) -> None:
    if pin != config.STAFF_PIN:
        raise HTTPException(401, "PIN da equipe inválido")


@app.get("/api/health")
def health():
    return {"ok": True}


@app.post("/api/players")
def criar_player(p: NovoPlayer):
    if not p.consentimento:
        raise HTTPException(400, "É preciso aceitar o uso dos dados para participar do ranking.")
    try:
        player = db.criar_player(p.apelido.strip(), p.nome.strip(), p.contato, p.rank_declarado, True)
    except db.ContatoDuplicado as e:
        existente = db.get_player(str(e))
        raise HTTPException(409, {
            "erro": "contato_ja_cadastrado",
            "player_id": existente["id"],
            "apelido": existente["apelido"],
            "ranqueado_disponivel": not existente["ranqueado_usado"],
        })
    return {"player_id": player["id"], "apelido": player["apelido"], "ranqueado_disponivel": True}


@app.post("/api/sessions")
def criar_sessao(s: NovaSessao):
    if s.bot:
        s.ranqueado, s.player_id = False, None
        modo, seed, duracao = config.RANKED["modo"], config.RANKED["seed"], config.RANKED["duracao_s"]
    elif s.ranqueado:
        if not s.player_id or not db.get_player(s.player_id):
            raise HTTPException(400, "Partida ranqueada exige jogador cadastrado.")
        modo, seed, duracao = config.RANKED["modo"], config.RANKED["seed"], config.RANKED["duracao_s"]
    else:
        modo, seed, duracao = s.modo, random.randint(1, 2**31 - 1), s.duracao_s or config.DURACAO_TREINO[s.modo]
    try:
        sessao = db.criar_sessao(s.player_id, modo, s.ranqueado, seed, duracao, bot=s.bot)
    except db.RanqueadoJaUsado:
        raise HTTPException(409, "Este jogador já usou a tentativa ranqueada.")
    return {"session_id": sessao["id"], "modo": modo, "seed": seed, "duracao_s": duracao, "ranqueado": s.ranqueado}


@app.get("/api/sessions/{sid}")
def ver_sessao(sid: str):
    sessao = db.get_sessao(sid)
    if not sessao:
        raise HTTPException(404, "Sessão não encontrada")
    return sessao


@app.get("/api/leaderboard")
def leaderboard(limite: int = 10):
    return db.ranking(max(1, min(limite, 100)))


@app.post("/api/sessions/{sid}/validacao")
async def validar(sid: str, v: Validacao, x_staff_pin: str | None = Header(default=None)):
    _exigir_staff(x_staff_pin)
    sessao = db.validar_sessao(sid, v.status, v.motivo)
    if not sessao:
        raise HTTPException(404, "Sessão não encontrada")
    await telao.ranking()
    return sessao


@app.get("/api/export/ranking.csv", response_class=PlainTextResponse)
def exportar(x_staff_pin: str | None = Header(default=None)):
    _exigir_staff(x_staff_pin)
    buf = io.StringIO()
    linhas = db.ranking(1000, com_contato=True)
    w = csv.DictWriter(buf, fieldnames=["pos", "apelido", "nome", "contato", "score", "precisao", "reacao_ms", "status", "session_id"])
    w.writeheader()
    w.writerows(linhas)
    return buf.getvalue()


# ---------------------------------------------------------------- WebSocket do jogo
@app.websocket("/ws/jogo/{sid}")
async def ws_jogo(ws: WebSocket, sid: str):
    sessao = db.get_sessao(sid)
    if not sessao or sessao["finalizado_em"]:
        await ws.close(code=4404)
        return
    await ws.accept()
    caminho = config.SESSIONS_DIR / f"{sid}.jsonl"
    eventos: list[dict] = []
    if sessao.get("bot") and not caminho.exists():   # rótulo para o retreino do anti-cheat
        caminho.write_text(json.dumps({"tipo": "meta", "bot": True}) + "\n", encoding="utf-8")
    acertos = tiros = 0
    ultimo_envio = 0.0
    try:
        with caminho.open("a", encoding="utf-8") as arq:
            while True:
                msg = await ws.receive_json()
                eventos.append(msg)
                arq.write(json.dumps(msg) + "\n")
                tipo = msg.get("tipo")
                if tipo == "inicio":
                    await ws.send_json({"tipo": "ack_inicio", "session_id": sid})
                elif tipo == "tiro":
                    tiros += 1
                    acertos += msg.get("classe_acertada") == "inimigo"
                    t = msg.get("t", 0)
                    if t - ultimo_envio > 500:  # no máximo 2 atualizações por segundo no telão
                        ultimo_envio = t
                        await telao.enviar({"tipo": "sessao_ao_vivo", "session_id": sid, "apelido": sessao.get("apelido"),
                                            "t": t, "acertos": acertos, "tiros": tiros})
                elif tipo == "fim":
                    arq.flush()
                    resultado = await asyncio.to_thread(_finalizar, sid, eventos, sessao["duracao_s"])
                    await ws.send_json({"tipo": "resultado", "session_id": sid, **resultado})
                    await telao.enviar({"tipo": "resultado", "session_id": sid, "apelido": sessao.get("apelido"), **resultado})
                    if sessao["ranqueado"]:
                        await telao.ranking()
                    # Coach depois do resultado: o jogador já vê o placar enquanto o SLM pensa
                    dica = await asyncio.to_thread(coach.treinar, resultado["stats"], resultado["analises"])
                    resultado["analises"]["coach"] = dica
                    db.finalizar_sessao(sid, resultado["score"], resultado["stats"], resultado["analises"])
                    await ws.send_json({"tipo": "coach", **dica})
                    await telao.enviar({"tipo": "coach", "session_id": sid, "apelido": sessao.get("apelido"), **dica})
                    break
    except WebSocketDisconnect:
        pass


def _finalizar(sid: str, eventos: list[dict], duracao_s: float) -> dict:
    stats = calcular_stats(eventos, duracao_s)
    score = calcular_score(stats)
    an = analises.analisar(eventos, stats)
    db.finalizar_sessao(sid, score, stats, an)
    return {"score": score, "stats": stats, "analises": an}


# ---------------------------------------------------------------- WebSocket do telão
@app.websocket("/ws/telao")
async def ws_telao(ws: WebSocket):
    await ws.accept()
    telao.conexoes.add(ws)
    await ws.send_json({"tipo": "ranking", "top": db.ranking(10)})
    try:
        while True:
            await ws.receive_text()  # mantém a conexão; o telão não envia nada útil
    except WebSocketDisconnect:
        telao.conexoes.discard(ws)


# Telão estático em /telao (página única)
if config.TELAO_DIR.exists():
    app.mount("/telao", StaticFiles(directory=config.TELAO_DIR, html=True), name="telao")
