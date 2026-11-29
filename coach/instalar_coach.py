"""Instala o coach SLM no Ollama e testa, num comando só.

Uso (com o Ollama instalado e aberto):
    python coach/instalar_coach.py

O que faz:
  1. Confere se o Ollama responde e se coach/neuroaim-coach-Q4_K_M.gguf existe (o .gguf não vai para o Git).
  2. Gera coach/Modelfile.gerado e roda `ollama create neuroaim-coach`.
  3. Roda o coach pelo mesmo caminho do backend numa partida de exemplo e mostra tempo, ferramentas e resposta.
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

    passo(f"Criando o modelo {MODELO}")
    # Sem TEMPLATE: o backend monta o prompt no formato exato do treino e chama /api/generate em modo raw
    # (server/app/coach.py -> prompt_qwen3). Assim não depende do template do Ollama nem de baixar o qwen3:4b.
    modelfile = PASTA / "Modelfile.gerado"
    modelfile.write_text(f"FROM ./{GGUF.name}\n\nPARAMETER temperature 0.4\nPARAMETER num_ctx 4096\n"
                         "PARAMETER stop \"<|im_end|>\"\nPARAMETER stop \"<|endoftext|>\"\n", encoding="utf-8")
    r = subprocess.run([EXE, "create", MODELO, "-f", modelfile.name], cwd=PASTA)
    if r.returncode != 0:
        falhar("`ollama create` falhou (veja a mensagem acima).")

    passo("Testando pelo mesmo caminho do backend (partida de exemplo com 3 fases)")
    sys.path.insert(0, str(PASTA.parent / "server"))
    from app import coach  # noqa: E402
    coach.TIMEOUT_S = 180
    ex = json.loads((PASTA / "exemplo_ranqueada.json").read_text(encoding="utf-8"))
    for tentativa in ("aquecimento (carrega o modelo na memória)", "medida"):
        inicio = time.monotonic()
        r = coach.treinar(ex["stats"], ex["analises"])
        seg = time.monotonic() - inicio
        print(f"{tentativa}: {seg:.1f} s · fonte: {r['fonte']}" + (f" ({r.get('motivo_fallback')})" if r.get("motivo_fallback") else ""))
    print("ferramentas chamadas:", ", ".join(r.get("ferramentas") or []) or "(nenhuma)")
    print("treino sugerido:", r.get("drill"))
    print("resposta:", r["texto"][:300])

    print(f"\nPronto. O backend usa o modelo '{MODELO}' sozinho; basta o Ollama estar aberto.")
    if seg > 6:
        print(f"[AVISO] A resposta levou {seg:.1f} s, acima do limite de 6 s do backend: o coach por regras vai assumir.\n"
              "        Normal em PC sem GPU NVIDIA ou com pouca VRAM. Para testar mesmo assim, antes do uvicorn rode:\n"
              "        set NEUROAIM_COACH_TIMEOUT=30")
    if r["fonte"] == "slm" and not r.get("ferramentas"):
        print("[AVISO] O modelo respondeu sem chamar ferramentas. Confira se o .gguf é o do treino com o dataset completo.")

if __name__ == "__main__":
    main()
