# NeuroAim

Aim trainer 3D no navegador com quatro IAs analisando cada partida: coach (SLM), anti-cheat (LSTM), estimador de rank (MLP) e um bot que só enxerga a tela (YOLO). Projeto do workshop de IA de Redes Neurais e Tópicos em Engenharia de Software II (UniRV), apresentação em 30/11/2026.

## Estrutura

| Pasta | O que tem |
| --- | --- |
| `docs/` | `CONTRATO.md`: mensagens e rotas entre jogo, backend e telão. Leia antes de mudar qualquer integração |
| `game/` | Jogo 3D (TypeScript + Three.js + Vite) |
| `server/` | Backend (Python + FastAPI): sessões, telemetria, pontuação, ranking, validação e análises |
| `telao/` | Página do telão (ranking ao vivo), servida pelo backend em `/telao` |
| `ml/` | Treino dos modelos (LSTM, MLP, CNN, YOLO, roteador) — em construção |
| `coach/` | Dataset sintético, fine-tuning QLoRA e Modelfile do Ollama — em construção |

## Como rodar (desenvolvimento)

Requisitos: Python 3.11+ e Node 20+.

```bash
# 1) backend
cd server
python -m venv .venv
.venv\Scripts\activate          # Windows  (Linux/WSL: source .venv/bin/activate)
pip install -r requirements.txt
set NEUROAIM_STAFF_PIN=1234      # Windows  (Linux/WSL: export NEUROAIM_STAFF_PIN=1234)
uvicorn app.main:app --reload --port 8000

# 2) jogo (outro terminal)
cd game
npm install
npm run dev                      # http://localhost:5173

# 3) telão (outra tela/janela)
# http://localhost:8000/telao/
```

Sem o backend o jogo roda em modo treino local (sem ranking e sem análises).

### Parâmetros de URL do jogo

| Parâmetro | Efeito |
| --- | --- |
| `?qualidade=baixa` | Sem antialias e meia resolução (máquinas fracas) |
| `?teste=1` | Não trava o mouse; usado por testes automatizados e pelo bot via `window.neuroaim` |

## Ranking com premiação

- Cenário ranqueado fixo para todos (`server/app/config.py` → `RANKED`): modo refém, mesma seed, 30 s.
- **Uma tentativa por pessoa**, controlada pelo contato (telefone ou e-mail normalizado).
- Pontuação recalculada no backend: `100 × acertos − 300 × reféns + 2000 × precisão`; desempate pela menor reação média.
- Toda partida ranqueada entra como `pendente`. A equipe valida ou desclassifica (o anti-cheat ajuda, mas quem decide é a equipe):

```bash
curl -X POST http://localhost:8000/api/sessions/<session_id>/validacao \
  -H "X-Staff-Pin: 1234" -H "Content-Type: application/json" -d "{\"status\": \"validada\"}"
```

- Contatos para a premiação: `GET /api/export/ranking.csv` com o header `X-Staff-Pin`. Apague `data/` depois do evento (LGPD).

## Testes

```bash
cd server && python -m pytest -q
```

## Controle virtual (bot e testes)

O jogo expõe `window.neuroaim` com `girar(dx, dy)`, `atirar()`, `estado()` e `iniciarTreino(modo, seed, duracaoS)`. O bot de visão usa só `girar` e `atirar`; `estado()` existe apenas para testes.
