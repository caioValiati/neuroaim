# coach/

Coach SLM do NeuroAim: destilação de um LLM professor para o Qwen3-4B, com tool calling.

| Passo | Onde roda | Comando / arquivo |
| --- | --- | --- |
| 1. Dataset (Evol-Instruct + curadoria) | Qualquer PC com internet, ou Colab (sem GPU) | `python coach/gerar_dataset.py --cenarios 900` |
| 2. Fine-tuning QLoRA + GGUF | Google Colab com GPU T4 gratuita | `coach/treinar_coach_colab.ipynb` |
| 3. Servir no estande | Notebook do estande | `ollama create neuroaim-coach -f coach/Modelfile` |

### Professores (redundância)

`coach/professores.json` lista vários professores, em ordem de preferência. O script reveza entre eles respeitando o
limite por minuto de cada um. Quando um falha (limite estourado, servidor fora, rede), ele fica em espera e o próximo
assume. Chave ou modelo inválido desativa aquele professor só nesta execução. Sem chave configurada, o professor é pulado.

Coloque as chaves num `.env` na raiz do repositório (ele não vai para o Git). Basta uma; quanto mais, mais rápido e mais robusto:

```
GEMINI_API_KEY=...        # Google AI Studio (gemini-2.5-flash e gemini-2.5-flash-lite, cotas separadas)
GROQ_API_KEY=...          # console.groq.com (llama-3.3-70b-versatile)
OPENROUTER_API_KEY=...    # opcional: preencha um modelo gratuito em professores.json
OLLAMA_LOCAL=1            # opcional: usa um modelo local do Ollama como último recurso (qualidade menor)
```

### Progresso salvo e retomada

- Cada pergunta do Evol-Instruct é gravada na hora em `coach/dados/perguntas.json`.
- Cada exemplo aprovado pelo professor é gravado na hora em `coach/dados/bruto_api.jsonl`. Falhas não são gravadas.
- Se todos os professores ficarem indisponíveis por mais de 30 min (`--espera-max`), ou se você apertar Ctrl+C, o script
  para, exporta o que já tem e avisa. **Rode o mesmo comando de novo** para continuar de onde parou. O cenário número N é
  sempre o mesmo, então retomar não muda o dataset.
- `python coach/gerar_dataset.py --so-exportar` refaz só a curadoria e a exportação, sem chamar nenhum professor.
- O relatório (`coach/dados/relatorio_curadoria.json`) mostra quantos exemplos cada professor gerou e por que os rejeitados caíram.

Para testar o pipeline sem API: `python coach/gerar_dataset.py --cenarios 40 --professor falso`.

O backend usa o modelo `neuroaim-coach` do Ollama em `http://localhost:11434` (ver `server/app/coach.py`).
Sem Ollama, ou se o modelo falhar ou passar de 6 s, entra o coach por regras: o estande nunca fica sem coach.

Para medir o ganho da destilação no relatório: compare, no `val.jsonl`, o Qwen3-4B **base** e o **ajustado**
(taxa de tool calls com JSON válido, uso de números corretos e nota de um LLM-juiz).
