# coach/

Coach SLM do NeuroAim: destilação de um LLM professor para o Qwen3-4B, com tool calling.

| Passo | Onde roda | Comando / arquivo |
| --- | --- | --- |
| 1. Dataset (Evol-Instruct + curadoria) | Qualquer PC com internet, ou Colab (sem GPU) | `python coach/gerar_dataset.py --cenarios 900` |
| 2. Fine-tuning QLoRA + GGUF | Google Colab com GPU T4 gratuita | `coach/treinar_coach_colab.ipynb` |
| 3. Servir no estande | Notebook do estande | `ollama create neuroaim-coach -f coach/Modelfile` |

O professor é configurado por variáveis de ambiente (ou `.env` na raiz, que não vai para o Git):

```
NEUROAIM_TEACHER_URL=https://generativelanguage.googleapis.com/v1beta/openai
NEUROAIM_TEACHER_MODEL=gemini-2.5-flash
NEUROAIM_TEACHER_KEY=<chave do Google AI Studio>
```

Para testar o pipeline sem API: `python coach/gerar_dataset.py --cenarios 40 --professor falso`.

O backend usa o modelo `neuroaim-coach` do Ollama em `http://localhost:11434` (ver `server/app/coach.py`).
Sem Ollama, ou se o modelo falhar ou passar de 6 s, entra o coach por regras: o estande nunca fica sem coach.

Para medir o ganho da destilação no relatório: compare, no `val.jsonl`, o Qwen3-4B **base** e o **ajustado**
(taxa de tool calls com JSON válido, uso de números corretos e nota de um LLM-juiz).
