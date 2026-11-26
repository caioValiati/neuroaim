"""Dados do telão de bastidores: o que cada IA recebeu e devolveu numa partida.

O telão do ranking mostra QUEM está ganhando; este mostra COMO as IAs chegaram às respostas.
"""
from __future__ import annotations

import math

from . import config
from .stats import _amostras, _janela, janelas_anticheat, mapa_calor, wrap180


def _decimar(lista: list, maximo: int) -> list:
    if len(lista) <= maximo:
        return lista
    passo = len(lista) / maximo
    return [lista[int(i * passo)] for i in range(maximo)] + [lista[-1]]


def flicks(eventos: list[dict], max_pontos: int = 40) -> list[dict]:
    """Trajetória da mira em cada alvo, do spawn até sumir, em graus relativos ao alvo.

    x/y = posição da mira menos o centro do alvo (yaw invertido para a direita ficar à direita na tela).
    """
    amostras = _amostras(eventos)
    spawns = {e["alvo"]: e for e in eventos if e.get("tipo") == "spawn"}
    fins = {e["alvo"]: e for e in eventos if e.get("tipo") == "despawn"}
    tiros = [e for e in eventos if e.get("tipo") == "tiro"]
    out = []
    for alvo, sp in spawns.items():
        fim = fins.get(alvo)
        if not fim:
            continue
        jan = _janela(amostras, sp["t"], fim["t"])
        antes = [s for s in amostras if s[0] <= sp["t"]]
        if antes:
            jan = [antes[-1]] + jan
        if len(jan) < 2:
            continue
        pts = [[round(s[0] - sp["t"]), round(-wrap180(s[3] - sp["yaw"]), 2), round(s[4] - sp["pitch"], 2)] for s in jan]
        tiro = next((t for t in tiros if t.get("alvo_proximo") == alvo and sp["t"] <= t["t"] <= fim["t"]), None)
        out.append({
            "alvo": alvo, "classe": sp.get("classe"), "raio": sp.get("raio_graus", 1.0), "motivo": fim.get("motivo"),
            "pontos": _decimar(pts, max_pontos),
            "tiro": None if not tiro else {"t": round(tiro["t"] - sp["t"]), "x": round(-wrap180(tiro["yaw"] - sp["yaw"]), 2),
                                           "y": round(tiro["pitch"] - sp["pitch"], 2), "classe": tiro.get("classe_acertada")},
        })
    return out


def janelas_destaque(eventos: list[dict], anticheat: dict | None) -> dict | None:
    """Velocidade angular (°/s) na janela da LSTM do tiro mais humano e do mais atípico."""
    if not anticheat or not anticheat.get("por_tiro"):
        return None
    jan = janelas_anticheat(eventos)
    pt = anticheat["por_tiro"]
    if len(jan) != len(pt):
        return None
    i_hum = max(range(len(pt)), key=lambda i: pt[i]["p_humano"])
    i_sus = min(range(len(pt)), key=lambda i: pt[i]["p_humano"])
    vel = lambda i: [round(passo[2]) for passo in jan[i]]   # noqa: E731
    return {"passo_ms": round(750 / 59, 2), "tiro_ms": 500,
            "mais_humano": {"p_humano": pt[i_hum]["p_humano"], "vel": vel(i_hum)},
            "mais_atipico": {"p_humano": pt[i_sus]["p_humano"], "vel": vel(i_sus)}}


def montar(sessao: dict, eventos: list[dict], stats: dict, analises: dict, score: int, eventos_flick: list[dict] | None = None) -> dict:
    """Pacote do telão de bastidores. Flicks e mapa de calor vêm da fase de flick (`eventos_flick`)."""
    flick = eventos if eventos_flick is None else eventos_flick
    return {
        "tipo": "bastidores",
        "session_id": sessao["id"],
        "apelido": sessao.get("apelido") or ("Bot de visão" if sessao.get("bot") else "Treino"),
        "modo": sessao.get("modo"), "ranqueado": bool(sessao.get("ranqueado")), "bot": bool(sessao.get("bot")),
        "score": score, "stats": stats, "analises": analises,
        "flicks": flicks(flick),
        "mapa_calor": [[round(v, 2) for v in linha] for linha in mapa_calor(flick)],
        "janelas": janelas_destaque(eventos, analises.get("anticheat")),
    }


def tco(usos: list[dict]) -> dict:
    """Custo do coach: SLM local (energia do notebook) contra o mesmo volume de tokens numa API paga."""
    c = config.TCO
    slm = [u for u in usos if u.get("fonte") == "slm"]
    tin = sum(u.get("tokens_entrada", 0) for u in slm)
    tout = sum(u.get("tokens_saida", 0) for u in slm)
    seg = sum((u.get("ms") or 0) for u in slm) / 1000
    # Para chamadas que caíram nas regras, estima quantos tokens o SLM teria usado (só para a projeção).
    est_in = [u.get("tokens_estimados") for u in usos if u.get("tokens_estimados")]
    media_in = (tin / len(slm)) if slm else (sum(est_in) / len(est_in) if est_in else 1500)
    media_out = (tout / len(slm)) if slm else 120
    media_seg = (seg / len(slm)) if slm else 2.5
    custo_api = lambda i, o: (i * c["api_usd_mtok_entrada"] + o * c["api_usd_mtok_saida"]) / 1e6 * c["usd_brl"]   # noqa: E731
    custo_local = lambda s: c["watts_inferencia"] * s / 3_600_000 * c["brl_kwh"]   # noqa: E731
    return {
        "tipo": "tco",
        "chamadas": len(usos), "chamadas_slm": len(slm), "chamadas_regras": len(usos) - len(slm),
        "tokens_entrada": tin, "tokens_saida": tout, "segundos_slm": round(seg, 1),
        "custo_local_brl": round(custo_local(seg), 4), "custo_api_brl": round(custo_api(tin, tout), 4),
        "por_mil": {   # projeção para 1000 jogadores, com a média por chamada
            "tokens_medios_entrada": round(media_in), "tokens_medios_saida": round(media_out), "estimado": not slm,
            "local_brl": round(custo_local(media_seg) * 1000, 2), "api_brl": round(custo_api(media_in, media_out) * 1000, 2),
        },
        "premissas": {**c, "segundos_medios": round(media_seg, 2)},
    }
