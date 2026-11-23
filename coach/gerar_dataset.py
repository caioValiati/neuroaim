"""Dataset sintético do Coach (destilação Teacher -> Student), no formato de conversa com tool calling.

Pipeline (o mesmo da prática avaliativa da disciplina):
  1. 10 perguntas semente escritas à mão (coach/sementes.json)
  2. Evol-Instruct com o LLM professor: In-Depth (mais restrições/detalhes) e In-Breadth (outros contextos)
  3. Cenários de rodada vindos do simulador + saídas reais dos modelos ONNX (rank, anti-cheat)
  4. O professor escolhe as ferramentas, raciocina em <pensamento> e responde em <resposta>
  5. Curadoria: JSON válido, drill dentro dos limites, sem números inventados, sem recusas, sem duplicatas
  6. Exporta coach/dados/train.jsonl e val.jsonl ({"messages": [...], "tools": [...]})

O professor é qualquer API compatível com OpenAI (não precisa de GPU; rode em qualquer PC ou no Colab):
  Gemini:  NEUROAIM_TEACHER_URL=https://generativelanguage.googleapis.com/v1beta/openai
           NEUROAIM_TEACHER_MODEL=gemini-2.5-flash   NEUROAIM_TEACHER_KEY=<sua chave do AI Studio>
  Groq:    NEUROAIM_TEACHER_URL=https://api.groq.com/openai/v1
           NEUROAIM_TEACHER_MODEL=llama-3.3-70b-versatile   NEUROAIM_TEACHER_KEY=<sua chave do Groq>
A chave fica no ambiente ou num .env (nunca no repositório).

Uso:
  python coach/gerar_dataset.py --cenarios 900
  python coach/gerar_dataset.py --cenarios 50 --professor falso    # testa o pipeline sem API (coach por regras)
"""
from __future__ import annotations

import argparse
import json
import os
import random
import re
import sys
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "server"))
sys.path.insert(0, str(RAIZ / "ml"))
from app.analises import analisar  # noqa: E402
from app.coach import FERRAMENTAS, SYSTEM, resultados_ferramentas, treinar_por_regras, validar_drill, _mensagem_rodada  # noqa: E402
from app.stats import calcular_stats  # noqa: E402
from simulador import perfil_bot, perfil_humano, simular_partida  # noqa: E402

DADOS = RAIZ / "coach" / "dados"
NOMES_FERRAMENTAS = [f["function"]["name"] for f in FERRAMENTAS if f["function"]["name"] != "set_next_drill"]

EVOL_PROFUNDIDADE = (
    "Reescreva a pergunta de um jogador para um coach de mira (aim trainer) deixando-a mais específica e difícil: "
    "acrescente UMA restrição ou detalhe concreto (um jogo, uma situação de partida, uma limitação do jogador). "
    "Responda só com a nova pergunta, em português do Brasil, com no máximo 25 palavras.\n\nPergunta: {p}"
)
EVOL_AMPLITUDE = (
    "Crie uma pergunta NOVA de um jogador para um coach de mira, sobre a mesma habilidade da pergunta abaixo, "
    "mas em outro contexto (outro jogo de tiro, outro momento do treino, outro tipo de jogador). "
    "Responda só com a pergunta, em português do Brasil, com no máximo 25 palavras.\n\nPergunta: {p}"
)
PROMPT_COACH = """Você é o professor que gera exemplos de treino para um coach de mira de e-sports.
Ferramentas disponíveis (o coach pode consultar no máximo 3): {ferramentas}
Contexto da rodada (estatísticas e o que cada ferramenta devolveria):
{contexto}
{pergunta}
Escreva o que o coach ideal faria. Regras:
- escolha só as ferramentas realmente úteis para esta rodada;
- "pensamento": raciocínio curto (até 30 palavras) ligando os números ao problema principal;
- "resposta": fala para o jogador, em português do Brasil, tom de coach de e-sports bem-humorado e nunca ofensivo,
  no máximo 3 frases curtas, usando SÓ números que aparecem no contexto;
- "drill": próximo treino com modo ("flick" ou "refem"), tamanho_alvo (0.6 a 1.6), velocidade (0) e duracao_s (15 a 60).
Responda APENAS com JSON: {{"ferramentas": [...], "pensamento": "...", "resposta": "...", "drill": {{...}}}}"""


# ---------------------------------------------------------------- professor
class Professor:
    def __init__(self, tipo: str):
        self.tipo = tipo
        self.url = os.getenv("NEUROAIM_TEACHER_URL", "https://generativelanguage.googleapis.com/v1beta/openai").rstrip("/")
        self.modelo = os.getenv("NEUROAIM_TEACHER_MODEL", "gemini-2.5-flash")
        self.chave = os.getenv("NEUROAIM_TEACHER_KEY") or os.getenv("GEMINI_API_KEY") or os.getenv("GROQ_API_KEY")
        if tipo == "api" and not self.chave:
            sys.exit("Defina NEUROAIM_TEACHER_KEY (ou GEMINI_API_KEY / GROQ_API_KEY) no ambiente ou no .env.")

    def perguntar(self, prompt: str, json_saida: bool = False, temperatura: float = 0.8) -> str:
        import httpx
        corpo = {"model": self.modelo, "messages": [{"role": "user", "content": prompt}], "temperature": temperatura}
        if json_saida:
            corpo["response_format"] = {"type": "json_object"}
        for tentativa in range(6):
            r = httpx.post(f"{self.url}/chat/completions", json=corpo, timeout=60,
                           headers={"Authorization": f"Bearer {self.chave}"})
            if r.status_code == 429 or r.status_code >= 500:     # limite do plano gratuito: espera e tenta de novo
                time.sleep(min(60, 5 * 2 ** tentativa))
                continue
            r.raise_for_status()
            return r.json()["choices"][0]["message"]["content"]
        raise RuntimeError("professor indisponível após várias tentativas")


def carregar_env() -> None:
    env = RAIZ / ".env"
    if env.exists():
        for linha in env.read_text(encoding="utf-8").splitlines():
            if "=" in linha and not linha.strip().startswith("#"):
                k, v = linha.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"'))


# ---------------------------------------------------------------- etapas
def evoluir(professor: Professor, sementes: list[str], alvo: int, rng: random.Random) -> list[str]:
    perguntas = list(sementes)
    if professor.tipo == "falso":
        return perguntas
    while len(perguntas) < alvo:
        base = rng.choice(perguntas)
        modelo = EVOL_PROFUNDIDADE if rng.random() < 0.5 else EVOL_AMPLITUDE
        nova = professor.perguntar(modelo.format(p=base)).strip().strip('"')
        if 8 <= len(nova) <= 200 and nova not in perguntas:
            perguntas.append(nova)
            print(f"[evol] {len(perguntas)}/{alvo}: {nova}", flush=True)
    return perguntas


def cenario(rng: random.Random) -> tuple[dict, dict]:
    r = rng.random()
    perfil = perfil_bot(rng, rng.choice(["rage", "humanizado"])) if r < 0.08 else perfil_humano(rng)
    eventos = simular_partida(perfil, seed=rng.randrange(1, 2**31))
    stats = calcular_stats(eventos, 30)
    return stats, analisar(eventos, stats)


def responder(professor: Professor, stats: dict, analises: dict, pergunta: str | None) -> dict:
    if professor.tipo == "falso":
        r = treinar_por_regras(stats, analises)
        return {"ferramentas": ["get_rank", "anticheat_verdict"], "pensamento": "Resposta do coach por regras (teste do pipeline).",
                "resposta": r["texto"], "drill": r["drill"]}
    contexto = json.dumps(resultados_ferramentas(stats, analises), ensure_ascii=False)
    p = PROMPT_COACH.format(ferramentas=", ".join(NOMES_FERRAMENTAS), contexto=contexto,
                            pergunta=f"Pergunta do jogador: {pergunta}" if pergunta else "O jogador não fez pergunta.")
    txt = professor.perguntar(p, json_saida=True, temperatura=0.7)
    m = re.search(r"\{.*\}", txt, flags=re.S)
    return json.loads(m.group(0) if m else txt)


# ---------------------------------------------------------------- curadoria
RECUSAS = ("como um modelo de ia", "como uma ia", "não posso ajudar", "sou apenas um")


def numeros_permitidos(stats: dict, analises: dict) -> set[float]:
    ok: set[float] = set()

    def visitar(v):
        if isinstance(v, bool) or v is None:
            return
        if isinstance(v, (int, float)):
            for x in (v, v * 100, v / 1000):
                ok.update({round(x), round(x, 1), round(x, 2)})
        elif isinstance(v, dict):
            for x in v.values():
                visitar(x)
        elif isinstance(v, list):
            for x in v:
                visitar(x)
    visitar(resultados_ferramentas(stats, analises))
    ok.update(range(0, 11))          # contagens pequenas e números comuns na fala ("3 frases", "2 reféns")
    ok.update({15, 30, 45, 60, 100, 300})
    return ok


def curar(saida: dict, stats: dict, analises: dict) -> str | None:
    """Devolve o motivo da rejeição, ou None se o exemplo for aprovado."""
    if not isinstance(saida, dict) or not all(k in saida for k in ("ferramentas", "resposta", "drill")):
        return "json_incompleto"
    if not isinstance(saida["ferramentas"], list) or any(f not in NOMES_FERRAMENTAS for f in saida["ferramentas"]) or len(saida["ferramentas"]) > 3:
        return "ferramenta_invalida"
    resp = str(saida["resposta"]).strip()
    if not 30 <= len(resp) <= 420:
        return "tamanho"
    if any(r in resp.lower() for r in RECUSAS):
        return "recusa"
    permitidos = numeros_permitidos(stats, analises)
    for n in re.findall(r"\d+(?:[.,]\d+)?", resp):
        v = float(n.replace(",", "."))
        if not any(abs(v - p) <= 1 for p in permitidos):
            return "numero_inventado"
    return None


def shingles(t: str) -> set[str]:
    t = re.sub(r"\W+", " ", t.lower())
    return {t[i:i + 5] for i in range(max(1, len(t) - 4))}


def exemplo_chatml(stats: dict, analises: dict, pergunta: str | None, saida: dict) -> dict:
    resultados = resultados_ferramentas(stats, analises)
    drill = validar_drill(saida["drill"] if isinstance(saida["drill"], dict) else {})
    msgs = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": _mensagem_rodada(stats, pergunta)}]
    if saida["ferramentas"]:
        msgs.append({"role": "assistant", "content": "", "tool_calls": [
            {"type": "function", "function": {"name": f, "arguments": {}}} for f in saida["ferramentas"]]})
        for f in saida["ferramentas"]:
            msgs.append({"role": "tool", "name": f, "content": json.dumps(resultados[f], ensure_ascii=False)})
    msgs.append({"role": "assistant", "content": "", "tool_calls": [
        {"type": "function", "function": {"name": "set_next_drill", "arguments": drill}}]})
    msgs.append({"role": "tool", "name": "set_next_drill", "content": json.dumps({"ok": True})})
    pensamento = str(saida.get("pensamento", "")).strip()
    final = (f"<pensamento>{pensamento}</pensamento>" if pensamento else "") + f"<resposta>{saida['resposta'].strip()}</resposta>"
    msgs.append({"role": "assistant", "content": final})
    return {"messages": msgs, "tools": FERRAMENTAS}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cenarios", type=int, default=900)
    ap.add_argument("--perguntas", type=int, default=100, help="tamanho do banco de perguntas após o Evol-Instruct")
    ap.add_argument("--professor", choices=["api", "falso"], default="api")
    ap.add_argument("--seed", type=int, default=7)
    a = ap.parse_args()
    carregar_env()
    rng = random.Random(a.seed)
    DADOS.mkdir(parents=True, exist_ok=True)
    prof = Professor(a.professor)

    sementes = json.loads((RAIZ / "coach" / "sementes.json").read_text(encoding="utf-8"))
    banco = DADOS / "perguntas.json"
    perguntas = json.loads(banco.read_text(encoding="utf-8")) if banco.exists() and a.professor == "api" else evoluir(prof, sementes, a.perguntas, rng)
    banco.write_text(json.dumps(perguntas, ensure_ascii=False, indent=1), encoding="utf-8")

    bruto = DADOS / f"bruto_{a.professor}.jsonl"           # retomável: guarda tudo o que o professor respondeu
    feitos = sum(1 for _ in bruto.open(encoding="utf-8")) if bruto.exists() else 0
    with bruto.open("a", encoding="utf-8") as f:
        for i in range(feitos, a.cenarios):
            r = random.Random(a.seed * 100003 + i)
            stats, analises = cenario(r)
            pergunta = r.choice(perguntas) if r.random() < 0.4 else None
            try:
                saida = responder(prof, stats, analises, pergunta)
            except Exception as e:  # noqa: BLE001
                saida = {"erro": str(e)}
            f.write(json.dumps({"stats": stats, "analises": analises, "pergunta": pergunta, "saida": saida}, ensure_ascii=False) + "\n")
            f.flush()
            if (i + 1) % 25 == 0:
                print(f"[professor] {i + 1}/{a.cenarios}", flush=True)

    aprovados, motivos, vistos = [], {}, []
    for linha in bruto.read_text(encoding="utf-8").splitlines():
        reg = json.loads(linha)
        motivo = curar(reg["saida"], reg["stats"], reg["analises"])
        if motivo is None:
            sh = shingles(reg["saida"]["resposta"])
            if any(len(sh & v) / max(1, len(sh | v)) > 0.8 for v in vistos[-300:]):
                motivo = "duplicata"
            else:
                vistos.append(sh)
        if motivo:
            motivos[motivo] = motivos.get(motivo, 0) + 1
            continue
        aprovados.append(exemplo_chatml(reg["stats"], reg["analises"], reg["pergunta"], reg["saida"]))

    rng.shuffle(aprovados)
    corte = max(1, int(len(aprovados) * 0.9))
    for nome, parte in (("train", aprovados[:corte]), ("val", aprovados[corte:])):
        with (DADOS / f"{nome}.jsonl").open("w", encoding="utf-8") as f:
            for ex in parte:
                f.write(json.dumps(ex, ensure_ascii=False) + "\n")
    relatorio = {"professor": a.professor, "modelo_professor": prof.modelo if a.professor == "api" else None,
                 "perguntas": len(perguntas), "brutos": a.cenarios, "aprovados": len(aprovados), "rejeitados": motivos}
    (DADOS / "relatorio_curadoria.json").write_text(json.dumps(relatorio, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(relatorio, ensure_ascii=False))


if __name__ == "__main__":
    main()
