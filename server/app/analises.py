"""Ponto único onde as IAs analisam uma sessão finalizada.

Os modelos ficam em ml/modelos/*.onnx e rodam com ONNX Runtime (CPU, sem PyTorch).
Modelo ausente ou com erro -> o campo volta None e o jogo mostra "em treinamento".
"""
from __future__ import annotations

import logging
import time
from functools import lru_cache

import numpy as np

from . import config
from .stats import FEATURES_RANK, janelas_anticheat, mapa_calor, stats_flick, vetor_rank

log = logging.getLogger("neuroaim.analises")
RANKS = ["Prata", "Ouro", "Diamante", "Imortal", "Global"]
PADROES = {"consistente": "Consistente", "disperso": "Disperso", "nao_chega": "Não chega no alvo", "passa_do_alvo": "Passa do alvo"}


@lru_cache(maxsize=None)
def _sessao(nome: str):
    caminho = config.MODELOS_DIR / f"{nome}.onnx"
    if not caminho.exists():
        return None
    import onnxruntime as ort
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 2
    return ort.InferenceSession(str(caminho), opts, providers=["CPUExecutionProvider"])


def _anticheat(eventos: list[dict]) -> dict | None:
    s = _sessao("anticheat")
    jan = janelas_anticheat(eventos)
    if s is None or not jan:
        return None
    p = s.run(None, {"janelas": np.asarray(jan, dtype=np.float32)})[0]
    tiros = [e for e in eventos if e.get("tipo") == "tiro"]
    ordem = np.argsort(p)[:3]
    return {
        "p_humano": round(float(p.mean()), 4),
        "tiros_analisados": int(len(p)),
        "suspeitos": [{"t": tiros[i]["t"], "p_humano": round(float(p[i]), 3)} for i in ordem],
        "por_tiro": [{"t": round(tiros[i]["t"]), "p_humano": round(float(v), 3), "classe": tiros[i].get("classe_acertada")}
                     for i, v in enumerate(p)],
    }


def _rank(stats: dict) -> dict | None:
    s = _sessao("rank")
    stats = stats_flick(stats)          # métricas da fase de flick (o MLP foi treinado com flicks)
    if s is None or not stats.get("tiros"):
        return None
    vetor = vetor_rank(stats)
    probs = s.run(None, {"features": np.asarray([vetor], dtype=np.float32)})[0][0]
    return {"faixa": RANKS[int(probs.argmax())], "probs": {r: round(float(v), 3) for r, v in zip(RANKS, probs)},
            "entrada": {k: round(v, 4) for k, v in zip(FEATURES_RANK, vetor)}}


def _mira(eventos: list[dict]) -> dict | None:
    s = _sessao("mira")
    if s is None:
        return None
    m = np.asarray(mapa_calor(eventos), dtype=np.float32)
    if m.max() <= 0:
        return None
    x = np.repeat(m[None, None], 3, axis=1)                       # (1, 3, 64, 64), valores 0..1
    entrada = s.get_inputs()[0]
    probs = s.run(None, {entrada.name: x})[0][0]
    nomes = sorted(PADROES)                                         # ordem alfabética das pastas no treino
    k = int(np.argmax(probs))
    return {"padrao": nomes[k], "rotulo": PADROES[nomes[k]], "confianca": round(float(probs[k]), 3),
            "probs": {n: round(float(v), 3) for n, v in zip(nomes, probs)}}


def aquecer() -> None:
    for nome in ("anticheat", "rank", "mira"):
        try:
            _sessao(nome)
        except Exception:
            log.exception("falha ao carregar o modelo %s", nome)


def analisar(eventos: list[dict], stats: dict, eventos_flick: list[dict] | None = None) -> dict:
    """Anti-cheat: todos os tiros. Rank e mapa de calor: só a fase de flick (`eventos_flick`), a mais parecida
    com o que os modelos viram no treino. Rastreio não tem tiro: fica só nas estatísticas e no coach."""
    flick = eventos if eventos_flick is None else eventos_flick
    out = {"rank": None, "anticheat": None, "mira": None, "coach": None}
    for chave, fn in (("anticheat", lambda: _anticheat(eventos)), ("rank", lambda: _rank(stats)), ("mira", lambda: _mira(flick))):
        inicio = time.perf_counter()
        try:
            out[chave] = fn()
        except Exception:  # um modelo com problema não derruba a partida
            log.exception("falha na análise %s", chave)
        if out[chave] is not None:   # tempo total: preparo da entrada + inferência na CPU (telão de bastidores)
            out[chave]["ms"] = round((time.perf_counter() - inicio) * 1000, 1)
    return out
