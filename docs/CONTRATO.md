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
| Origem | O jogador fica parado na origem da arena; a posição dos alvos é dada em ângulo (yaw/pitch) + distância em metros |
| Tamanho do alvo | `raio_graus` = raio angular do alvo visto do jogador (`atan(raio_m / dist_m)` em graus) |
| Erro do tiro | `erro_yaw` e `erro_pitch` = mira menos centro do alvo mais próximo, em graus, já normalizados para [-180, 180] |
| IDs | `session_id` e `player_id` são UUID v4 gerados pelo backend; `target_id` é um inteiro sequencial por sessão |

## Modos de jogo

| `modo` | Descrição | Classes de alvo |
| --- | --- | --- |
| `flick` | Um alvo por vez em posição aleatória; some após acerto ou timeout | `inimigo` |
| `refem` | Como o flick, mas ~25% dos alvos são reféns (não atirar) | `inimigo`, `refem` |
| `tracking` | Um alvo em movimento; segurar o botão sobre ele pontua (fase 2) | `inimigo` |
| `ranqueado` | Cenário fixo: `refem` com `seed` fixa, 30 s, igual para todos | `inimigo`, `refem` |

## REST

| Método e rota | Corpo | Resposta | Quem usa |
| --- | --- | --- | --- |
| `GET /api/health` | — | `{"ok": true}` | todos |
| `POST /api/players` | `{"apelido", "nome", "contato", "rank_declarado"?, "consentimento": true}` | `{"player_id", "apelido", "ranqueado_disponivel"}` | jogo (cadastro) |
| `POST /api/sessions` | `{"player_id"?, "modo", "ranqueado"}` | `{"session_id", "seed", "duracao_s", "config"}` ou **409** se a tentativa ranqueada já foi usada | jogo |
| `GET /api/sessions/{id}` | — | sessão com `stats`, `score` e `analises` | jogo, telão |
| `GET /api/leaderboard?limite=10` | — | lista ordenada (só sessões ranqueadas **validadas** ou pendentes, nunca desclassificadas) | telão |
| `POST /api/sessions/{id}/validacao` | `{"status": "validada" \| "desclassificada", "motivo"?}` + header `X-Staff-Pin` | sessão atualizada | equipe |
| `GET /api/export/ranking.csv` | header `X-Staff-Pin` | CSV com contato (só para a premiação) | equipe |

`ranqueado_disponivel = false` depois que o jogador inicia **uma** sessão ranqueada. A regra vale por `contato` normalizado (o mesmo contato não cadastra duas vezes).

## WebSocket do jogo: `ws://localhost:8000/ws/jogo/{session_id}`

O jogo manda mensagens JSON. Amostras do mouse vão em lote a cada ~100 ms.

```jsonc
// 1) início
{"tipo": "inicio", "modo": "ranqueado", "fov": 103, "sens": 1.0, "graus_por_contagem": 0.07,
 "tela": {"w": 1920, "h": 1080}, "hz_estimado": 1000}

// 2) amostras: [t, dx, dy, yaw, pitch] — dx/dy = movementX/Y brutos daquele evento
{"tipo": "amostras", "dados": [[1532.4, 3, -1, 12.31, -2.05], [1533.4, 4, 0, 12.03, -2.05]]}

// 3) alvo apareceu
{"tipo": "spawn", "t": 1600.0, "alvo": 7, "classe": "inimigo",
 "yaw": 31.5, "pitch": 4.2, "dist": 14.0, "raio_graus": 1.64}

// 4) tiro
{"tipo": "tiro", "t": 1912.7, "yaw": 31.2, "pitch": 4.6,
 "acertou": 7, "classe_acertada": "inimigo",       // null se errou
 "alvo_proximo": 7, "erro_yaw": -0.3, "erro_pitch": 0.4}

// 5) alvo sumiu
{"tipo": "despawn", "t": 1912.7, "alvo": 7, "motivo": "acerto"}   // "acerto" | "timeout"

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
score = 100 × acertos_inimigo − 300 × acertos_refem + round(2000 × precisao)
precisao = acertos_inimigo / tiros
desempate: menor reação média (ms entre spawn e acerto)
```

O placar do cliente é ignorado: o backend recalcula a partir dos eventos.

## Estatísticas da sessão (entrada do MLP de rank e do coach)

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
