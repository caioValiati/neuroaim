"""Configuração central do backend. Valores podem ser trocados por variáveis de ambiente."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]          # raiz do repositório
DATA_DIR = Path(os.getenv("NEUROAIM_DATA", ROOT / "data"))
SESSIONS_DIR = DATA_DIR / "sessions"                 # um JSONL de eventos por sessão
DB_PATH = DATA_DIR / "neuroaim.sqlite3"
TELAO_DIR = ROOT / "telao"
MODELOS_DIR = Path(os.getenv("NEUROAIM_MODELOS", ROOT / "ml" / "modelos"))   # *.onnx treinados

# PIN da equipe para validar partidas e exportar contatos. TROQUE antes do evento.
STAFF_PIN = os.getenv("NEUROAIM_STAFF_PIN", "0000")

# Cenário ranqueado: igual para todos (mesma seed, mesmo modo, mesma duração).
RANKED = {"modo": "refem", "seed": 20261130, "duracao_s": 30}

# Durações padrão dos modos de treino (segundos).
DURACAO_TREINO = {"flick": 30, "refem": 30, "tracking": 30}

# Origens liberadas para o jogo em modo dev (Vite).
CORS_ORIGINS = os.getenv(
    "NEUROAIM_CORS", "http://localhost:5173,http://127.0.0.1:5173"
).split(",")


def ensure_dirs() -> None:
    SESSIONS_DIR.mkdir(parents=True, exist_ok=True)
