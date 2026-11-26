"""Análises (ONNX) e coach, usando partidas do simulador."""
import random
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ml"))
from simulador import perfil_bot, perfil_humano, simular_partida  # noqa: E402

from app import coach  # noqa: E402
from app.analises import analisar  # noqa: E402
from app.config import MODELOS_DIR  # noqa: E402
from app.stats import calcular_stats, mapa_calor  # noqa: E402

tem_modelos = pytest.mark.skipif(not (MODELOS_DIR / "anticheat.onnx").exists(), reason="modelos ONNX não treinados")


def _partida(perfil, seed=11):
    ev = simular_partida(perfil, seed)
    return ev, calcular_stats(ev, 30)


@tem_modelos
def test_anticheat_separa_humano_de_bot():
    rng = random.Random(3)
    ev, st = _partida(perfil_humano(rng, 0.6, "consistente"))
    assert analisar(ev, st)["anticheat"]["p_humano"] > 0.8
    for tipo in ("rage", "humanizado"):
        ev, st = _partida(perfil_bot(rng, tipo))
        assert analisar(ev, st)["anticheat"]["p_humano"] < 0.3, tipo


@tem_modelos
def test_rank_e_mira_preenchidos():
    ev, st = _partida(perfil_humano(random.Random(5), 0.9, "passa_do_alvo"))
    an = analisar(ev, st)
    assert an["rank"]["faixa"] in ("Prata", "Ouro", "Diamante", "Imortal", "Global")
    assert abs(sum(an["rank"]["probs"].values()) - 1) < 0.01
    assert an["mira"]["padrao"] in ("consistente", "disperso", "nao_chega", "passa_do_alvo")


def test_mapa_calor_marca_overshoot_a_direita():
    ev, _ = _partida(perfil_humano(random.Random(9), 0.5, "passa_do_alvo"))
    m = mapa_calor(ev)
    esquerda = sum(sum(l[:32]) for l in m)
    direita = sum(sum(l[32:]) for l in m)
    assert direita > esquerda


def test_coach_cai_para_regras_sem_ollama(monkeypatch):
    monkeypatch.setattr(coach, "OLLAMA_URL", "http://127.0.0.1:9")   # porta fechada
    ev, st = _partida(perfil_humano(random.Random(1), 0.4, "consistente"))
    r = coach.treinar(st, {"rank": {"faixa": "Ouro"}, "anticheat": {"p_humano": 0.99}, "mira": None})
    assert r["fonte"] == "regras" and r["texto"] and 15 <= r["drill"]["duracao_s"] <= 60


def test_coach_avisa_suspeita_do_anticheat():
    r = coach.treinar_por_regras({"precisao": 1.0, "acertos_refem": 0}, {"anticheat": {"p_humano": 0.02}})
    assert "anti-cheat" in r["texto"] and "bot" in r["texto"]


def test_drill_sempre_dentro_dos_limites():
    d = coach.validar_drill({"modo": "x", "tamanho_alvo": 9, "duracao_s": 1})
    assert d == {"modo": "aranha", "tamanho_alvo": 1.6, "velocidade": 0.0, "duracao_s": 15}
    assert coach.validar_drill({"modo": "flick"})["modo"] == "aranha" and coach.validar_drill({"modo": "rastreio"})["modo"] == "rastreio"
