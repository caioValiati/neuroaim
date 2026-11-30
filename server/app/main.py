"""Backend do NeuroAim: sessões, telemetria, pontuação, ranking e telão.

Rodar (na pasta server/):  uvicorn app.main:app --reload --port 8000
"""
from __future__ import annotations

import asyncio
import csv
import io
import json
import logging
import random
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI, Header, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import analises, auditoria, bastidores, coach, config, db
from .stats import calcular_score, calcular_stats_sessao

log = logging.getLogger("neuroaim")


@asynccontextmanager
async def lifespan(_: FastAPI):
    db.init()
    await asyncio.to_thread(analises.aquecer)   # carrega os ONNX antes da primeira partida
    tarefa = asyncio.create_task(asyncio.to_thread(_aquecer_coach))   # em paralelo: não atrasa a subida do backend
    yield
    tarefa.cancel()


def _aquecer_coach() -> None:
    log.warning("coach SLM (%s): %s", coach.MODELO, coach.aquecer_slm())


app = FastAPI(title="NeuroAim", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=config.CORS_ORIGINS, allow_methods=["*"], allow_headers=["*"])

# Outro computador na rede (ex.: o notebook que mostra o telão) só pode LER o telão. Cadastro, partidas, validação e
# exportação de contatos ficam restritos ao próprio notebook do jogo, mesmo com o backend aberto na rede (--host 0.0.0.0).
LIBERADO_NA_REDE = ("/telao", "/ws/telao", "/api/bastidores/", "/api/tco", "/api/leaderboard", "/api/health")
LOCAIS = {"127.0.0.1", "::1", "localhost", "testclient"}


class SoTelaoNaRede:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] in ("http", "websocket"):
            host = (scope.get("client") or ("",))[0]
            caminho = scope.get("path", "")
            leitura = scope["type"] == "websocket" or scope.get("method") in ("GET", "HEAD", "OPTIONS")
            if host not in LOCAIS and not (leitura and caminho.startswith(LIBERADO_NA_REDE)):
                if scope["type"] == "websocket":
                    await send({"type": "websocket.close", "code": 1008})
                    return
                await send({"type": "http.response.start", "status": 403, "headers": [(b"content-type", b"text/plain; charset=utf-8")]})
                await send({"type": "http.response.body", "body": "Fora deste computador, só o telão.".encode()})
                return
        await self.app(scope, receive, send)


app.add_middleware(SoTelaoNaRede)


# ---------------------------------------------------------------- telão (broadcast)
class Telao:
    """Envia os eventos ao vivo para os telões.

    Cada telão tem a própria fila e a própria tarefa de envio: um telão lento ou com a conexão caída (Wi-Fi, hotspot)
    nunca trava a partida, e quando a fila enche o que sai primeiro são as amostras de mira (as mais numerosas).
    A cada 10 s vai um "ping": o telão que ficar 25 s sem receber nada reconecta sozinho.
    """
    FILA = 300

    def __init__(self) -> None:
        self.conexoes: dict[WebSocket, asyncio.Queue] = {}

    def conectar(self, ws: WebSocket) -> asyncio.Queue:
        fila: asyncio.Queue = asyncio.Queue(self.FILA)
        self.conexoes[ws] = fila
        return fila

    def desconectar(self, ws: WebSocket) -> None:
        self.conexoes.pop(ws, None)

    async def enviar(self, msg: dict) -> None:
        for ws, fila in list(self.conexoes.items()):
            if fila.full():
                if msg.get("tipo") == "mira_ao_vivo":
                    continue                       # descarta amostra de mira antes de qualquer outra coisa
                try:
                    fila.get_nowait()              # abre espaço jogando fora o mais antigo
                except asyncio.QueueEmpty:
                    pass
            fila.put_nowait(msg)

    async def ranking(self) -> None:
        await self.enviar({"tipo": "ranking", "top": db.ranking(10)})

    async def tco(self) -> None:
        await self.enviar(await asyncio.to_thread(lambda: bastidores.tco(db.coach_usos())))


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
    modo: Literal["grade", "aranha", "rastreio", "refem", "flick"] = "grade"   # treino: um cenário ("flick" = aranha)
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
        modo = "aranha" if s.modo == "flick" else s.modo
        seed, duracao = random.randint(1, 2**31 - 1), s.duracao_s or config.DURACAO_TREINO[modo]
    try:
        sessao = db.criar_sessao(s.player_id, modo, s.ranqueado, seed, duracao, bot=s.bot)
    except db.RanqueadoJaUsado:
        raise HTTPException(409, "Este jogador já usou a tentativa ranqueada.")
    return {"session_id": sessao["id"], "modo": modo, "seed": seed, "duracao_s": duracao, "ranqueado": s.ranqueado,
            "fases": config.fases_da(sessao)}


@app.get("/api/sessions/{sid}")
def ver_sessao(sid: str):
    sessao = db.get_sessao(sid)
    if not sessao:
        raise HTTPException(404, "Sessão não encontrada")
    return sessao


@app.get("/api/leaderboard")
def leaderboard(limite: int = 10):
    return db.ranking(max(1, min(limite, 100)))


def _eventos(sid: str) -> list[dict]:
    caminho = config.SESSIONS_DIR / f"{sid}.jsonl"
    if not caminho.exists():
        return []
    return [json.loads(l) for l in caminho.read_text(encoding="utf-8").splitlines() if l.strip()]


@app.get("/api/bastidores/ultima")
def bastidores_ultima():
    sid = db.ultima_sessao_finalizada()
    if not sid:
        raise HTTPException(404, "Nenhuma partida finalizada ainda")
    return bastidores_sessao(sid)


@app.get("/api/bastidores/{sid}")
def bastidores_sessao(sid: str):
    """Mesmo conteúdo que o telão de bastidores recebe ao vivo (para recarregar a página ou rever uma partida)."""
    sessao = db.get_sessao(sid)
    if not sessao or not sessao["finalizado_em"]:
        raise HTTPException(404, "Sessão não encontrada ou não finalizada")
    eventos, _ = _auditar(sessao, _eventos(sid))
    dados = bastidores.montar(sessao, eventos, sessao["stats"] or {}, sessao["analises"] or {}, sessao["score"],
                              _eventos_flick(sessao, eventos))
    dados["coach"] = (sessao["analises"] or {}).get("coach")
    return dados


@app.get("/api/tco")
def ver_tco():
    return bastidores.tco(db.coach_usos())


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
    w = csv.DictWriter(buf, fieldnames=["pos", "apelido", "nome", "contato", "score", "precisao", "reacao_ms", "status", "auditoria", "session_id"], extrasaction="ignore")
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
                    await telao.enviar({"tipo": "sessao_inicio", "session_id": sid, "apelido": sessao.get("apelido"),
                                        "modo": sessao["modo"], "ranqueado": sessao["ranqueado"], "bot": sessao["bot"],
                                        "duracao_s": sessao["duracao_s"], "fases": config.fases_da(sessao)})
                elif tipo == "fase":
                    # telões: em que fase a pessoa está (e quanto dura)
                    await telao.enviar({"tipo": "fase_ao_vivo", "session_id": sid, "apelido": sessao.get("apelido"),
                                        "fase": msg.get("fase"), "indice": msg.get("indice"), "duracao_s": msg.get("duracao_s")})
                elif tipo == "amostras" and telao.conexoes:
                    # mira ao vivo no telão de bastidores: até 8 pontos por lote (~10 lotes por segundo)
                    pts = [[round(a[0]), round(a[3], 2), round(a[4], 2)] for a in msg.get("dados", [])]
                    if pts:
                        await telao.enviar({"tipo": "mira_ao_vivo", "session_id": sid, "pts": bastidores._decimar(pts, 7)})
                elif tipo in ("spawn", "despawn") and telao.conexoes:
                    await telao.enviar({"tipo": "alvo_ao_vivo", "session_id": sid, **{k: msg.get(k) for k in
                                        ("t", "alvo", "classe", "yaw", "pitch", "raio_graus", "motivo")},
                                        "evento": tipo})
                elif tipo == "tiro":
                    tiros += 1
                    acertos += msg.get("classe_acertada") == "inimigo"
                    t = msg.get("t", 0)
                    await telao.enviar({"tipo": "tiro_ao_vivo", "session_id": sid, "t": t, "yaw": msg.get("yaw"),
                                        "pitch": msg.get("pitch"), "classe": msg.get("classe_acertada")})
                    if t - ultimo_envio > 500:  # no máximo 2 atualizações por segundo no telão
                        ultimo_envio = t
                        await telao.enviar({"tipo": "sessao_ao_vivo", "session_id": sid, "apelido": sessao.get("apelido"),
                                            "t": t, "acertos": acertos, "tiros": tiros})
                elif tipo == "fim":
                    arq.flush()
                    resultado, auditados = await asyncio.to_thread(_finalizar, sessao, eventos)
                    await ws.send_json({"tipo": "resultado", "session_id": sid, **resultado})
                    await telao.enviar({"tipo": "resultado", "session_id": sid, "apelido": sessao.get("apelido"), **resultado})
                    if telao.conexoes:
                        await telao.enviar(await asyncio.to_thread(bastidores.montar, sessao, auditados, resultado["stats"],
                                                                   resultado["analises"], resultado["score"],
                                                                   _eventos_flick(sessao, auditados)))
                    if sessao["ranqueado"]:
                        await telao.ranking()
                    # Coach depois do resultado: o jogador já vê o placar enquanto o SLM pensa
                    dica = await asyncio.to_thread(coach.treinar, resultado["stats"], resultado["analises"])
                    resultado["analises"]["coach"] = dica
                    db.finalizar_sessao(sid, resultado["score"], resultado["stats"], resultado["analises"])
                    await ws.send_json({"tipo": "coach", **dica})
                    await telao.enviar({"tipo": "coach", "session_id": sid, "apelido": sessao.get("apelido"), **dica})
                    await telao.tco()
                    break
    except WebSocketDisconnect:
        pass


def _auditar(sessao: dict, eventos: list[dict]) -> tuple[list[dict], dict]:
    """Eventos com os acertos conferidos pelo backend (ver auditoria.py) e o relatório da conferência."""
    if not auditoria.deve_auditar(sessao):
        return eventos, {"aplicada": False}
    try:
        return auditoria.auditar(eventos, sessao["seed"], config.fases_da(sessao))
    except Exception as e:   # a partida nunca trava; a equipe vê o erro na auditoria e revisa
        log.exception("falha na auditoria da sessão %s", sessao["id"])
        return eventos, {"aplicada": False, "erro": type(e).__name__, "divergente": True}


def _eventos_flick(sessao: dict, eventos: list[dict]) -> list[dict]:
    """Eventos da fase de flick (ida e volta na ranqueada): entrada do mapa de calor da CNN e dos flicks do telão."""
    fases = auditoria.fases_da_sessao(eventos, config.fases_da(sessao))
    f = next((x for x in fases if x["cenario"] == "aranha"), None) or next((x for x in fases if x["cenario"] != "rastreio"), None)
    return auditoria.eventos_da_fase(eventos, f) if f else []


def _finalizar(sessao: dict, eventos: list[dict]) -> tuple[dict, list[dict]]:
    """Pontuação, estatísticas e IAs a partir dos eventos auditados (o placar do cliente é ignorado)."""
    auditados, relatorio = _auditar(sessao, eventos)
    stats = calcular_stats_sessao(auditados, sessao["seed"], config.fases_da(sessao))
    score = calcular_score(stats)
    an = analises.analisar(auditados, stats, _eventos_flick(sessao, auditados))
    an["auditoria"] = relatorio
    db.finalizar_sessao(sessao["id"], score, stats, an)
    return {"score": score, "stats": stats, "analises": an}, auditados


# ---------------------------------------------------------------- WebSocket do telão
@app.websocket("/ws/telao")
async def ws_telao(ws: WebSocket):
    await ws.accept()
    fila = telao.conectar(ws)
    await fila.put({"tipo": "ranking", "top": db.ranking(10)})
    await fila.put(bastidores.tco(db.coach_usos()))

    async def enviar() -> None:
        while True:
            try:
                msg = await asyncio.wait_for(fila.get(), timeout=10)
            except asyncio.TimeoutError:
                msg = {"tipo": "ping"}             # sinal de vida para o telão
            await ws.send_json(msg)

    async def receber() -> None:
        while True:
            await ws.receive_text()                # o telão não envia nada útil; serve para notar a desconexão

    tarefas = [asyncio.create_task(enviar()), asyncio.create_task(receber())]
    try:
        await asyncio.wait(tarefas, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for t in tarefas:
            t.cancel()
        telao.desconectar(ws)


# Telão estático em /telao (página única)
if config.TELAO_DIR.exists():
    app.mount("/telao", StaticFiles(directory=config.TELAO_DIR, html=True), name="telao")
