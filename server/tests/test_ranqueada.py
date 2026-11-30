"""Ranqueada em 3 fases (grade → ida e volta → rastreio): cenários iguais aos do jogo, pontuação e auditoria."""
import copy
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from partidas import partida_ranqueada  # noqa: E402

from app import cenarios as C  # noqa: E402
from app.auditoria import auditar  # noqa: E402
from app.config import RANKED  # noqa: E402
from app.stats import calcular_score, calcular_stats_sessao  # noqa: E402

SEED, FASES = RANKED["seed"], RANKED["fases"]


def _auditar(ev):
    return auditar(ev, SEED, FASES)


def _da_fase(ev, fase, tipo):
    return [e for e in ev if e.get("tipo") == tipo and e.get("fase") == fase]


def test_cenarios_iguais_aos_do_jogo():
    """Valores gerados rodando game/src/cenarios.ts no Node com a seed da ranqueada."""
    g = C.rng_fase(SEED, "grade")
    oc: set[int] = set()
    casas = []
    for _ in range(3):
        c = C.sortear_celula(g, oc, -1)
        oc.add(c)
        casas.append(c)
    oc.discard(casas[0])
    casas.append(C.sortear_celula(g, oc, casas[0]))
    assert casas == [7, 9, 3, 12] and C.celula_grade(7) == (0.0, 2.0, 12.0)

    a = C.rng_fase(SEED, "aranha")
    assert [[round(v, 3) for v in C.alvo_aranha(k, a)] for k in range(4)] == \
        [[0, 4, 12], [9.551, 6.585, 12.711], [0, 4, 12], [29.647, 8.192, 13.093]]

    t = C.TrajetoriaRastreio(C.rng_fase(SEED, "rastreio"), 20000)
    assert [round(t.yaw_em(ms), 3) for ms in (0, 500, 1234, 5000, 12345, 19999)] == [0, -13.761, -33.963, -30.888, 19.698, -32.94]


def test_jogador_honesto_passa_e_soma_as_fases():
    ev = partida_ranqueada()
    corrigidos, rel = _auditar(ev)
    assert not rel["divergente"], rel
    st = calcular_stats_sessao(corrigidos, SEED, FASES)
    f = st["fases"]
    assert set(f) == {"grade", "aranha", "rastreio"}
    assert f["grade"]["acertos"] == len(_da_fase(ev, "grade", "tiro")) > 15
    assert f["aranha"]["acertos"] == len(_da_fase(ev, "aranha", "tiro")) > 8
    assert 0.6 < f["rastreio"]["fracao_no_alvo"] <= 1.0
    assert calcular_score(st) == f["grade"]["score"] + f["aranha"]["score"] + f["rastreio"]["score"]
    assert f["grade"]["score"] == 100 * f["grade"]["acertos"]          # precisão 100%
    assert st["reacao_media_ms"] == f["aranha"]["reacao_media_ms"]       # desempate pela ida e volta


def test_grade_acerto_longe_e_recusado_e_desalinha_as_casas():
    ev = partida_ranqueada()
    tiro = _da_fase(ev, "grade", "tiro")[2]
    for e in ev:
        if e["tipo"] == "amostras":
            e["dados"] = [[s[0], s[1], s[2], s[3] + 9, s[4]] if tiro["t"] - 5 <= s[0] <= tiro["t"] else s for s in e["dados"]]
    tiro["yaw"] += 9
    _, rel = _auditar(ev)
    assert rel["divergente"]
    assert rel["rejeitados"][0]["motivo"] == "mira longe do alvo"
    # o jogo sorteou a casa seguinte achando que acertou: daí em diante as casas não batem com a seed
    assert any("casa sorteada" in i["motivo"] or "sem acerto" in i["motivo"] for i in rel["inconsistencias"])
    assert rel["acertos_validos"] < rel["acertos_cliente"] - 1


def test_grade_quarto_alvo_inventado():
    ev = partida_ranqueada()
    i = ev.index(_da_fase(ev, "grade", "spawn")[2])
    extra = {**ev[i], "alvo": 9999, "yaw": 20.0, "pitch": 14.0}
    ev.insert(i + 1, extra)
    _, rel = _auditar(ev)
    assert rel["divergente"] and rel["n_inconsistencias"] >= 1


def test_aranha_centro_e_borda_vem_da_seed():
    ev = partida_ranqueada()
    sp = _da_fase(ev, "aranha", "spawn")
    assert (sp[0]["yaw"], sp[0]["pitch"]) == (0.0, 4.0) and (sp[2]["yaw"], sp[2]["pitch"]) == (0.0, 4.0)
    sp[1]["yaw"] = 0.5                                                  # cliente "puxa" o alvo longe para perto do centro
    _, rel = _auditar(ev)
    assert any("diferente do cenário" in i["motivo"] for i in rel["inconsistencias"])


def test_rastreio_e_calculado_pelo_servidor():
    """O cliente não manda o tempo na mira: quem não acompanha o alvo não ganha os pontos."""
    ev = partida_ranqueada()
    honesto = calcular_stats_sessao(ev, SEED, FASES)["fases"]["rastreio"]
    parado = copy.deepcopy(ev)
    inicio = next(e for e in parado if e.get("tipo") == "fase" and e["fase"] == "rastreio")["t"]
    for e in parado:
        if e["tipo"] == "amostras":
            e["dados"] = [s for s in e["dados"] if s[0] <= inicio]       # mouse parado no centro a fase toda
    st = calcular_stats_sessao(parado, SEED, FASES)["fases"]["rastreio"]
    assert st["fracao_no_alvo"] < 0.25 < honesto["fracao_no_alvo"]
    assert st["score"] < honesto["score"]


def test_clique_no_rastreio_nao_vale_acerto():
    ev = partida_ranqueada()
    t = next(e for e in ev if e.get("tipo") == "fase" and e["fase"] == "rastreio")["t"] + 1000
    ev.append({"tipo": "tiro", "fase": "rastreio", "t": t, "yaw": 0, "pitch": 0, "acertou": 5, "classe_acertada": "inimigo"})
    corrigidos, rel = _auditar(ev)
    assert rel["acertos_cliente"] == rel["acertos_validos"] + 1
    assert all(e.get("classe_acertada") is None for e in corrigidos if e.get("tipo") == "tiro" and e.get("fase") == "rastreio")


def test_fases_fora_da_ordem_ou_com_alvo_maior():
    ev = partida_ranqueada()
    for e in ev:
        if e.get("tipo") == "fase" and e["fase"] == "grade":
            e["escala"] = 1.6
    _, rel = _auditar(ev)
    assert any("tamanho de alvo" in i["motivo"] for i in rel["inconsistencias"])
