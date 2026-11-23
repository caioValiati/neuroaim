"""Dataset sintético do Coach (destilação Teacher -> Student), no formato de conversa com tool calling.

Pipeline (o mesmo da prática avaliativa da disciplina):
  1. 10 perguntas semente escritas à mão (coach/sementes.json)
  2. Evol-Instruct com o LLM professor: In-Depth (mais restrições/detalhes) e In-Breadth (outros contextos)
  3. Cenários de rodada vindos do simulador + saídas reais dos modelos ONNX (rank, anti-cheat)
  4. O professor escolhe as ferramentas, raciocina em <pensamento> e responde em <resposta>
  5. Curadoria: JSON válido, drill dentro dos limites, sem números inventados, sem recusas, sem duplicatas
  6. Exporta coach/dados/train.jsonl e val.jsonl ({"messages": [...], "tools": [...]})

Professores: coach/professores.json lista várias APIs compatíveis com OpenAI (Gemini, Groq, OpenRouter,
Ollama local...). O script reveza entre elas respeitando o limite de cada uma; se uma cair (429, 5xx, rede),
entra em espera e a próxima assume. Chave/modelo inválidos desativam aquele professor na execução.
As chaves ficam no ambiente ou no .env da raiz (nunca no repositório):
  GEMINI_API_KEY=...   GROQ_API_KEY=...   OPENROUTER_API_KEY=...   OLLAMA_LOCAL=1 (para usar o Ollama local)

Tudo é salvo a cada passo (coach/dados/perguntas.json e bruto_api.jsonl). Se parar por falta de professor,
Ctrl+C ou queda de energia, rode o MESMO comando de novo: ele continua de onde parou.

Uso:
  python coach/gerar_dataset.py --cenarios 900
  python coach/gerar_dataset.py --so-exportar                       # só curadoria + exportação do que já existe
  python coach/gerar_dataset.py --cenarios 50 --professor falso     # testa o pipeline sem API (coach por regras)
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


# ---------------------------------------------------------------- professores (com redundância)
class ProfessorIndisponivel(RuntimeError):
    pass


class _Fonte:
    def __init__(self, cfg: dict):
        self.nome, self.url, self.modelo = cfg["nome"], cfg["url"].rstrip("/"), cfg["modelo"]
        self.chave = os.getenv(cfg["chave_env"], "")
        self.intervalo = 60.0 / max(1, cfg.get("rpm", 10))
        self.json = cfg.get("json", True)
        self.livre_em = 0.0          # só usa de novo depois deste instante (limite de taxa / espera)
        self.falhas = 0
        self.ativo = bool(self.chave)
        self.usos = 0


class Professor:
    """Pool de professores: reveza entre as fontes disponíveis e troca quando uma falha."""

    def __init__(self, tipo: str, arquivo: Path | None = None, espera_max_s: float = 1800):
        self.tipo = tipo
        self.espera_max_s = espera_max_s
        self.fontes: list[_Fonte] = []
        if tipo == "falso":
            return
        cfg = json.loads((arquivo or RAIZ / "coach" / "professores.json").read_text(encoding="utf-8"))
        self.fontes = [_Fonte(c) for c in cfg["professores"]]
        ativos = [f.nome for f in self.fontes if f.ativo]
        if not ativos:
            sys.exit("Nenhum professor com chave configurada. Defina GEMINI_API_KEY, GROQ_API_KEY etc. no ambiente ou no .env.")
        print(f"[professores] disponíveis: {', '.join(ativos)}", flush=True)

    @property
    def modelo(self) -> str:
        return ", ".join(f"{f.nome}={f.usos}" for f in self.fontes if f.usos)

    def perguntar(self, prompt: str, json_saida: bool = False, temperatura: float = 0.8) -> tuple[str, str]:
        """Devolve (texto, nome_do_professor). Espera e troca de fonte até `espera_max_s` sem nenhuma resposta."""
        import httpx
        inicio = time.monotonic()
        while True:
            ativos = [f for f in self.fontes if f.ativo]
            if not ativos:
                raise ProfessorIndisponivel("todos os professores foram desativados (chave ou modelo inválido)")
            agora = time.monotonic()
            prontos = sorted((f for f in ativos if f.livre_em <= agora), key=lambda f: (f.falhas, f.usos))
            if not prontos:
                espera = min(f.livre_em for f in ativos) - agora
                if agora - inicio + espera > self.espera_max_s:
                    raise ProfessorIndisponivel(f"nenhum professor respondeu em {self.espera_max_s / 60:.0f} min")
                if espera >= 2:
                    print(f"[professores] todos em espera; aguardando {espera:.0f} s", flush=True)
                time.sleep(max(1.0, espera))
                continue
            f = prontos[0]
            f.livre_em = time.monotonic() + f.intervalo           # respeita o rpm configurado
            corpo = {"model": f.modelo, "messages": [{"role": "user", "content": prompt}], "temperature": temperatura}
            if json_saida and f.json:
                corpo["response_format"] = {"type": "json_object"}
            try:
                r = httpx.post(f"{f.url}/chat/completions", json=corpo, timeout=90,
                               headers={"Authorization": f"Bearer {f.chave}"})
            except httpx.HTTPError as e:
                self._esperar(f, 30, f"rede: {type(e).__name__}")
                continue
            if r.status_code in (401, 403, 404):
                f.ativo = False
                print(f"[professores] {f.nome} desativado ({r.status_code}): confira a chave e o nome do modelo", flush=True)
                continue
            if r.status_code == 429 or r.status_code >= 500:
                retry = r.headers.get("retry-after")
                base = float(retry) if retry and retry.replace(".", "", 1).isdigit() else min(300, 15 * 2 ** f.falhas)
                self._esperar(f, base, f"HTTP {r.status_code}")
                continue
            if r.status_code >= 400:
                self._esperar(f, 60, f"HTTP {r.status_code}: {r.text[:120]}")
                continue
            try:
                texto = r.json()["choices"][0]["message"]["content"] or ""
            except (ValueError, KeyError, IndexError):
                self._esperar(f, 30, "resposta em formato inesperado")
                continue
            f.falhas = 0
            f.usos += 1
            return texto, f.nome

    @staticmethod
    def _esperar(f: _Fonte, segundos: float, motivo: str) -> None:
        f.falhas += 1
        f.livre_em = time.monotonic() + segundos
        print(f"[professores] {f.nome} em espera por {segundos:.0f} s ({motivo})", flush=True)


def carregar_env() -> None:
    env = RAIZ / ".env"
    if env.exists():
        for linha in env.read_text(encoding="utf-8").splitlines():
            if "=" in linha and not linha.strip().startswith("#"):
                k, v = linha.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"'))


# ---------------------------------------------------------------- etapas
def evoluir(professor: Professor, sementes: list[str], alvo: int, rng: random.Random, banco: Path) -> list[str]:
    """Evol-Instruct com checkpoint: cada pergunta nova é gravada na hora; retoma do arquivo existente."""
    perguntas = json.loads(banco.read_text(encoding="utf-8")) if banco.exists() else list(sementes)
    if professor.tipo == "falso":
        return perguntas
    while len(perguntas) < alvo:
        base = rng.choice(perguntas)
        modelo = EVOL_PROFUNDIDADE if rng.random() < 0.5 else EVOL_AMPLITUDE
        texto, quem = professor.perguntar(modelo.format(p=base))
        nova = texto.strip().strip('"').strip()
        if 8 <= len(nova) <= 200 and nova not in perguntas:
            perguntas.append(nova)
            banco.write_text(json.dumps(perguntas, ensure_ascii=False, indent=1), encoding="utf-8")
            print(f"[evol {quem}] {len(perguntas)}/{alvo}: {nova}", flush=True)
    return perguntas


def cenario(rng: random.Random) -> tuple[dict, dict]:
    r = rng.random()
    perfil = perfil_bot(rng, rng.choice(["rage", "humanizado"])) if r < 0.08 else perfil_humano(rng)
    eventos = simular_partida(perfil, seed=rng.randrange(1, 2**31))
    stats = calcular_stats(eventos, 30)
    return stats, analisar(eventos, stats)


def responder(professor: Professor, stats: dict, analises: dict, pergunta: str | None) -> tuple[dict, str]:
    if professor.tipo == "falso":
        r = treinar_por_regras(stats, analises)
        return {"ferramentas": ["get_rank", "anticheat_verdict"], "pensamento": "Resposta do coach por regras (teste do pipeline).",
                "resposta": r["texto"], "drill": r["drill"]}, "falso"
    contexto = json.dumps(resultados_ferramentas(stats, analises), ensure_ascii=False)
    p = PROMPT_COACH.format(ferramentas=", ".join(NOMES_FERRAMENTAS), contexto=contexto,
                            pergunta=f"Pergunta do jogador: {pergunta}" if pergunta else "O jogador não fez pergunta.")
    ultimo_erro = None
    for _ in range(3):                      # JSON quebrado: pede de novo (a próxima vez pode cair em outro professor)
        txt, quem = professor.perguntar(p, json_saida=True, temperatura=0.7)
        m = re.search(r"\{.*\}", txt, flags=re.S)
        try:
            return json.loads(m.group(0) if m else txt), quem
        except json.JSONDecodeError as e:
            ultimo_erro = e
    raise ValueError(f"JSON inválido após 3 tentativas: {ultimo_erro}")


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


def gerar(prof: Professor, perguntas: list[str], a, bruto: Path) -> None:
    """Gera os exemplos brutos. Só grava sucessos; o que falhou é refeito na próxima execução."""
    feitos: set[int] = set()
    if bruto.exists():
        for linha in bruto.read_text(encoding="utf-8").splitlines():
            try:
                reg = json.loads(linha)
            except json.JSONDecodeError:
                continue                      # linha cortada por uma interrupção: ignora
            if "i" in reg and "erro" not in reg.get("saida", {}):
                feitos.add(reg["i"])
    faltam = [i for i in range(a.cenarios) if i not in feitos]
    print(f"[professor] {len(feitos)} prontos, {len(faltam)} a gerar", flush=True)
    with bruto.open("a", encoding="utf-8") as f:
        for n, i in enumerate(faltam, start=1):
            r = random.Random(a.seed * 100003 + i)        # o cenário i é sempre o mesmo: retomar não muda o dataset
            stats, analises = cenario(r)
            pergunta = r.choice(perguntas) if r.random() < 0.4 else None
            try:
                saida, quem = responder(prof, stats, analises, pergunta)
            except ValueError as e:
                print(f"[professor] cenário {i} pulado ({e}); será refeito na próxima execução", flush=True)
                continue
            f.write(json.dumps({"i": i, "professor": quem, "stats": stats, "analises": analises,
                                "pergunta": pergunta, "saida": saida}, ensure_ascii=False) + "\n")
            f.flush()
            if n % 25 == 0 or n == len(faltam):
                print(f"[professor] {len(feitos) + n}/{a.cenarios}", flush=True)


def exportar(bruto: Path, perguntas: list[str], rng: random.Random, professor_tipo: str) -> dict:
    registros: dict[int, dict] = {}
    if bruto.exists():
        for linha in bruto.read_text(encoding="utf-8").splitlines():
            try:
                reg = json.loads(linha)
            except json.JSONDecodeError:
                continue
            if "erro" not in reg.get("saida", {}):
                registros[reg.get("i", len(registros))] = reg     # se um cenário aparecer 2x, vale o último
    aprovados, motivos, vistos, por_professor = [], {}, [], {}
    for _, reg in sorted(registros.items()):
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
        quem = reg.get("professor", "?")
        por_professor[quem] = por_professor.get(quem, 0) + 1
        aprovados.append(exemplo_chatml(reg["stats"], reg["analises"], reg["pergunta"], reg["saida"]))

    rng.shuffle(aprovados)
    corte = max(1, int(len(aprovados) * 0.9))
    for nome, parte in (("train", aprovados[:corte]), ("val", aprovados[corte:])):
        with (DADOS / f"{nome}.jsonl").open("w", encoding="utf-8") as f:
            for ex in parte:
                f.write(json.dumps(ex, ensure_ascii=False) + "\n")
    relatorio = {"professor": professor_tipo, "perguntas": len(perguntas), "brutos": len(registros),
                 "aprovados": len(aprovados), "aprovados_por_professor": por_professor, "rejeitados": motivos}
    (DADOS / "relatorio_curadoria.json").write_text(json.dumps(relatorio, ensure_ascii=False, indent=1), encoding="utf-8")
    return relatorio


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cenarios", type=int, default=900)
    ap.add_argument("--perguntas", type=int, default=100, help="tamanho do banco de perguntas após o Evol-Instruct")
    ap.add_argument("--professor", choices=["api", "falso"], default="api")
    ap.add_argument("--professores", type=Path, help="arquivo de professores (padrão: coach/professores.json)")
    ap.add_argument("--espera-max", type=float, default=30, help="minutos esperando sem nenhum professor antes de parar")
    ap.add_argument("--so-exportar", action="store_true", help="não chama professores; só cura e exporta o que já existe")
    ap.add_argument("--seed", type=int, default=7)
    a = ap.parse_args()
    carregar_env()
    rng = random.Random(a.seed)
    DADOS.mkdir(parents=True, exist_ok=True)
    banco = DADOS / ("perguntas.json" if a.professor == "api" else "perguntas_falso.json")
    bruto = DADOS / f"bruto_{a.professor}.jsonl"

    perguntas: list[str] = []
    if not a.so_exportar:
        prof = Professor(a.professor, a.professores, a.espera_max * 60)
        sementes = json.loads((RAIZ / "coach" / "sementes.json").read_text(encoding="utf-8"))
        try:
            perguntas = evoluir(prof, sementes, a.perguntas, rng, banco)
            gerar(prof, perguntas, a, bruto)
        except ProfessorIndisponivel as e:
            print(f"\n[parado] {e}. O progresso está salvo em {DADOS}. Rode o mesmo comando de novo para continuar.", flush=True)
        except KeyboardInterrupt:
            print(f"\n[parado pelo usuário] Progresso salvo em {DADOS}. Rode o mesmo comando de novo para continuar.", flush=True)
        if prof.modelo:
            print(f"[professores] respostas por professor nesta execução: {prof.modelo}", flush=True)
    if banco.exists():
        perguntas = json.loads(banco.read_text(encoding="utf-8"))
    print(json.dumps(exportar(bruto, perguntas, rng, a.professor), ensure_ascii=False))


if __name__ == "__main__":
    main()
