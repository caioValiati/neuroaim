"""Instala o coach SLM no Ollama e testa, num comando só.

Uso (com o Ollama instalado e aberto):
    python coach/instalar_coach.py

O que faz:
  1. Confere se o Ollama responde e se coach/neuroaim-coach-Q4_K_M.gguf existe (o .gguf não vai para o Git).
  2. Baixa o qwen3:4b só para copiar o template oficial de conversa/ferramentas do Qwen3.
  3. Gera coach/Modelfile.gerado e roda `ollama create neuroaim-coach`.
  4. Faz uma pergunta de teste com ferramentas e mostra o tempo de resposta.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import httpx

PASTA = Path(__file__).resolve().parent
GGUF = PASTA / "neuroaim-coach-Q4_K_M.gguf"
MODELO = "neuroaim-coach"
OLLAMA = "http://localhost:11434"


def passo(msg: str) -> None:
    print(f"\n==> {msg}", flush=True)


def falhar(msg: str) -> None:
    sys.exit(f"\n[ERRO] {msg}")


def achar_ollama() -> str | None:
    """Procura o executável no PATH e nos locais padrão do instalador do Windows/macOS.
    (Um terminal aberto antes de instalar o Ollama não enxerga o PATH novo.)"""
    if achado := shutil.which("ollama"):
        return achado
    candidatos = [
        Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Ollama" / "ollama.exe",
        Path(os.environ.get("ProgramFiles", "")) / "Ollama" / "ollama.exe",
        Path("/usr/local/bin/ollama"),
        Path("/Applications/Ollama.app/Contents/Resources/ollama"),
    ]
    return next((str(c) for c in candidatos if c.is_file()), None)


EXE = "ollama"


def ollama(*args: str) -> str:
    r = subprocess.run([EXE, *args], capture_output=True, text=True, encoding="utf-8")
    if r.returncode != 0:
        falhar(f"`ollama {' '.join(args)}` falhou:\n{r.stderr.strip()}")
    return r.stdout


def main() -> None:
    global EXE
    passo("Conferindo o Ollama")
    exe = achar_ollama()
    if not exe:
        falhar("Ollama não encontrado. Instale em https://ollama.com/download e abra o app.\n"
               "Se já instalou, feche e abra o VS Code de novo (o terminal antigo não vê o PATH novo).")
    EXE = exe
    print(f"ok: {EXE}")
    try:
        httpx.get(f"{OLLAMA}/api/version", timeout=5).raise_for_status()
    except httpx.HTTPError:
        falhar("O Ollama está instalado mas não está rodando. Abra o app do Ollama (ícone na bandeja) e rode de novo.")

    passo("Conferindo o arquivo do modelo")
    if not GGUF.exists():
        falhar(f"Não achei {GGUF}.\nPeça o .gguf para quem treinou no Colab e coloque nesta pasta com esse nome exato.")
    print(f"ok: {GGUF.name} ({GGUF.stat().st_size / 1e9:.2f} GB)")

    passo("Copiando o template oficial do Qwen3 (baixa o qwen3:4b na primeira vez, ~2,5 GB)")
    subprocess.run([EXE, "pull", "qwen3:4b"], check=False)
    template = ollama("show", "qwen3:4b", "--template").strip()
    if "tool" not in template.lower():
        falhar("O template do qwen3:4b não tem suporte a ferramentas. Atualize o Ollama e rode de novo.")

    passo(f"Criando o modelo {MODELO}")
    modelfile = PASTA / "Modelfile.gerado"
    modelfile.write_text(
        f"FROM ./{GGUF.name}\n\nTEMPLATE \"\"\"{template}\"\"\"\n\n"
        "PARAMETER temperature 0.4\nPARAMETER num_ctx 4096\nPARAMETER stop \"<|im_end|>\"\n",
        encoding="utf-8",
    )
    r = subprocess.run([EXE, "create", MODELO, "-f", modelfile.name], cwd=PASTA)
    if r.returncode != 0:
        falhar("`ollama create` falhou (veja a mensagem acima).")

    passo("Testando com uma chamada de ferramenta")
    sys.path.insert(0, str(PASTA.parent / "server"))
    from app.coach import FERRAMENTAS, SYSTEM  # noqa: E402

    corpo = {"model": MODELO, "stream": False, "think": False, "tools": FERRAMENTAS,
             "options": {"temperature": 0.4, "num_predict": 220},
             "messages": [{"role": "system", "content": SYSTEM},
                          {"role": "user", "content": "Rodada: precisão 62%, reação média 540 ms. Qual meu rank e o que treinar?"}]}
    for tentativa in ("aquecimento (carrega o modelo na memória)", "medida"):
        inicio = time.monotonic()
        resp = httpx.post(f"{OLLAMA}/api/chat", json=corpo, timeout=180).json()
        seg = time.monotonic() - inicio
        print(f"{tentativa}: {seg:.1f} s")
    msg = resp.get("message", {})
    chamadas = [c["function"]["name"] for c in msg.get("tool_calls") or []]
    print("ferramentas chamadas:", ", ".join(chamadas) or "(nenhuma)")
    if msg.get("content"):
        print("resposta:", msg["content"][:300])

    print(f"\nPronto. O backend usa o modelo '{MODELO}' sozinho; basta o Ollama estar aberto.")
    if seg > 6:
        print(f"[AVISO] A resposta levou {seg:.1f} s, acima do limite de 6 s do backend: o coach por regras vai assumir.\n"
              "        Normal em PC sem GPU NVIDIA. Para testar mesmo assim, antes do uvicorn rode:\n"
              "        set NEUROAIM_COACH_TIMEOUT=30")
    if not chamadas:
        print("[AVISO] O modelo não chamou nenhuma ferramenta. Funciona, mas confira se o .gguf é o do treino com o dataset completo.")


if __name__ == "__main__":
    main()
