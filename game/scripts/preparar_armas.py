"""Converte as armas do "Ultimate Gun Pack" (Quaternius, CC0) de OBJ para GLB prontas para o jogo.

Uso: python game/scripts/preparar_armas.py "<pasta do pack>/OBJ"
Saída: game/public/models/armas/<id>.glb e armas.json (catálogo lido pelo jogo).

Cada GLB sai normalizada: cano apontando para +Z, eixo vertical Y, origem na empunhadura (na altura do cano) e
comprimento real aproximado em metros. O catálogo guarda a posição da boca do cano (onde aparece o clarão).
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy as np
import trimesh

# id do arquivo -> (nome no jogo, comprimento em metros, escala na tela, deslocamento na tela em m)
ARMAS = {
    "Pistol_1": ("Pistola", 0.20, 1.0, [0, 0, 0]),
    "Pistol_3": ("Pistola II", 0.21, 1.0, [0, 0, 0]),
    "Pistol_6": ("Pistola III", 0.22, 1.0, [0, 0, 0]),
    "AssaultRifle_1": ("Fuzil", 0.62, 1.0, [0, 0, 0]),
    "AssaultRifle2_1": ("Fuzil II", 0.62, 1.0, [0, 0, 0]),
}
CLAREAR = {"AssaultRifle2_1": 4.5}        # modelos escuros demais para o cenário (padrão do jogo: 2,2)
SAIDA = Path(__file__).resolve().parents[1] / "public" / "models" / "armas"


def preparar(obj: Path, comprimento: float) -> tuple[trimesh.Scene, list[float]]:
    cena = trimesh.load(obj, force="scene")
    v = cena.to_geometry().vertices
    ext = v.max(0) - v.min(0)
    assert ext[0] == ext.max(), f"{obj.name}: esperava o cano no eixo X"
    baixo = v[v[:, 1] < v[:, 1].min() + 0.35 * ext[1]]                 # empunhadura = parte que pende para baixo
    cano_em_mais_x = baixo[:, 0].mean() < (v[:, 0].min() + v[:, 0].max()) / 2
    giro = trimesh.transformations.rotation_matrix(math.radians(-90 if cano_em_mais_x else 90), [0, 1, 0])
    cena.apply_transform(giro)                                         # cano -> +Z
    v = cena.to_geometry().vertices
    L = v[:, 2].max() - v[:, 2].min()
    baixo = v[v[:, 1] < v[:, 1].min() + 0.35 * (v[:, 1].max() - v[:, 1].min())]
    frente = v[v[:, 2] > v[:, 2].max() - 0.06 * L]
    origem = np.array([(v[:, 0].min() + v[:, 0].max()) / 2, frente[:, 1].mean(), baixo[:, 2].mean()])
    cena.apply_translation(-origem)
    cena.apply_scale(comprimento / L)
    v = cena.to_geometry().vertices
    boca = [0.0, 0.0, round(float(v[:, 2].max()), 4)]
    return cena, boca


def main() -> None:
    pasta = Path(sys.argv[1])
    SAIDA.mkdir(parents=True, exist_ok=True)
    catalogo = []
    for id_, (nome, comp, escala, posicao) in ARMAS.items():
        cena, boca = preparar(pasta / f"{id_}.obj", comp)
        cena.export(SAIDA / f"{id_}.glb")
        catalogo.append({"id": id_, "nome": nome, "boca": boca, "escala": escala, "posicao": posicao,
                         **({"clarear": CLAREAR[id_]} if id_ in CLAREAR else {})})
        print(f"{id_:18s} {nome:16s} boca z={boca[2]:.3f} m  {(SAIDA / f'{id_}.glb').stat().st_size // 1024} KB")
    catalogo.append({"id": "nenhuma", "nome": "Sem arma"})          # só a mira
    for velho in SAIDA.glob("*.glb"):                                 # remove modelos que saíram do catálogo
        if velho.stem not in ARMAS:
            velho.unlink()
    (SAIDA / "armas.json").write_text(json.dumps(catalogo, ensure_ascii=False, indent=1), encoding="utf-8")
    (SAIDA / "LICENCA.txt").write_text("Ultimate Gun Pack, por Quaternius (quaternius.com). Licença CC0 1.0 (domínio público).\n", encoding="utf-8")


if __name__ == "__main__":
    main()
