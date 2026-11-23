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


# Painel de custo (TCO) do telão de bastidores. São estimativas: ajuste antes da apresentação.
# Referência de API: preço público do Claude Haiku 4.5 (US$ por milhão de tokens), anthropic.com/claude/haiku.
TCO = {
    "api_nome": os.getenv("NEUROAIM_TCO_API_NOME", "Claude Haiku 4.5 (API)"),
    "api_usd_mtok_entrada": float(os.getenv("NEUROAIM_TCO_API_IN", "1.0")),
    "api_usd_mtok_saida": float(os.getenv("NEUROAIM_TCO_API_OUT", "5.0")),
    "usd_brl": float(os.getenv("NEUROAIM_TCO_USD_BRL", "5.40")),
    "watts_inferencia": float(os.getenv("NEUROAIM_TCO_WATTS", "120")),     # notebook com RTX 4060 gerando
    "brl_kwh": float(os.getenv("NEUROAIM_TCO_KWH", "0.95")),
}
