"""Descobre qual template do Ollama faz o coach ajustado se comportar como no treino.

O fine-tuning usou o template do Qwen3 do Hugging Face com enable_thinking=False. Este script compara, nos exemplos
de validação (coach/dados/val.jsonl), o modelo `neuroaim-coach` com variações de template e com o prompt montado
à mão exatamente como no treino (sem template do Ollama), e mostra qual chega mais perto do esperado:
1ª resposta = chamadas de ferramenta; resposta final em português com <resposta>.

Uso (Ollama aberto, modelo neuroaim-coach já criado):
    python coach/diagnosticar_template.py [--n 6] [--aplicar B|C]
--aplicar grava o template escolhido em coach/template_coach.txt (usado pelo instalar_coach.py) e recria o neuroaim-coach.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx

PASTA = Path(__file__).resolve().parent
OLLAMA = "http://localhost:11434"
sys.path.insert(0, str(PASTA))
from instalar_coach import achar_ollama  # noqa: E402

INGLES = re.compile(r"\b(the|user|okay|need|their|should|let me|first)\b", re.I)

# Template no formato do Qwen3 do Hugging Face (o mesmo do treino). {PREFIXO} entra depois de "<|im_start|>assistant\n"
# na hora de gerar.
TEMPLATE = """{{- if or .System .Tools }}<|im_start|>system
{{- if .System }}
{{ .System }}
{{- end }}
{{- if .Tools }}

# Tools

You may call one or more functions to assist with the user query.

You are provided with function signatures within <tools></tools> XML tags:
<tools>
{{- range .Tools }}
{"type": "function", "function": {{ .Function }}}
{{- end }}
</tools>

For each function call, return a json object with function name and arguments within <tool_call></tool_call> XML tags:
<tool_call>
{"name": <function-name>, "arguments": <args-json-object>}
</tool_call>
{{- end }}<|im_end|>
{{ end }}
{{- range $i, $_ := .Messages }}
{{- $last := eq (len (slice $.Messages $i)) 1 -}}
{{- if eq .Role "user" }}<|im_start|>user
{{ .Content }}<|im_end|>
{{ else if eq .Role "assistant" }}<|im_start|>assistant
{{ $conteudo := .Content }}{{ if $conteudo }}{{ $conteudo }}{{ end }}
{{- range $j, $c := .ToolCalls }}{{ if or $j $conteudo }}
{{ end }}<tool_call>
{"name": "{{ $c.Function.Name }}", "arguments": {{ $c.Function.Arguments }}}
</tool_call>
{{- end }}{{ if not $last }}<|im_end|>
{{ end }}
{{- else if eq .Role "tool" }}<|im_start|>user
<tool_response>
{{ .Content }}
</tool_response><|im_end|>
{{ end }}
{{- if and (ne .Role "assistant") $last }}<|im_start|>assistant
{PREFIXO}{{ end }}
{{- end }}"""

VARIANTES = {
    # B: sem prefixo; o próprio modelo decide (no treino, a resposta final começa com o bloco <think> vazio)
    "B": "{{ if and $.IsThinkSet $.Think }}<think>\n{{ end }}",
    # C: prefixo <think></think> vazio sempre que não pedirem raciocínio (igual ao teste do notebook)
    "C": "{{ if and $.IsThinkSet $.Think }}<think>\n{{ else }}<think>\n\n</think>\n\n{{ end }}",
}


def criar(nome: str, template: str) -> None:
    mf = f'FROM neuroaim-coach\nTEMPLATE """{template}"""\nPARAMETER temperature 0.4\nPARAMETER num_ctx 4096\nPARAMETER stop "<|im_end|>"\n'
    with tempfile.NamedTemporaryFile("w", suffix=".Modelfile", delete=False, encoding="utf-8") as f:
        f.write(mf)
    r = subprocess.run([achar_ollama() or "ollama", "create", nome, "-f", f.name], capture_output=True, text=True, encoding="utf-8")
    if r.returncode != 0:
        raise RuntimeError(f"ollama create {nome} falhou: {r.stderr.strip()[-400:]}")


def prompt_hf(ex: dict, prefixo: str) -> str:
    """Prompt da 1ª resposta montado exatamente como o tokenizer do Qwen3 faz no treino."""
    sistema, usuario = ex["messages"][0]["content"], ex["messages"][1]["content"]
    ferr = "".join("\n" + json.dumps(t, ensure_ascii=False) for t in ex["tools"])
    return (f"<|im_start|>system\n{sistema}\n\n# Tools\n\nYou may call one or more functions to assist with the user query.\n\n"
            f"You are provided with function signatures within <tools></tools> XML tags:\n<tools>{ferr}\n</tools>\n\n"
            "For each function call, return a json object with function name and arguments within <tool_call></tool_call> XML tags:\n"
            "<tool_call>\n{\"name\": <function-name>, \"arguments\": <args-json-object>}\n</tool_call><|im_end|>\n"
            f"<|im_start|>user\n{usuario}<|im_end|>\n<|im_start|>assistant\n{prefixo}")


def agente(cli: httpx.Client, modelo: str, ex: dict) -> dict:
    """Loop de ferramentas igual ao do backend, respondendo com os resultados gravados no exemplo."""
    gravados = {m.get("name"): m["content"] for m in ex["messages"] if m["role"] == "tool"}
    msgs = ex["messages"][:2]
    inicio, chamadas, primeira = time.monotonic(), [], None
    for _ in range(5):
        r = cli.post(f"{OLLAMA}/api/chat", json={"model": modelo, "messages": msgs, "tools": ex["tools"], "stream": False,
                                                 "think": False, "options": {"temperature": 0.4, "num_predict": 220}}).json()
        if "error" in r:
            return {"erro": r["error"]}
        msg = r["message"]
        msgs.append(msg)
        tc = msg.get("tool_calls") or []
        if primeira is None:
            primeira = bool(tc)
        if not tc:
            txt = msg.get("content", "")
            return {"1a_ferramenta": primeira, "ferramentas": chamadas, "tag_resposta": "<resposta>" in txt,
                    "ingles": len(INGLES.findall(txt)), "ms": round((time.monotonic() - inicio) * 1000), "texto": txt[:220]}
        for c in tc:
            nome = c["function"]["name"]
            chamadas.append(nome)
            msgs.append({"role": "tool", "tool_name": nome,
                         "content": gravados.get(nome, json.dumps({"ok": True} if nome == "set_next_drill" else {"erro": "indisponível"}))})
    return {"1a_ferramenta": primeira, "ferramentas": chamadas, "erro": "não terminou"}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=6)
    ap.add_argument("--aplicar", choices=list(VARIANTES))
    a = ap.parse_args()

    if a.aplicar:
        t = TEMPLATE.replace("{PREFIXO}", VARIANTES[a.aplicar])
        (PASTA / "template_coach.txt").write_text(t, encoding="utf-8")
        criar("neuroaim-coach", t)
        print(f"template {a.aplicar} gravado em coach/template_coach.txt e aplicado ao neuroaim-coach")
        return

    exemplos = [json.loads(l) for l in (PASTA / "dados" / "val.jsonl").read_text(encoding="utf-8").splitlines()[: a.n]]
    for v, pref in VARIANTES.items():
        criar(f"neuroaim-coach-{v}", TEMPLATE.replace("{PREFIXO}", pref))
    resumo = {}
    with httpx.Client(timeout=120) as cli:
        print("\n==> D: prompt montado à mão como no treino (1ª resposta, sem template do Ollama)")
        for nome, pref in (("D-sem-prefixo", ""), ("D-think-vazio", "<think>\n\n</think>\n\n")):
            ok = 0
            for ex in exemplos:
                r = cli.post(f"{OLLAMA}/api/generate", json={"model": "neuroaim-coach", "prompt": prompt_hf(ex, pref), "raw": True,
                                                             "stream": False, "options": {"temperature": 0.4, "num_predict": 120, "stop": ["<|im_end|>"]}}).json()
                txt = r.get("response", r.get("error", ""))
                ok += "<tool_call>" in txt
                print(f"  {nome:14s} {txt[:150]!r}")
            resumo[nome] = f"{ok}/{len(exemplos)} começaram com <tool_call>"
        for modelo in ("neuroaim-coach", "neuroaim-coach-B", "neuroaim-coach-C"):
            print(f"\n==> {modelo} (agente completo)")
            linhas = []
            for ex in exemplos:
                r = agente(cli, modelo, ex)
                linhas.append(r)
                print("  ", json.dumps(r, ensure_ascii=False)[:330])
            ok = [l for l in linhas if "erro" not in l]
            resumo[modelo] = {"1a_resposta_com_ferramenta": sum(bool(l.get("1a_ferramenta")) for l in ok),
                              "final_com_<resposta>": sum(l["tag_resposta"] for l in ok),
                              "final_em_ingles": sum(l["ingles"] >= 2 for l in ok),
                              "ms_medio": round(sum(l["ms"] for l in ok) / len(ok)) if ok else None,
                              "erros": len(linhas) - len(ok), "de": len(linhas)}
    print("\nRESUMO", json.dumps(resumo, ensure_ascii=False, indent=1))
    (PASTA / "diagnostico_template.json").write_text(json.dumps(resumo, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
