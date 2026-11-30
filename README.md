# NeuroAim

Aim trainer 3D no navegador (só mouse, no estilo Aim Lab/KovaaK's) com IAs analisando cada partida: coach (SLM agente), anti-cheat (LSTM), estimador de rank (MLP), diagnóstico de mira (CNN) e um bot que só enxerga a tela (YOLO). Projeto do workshop de IA de Redes Neurais e Tópicos em Engenharia de Software II (UniRV), apresentação em 30/11/2026.

## As IAs

| IA | Entrada | Modelo | Onde roda | Treino |
| --- | --- | --- | --- | --- |
| Anti-cheat | Janela de 0,75 s em volta de cada tiro (60 × 5) | LSTM 2 camadas | Backend (ONNX Runtime) | `ml/treinar_comportamento.py` |
| Rank | 12 métricas da partida | MLP 12 → 64 → 32 → 5 | Backend (ONNX Runtime) | `ml/treinar_comportamento.py` |
| Diagnóstico de mira | Mapa de calor do fim do 1º movimento (64 × 64) | YOLO11n-cls (transfer learning da ImageNet) | Backend (ONNX Runtime) | `ml/mira/treinar.py` |
| Bot de visão | Quadro do jogo (416 × 416) | YOLO11n (transfer learning do COCO) | Navegador (ONNX Runtime Web) | `ml/yolo/treinar.py` |
| Coach | Estatísticas + resultados das outras IAs | Qwen3-4B destilado (QLoRA), tool calling | Ollama | `coach/` |

Métricas e curvas de treino: `ml/modelos/relatorios/`. Os modelos de comportamento foram treinados com jogadores **simulados** (`ml/simulador.py`); retreine com as partidas reais coletadas (`python ml/gerar_dados.py <saida> --reais data/`).

## Estrutura

| Pasta | O que tem |
| --- | --- |
| `docs/CONTRATO.md` | Mensagens e rotas entre jogo, backend e telão. Leia antes de mudar qualquer integração |
| `game/` | Jogo 3D (TypeScript + Three.js + Vite), bot de visão e modo de geração de dataset |
| `server/` | Backend (FastAPI): sessões, telemetria, pontuação, ranking, análises e coach |
| `telao/` | Ranking ao vivo (`/telao/`) e telão de bastidores (`/telao/bastidores.html`), servidos pelo backend |
| `ml/` | Simulador, geração de dados, treino e modelos ONNX |
| `coach/` | Dataset sintético (Evol-Instruct), notebook do Colab (QLoRA) e Modelfile do Ollama |

## Rodar no Windows (estande)

Jeito rápido, com dois scripts (PowerShell, na pasta do projeto):

```powershell
git clone https://github.com/caioValiati/neuroaim.git; cd neuroaim
# uma vez: instala o que faltar (Git, Python, Node, Ollama via winget), prepara tudo, roda os testes e instala o coach
powershell -ExecutionPolicy Bypass -File estande\instalar.ps1 -Gguf C:\caminho\do\modelo.gguf
# a cada dia de evento: abre Ollama, backend, jogo e os dois telões
powershell -ExecutionPolicy Bypass -File estande\iniciar.ps1 -Pin 1234
# antes de abrir ao público (depois dos testes): zera o ranking e guarda o banco antigo em data\backup\
powershell -ExecutionPolicy Bypass -File estande\iniciar.ps1 -Pin 1234 -ZerarRanking
```

**Telões em outro notebook (sem segundo monitor):** rode `estande\iniciar.ps1 -Pin 1234 -Rede` no notebook do jogo.
O backend abre na rede local (a primeira vez pede permissão de administrador para liberar a porta 8000 no firewall) e o
script mostra os endereços para abrir no outro notebook, como `http://192.168.x.x:8000/telao/` e `.../telao/bastidores.html`.
Fora do notebook do jogo o backend só serve o telão (leitura): cadastro, partidas, validação e exportação de contatos
respondem 403. Os dois precisam estar na mesma rede; Wi-Fi de faculdade costuma isolar os aparelhos, então o mais
garantido é ligar o Hotspot móvel do Windows no notebook do jogo (ou o roteador de um celular) e conectar o outro nele.

Passo a passo manual, se preferir. Requisitos: Python 3.11+, Node 20+ e, para o coach SLM, o [Ollama](https://ollama.com).

```bat
:: 1) backend
cd server
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
set NEUROAIM_STAFF_PIN=1234
uvicorn app.main:app --port 8000

:: 2) jogo (outro terminal)
cd game
npm install
npm run build
npm run preview -- --port 5173       & rem abra http://localhost:5173 em tela cheia

:: 3) telões (segundo monitor ou TV)
:: http://localhost:8000/telao/                  ranking ao vivo
:: http://localhost:8000/telao/bastidores.html   o que cada IA viu na última partida
:: (ou abra os arquivos direto; outro backend: ?api=http://IP:8000)
```

### Telão de bastidores

Mostra, ao vivo, o que o backend recebe do mouse e, no fim de cada partida, a entrada e a saída de cada IA:

| Painel | O que aparece |
| --- | --- |
| Mira | Durante a partida: rastro da mira, alvos e tiros em graus. Depois: todos os flicks alinhados (início → alvo), a mesma ideia do mapa de calor |
| Anti-cheat (LSTM) | Probabilidade de humano em cada tiro e a velocidade da mira no tiro mais humano e no mais atípico |
| Diagnóstico de mira (CNN) | O mapa de calor 64 × 64 que entra na rede e a probabilidade de cada padrão |
| Rank (MLP) | As 12 métricas de entrada e a probabilidade de cada faixa |
| Coach (agente) | Cada ferramenta que o SLM chamou, com argumentos e resultado, a resposta final e o tempo |
| Custo do coach (TCO) | Tokens gastos no evento e o custo do SLM local (energia) contra o mesmo volume numa API paga |

As premissas do custo (preço da API, dólar, potência do notebook e tarifa de energia) ficam em `server/app/config.py` → `TCO` e podem ser trocadas por variáveis de ambiente. Recarregar a página mostra a última partida (`GET /api/bastidores/ultima`).

### Ranqueada em 3 fases

| Fase | Inspirada em | O que fazer | Pontos |
| --- | --- | --- | --- |
| 1. Grade (20 s) | Gridshot / Sixshot | 3 esferas paradas; quebrou uma, nasce outra | 100 × acertos × precisão |
| 2. Ida e volta (20 s) | Spidershot | Centro, borda, centro… (o alvo longe some em 2,5 s) | 150 × acertos × precisão |
| 3. Rastreio (20 s) | Strafetrack | Manter a mira na esfera que anda (sem clicar) | 5000 × % do tempo na mira |

Antes da primeira fase aparece a visão geral (as 3 fases e o tempo). Antes de cada fase, uma tela explica o que fazer, com uma
animação da mecânica e como a fase pontua; depois de clicar vem a contagem 3-2-1. Entre as fases, um resumo mostra os pontos
da fase e o total até ali. No fim, a pontuação total, um cartão por fase e o que as IAs acharam. Os alvos são esferas ciano
num cenário escuro e neutro; no rastreio a esfera e a mira acendem quando a mira está em cima, e uma barra de vida em cima do alvo desce enquanto você pontua (ao zerar, o alvo "quebra" e a vida volta; é só visual, a pontuação é o tempo na mira).

Os mesmos cenários existem como treino livre de 30 s (Grade, Ida e volta, Rastreio e Refém), sem contar para o ranking.

### Controles

| Tecla | Ação |
| --- | --- |
| Mouse | Mirar e atirar (no rastreio, só mirar) |
| Esc | Soltar o mouse |

Não há movimentação: todos jogam do mesmo ponto, o que deixa o ranking justo e os dados do anti-cheat comparáveis.

No menu, **"Primeira vez? Tutorial de 45 s"** ensina a olhar com o mouse, quebrar esferas e acompanhar um alvo que anda. O tutorial roda só no navegador e não conta para nada.

No menu dá para **escolher a arma** (3 pistolas, 2 fuzis ou "sem arma", só com a mira). É só o visual: o tiro, a mira e a pontuação são iguais para todas, e a escolha fica salva no navegador. Modelos do *Ultimate Gun Pack* (Quaternius, CC0), convertidos por `game/scripts/preparar_armas.py`; escala e posição de cada uma ficam em `game/public/models/armas/armas.json`.

O anti-cheat nunca acusa ninguém na tela: abaixo de 50% de "humano" o resultado aparece como "Inconclusivo" ou "Movimento atípico", e quem decide é a equipe.

### Demonstração do anti-cheat (aimbot YOLO)

No menu, **"Aimbot YOLO · rage"** (trava no alvo na hora) e **"Aimbot YOLO · humanizado"** (aproxima aos poucos, com ruído) põem o bot de visão para jogar as 3 fases da ranqueada (no rastreio ele só acompanha o alvo; as telas entre as fases passam sozinhas). Ele só recebe a imagem da tela: a cada quadro o YOLO11n detecta os alvos no navegador e o bot gira a mira pelo controle virtual. Na tela aparecem as caixas detectadas, a linha da mira até o alvo escolhido e, no canto, a imagem 416 × 416 que entra no modelo. No fim, o resultado destaca se a LSTM do anti-cheat percebeu o bot. A partida do bot não entra no ranking e fica marcada como bot no backend (dado para retreinar o anti-cheat).

Sem o backend, o jogo roda em modo treino local. Sem o Ollama, o coach por regras responde no lugar do SLM.

### Coach SLM no Ollama

1. Gere o dataset com o LLM professor (qualquer PC com internet; sem GPU): veja `coach/README.md`.
2. Rode `coach/treinar_coach_colab.ipynb` no Google Colab (GPU T4 gratuita) e baixe o `.gguf`.
3. Coloque o `.gguf` em `coach/neuroaim-coach-Q4_K_M.gguf`, abra o Ollama e rode `python coach/instalar_coach.py` (cria o modelo `neuroaim-coach` e testa).
4. Opcional: `python coach/avaliar_coach.py` compara o modelo ajustado com o `qwen3:4b` base (tempo, ferramentas, idioma e números inventados).

O backend monta o prompt no formato exato do treino (template do Qwen3 do Hugging Face) e chama `/api/generate` em modo raw,
então não depende do template do Ollama. Para usar `/api/chat` com o template do Ollama: `set NEUROAIM_COACH_API=chat`.

### Parâmetros de URL do jogo

| Parâmetro | Efeito |
| --- | --- |
| `?qualidade=baixa` | Sem antialias e meia resolução (máquinas fracas) |
| `?teste=1` | Não trava o mouse; usado por testes automatizados |
| `?dataset=1` | Modo de geração do dataset do YOLO (usado por `ml/yolo/gerar_dataset.mjs`) |
| `?dataset=1&arma=<id>` | Gera os quadros com a arma escolhida (ex.: `AssaultRifle_1`) |
| `?fps=1` | Mostra quadros por segundo e o pior quadro (para achar engasgos) |

O controle virtual também tem `continuar()` (passa a tela de explicação ou de resumo) e `estado()` traz a fase atual.

## Ranking com premiação

- Cenário ranqueado fixo para todos (`server/app/config.py` → `RANKED`): as 3 fases, mesma seed, 20 s cada.
- **Uma tentativa por pessoa**, controlada pelo contato (telefone ou e-mail normalizado).
- Pontuação recalculada no backend: soma das 3 fases (tabela acima, pesos em `config.PONTOS`); desempate pela menor reação média na ida e volta. O tempo na mira do rastreio é calculado pelo servidor.
- **Acertos auditados**: o backend refaz os alvos de cada fase pela seed (`server/app/cenarios.py`, espelho de `game/src/cenarios.ts`) e confere a mira, o tempo e a hitbox de cada tiro; acerto inventado pelo navegador não conta (ver `docs/CONTRATO.md`). A coluna `auditoria` do CSV mostra `ok` ou a divergência. Olhe a partida com divergência antes de premiar.
- Toda partida ranqueada entra como `pendente`. O anti-cheat ajuda, mas **quem decide é a equipe**:

```bat
curl -X POST http://localhost:8000/api/sessions/<session_id>/validacao -H "X-Staff-Pin: 1234" -H "Content-Type: application/json" -d "{\"status\": \"validada\"}"
```

- Contatos para a premiação: `GET /api/export/ranking.csv` com o header `X-Staff-Pin`. Apague `data/` depois do evento (LGPD).

## Retreinar os modelos

```bash
# dados simulados (+ reais, se houver) para anti-cheat, rank e mapas de calor
python ml/gerar_dados.py dados_sim --reais data/
python ml/treinar_comportamento.py dados_sim
python ml/treinar_rank.py                  # MLP de rank na geometria da ida e volta (substitui o rank.onnx)
python ml/mira/treinar.py dados_sim/mapas 15 cpu        # ou device 0 na GPU

# dataset e treino do YOLO (com o jogo rodando em http://localhost:5173)
node ml/yolo/gerar_dataset.mjs dados_yolo 1200     # sem o Chromium do Playwright: PW_CANAL=msedge
python ml/yolo/treinar.py dados_yolo 20 416 cpu          # GPU: 60 640 0
```

## Testes

```bash
cd server && python -m pytest -q
```

## Controle virtual

O jogo expõe `window.neuroaim` com `girar(dx, dy)`, `atirar()`, `continuar()`, `estado()` e `iniciarTreino(cenario, seed, duracaoS)`. O bot de visão usa só a imagem do jogo, `girar` e `atirar`; `estado()` existe apenas para testes.
