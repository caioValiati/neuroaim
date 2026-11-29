"""Formato do prompt do coach (igual ao do treino) e loop de ferramentas no modo raw."""
import json
import sys
from pathlib import Path

import httpx

from app import coach

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ / "coach"))


def _exemplo():
    return json.loads((RAIZ / "coach" / "dados" / "val.jsonl").read_text(encoding="utf-8").splitlines()[0])


def test_primeiro_turno_igual_ao_prompt_do_treino():
    from diagnosticar_template import prompt_hf   # prompt montado à mão e validado no Ollama (6/6 chamaram ferramenta)
    ex = _exemplo()
    assert coach.prompt_qwen3(ex["messages"][:2], ex["tools"]) == prompt_hf(ex, "")


def test_conversa_com_ferramentas_no_formato_do_qwen3():
    ex = _exemplo()
    p = coach.prompt_qwen3(ex["messages"][:-1], ex["tools"])
    assert p.endswith("<|im_start|>assistant\n")
    assert '<|im_start|>assistant\n<tool_call>\n{"name": "diagnose_heatmap", "arguments": {}}\n</tool_call>\n<tool_call>' in p
    # respostas de ferramentas seguidas ficam num único turno "user"
    assert "<|im_start|>user\n<tool_response>\n" in p and "</tool_response>\n<tool_response>\n" in p
    assert "<think>" not in p


def test_ler_saida():
    s = coach.ler_saida('<tool_call>\n{"name": "get_rank", "arguments": {}}\n</tool_call>\n'
                        '<tool_call>\n{"name": "set_next_drill", "arguments": {"modo": "grade", "tamanho_alvo": 1, "duracao_s": 30}}\n</tool_call>')
    assert [c["function"]["name"] for c in s["tool_calls"]] == ["get_rank", "set_next_drill"]
    assert s["tool_calls"][1]["function"]["arguments"]["modo"] == "grade"
    assert coach.ler_saida("<think>\n\n</think>\n\n<resposta>oi</resposta>")["tool_calls"] == []


def test_limpar():
    assert coach._limpar("<think>\n\n</think>\n\n<pensamento>x</pensamento><resposta>Boa mira.</resposta>") == "Boa mira."
    assert coach._limpar("<pensamento>cortado no mei") == ""
    assert coach._limpar("<resposta>Resposta cortada") == "Resposta cortada"


def test_loop_raw_com_ollama_falso(monkeypatch):
    saidas = iter([
        '<tool_call>\n{"name": "get_rank", "arguments": {}}\n</tool_call>',
        '<tool_call>\n{"name": "set_next_drill", "arguments": {"modo": "rastreio", "tamanho_alvo": 1.2, "duracao_s": 30}}\n</tool_call>',
        "<think>\n\n</think>\n\n<pensamento>ok</pensamento><resposta>Mira firme, agora rastreio.</resposta>",
    ])
    prompts = []

    def responder(req: httpx.Request) -> httpx.Response:
        corpo = json.loads(req.content)
        assert req.url.path == "/api/generate" and corpo["raw"] is True
        prompts.append(corpo["prompt"])
        return httpx.Response(200, json={"response": next(saidas), "prompt_eval_count": 10, "eval_count": 5})

    real = httpx.Client
    monkeypatch.setattr(coach.httpx, "Client", lambda **kw: real(transport=httpx.MockTransport(responder), **kw))
    monkeypatch.setattr(coach, "API", "raw")
    ex = json.loads((RAIZ / "coach" / "exemplo_ranqueada.json").read_text(encoding="utf-8"))
    r = coach.treinar(ex["stats"], ex["analises"])
    assert r["fonte"] == "slm" and r["texto"] == "Mira firme, agora rastreio."
    assert r["drill"]["modo"] == coach.treinar_por_regras(ex["stats"], ex["analises"])["drill"]["modo"]   # cenário vem da regra
    assert r["drill"]["duracao_s"] == 30 and r["ferramentas"] == ["get_rank", "set_next_drill"]
    assert "<tool_response>" in prompts[1] and prompts[2].count("<tool_call>") >= 3
