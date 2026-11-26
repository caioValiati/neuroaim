"""Dataset sintético do Coach (destilação Teacher -> Student), no formato de conversa com tool calling.

Pipeline (o mesmo da prática avaliativa da disciplina):
  1. 10 perguntas semente escritas à mão (coach/sementes.json)
  2. Evol-Instruct com o LLM professor: In-Depth (mais restrições/detalhes) e In-Breadth (outros contextos)
  3. Cenários de rodada vindos do simulador + saídas reais dos modelos ONNX (rank, anti-cheat)
  4. O professor escolhe as ferramentas, raciocina em <pensamento> e responde em <resposta>
  5. Curadoria: JSON válido, drill dentro dos limites, sem números inventados, sem recusas, sem duplicatas
  6. Exporta coach/dados/train.jsonl e val.jsonl ({"messages": [...], "tools": [...]})

Professores: coach/professores.json lista várias APIs compatíveis com OpenAI (Gemini, Groq, Cerebras, OpenRouter,
Ollama local...). O script usa TODOS ao mesmo tempo (--paralelo), respeitando o limite de requisições e de tokens
por minuto de cada um; se um cair (429, 5xx, rede), entra em espera e os outros continuam. Chave/modelo inválidos
desativam aquele professor na execução; parâmetro não aceito (400) é retirado automaticamente.
As chaves ficam no ambiente ou no .env da raiz (nunca no repositório):
  GEMINI_API_KEY=...   GROQ_API_KEY=...   CEREBRAS_API_KEY=...   OPENROUTER_API_KEY=...   OLLAMA_LOCAL=1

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
import threading
import time
from concurrent.futures import FIRST_EXCEPTION, ThreadPoolExecutor, wait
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
- "drill": próximo treino com modo ("grade" = flick curto entre 3 alvos, "aranha" = flick longo, "rastreio" = tracking ou "refem"), tamanho_alvo (0.6 a 1.6), velocidade (0) e duracao_s (15 a 60).
Responda APENAS com JSON: {{"ferramentas": [...], "pensamento": "...", "resposta": "...", "drill": {{...}}}}"""


# ---------------------------------------------------------------- professores (com redundância)
class ProfessorIndisponivel(RuntimeError):
    pass


PARAR = threading.Event()      # Ctrl+C ou falha geral: as threads param no próximo pedido


class _Fonte:
    def __init__(self, cfg: dict):
        self.nome, self.url, self.modelo = cfg["nome"], cfg["url"].rstrip("/"), cfg["modelo"]
        self.chave = os.getenv(cfg["chave_env"], "")
        self.rpm = max(1, cfg.get("rpm", 10))
        self.tpm = cfg.get("tpm")                  # limite de tokens por minuto (o que mais trava no plano gratuito)
        self.extra = dict(cfg.get("extra") or {})  # campos extras do corpo, ex.: {"reasoning_effort": "low"}
        self.json = cfg.get("json", True)
        self.grupo = cfg.get("grupo")              # fontes que dividem a mesma cota da conta (ex.: NVIDIA)
        self.livre_em = 0.0          # só usa de novo depois deste instante (limite de taxa / espera)
        self.falhas = 0
        self.erros_400 = 0
        self.ativo = bool(self.chave) and not self.modelo.startswith("COLOQUE")
        self.usos = 0
        self.ocupado = 0             # requisições em andamento nesta fonte

    def intervalo(self, tokens: int) -> float:
        """Segundos até a próxima requisição, pelo limite de requisições E de tokens por minuto."""
        por_req = 60.0 / self.rpm
        return max(por_req, 60.0 * tokens / self.tpm) if self.tpm else por_req


class Professor:
    """Pool de professores: usa todos ao mesmo tempo (uma thread por pedido) e troca quando um falha."""

    def __init__(self, tipo: str, arquivo: Path | None = None, espera_max_s: float = 1800):
        self.tipo = tipo
        self.espera_max_s = espera_max_s
        self.fontes: list[_Fonte] = []
        self.grupos: dict[str, dict] = {}
        self.trava = threading.Lock()
        if tipo == "falso":
            return
        cfg = json.loads((arquivo or RAIZ / "coach" / "professores.json").read_text(encoding="utf-8"))
        self.fontes = [_Fonte(c) for c in cfg["professores"]]
        # grupos: {"nvidia": {"rpm": 38}} = todos os modelos com "grupo": "nvidia" somados ficam abaixo de 38/min
        self.grupos = {g: {"intervalo": 60.0 / max(1, c.get("rpm", 30)), "livre_em": 0.0} for g, c in (cfg.get("grupos") or {}).items()}
        ativos = [f.nome for f in self.fontes if f.ativo]
        if not ativos:
            sys.exit("Nenhum professor com chave configurada. Defina GEMINI_API_KEY, GROQ_API_KEY etc. no ambiente ou no .env.")
        print(f"[professores] disponíveis: {', '.join(ativos)}", flush=True)

    @property
    def ativos(self) -> int:
        return sum(f.ativo for f in self.fontes)

    @property
    def modelo(self) -> str:
        return ", ".join(f"{f.nome}={f.usos}" for f in self.fontes if f.usos)

    def _reservar(self, tokens: int) -> _Fonte | float:
        """Escolhe uma fonte livre e marca a próxima vez que ela pode ser usada; senão, devolve quanto esperar."""
        with self.trava:
            ativos = [f for f in self.fontes if f.ativo]
            if not ativos:
                raise ProfessorIndisponivel("todos os professores foram desativados (chave ou modelo inválido)")
            agora = time.monotonic()
            livre = lambda f: max(f.livre_em, self.grupos[f.grupo]["livre_em"] if f.grupo in self.grupos else 0.0)  # noqa: E731
            prontos = sorted((f for f in ativos if livre(f) <= agora), key=lambda f: (f.falhas, f.ocupado, f.usos))
            if not prontos:
                return min(livre(f) for f in ativos) - agora
            f = prontos[0]
            f.livre_em = agora + f.intervalo(tokens)
            if f.grupo in self.grupos:
                self.grupos[f.grupo]["livre_em"] = agora + self.grupos[f.grupo]["intervalo"]
            f.ocupado += 1
            return f

    def perguntar(self, prompt: str, json_saida: bool = False, temperatura: float = 0.8, max_saida: int = 600) -> tuple[str, str]:
        """Devolve (texto, nome_do_professor). Pode ser chamado por várias threads ao mesmo tempo."""
        import httpx
        inicio = time.monotonic()
        tokens = int(len(prompt) / 3.5) + max_saida + 300    # estimativa (com o raciocínio) para o limite de tokens/min
        while True:
            if PARAR.is_set():
                raise ProfessorIndisponivel("interrompido")
            f = self._reservar(tokens)
            if not isinstance(f, _Fonte):
                espera = f
                if time.monotonic() - inicio + espera > self.espera_max_s:
                    raise ProfessorIndisponivel(f"nenhum professor respondeu em {self.espera_max_s / 60:.0f} min")
                time.sleep(min(max(0.5, espera), 5))
                continue
            corpo = {"model": f.modelo, "messages": [{"role": "user", "content": prompt}], "temperature": temperatura,
                     "max_tokens": max_saida + 800, **f.extra}             # folga para modelos que raciocinam antes
            if json_saida and f.json:
                corpo["response_format"] = {"type": "json_object"}
            try:
                r = httpx.post(f"{f.url}/chat/completions", json=corpo, timeout=120,
                               headers={"Authorization": f"Bearer {f.chave}"})
            except httpx.HTTPError as e:
                self._esperar(f, 30, f"rede: {type(e).__name__}")
                continue
            finally:
                with self.trava:
                    f.ocupado -= 1
            if r.status_code in (401, 403, 404):
                self._desativar(f, f"{r.status_code}: confira a chave e o nome do modelo")
                continue
            if r.status_code == 429 or r.status_code >= 500:
                retry = r.headers.get("retry-after")
                base = float(retry) if retry and retry.replace(".", "", 1).isdigit() else min(300, 20 * 2 ** f.falhas)
                self._esperar(f, base, f"HTTP {r.status_code}")
                continue
            if r.status_code >= 400:
                self._erro_400(f, r)
                continue
            try:
                texto = r.json()["choices"][0]["message"]["content"] or ""
            except (ValueError, KeyError, IndexError):
                self._esperar(f, 30, "resposta em formato inesperado")
                continue
            if not texto.strip():
                self._esperar(f, 10, "resposta vazia")
                continue
            with self.trava:
                f.falhas = 0
                f.erros_400 = 0
                f.usos += 1
            return texto, f.nome

    def _erro_400(self, f: _Fonte, r) -> None:
        """400 costuma ser parâmetro que aquele provedor não aceita: tira o extra, depois o modo JSON, depois desiste."""
        msg = r.text[:160].replace("\n", " ")
        with self.trava:
            f.erros_400 += 1
            if "model" in msg.lower() and any(x in msg.lower() for x in ("not found", "does not exist", "not exist", "decommission", "invalid model")):
                f.ativo = False
                print(f"[professores] {f.nome} desativado: modelo indisponível ({msg})", flush=True)
            elif f.extra:
                print(f"[professores] {f.nome}: removendo {list(f.extra)} ({msg})", flush=True)
                f.extra = {}
            elif f.json:
                print(f"[professores] {f.nome}: sem modo JSON ({msg})", flush=True)
                f.json = False
            elif f.erros_400 >= 3:
                f.ativo = False
                print(f"[professores] {f.nome} desativado após erros 400 seguidos ({msg})", flush=True)
            else:
                f.livre_em = time.monotonic() + 30

    def _desativar(self, f: _Fonte, motivo: str) -> None:
        with self.trava:
            f.ativo = False
        print(f"[professores] {f.nome} desativado ({motivo})", flush=True)

    def _esperar(self, f: _Fonte, segundos: float, motivo: str) -> None:
        with self.trava:
            f.falhas += 1
            f.livre_em = max(f.livre_em, time.monotonic() + segundos)
        print(f"[professores] {f.nome} em espera por {segundos:.0f} s ({motivo})", flush=True)


def carregar_env() -> None:
    env = RAIZ / ".env"
    if env.exists():
        for linha in env.read_text(encoding="utf-8").splitlines():
            if "=" in linha and not linha.strip().startswith("#"):
                k, v = linha.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"'))


# ---------------------------------------------------------------- etapas
def evoluir(professor: Professor, sementes: list[str], alvo: int, rng: random.Random, banco: Path, paralelo: int) -> list[str]:
    """Evol-Instruct com checkpoint: cada pergunta nova é gravada na hora; retoma do arquivo existente."""
    perguntas = json.loads(banco.read_text(encoding="utf-8")) if banco.exists() else list(sementes)
    if professor.tipo == "falso" or len(perguntas) >= alvo:
        return perguntas
    trava = threading.Lock()

    def uma() -> None:
        while not PARAR.is_set():
            with trava:
                if len(perguntas) >= alvo:
                    return
                base = rng.choice(perguntas)
                modelo = EVOL_PROFUNDIDADE if rng.random() < 0.5 else EVOL_AMPLITUDE
            texto, quem = professor.perguntar(modelo.format(p=base), max_saida=80)
            nova = texto.strip().strip('"').strip()
            with trava:
                if 8 <= len(nova) <= 200 and nova not in perguntas and len(perguntas) < alvo:
                    perguntas.append(nova)
                    banco.write_text(json.dumps(perguntas, ensure_ascii=False, indent=1), encoding="utf-8")
                    print(f"[evol {quem}] {len(perguntas)}/{alvo}: {nova}", flush=True)

    _rodar([uma] * paralelo, paralelo)
    return perguntas


def _rodar(tarefas: list, paralelo: int) -> None:
    """Executa as tarefas em threads; a primeira exceção para todas (o progresso já está salvo)."""
    with ThreadPoolExecutor(max_workers=paralelo) as ex:
        futuros = [ex.submit(t) for t in tarefas]
        try:
            feitos, _ = wait(futuros, return_when=FIRST_EXCEPTION)
        except KeyboardInterrupt:
            PARAR.set()
            ex.shutdown(wait=True, cancel_futures=True)
            raise
        for fu in feitos:
            if fu.exception():
                PARAR.set()
                ex.shutdown(wait=True, cancel_futures=True)
                raise fu.exception()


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
        txt, quem = professor.perguntar(p, json_saida=True, temperatura=0.7, max_saida=400)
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
    """Gera os exemplos brutos em paralelo. Só grava sucessos; o que falhou é refeito na próxima execução."""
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
    print(f"[professor] {len(feitos)} prontos, {len(faltam)} a gerar, {a.paralelo} em paralelo", flush=True)
    trava = threading.Lock()
    cont = {"n": 0, "t0": time.monotonic()}
    with bruto.open("a", encoding="utf-8") as f:
        def um(i: int) -> None:
            if PARAR.is_set():
                return
            r = random.Random(a.seed * 100003 + i)        # o cenário i é sempre o mesmo: retomar não muda o dataset
            with trava:                                   # ONNX + simulador: rápido, mas fora de paralelo
                stats, analises = cenario(r)
                pergunta = r.choice(perguntas) if r.random() < 0.4 else None
            try:
                saida, quem = responder(prof, stats, analises, pergunta)
            except ValueError as e:
                print(f"[professor] cenário {i} pulado ({e}); será refeito na próxima execução", flush=True)
                return
            with trava:
                f.write(json.dumps({"i": i, "professor": quem, "stats": stats, "analises": analises,
                                    "pergunta": pergunta, "saida": saida}, ensure_ascii=False) + "\n")
                f.flush()
                cont["n"] += 1
                n = cont["n"]
                if n % 10 == 0 or n == len(faltam):
                    por_min = n / max(1e-6, (time.monotonic() - cont["t0"]) / 60)
                    resta = (len(faltam) - n) / max(por_min, 1e-6)
                    print(f"[professor] {len(feitos) + n}/{a.cenarios} · {por_min:.1f}/min · faltam ~{resta:.0f} min · {prof.modelo}", flush=True)
        _rodar([lambda i=i: um(i) for i in faltam], a.paralelo)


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
    ap.add_argument("--paralelo", type=int, default=0, help="pedidos simultâneos (padrão: 2 por professor ativo, até 12)")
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
            a.paralelo = a.paralelo or max(1, min(12, 2 * prof.ativos))
            perguntas = evoluir(prof, sementes, a.perguntas, rng, banco, a.paralelo)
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
