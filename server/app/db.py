"""Persistência em SQLite (arquivo local no notebook do estande)."""
import json
import re
import sqlite3
import time
import uuid
from contextlib import contextmanager

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS players (
    id TEXT PRIMARY KEY,
    apelido TEXT NOT NULL,
    nome TEXT NOT NULL,
    contato TEXT NOT NULL,
    contato_norm TEXT NOT NULL UNIQUE,
    rank_declarado TEXT,
    consentimento INTEGER NOT NULL,
    ranqueado_usado INTEGER NOT NULL DEFAULT 0,
    criado_em REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    player_id TEXT REFERENCES players(id),
    modo TEXT NOT NULL,
    ranqueado INTEGER NOT NULL,
    seed INTEGER NOT NULL,
    duracao_s INTEGER NOT NULL,
    criado_em REAL NOT NULL,
    finalizado_em REAL,
    score INTEGER,
    reacao_media_ms REAL,
    stats_json TEXT,
    analises_json TEXT,
    validacao TEXT NOT NULL DEFAULT 'pendente',
    motivo TEXT,
    bot INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS ix_sessions_rank ON sessions(ranqueado, score DESC);
"""


@contextmanager
def connect():
    conn = sqlite3.connect(config.DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init() -> None:
    config.ensure_dirs()
    with connect() as c:
        c.executescript(SCHEMA)
        colunas = {r["name"] for r in c.execute("PRAGMA table_info(sessions)")}
        if "bot" not in colunas:   # banco criado por uma versão anterior
            c.execute("ALTER TABLE sessions ADD COLUMN bot INTEGER NOT NULL DEFAULT 0")


def normalizar_contato(contato: str) -> str:
    """E-mail em minúsculas; telefone só com dígitos. Evita cadastro duplicado."""
    contato = contato.strip().lower()
    if "@" in contato:
        return contato
    return re.sub(r"\D", "", contato)


class ContatoDuplicado(Exception):
    pass


def criar_player(apelido: str, nome: str, contato: str, rank_declarado: str | None, consentimento: bool) -> dict:
    pid = str(uuid.uuid4())
    norm = normalizar_contato(contato)
    with connect() as c:
        existente = c.execute("SELECT * FROM players WHERE contato_norm = ?", (norm,)).fetchone()
        if existente:
            raise ContatoDuplicado(existente["id"])
        c.execute(
            "INSERT INTO players VALUES (?,?,?,?,?,?,?,0,?)",
            (pid, apelido, nome, contato, norm, rank_declarado, int(consentimento), time.time()),
        )
    return get_player(pid)


def get_player(pid: str) -> dict | None:
    with connect() as c:
        row = c.execute("SELECT * FROM players WHERE id = ?", (pid,)).fetchone()
    return dict(row) if row else None


class RanqueadoJaUsado(Exception):
    pass


def criar_sessao(player_id: str | None, modo: str, ranqueado: bool, seed: int, duracao_s: int, bot: bool = False) -> dict:
    sid = str(uuid.uuid4())
    with connect() as c:
        if ranqueado:
            # Marca a tentativa como usada na criação: começou, contou.
            cur = c.execute(
                "UPDATE players SET ranqueado_usado = 1 WHERE id = ? AND ranqueado_usado = 0",
                (player_id,),
            )
            if cur.rowcount == 0:
                raise RanqueadoJaUsado(player_id)
        c.execute(
            "INSERT INTO sessions (id, player_id, modo, ranqueado, seed, duracao_s, criado_em, bot) VALUES (?,?,?,?,?,?,?,?)",
            (sid, player_id, modo, int(ranqueado), seed, duracao_s, time.time(), int(bot)),
        )
    return get_sessao(sid)


def get_sessao(sid: str) -> dict | None:
    with connect() as c:
        row = c.execute(
            "SELECT s.*, p.apelido FROM sessions s LEFT JOIN players p ON p.id = s.player_id WHERE s.id = ?",
            (sid,),
        ).fetchone()
    if not row:
        return None
    d = dict(row)
    d["stats"] = json.loads(d.pop("stats_json") or "null")
    d["analises"] = json.loads(d.pop("analises_json") or "null")
    d["ranqueado"] = bool(d["ranqueado"])
    d["bot"] = bool(d.get("bot"))
    return d


def finalizar_sessao(sid: str, score: int, stats: dict, analises: dict) -> dict:
    with connect() as c:
        c.execute(
            "UPDATE sessions SET finalizado_em = ?, score = ?, reacao_media_ms = ?, stats_json = ?, analises_json = ? WHERE id = ?",
            (time.time(), score, stats.get("reacao_media_ms"), json.dumps(stats), json.dumps(analises), sid),
        )
    return get_sessao(sid)


def validar_sessao(sid: str, status: str, motivo: str | None) -> dict | None:
    with connect() as c:
        c.execute("UPDATE sessions SET validacao = ?, motivo = ? WHERE id = ?", (status, motivo, sid))
    return get_sessao(sid)


def ranking(limite: int = 10, com_contato: bool = False) -> list[dict]:
    campos = "p.apelido, s.id AS session_id, s.score, s.reacao_media_ms, s.stats_json, s.validacao"
    if com_contato:
        campos += ", p.nome, p.contato, s.analises_json"
    with connect() as c:
        rows = c.execute(
            f"""SELECT {campos} FROM sessions s JOIN players p ON p.id = s.player_id
                WHERE s.ranqueado = 1 AND s.score IS NOT NULL AND s.validacao != 'desclassificada'
                ORDER BY s.score DESC, s.reacao_media_ms ASC LIMIT ?""",
            (limite,),
        ).fetchall()
    out = []
    for i, r in enumerate(rows, start=1):
        stats = json.loads(r["stats_json"] or "{}")
        item = {
            "pos": i,
            "apelido": r["apelido"],
            "session_id": r["session_id"],
            "score": r["score"],
            "precisao": stats.get("precisao"),
            "reacao_ms": r["reacao_media_ms"],
            "status": r["validacao"],
            "fases": {c: f.get("score") for c, f in (stats.get("fases") or {}).items()},   # pontos de cada fase
        }
        if com_contato:
            item["nome"] = r["nome"]
            item["contato"] = r["contato"]
            item["auditoria"] = _resumo_auditoria((json.loads(r["analises_json"] or "{}") or {}).get("auditoria"))
        out.append(item)
    return out


def _resumo_auditoria(a: dict | None) -> str:
    """Uma palavra para a planilha da equipe: 'ok', 'divergente (...)' ou 'sem auditoria'."""
    if not a or not a.get("aplicada"):
        return "erro: revisar" if a and a.get("erro") else "sem auditoria"
    if not a.get("divergente"):
        return "ok"
    return (f"divergente: {a.get('acertos_cliente')} acertos ditos pelo jogo, {a.get('acertos_validos')} conferidos, "
            f"{a.get('n_rejeitados', 0)} tiros recusados")


def coach_usos() -> list[dict]:
    """Uso do coach (fonte, tokens, ms) de todas as sessões finalizadas, para o painel de TCO."""
    with connect() as c:
        rows = c.execute("SELECT analises_json FROM sessions WHERE finalizado_em IS NOT NULL AND analises_json IS NOT NULL").fetchall()
    out = []
    for r in rows:
        coach = (json.loads(r["analises_json"]) or {}).get("coach") or {}
        if coach:
            out.append({"fonte": coach.get("fonte"), "ms": coach.get("ms"), **(coach.get("uso") or {})})
    return out


def ultima_sessao_finalizada() -> str | None:
    with connect() as c:
        row = c.execute("SELECT id FROM sessions WHERE finalizado_em IS NOT NULL ORDER BY finalizado_em DESC LIMIT 1").fetchone()
    return row["id"] if row else None
