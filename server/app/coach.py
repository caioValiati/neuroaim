"""Coach agente do NeuroAim.

Fluxo ("code agency", artigo da NVIDIA): o controlador chama o coach ao fim da rodada com as
estatísticas já injetadas; o SLM decide quais ferramentas consultar (até MAX_FERRAMENTAS) e
termina chamando set_next_drill. Se o Ollama não estiver rodando, se o JSON vier inválido ou se
passar do tempo limite, o coach por regras responde no lugar. O estande nunca fica sem coach.
"""
from __future__ import annotations

import json
import os
import re
import time

import httpx

from .stats import stats_flick

OLLAMA_URL = os.getenv("NEUROAIM_OLLAMA", "http://localhost:11434")
MODELO = os.getenv("NEUROAIM_COACH_MODELO", "neuroaim-coach")
TIMEOUT_S = float(os.getenv("NEUROAIM_COACH_TIMEOUT", "6"))
# "raw": o backend monta o prompt no formato exato do treino (template do Qwen3 do Hugging Face) e usa /api/generate.
# "chat": usa /api/chat e o template do Ollama (mais simples, mas o template precisa bater com o do treino).
API = os.getenv("NEUROAIM_COACH_API", "raw")
# O Ollama descarrega o modelo depois de 5 min parado, e recarregar leva de 1 a 2 min (o coach por regras assumiria).
# -1 = manter na memória enquanto o Ollama estiver aberto.
KEEP_ALIVE = os.getenv("NEUROAIM_COACH_KEEP_ALIVE", "-1")
MAX_FERRAMENTAS = 3

SYSTEM = (
    "Você é o Coach do NeuroAim, um treinador brasileiro de e-sports, direto e bem-humorado, nunca ofensivo. "
    "Ao fim de cada rodada, consulte as ferramentas que precisar (no máximo 3), depois chame set_next_drill "
    "com o próximo treino e responda em no máximo 3 frases curtas, em português, falando com o jogador. "
    "Use só números que vieram das estatísticas ou das ferramentas. Fale apenas de mira e do jogo."
)

LIMIAR_SUSPEITA = 0.2      # abaixo disso o coach comenta; a decisão é sempre da equipe
LIMIAR_RASTREIO = 0.35     # fração do tempo na mira abaixo da qual o rastreio vira o ponto fraco
DRILL_PADRAO = {"modo": "aranha", "tamanho_alvo": 1.0, "velocidade": 0, "duracao_s": 30}
MODOS_DRILL = ("grade", "aranha", "rastreio", "refem")

FERRAMENTAS = [
    {"type": "function", "function": {
        "name": "get_rank", "description": "Faixa de rank estimada pelo MLP a partir das métricas da rodada.",
        "parameters": {"type": "object", "properties": {}, "required": []}}},
    {"type": "function", "function": {
        "name": "anticheat_verdict", "description": "Probabilidade de o jogador ser humano, segundo a LSTM anti-cheat.",
        "parameters": {"type": "object", "properties": {}, "required": []}}},
    {"type": "function", "function": {
        "name": "diagnose_heatmap", "description": "Padrão de erro da mira (CNN sobre o mapa de calor dos cliques).",
        "parameters": {"type": "object", "properties": {}, "required": []}}},
    {"type": "function", "function": {
        "name": "compare_with_bot", "description": "Diferença de reação e precisão em relação ao bot de visão.",
        "parameters": {"type": "object", "properties": {}, "required": []}}},
    {"type": "function", "function": {
        "name": "set_next_drill", "description": "Define o próximo treino que o jogo vai carregar.",
        "parameters": {"type": "object", "properties": {
            "modo": {"type": "string", "enum": ["grade", "aranha", "rastreio", "refem"],
                     "description": "grade = flick curto entre 3 alvos; aranha = flick longo (ida e volta); rastreio = tracking; refem = decisão"},
            "tamanho_alvo": {"type": "number", "description": "Multiplicador do tamanho do alvo, de 0.6 a 1.6"},
            "velocidade": {"type": "number", "description": "0 (parado) a 1 (rápido); reservado para tracking"},
            "duracao_s": {"type": "integer", "description": "15 a 60"},
        }, "required": ["modo", "tamanho_alvo", "duracao_s"]}}},
]

# Referência do bot de visão (atualizada quando o bot for medido no jogo)
BOT_REF = {"reacao_media_ms": 320.0, "precisao": 0.95}


# Detalhes que só o telão de bastidores usa: fora do contexto do coach (prompt menor e igual ao do treino)
_SO_BASTIDORES = {"por_tiro", "entrada", "ms", "probs_mira"}


def _ferramenta(analise: dict | None, chave_vazia: str, tirar: tuple[str, ...] = ()) -> dict:
    if not analise:
        return {chave_vazia: None, "obs": "modelo ainda não disponível"}
    return {k: v for k, v in analise.items() if k not in _SO_BASTIDORES and k not in tirar}


def resultados_ferramentas(stats: dict, analises: dict) -> dict:
    """O que cada ferramenta devolve para esta rodada (o backend já calculou tudo)."""
    return {
        "get_stats": stats,
        "get_rank": _ferramenta(analises.get("rank"), "faixa"),
        "anticheat_verdict": _ferramenta(analises.get("anticheat"), "p_humano"),
        "diagnose_heatmap": _ferramenta(analises.get("mira"), "padrao", tirar=("probs",)),
        "compare_with_bot": {
            "dif_reacao_ms": None if stats.get("reacao_media_ms") is None else round(stats["reacao_media_ms"] - BOT_REF["reacao_media_ms"]),
            "dif_precisao": round(stats.get("precisao", 0) - BOT_REF["precisao"], 3),
        },
    }


def validar_drill(d: dict) -> dict:
    try:
        return {
            "modo": d.get("modo") if d.get("modo") in MODOS_DRILL else ("rastreio" if d.get("modo") == "tracking" else "aranha"),
            "tamanho_alvo": round(min(1.6, max(0.6, float(d.get("tamanho_alvo", 1.0)))), 2),
            "velocidade": round(min(1.0, max(0.0, float(d.get("velocidade", 0)))), 2),
            "duracao_s": int(min(60, max(15, int(d.get("duracao_s", 30))))),
        }
    except (TypeError, ValueError):
        return dict(DRILL_PADRAO)


def treinar_por_regras(stats: dict, analises: dict) -> dict:
    """Coach de reserva: escolhe o ponto mais fraco e um treino para ele.

    Precisão, reação e overshoot vêm da fase de flick (ida e volta): na grade os 3 alvos ficam esperando e a "reação"
    mede outra coisa (passa de 1,5 s até para quem joga bem).
    """
    sf = stats_flick(stats)
    prec = sf.get("precisao") or 0
    reac = sf.get("reacao_media_ms")
    over = sf.get("overshoot_taxa")
    padrao = (analises.get("mira") or {}).get("padrao")
    faixa = (analises.get("rank") or {}).get("faixa")
    abertura = f"Rank estimado: {faixa}. " if faixa else ""

    p_humano = (analises.get("anticheat") or {}).get("p_humano")
    # limiar baixo de propósito: um falso positivo (chamar humano de bot) é pior que deixar passar
    if p_humano is not None and p_humano < LIMIAR_SUSPEITA:
        texto = ("O anti-cheat achou seus movimentos parecidos com os de um bot. Isso acontece com quem é muito rápido; "
                 "a equipe revisa o replay e nada muda no seu placar até lá.")
        return {"texto": abertura + texto, "drill": validar_drill({"modo": "aranha", "tamanho_alvo": 1.0, "duracao_s": 30}),
                "fonte": "regras", "ferramentas": []}
    rastreio = (stats.get("fases") or {}).get("rastreio")
    if stats.get("acertos_refem", 0) > 0:
        texto = f"Você acertou {stats['acertos_refem']} refém(ns): cada um custa 300 pontos. Antes de atirar, confirme a cor do alvo; vamos treinar isso agora."
        drill = {"modo": "refem", "tamanho_alvo": 1.0, "duracao_s": 30}
    elif padrao == "passa_do_alvo" or (over is not None and over >= 0.45):
        pct = f"{round(over * 100)}% dos seus flicks" if over is not None else "Vários flicks"
        texto = f"{pct} passaram do alvo. Desacelere no fim do movimento e deixe a mira 'pousar'; vou diminuir os alvos para treinar o ajuste fino."
        drill = {"modo": "aranha", "tamanho_alvo": 0.8, "duracao_s": 30}
    elif rastreio and (rastreio.get("fracao_no_alvo") or 0) < LIMIAR_RASTREIO:
        texto = (f"No rastreio a mira ficou só {round((rastreio.get('fracao_no_alvo') or 0) * 100)}% do tempo no alvo. "
                 "Mova o braço junto com o alvo, sem dar trancos; vamos treinar com o alvo maior.")
        drill = {"modo": "rastreio", "tamanho_alvo": 1.3, "duracao_s": 30}
    elif padrao == "nao_chega":
        texto = "Seus flicks estão parando antes do alvo. Confie mais no primeiro movimento; alvos maiores para soltar o braço."
        drill = {"modo": "aranha", "tamanho_alvo": 1.3, "duracao_s": 30}
    elif prec < 0.7:
        texto = f"Precisão de {round(prec * 100)}%: você está atirando antes de a mira estabilizar. Um tiro certo vale mais que dois rápidos."
        drill = {"modo": "grade", "tamanho_alvo": 1.2, "duracao_s": 30}
    elif reac is not None and reac > 1000:          # ~mediana simulada de Diamante na ida e volta (ml/treinar_rank.py)
        texto = f"Mira boa, mas a reação média foi de {round(reac)} ms. Agora o foco é velocidade: alvos maiores, tiro assim que enxergar."
        drill = {"modo": "grade", "tamanho_alvo": 1.3, "duracao_s": 30}
    else:
        texto = f"Rodada sólida: {round(prec * 100)}% de precisão. Hora de subir a dificuldade com alvos menores."
        drill = {"modo": "aranha", "tamanho_alvo": 0.75, "duracao_s": 30}
    return {"texto": abertura + texto, "drill": validar_drill(drill), "fonte": "regras", "ferramentas": []}


def drill_final(sugerido: dict | None, stats: dict, analises: dict, passos: list[dict]) -> dict:
    """Treino que o jogo carrega: o cenário e o tamanho do alvo vêm da regra do diagnóstico.

    O dataset do coach foi gerado quando só existiam os treinos "flick" e "refém"; com os cenários novos no prompt, o
    SLM sempre escolhe o primeiro da lista (grade). A regra (a mesma do coach de reserva) liga o ponto fraco ao
    cenário; do SLM fica a duração. O ajuste aparece no telão de bastidores.
    """
    s = validar_drill(sugerido or DRILL_PADRAO)
    regra = treinar_por_regras(stats, analises)["drill"]
    if (s["modo"], s["tamanho_alvo"]) != (regra["modo"], regra["tamanho_alvo"]):
        passos.append({"tipo": "ajuste", "texto": f"Treino definido pela regra do diagnóstico: {regra['modo']}, alvo ×{regra['tamanho_alvo']} "
                                                  f"(o SLM sugeriu {s['modo']}, ×{s['tamanho_alvo']})"})
    return {**s, "modo": regra["modo"], "tamanho_alvo": regra["tamanho_alvo"]}


def _mensagem_rodada(stats: dict, pergunta: str | None) -> str:
    msg = "A rodada terminou. get_stats: " + json.dumps(stats, ensure_ascii=False)
    if pergunta:
        msg += f"\nPergunta do jogador: {pergunta}"
    return msg


def _tokens_estimados(mensagens: list[dict]) -> int:
    """Estimativa grosseira para comparar custos quando o SLM não rodou: ≈ 3,5 caracteres por token em PT-BR,
    vezes 3 porque o agente reenvia o histórico a cada rodada de ferramentas (2 consultas + a resposta)."""
    return round(len(json.dumps(mensagens, ensure_ascii=False) + json.dumps(FERRAMENTAS)) / 3.5 * 3)


def _resumo(conteudo: dict) -> dict:
    """Versão curta do resultado de uma ferramenta, para o log do agente no telão de bastidores."""
    return {k: v for k, v in conteudo.items() if k != "suspeitos"}


def treinar(stats: dict, analises: dict, pergunta: str | None = None) -> dict:
    """Tenta o SLM via Ollama com tool calling; cai para as regras em qualquer falha.

    Além da dica, devolve `passos` (o que o agente fez, na ordem) e `uso` (tokens e tempo), que o
    telão de bastidores mostra junto com o painel de custo (TCO).
    """
    inicio = time.monotonic()
    resultados = resultados_ferramentas(stats, analises)
    mensagens = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": _mensagem_rodada(stats, pergunta)}]
    usadas: list[str] = []
    passos: list[dict] = [{"tipo": "entrada", "texto": "Estatísticas da rodada injetadas no prompt (get_stats)"}]
    uso = {"tokens_entrada": 0, "tokens_saida": 0, "chamadas_llm": 0}
    drill = None
    motivo = None
    try:
        with httpx.Client(timeout=TIMEOUT_S) as cli:
            for _ in range(MAX_FERRAMENTAS + 2):
                restante = TIMEOUT_S - (time.monotonic() - inicio)
                if restante <= 0:
                    raise TimeoutError(f"passou de {TIMEOUT_S:g} s")
                msg, corpo = _chamar_llm(cli, mensagens, restante)
                uso["tokens_entrada"] += int(corpo.get("prompt_eval_count") or 0)
                uso["tokens_saida"] += int(corpo.get("eval_count") or 0)
                uso["chamadas_llm"] += 1
                mensagens.append(msg)
                chamadas = msg.get("tool_calls") or []
                if not chamadas:
                    texto = _limpar(msg.get("content", ""))
                    if not texto:
                        raise ValueError("resposta vazia")
                    final = drill_final(drill, stats, analises, passos)
                    passos.append({"tipo": "resposta", "texto": texto})
                    return {"texto": texto, "drill": final, "fonte": "slm",
                            "ferramentas": usadas, "passos": passos, "uso": uso,
                            "ms": round((time.monotonic() - inicio) * 1000)}
                for c in chamadas:
                    nome = c["function"]["name"]
                    args = c["function"].get("arguments") or {}
                    if isinstance(args, str):
                        args = json.loads(args)
                    usadas.append(nome)
                    if nome == "set_next_drill":
                        drill = args
                        conteudo = {"ok": True}
                    elif nome in resultados and len(usadas) <= MAX_FERRAMENTAS + 1:
                        conteudo = resultados[nome]
                    else:
                        conteudo = {"erro": "ferramenta indisponível ou limite atingido"}
                    passos.append({"tipo": "ferramenta", "nome": nome, "args": args, "resultado": _resumo(conteudo)})
                    mensagens.append({"role": "tool", "tool_name": nome, "content": json.dumps(conteudo, ensure_ascii=False)})
            motivo = "o agente não terminou dentro do limite de passos"
    except httpx.ConnectError:
        motivo = "Ollama desligado"
    except (httpx.TimeoutException, TimeoutError):
        motivo = f"SLM passou do tempo limite ({TIMEOUT_S:g} s)"
    except Exception as e:
        motivo = f"falha no SLM: {type(e).__name__}"
    r = treinar_por_regras(stats, analises)
    passos.append({"tipo": "fallback", "texto": f"Coach por regras assumiu: {motivo}"})
    passos.append({"tipo": "resposta", "texto": r["texto"]})
    r["passos"] = passos
    uso["tokens_estimados"] = _tokens_estimados(mensagens)
    r["uso"] = uso
    r["motivo_fallback"] = motivo
    r["ms"] = round((time.monotonic() - inicio) * 1000)
    return r


def _chamar_llm(cli: httpx.Client, mensagens: list[dict], restante: float) -> tuple[dict, dict]:
    """Uma rodada do SLM. Devolve a mensagem no formato do /api/chat ({role, content, tool_calls}) e o corpo da resposta."""
    opcoes = {"temperature": 0.4, "num_predict": 220}
    if API == "chat":
        r = cli.post(f"{OLLAMA_URL}/api/chat", timeout=restante, json={
            "model": MODELO, "messages": mensagens, "tools": FERRAMENTAS, "stream": False, "think": False, "options": opcoes,
            "keep_alive": _keep_alive()})
        r.raise_for_status()
        corpo = r.json()
        return corpo["message"], corpo
    r = cli.post(f"{OLLAMA_URL}/api/generate", timeout=restante, json={
        "model": MODELO, "prompt": prompt_qwen3(mensagens, FERRAMENTAS), "raw": True, "stream": False,
        "options": {**opcoes, "stop": ["<|im_end|>", "<|endoftext|>"]}, "keep_alive": _keep_alive()})
    r.raise_for_status()
    corpo = r.json()
    return ler_saida(corpo.get("response", "")), corpo


def _keep_alive():
    try:
        return int(KEEP_ALIVE)
    except ValueError:
        return KEEP_ALIVE          # ex.: "30m"


def aquecer_slm() -> str:
    """Carrega o SLM na memória da GPU ao subir o backend (a primeira carga leva de 1 a 2 min)."""
    try:
        r = httpx.post(f"{OLLAMA_URL}/api/generate", json={"model": MODELO, "keep_alive": _keep_alive()}, timeout=300)
        r.raise_for_status()
        return "carregado"
    except httpx.HTTPError as e:
        return f"indisponível ({type(e).__name__}); o coach por regras responde"


def prompt_qwen3(mensagens: list[dict], ferramentas: list[dict]) -> str:
    """Mesmo texto que o chat template do Qwen3 (Hugging Face) gera com add_generation_prompt=True.

    É o formato em que o coach foi ajustado (coach/treinar_coach_colab.ipynb). Sem o bloco <think> vazio no fim: no
    treino, os turnos que chamam ferramentas começam direto em <tool_call>, e o próprio modelo escreve o bloco vazio
    antes da resposta final.
    """
    def js(x):
        return x if isinstance(x, str) else json.dumps(x, ensure_ascii=False)

    partes = []
    inicio = 0
    if ferramentas:
        partes.append("<|im_start|>system\n")
        if mensagens and mensagens[0]["role"] == "system":
            partes.append(mensagens[0]["content"] + "\n\n")
            inicio = 1
        partes.append("# Tools\n\nYou may call one or more functions to assist with the user query.\n\n"
                      "You are provided with function signatures within <tools></tools> XML tags:\n<tools>")
        partes += ["\n" + json.dumps(f, ensure_ascii=False) for f in ferramentas]
        partes.append("\n</tools>\n\nFor each function call, return a json object with function name and arguments within "
                      "<tool_call></tool_call> XML tags:\n<tool_call>\n{\"name\": <function-name>, \"arguments\": "
                      "<args-json-object>}\n</tool_call><|im_end|>\n")
    for i in range(inicio, len(mensagens)):
        m = mensagens[i]
        papel, conteudo = m["role"], m.get("content") or ""
        if papel in ("user", "system"):
            partes.append(f"<|im_start|>{papel}\n{conteudo}<|im_end|>\n")
        elif papel == "assistant":
            partes.append("<|im_start|>assistant\n" + conteudo)
            for j, c in enumerate(m.get("tool_calls") or []):
                f = c.get("function", c)
                if j or conteudo:
                    partes.append("\n")
                partes.append('<tool_call>\n{"name": "' + f["name"] + '", "arguments": ' + js(f.get("arguments") or {}) + "}\n</tool_call>")
            partes.append("<|im_end|>\n")
        elif papel == "tool":
            if i == 0 or mensagens[i - 1]["role"] != "tool":
                partes.append("<|im_start|>user")
            partes.append(f"\n<tool_response>\n{conteudo}\n</tool_response>")
            if i == len(mensagens) - 1 or mensagens[i + 1]["role"] != "tool":
                partes.append("<|im_end|>\n")
    partes.append("<|im_start|>assistant\n")
    return "".join(partes)


def ler_saida(texto: str) -> dict:
    """Separa as chamadas <tool_call>{json}</tool_call> do texto (formato do Qwen3)."""
    chamadas = []
    for bloco in re.findall(r"<tool_call>\s*(.*?)\s*</tool_call>", texto, flags=re.S):
        try:
            d = json.loads(bloco)
        except json.JSONDecodeError:
            continue
        if isinstance(d, dict) and isinstance(d.get("name"), str):
            args = d.get("arguments") or {}
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except json.JSONDecodeError:
                    args = {}
            chamadas.append({"function": {"name": d["name"], "arguments": args}})
    conteudo = re.sub(r"<tool_call>.*?(</tool_call>|$)", "", texto, flags=re.S).strip() if chamadas else texto
    return {"role": "assistant", "content": conteudo, "tool_calls": chamadas}


def _limpar(texto: str) -> str:
    """Tira <think>/<pensamento> e devolve só a resposta para o jogador."""
    texto = re.sub(r"<(think|pensamento)>.*?(</\1>|$)", "", texto, flags=re.S)   # sem fechar = cortado no meio
    m = re.search(r"<resposta>(.*?)(</resposta>|$)", texto, flags=re.S)
    return (m.group(1) if m else texto).strip()
