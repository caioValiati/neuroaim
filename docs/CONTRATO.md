# Contrato entre jogo, backend e telão

Este documento é a fonte da verdade entre as duas trilhas. Mudou algo aqui? Avise o parceiro antes de fazer o push.

- **Jogo** (`game/`, navegador): envia telemetria e recebe comandos.
- **Backend** (`server/`, FastAPI): guarda sessões, calcula estatísticas e pontuação, chama os modelos e o coach.
- **Telão** (`telao/`): só recebe eventos.

Portas padrão: backend em `http://localhost:8000`, jogo (Vite) em `http://localhost:5173`.

## Convenções

| Item | Convenção |
| --- | --- |
| Tempo | `t` em milissegundos desde o início da sessão (`performance.now()` - início) |
| Ângulos | Graus. `yaw` cresce para a **esquerda** (convenção do Three.js); `pitch` cresce para **cima**, limitado a ±89° |
| Origem | O jogador fica parado na origem da arena (não há W A S D: só o mouse); a posição dos alvos é dada em ângulo (yaw/pitch) + distância em metros |
| Tamanho do alvo | `raio_graus` = raio angular do alvo visto do jogador (`atan(raio_m / dist_m)` em graus) |
| Erro do tiro | `erro_yaw` e `erro_pitch` = mira menos centro do alvo mais próximo, em graus, já normalizados para [-180, 180] |
| IDs | `session_id` e `player_id` são UUID v4 gerados pelo backend; `alvo` é um inteiro sequencial do jogo (não recomeça a cada partida: o backend casa os alvos pela ordem dos `spawn`) |

## Cenários e modos

Cada partida é uma lista de **fases**; cada fase usa um **cenário**. As regras de cada cenário são determinísticas pela seed
(`game/src/cenarios.ts`, com o espelho em `server/app/cenarios.py`; a fase usa o PRNG com `seed + SAL[cenario]`).

| Cenário | Inspirado em | Regras | Pontos da fase |
| --- | --- | --- | --- |
| `grade` | Gridshot / Sixshot | 3 esferas paradas numa parede de 5 × 4 casas (yaw −20…20°, pitch −4…14°, 12 m, raio 0,42 m). Acertou uma, nasce outra na hora numa casa livre sorteada (nunca a mesma) | `100 × acertos × precisão` |
| `aranha` ("Ida e volta") | Spidershot | Um alvo por vez: pares no centro (yaw 0, pitch 4°), ímpares longe (yaw ±8…40°, pitch −6…16°, 10–18 m, raio 0,35 m). O alvo longe some em 2,5 s | `150 × acertos × precisão` |
| `rastreio` | Strafetrack | Uma esfera (raio 0,55 m, 12 m) anda na horizontal (±35°) em trechos de 0,4–1,2 s a 20–45 °/s. Conta o tempo com a mira dentro dela; **não precisa clicar** | `5000 × fração do tempo na mira` |
| `refem` | — | Um alvo por vez; ~25% são reféns (não atirar). Some em 1,6 s (refém: 1,1 s) | `100 × acertos − 300 × reféns + 2000 × precisão` |

| `modo` | Fases |
| --- | --- |
| `ranqueada` | `grade` 20 s → `aranha` 20 s → `rastreio` 20 s, seed fixa (`config.RANKED`). Pontuação = soma das fases |
| `grade`, `aranha`, `rastreio`, `refem` | Treino de uma fase (30 s, ou o que o coach sugerir). `flick` ainda é aceito como `aranha` |

## REST

| Método e rota | Corpo | Resposta | Quem usa |
| --- | --- | --- | --- |
| `GET /api/health` | — | `{"ok": true}` | todos |
| `POST /api/players` | `{"apelido", "nome", "contato", "rank_declarado"?, "consentimento": true}` | `{"player_id", "apelido", "ranqueado_disponivel"}` | jogo (cadastro) |
| `POST /api/sessions` | `{"player_id"?, "modo"?, "ranqueado", "duracao_s"?, "bot"?}` | `{"session_id", "modo", "seed", "duracao_s", "ranqueado", "fases": [{"cenario", "duracao_s"}]}` ou **409** se a tentativa ranqueada já foi usada | jogo |
| `GET /api/sessions/{id}` | — | sessão com `stats`, `score` e `analises` | jogo, telão |
| `GET /api/leaderboard?limite=10` | — | lista ordenada (só sessões ranqueadas **validadas** ou pendentes, nunca desclassificadas) | telão |
| `POST /api/sessions/{id}/validacao` | `{"status": "validada" \| "desclassificada", "motivo"?}` + header `X-Staff-Pin` | sessão atualizada | equipe |
| `GET /api/export/ranking.csv` | header `X-Staff-Pin` | CSV com contato (só para a premiação) | equipe |

`ranqueado_disponivel = false` depois que o jogador inicia **uma** sessão ranqueada. A regra vale por `contato` normalizado (o mesmo contato não cadastra duas vezes).

## WebSocket do jogo: `ws://localhost:8000/ws/jogo/{session_id}`

O jogo manda mensagens JSON. Amostras do mouse vão em lote a cada ~100 ms.

```jsonc
// 1) início
{"tipo": "inicio", "modo": "ranqueada", "fov": 103, "sens": 1.0, "graus_por_contagem": 0.07,
 "tela": {"w": 1920, "h": 1080}, "hz_estimado": 1000, "fases": [{"cenario": "grade", "duracao_s": 20}, …]}

// 1b) começo de cada fase (depois da tela de explicação e da contagem). A mira volta ao centro:
//     o jogo manda logo em seguida a amostra [t, 0, 0, 0, 0]. Fora das fases não há amostras.
{"tipo": "fase", "fase": "grade", "indice": 0, "t": 4210.5, "duracao_s": 20, "escala": 1}

// 2) amostras: [t, dx, dy, yaw, pitch] — dx/dy = movementX/Y brutos daquele evento
{"tipo": "amostras", "dados": [[1532.4, 3, -1, 12.31, -2.05], [1533.4, 4, 0, 12.03, -2.05]]}

// 3) alvo apareceu (no rastreio: um spawn no começo da fase; a posição depois sai da seed)
{"tipo": "spawn", "fase": "aranha", "t": 1600.0, "alvo": 7, "classe": "inimigo",
 "yaw": 31.5, "pitch": 4.2, "dist": 14.0, "raio_graus": 1.64}

// 4) tiro (no rastreio o clique não vale nada; "alvo_proximo" = alvo vivo mais perto da mira)
{"tipo": "tiro", "fase": "aranha", "t": 1912.7, "yaw": 31.2, "pitch": 4.6,
 "acertou": 7, "classe_acertada": "inimigo",       // null se errou
 "alvo_proximo": 7, "erro_yaw": -0.3, "erro_pitch": 0.4}

// 5) alvo sumiu
{"tipo": "despawn", "fase": "aranha", "t": 1912.7, "alvo": 7, "motivo": "acerto"}   // "acerto" | "timeout" | "fim"

// 5b) fim da fase (os alvos vivos sumiram com motivo "fim" logo antes)
{"tipo": "fase_fim", "fase": "aranha", "t": 24210.5}

// 6) fim (o jogo manda o placar que viu, mas o backend recalcula)
{"tipo": "fim", "t": 30000.0, "placar_cliente": 2350}
```

O backend responde no mesmo socket:

```jsonc
{"tipo": "ack_inicio", "session_id": "…"}
{"tipo": "resultado", "score": 2350, "stats": {…}, "analises": {…}}   // após o "fim"
{"tipo": "drill", "modo": "flick", "tamanho_alvo": 0.8, "velocidade": 0, "duracao_s": 30}  // do coach (fase 2)
```

## WebSocket do telão: `ws://localhost:8000/ws/telao`

Só leitura. O backend envia:

```jsonc
{"tipo": "ranking", "top": [{"pos": 1, "apelido": "Coldzinho", "score": 3120, "precisao": 0.82, "reacao_ms": 412, "status": "pendente"}]}
{"tipo": "sessao_ao_vivo", "session_id": "…", "apelido": "…", "t": 12000, "acertos": 9, "tiros": 11}
{"tipo": "resultado", "session_id": "…", "apelido": "…", "score": 2350, "stats": {…}, "analises": {…}}

// telão de bastidores (o telão do ranking ignora estes tipos)
{"tipo": "sessao_inicio", "session_id": "…", "apelido": "…", "modo": "refem", "ranqueado": true, "bot": false, "duracao_s": 30}
{"tipo": "mira_ao_vivo", "session_id": "…", "pts": [[t, yaw, pitch], …]}           // até 8 pontos por lote do jogo
{"tipo": "alvo_ao_vivo", "session_id": "…", "evento": "spawn" | "despawn", "t", "alvo", "classe", "yaw", "pitch", "raio_graus", "motivo"}
{"tipo": "tiro_ao_vivo", "session_id": "…", "t", "yaw", "pitch", "classe"}
{"tipo": "bastidores", "session_id": "…", "score", "stats", "analises", "flicks": [...], "mapa_calor": [[64 × 64]], "janelas": {...}}
{"tipo": "coach", "session_id": "…", "texto", "drill", "fonte": "slm" | "regras", "passos": [...], "uso": {"tokens_entrada", "tokens_saida", ...}, "ms"}
{"tipo": "tco", "chamadas", "tokens_entrada", "tokens_saida", "custo_local_brl", "custo_api_brl", "por_mil": {...}, "premissas": {...}}
```

`GET /api/bastidores/ultima`, `GET /api/bastidores/{session_id}` e `GET /api/tco` devolvem o mesmo conteúdo para quem abrir a página no meio do evento.

## Pontuação (calculada no backend)

```
score = soma dos pontos de cada fase (tabela de cenários acima; pesos em config.PONTOS)
precisao = acertos_inimigo / tiros (da fase)
desempate na ranqueada: menor reação média na fase de ida e volta
```

O placar do cliente é ignorado: o backend recalcula a partir dos eventos. O tempo na mira do rastreio é calculado pelo
servidor com as amostras do mouse e a trajetória refeita pela seed (passos de 5 ms).

### Auditoria dos acertos (ranqueada e bot)

Na ranqueada e no bot, o backend não confia em `acertou`/`classe_acertada` (`server/app/auditoria.py`):

- As fases têm de ser as oficiais, na ordem e na duração certas, com `escala` 1.
- Refaz cada fase pela `seed` (`server/app/cenarios.py`, espelho de `game/src/cenarios.ts`). Posição e classe vêm da seed; o cliente só informa **quando** cada alvo nasceu e sumiu. Os alvos casam pela **ordem** dos `spawn`.
- Refém e ida e volta: um alvo por vez, alvo vivo no máximo `vida` + 250 ms (no refém, 400 ms até o primeiro e 180 ms entre alvos), cada alvo acertado uma vez só.
- Grade: no máximo 3 vivos; cada alvo novo só vale se nascer depois de um acerto conferido, na casa que o PRNG sorteia a partir daquele acerto. Acerto recusado desalinha as casas seguintes (o jogo sorteou achando que acertou), e os alvos fora da casa não valem.
- Rastreio: não há acerto a conferir; o tempo na mira é do servidor.
- Mira: o yaw/pitch do tiro tem de ser um estado real da mira nas `amostras`.
- Geometria: inimigo = esfera com o raio do cenário; refém = cápsula (raio 0,75 × 0,45 m, meio de 1,6 × 0,45 m) virada para o olho, igual a `hitboxAlvo` em `game/src/modelos.ts`. No jogo **só a hitbox conta** no raycast. Mudou a hitbox, o PRNG ou `JOGO.alvo`? Mude `auditoria.py` junto.
- Inimigo além de 1,2 × o raio é recusado; tiro dentro do refém conta como refém mesmo que o cliente diga que errou. Na borda (animação de entrada, pulsação), vale o que o cliente diz.

Pontuação, estatísticas e IAs usam os eventos auditados. O JSONL bruto fica como veio. O relatório vai em `analises.auditoria` (`acertos_cliente`, `acertos_validos`, `rejeitados`, `inconsistencias`, `divergente`) e na coluna `auditoria` do CSV da equipe. No treino não há auditoria (`{"aplicada": false}`): o jogador anda e o coach muda o tamanho do alvo.

## Estatísticas da sessão (entrada do MLP de rank e do coach)

`stats.fases` tem as estatísticas de cada fase (com `score`). No topo vão as métricas de mira da fase de flick (ida e volta;
no treino, a própria fase), que alimentam o MLP de rank e o coach; `tiros`, `acertos` e `precisao` do topo somam as fases de
tiro. O rastreio tem `fracao_no_alvo`, `tempo_no_alvo_ms` e `erro_medio_graus` (distância média da mira ao alvo).
O mapa de calor da CNN e os flicks do telão usam só a fase de ida e volta; o anti-cheat usa todos os tiros.

| Campo | Definição |
| --- | --- |
| `tiros`, `acertos`, `acertos_refem`, `timeouts` | contagens |
| `precisao` | acertos de inimigo / tiros |
| `reacao_media_ms`, `reacao_dp_ms` | média e desvio do tempo spawn → acerto |
| `erro_medio_graus` | média de √(erro_yaw² + erro_pitch²) nos tiros |
| `vies_yaw`, `vies_pitch` | média do erro com sinal (positivo = mira à esquerda/acima do alvo) |
| `overshoot_taxa` | fração de flicks em que a mira passou do centro do alvo antes de voltar |
| `vel_pico_media` | média do pico de velocidade angular (°/s) em cada flick |
| `cliques_por_alvo` | tiros / alvos que apareceram |
| `kps` | acertos por segundo |

## Janela do anti-cheat (entrada da LSTM)

Para cada tiro: amostras de **500 ms antes até 250 ms depois**, reamostradas em **60 passos**, com 5 atributos por passo: `dyaw`, `dpitch`, velocidade angular, aceleração angular e distância angular ao alvo mais próximo. Formato final: `(n_tiros, 60, 5)`.
