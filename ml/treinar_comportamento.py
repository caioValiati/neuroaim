"""Treina a LSTM anti-cheat e o MLP de rank e exporta para ONNX (usados pelo backend).

Uso: python ml/treinar_comportamento.py <pasta_dos_dados> [--threads 1]
Saída: ml/modelos/anticheat.onnx, ml/modelos/rank.onnx e ml/modelos/relatorios/*.{json,png}
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import torch
from torch import nn

SAIDA = Path(__file__).resolve().parent / "modelos"
REL = SAIDA / "relatorios"
RANKS = ["prata", "ouro", "diamante", "imortal", "global"]


class AntiCheat(nn.Module):
    """LSTM 2 camadas sobre a janela de 60 passos × 5 atributos em volta de cada tiro."""

    def __init__(self, media: np.ndarray, dp: np.ndarray):
        super().__init__()
        self.register_buffer("media", torch.tensor(media, dtype=torch.float32))
        self.register_buffer("dp", torch.tensor(dp, dtype=torch.float32))
        self.lstm = nn.LSTM(5, 64, num_layers=2, batch_first=True, dropout=0.2)
        self.cabeca = nn.Sequential(nn.Linear(64, 32), nn.ReLU(), nn.Linear(32, 1))

    def forward(self, x):                       # x: (n, 60, 5) -> P(humano) (n,)
        x = (x - self.media) / self.dp
        _, (h, _) = self.lstm(x)
        return torch.sigmoid(self.cabeca(h[-1]).squeeze(-1))


class Rank(nn.Module):
    """MLP 12 -> 64 -> 32 -> 5 com padronização embutida."""

    def __init__(self, media: np.ndarray, dp: np.ndarray):
        super().__init__()
        self.register_buffer("media", torch.tensor(media, dtype=torch.float32))
        self.register_buffer("dp", torch.tensor(dp, dtype=torch.float32))
        self.rede = nn.Sequential(nn.Linear(12, 64), nn.ReLU(), nn.Dropout(0.2), nn.Linear(64, 32), nn.ReLU(), nn.Linear(32, 5))

    def forward(self, x):                       # x: (n, 12) -> probabilidades (n, 5)
        return torch.softmax(self.rede((x - self.media) / self.dp), dim=-1)


def f1(y, p):
    tp = int(((p == 1) & (y == 1)).sum()); fp = int(((p == 1) & (y == 0)).sum()); fn = int(((p == 0) & (y == 1)).sum())
    return 2 * tp / max(1, 2 * tp + fp + fn)


def auc(y, s):
    ordem = np.argsort(s); ranks = np.empty(len(s)); ranks[ordem] = np.arange(1, len(s) + 1)
    pos = y == 1
    return float((ranks[pos].sum() - pos.sum() * (pos.sum() + 1) / 2) / (pos.sum() * (~pos).sum()))


def treinar_anticheat(dados: Path) -> dict:
    d = np.load(dados / "anticheat.npz")
    x, y, g = d["x"], d["y"].astype(np.float32), d["g"]
    resumo = json.loads((dados / "resumo.json").read_text())
    n_hum = sum(1 for _ in range(resumo["partidas"])) - 0  # grupos: humanos, depois rage, depois humanizados
    grupos = np.unique(g)
    rng = np.random.default_rng(0)
    val_g = set(rng.choice(grupos, size=len(grupos) // 5, replace=False).tolist())   # split POR PARTIDA
    vm = np.array([gi in val_g for gi in g])
    xt, yt, xv, yv, gv = x[~vm], y[~vm], x[vm], y[vm], g[vm]
    media, dp = xt.reshape(-1, 5).mean(0), xt.reshape(-1, 5).std(0) + 1e-6
    modelo = AntiCheat(media, dp)
    opt = torch.optim.Adam(modelo.parameters(), lr=1e-3)
    perda = nn.BCELoss()
    hist = {"perda_treino": [], "perda_val": [], "f1_val": []}
    Xt, Yt, Xv, Yv = map(torch.tensor, (xt, yt, xv, yv))
    for ep in range(8):
        modelo.train()
        idx = torch.randperm(len(Xt))
        soma = 0.0
        for i in range(0, len(idx), 256):
            b = idx[i:i + 256]
            opt.zero_grad()
            l = perda(modelo(Xt[b]), Yt[b])
            l.backward()
            opt.step()
            soma += l.item() * len(b)
        modelo.eval()
        with torch.no_grad():
            pv = modelo(Xv)
            lv = perda(pv, Yv).item()
        hist["perda_treino"].append(soma / len(Xt)); hist["perda_val"].append(lv)
        hist["f1_val"].append(f1(yv, (pv.numpy() > 0.5).astype(int)))
        print(f"anticheat época {ep + 1}: perda {hist['perda_treino'][-1]:.4f} / val {lv:.4f} · F1 {hist['f1_val'][-1]:.3f}", flush=True)

    pv = pv.numpy()
    # Nível de partida: média de P(humano) dos tiros
    n_h, n_r = 1200, 200
    tipo = np.where(gv < n_h, "humano", np.where(gv < n_h + n_r, "rage", "humanizado"))
    por_partida = {}
    for gi in np.unique(gv):
        m = gv == gi
        por_partida[int(gi)] = (tipo[m][0], float(pv[m].mean()))
    met = {
        "janelas_val": int(len(yv)), "f1_janela": round(f1(yv, (pv > 0.5).astype(int)), 4), "auc_janela": round(auc(yv, pv), 4),
        "acerto_partida": {t: round(float(np.mean([(p > 0.5) == (t == "humano") for tt, p in por_partida.values() if tt == t])), 4)
                           for t in ("humano", "rage", "humanizado")},
    }
    torch.onnx.export(modelo, torch.zeros(1, 60, 5), SAIDA / "anticheat.onnx", input_names=["janelas"], output_names=["p_humano"],
                      dynamic_axes={"janelas": {0: "n"}, "p_humano": {0: "n"}}, opset_version=17, dynamo=False)
    _curva(hist, "anticheat", "LSTM anti-cheat")
    return met


def treinar_rank(dados: Path) -> dict:
    d = np.load(dados / "rank.npz")
    x, y = d["x"], d["y"]
    rng = np.random.default_rng(1)
    idx = rng.permutation(len(x)); corte = int(len(x) * 0.8)
    t, v = idx[:corte], idx[corte:]
    media, dp = x[t].mean(0), x[t].std(0) + 1e-6
    modelo = Rank(media, dp)
    opt = torch.optim.Adam(modelo.parameters(), lr=3e-3, weight_decay=1e-4)
    Xt, Yt, Xv, Yv = torch.tensor(x[t]), torch.tensor(y[t]), torch.tensor(x[v]), torch.tensor(y[v])
    hist = {"perda_treino": [], "perda_val": [], "acc_val": []}
    nll = nn.NLLLoss()
    for ep in range(150):
        modelo.train()
        opt.zero_grad()
        l = nll(torch.log(modelo(Xt) + 1e-9), Yt)
        l.backward(); opt.step()
        modelo.eval()
        with torch.no_grad():
            pv = modelo(Xv)
            hist["perda_treino"].append(l.item()); hist["perda_val"].append(nll(torch.log(pv + 1e-9), Yv).item())
            hist["acc_val"].append(float((pv.argmax(1) == Yv).float().mean()))
    pred = pv.argmax(1).numpy()
    conf = np.zeros((5, 5), dtype=int)
    for a, b in zip(y[v], pred):
        conf[a, b] += 1
    print(f"rank: acurácia {hist['acc_val'][-1]:.3f}", flush=True)
    torch.onnx.export(modelo, torch.zeros(1, 12), SAIDA / "rank.onnx", input_names=["features"], output_names=["probs"],
                      dynamic_axes={"features": {0: "n"}, "probs": {0: "n"}}, opset_version=17, dynamo=False)
    _curva(hist, "rank", "MLP de rank")
    return {"acuracia": round(hist["acc_val"][-1], 4), "acuracia_mais_menos_1_faixa": round(float(np.mean(np.abs(pred - y[v]) <= 1)), 4),
            "matriz_confusao": conf.tolist(), "classes": RANKS, "n_val": int(len(v))}


def _curva(hist: dict, nome: str, titulo: str) -> None:
    fig, ax = plt.subplots(1, 2, figsize=(9, 3.2))
    ax[0].plot(hist["perda_treino"], label="treino"); ax[0].plot(hist["perda_val"], label="validação")
    ax[0].set_title(f"{titulo}: perda"); ax[0].set_xlabel("época"); ax[0].legend()
    chave = [k for k in hist if k not in ("perda_treino", "perda_val")][0]
    ax[1].plot(hist[chave]); ax[1].set_title(f"{titulo}: {chave}"); ax[1].set_xlabel("época")
    fig.tight_layout(); fig.savefig(REL / f"{nome}_curvas.png", dpi=110); plt.close(fig)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("dados")
    ap.add_argument("--threads", type=int, default=1)
    a = ap.parse_args()
    torch.set_num_threads(a.threads)
    torch.manual_seed(0)
    REL.mkdir(parents=True, exist_ok=True)
    dados = Path(a.dados)
    metricas = {"fonte_dos_dados": "simulador (ml/simulador.py); substituir/complementar com partidas reais",
                "anticheat": treinar_anticheat(dados), "rank": treinar_rank(dados)}
    (REL / "metricas_comportamento.json").write_text(json.dumps(metricas, indent=1, ensure_ascii=False))
    print(json.dumps(metricas, ensure_ascii=False))
