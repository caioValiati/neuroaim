# Ciclo do anti-cheat: um bot novo aparece, é rotulado e entra no treino

Mesma lógica do VACnet (Valve): o modelo aprende com casos novos confirmados.

1. A LSTM foi treinada só com jogadores **simulados** (humanos e dois tipos de bot simulado).
2. O bot de visão de verdade (YOLO no navegador) jogou 8 partidas. O anti-cheat original deu a ele
   **32% a 42%** de chance de ser humano: já classificava como bot, mas com pouca margem.
3. As 8 partidas entraram no treino como "cheat" (`ml/gerar_dados.py --reais`). Separação por partida:
   6 no treino, 2 fora (validação).

| Partida do bot | Conjunto | P(humano) antes | P(humano) depois |
| --- | --- | --- | --- |
| 1701 | validação | 0,40 | 0,16 |
| 1704 | validação | 0,34 | 0,11 |
| demais 6 | treino | 0,32 a 0,42 | 0,05 a 0,17 |

Humanos simulados na validação: 238 de 238 continuaram classificados como humanos.

Ressalva: as partidas do bot foram gravadas num navegador sem GPU (~200 ms por quadro de YOLO). No notebook
do estande o bot fica mais rápido; regrave algumas partidas dele lá e retreine (`ml/treinar_comportamento.py`,
poucos minutos em CPU).

## Partidas reais da equipe (nov/2026)

Probabilidade média de "humano" nas 4 partidas reais da equipe (`data/sessions/`):

| Partida | Modelo antigo | Só simulação corrigida | Final (simulação + reais) |
| --- | --- | --- | --- |
| 86d5 | 0,13 | 0,49 | 0,80 |
| 8b58 | 0,28 | 0,66 | 0,88 |
| ceb7 | 0,05 | 0,37 | 0,77 |
| d6d6 | 0,19 | 0,52 | 0,77 |

O que mudou: o simulador passou a usar taxas de amostragem e tempos de reação reais, e a velocidade agora é calculada numa grade regular de 5 ms, o que elimina picos causados por timestamps irregulares. O modelo final inclui essas 4 partidas no treino, então os números dele nessas partidas são otimistas. A medida honesta vem de partidas novas de colegas.
