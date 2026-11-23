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
