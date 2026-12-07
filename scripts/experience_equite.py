"""Équité entre livreurs : répartition gloutonne contre répartition équilibrée.

Pour des journées variées à Dakar (taille, part de créneaux, graine), on
calcule les tournées une fois (ruine et reconstruction), puis on les répartit
entre livreurs de deux façons :
  - glouton : chaque tournée au premier livreur libre (règle précédente) ;
  - équilibré : programme linéaire en nombres entiers (src/livraison/equite.py).
Mêmes tournées, même nombre de livreurs : seul le partage change.

Usage : python scripts/experience_equite.py [--clients 40 60 90] [--parts 0.3 0.6] [--graines 5]
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE / "src"))

from livraison.dakar import DonneesDakar, generer_journee  # noqa: E402
from livraison.equite import verifier_affectation  # noqa: E402
from livraison.instance import verifier  # noqa: E402
from livraison.planning import affecter_livreurs  # noqa: E402
from livraison.solveurs.constructifs import clarke_wright  # noqa: E402
from livraison.solveurs.recherche_locale import ruine_reconstruction  # noqa: E402


def resume(livreurs):
    trav = [l.travail for l in livreurs]
    return dict(livreurs=len(livreurs), max=max(trav), min=min(trav), total=sum(trav),
                amplitude_max=max(l.duree for l in livreurs))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--clients", type=int, nargs="+", default=[40, 60, 90])
    ap.add_argument("--parts", type=float, nargs="+", default=[0.3, 0.6])
    ap.add_argument("--graines", type=int, default=5)
    ap.add_argument("--duree", type=float, default=8.0)
    args = ap.parse_args()

    d = DonneesDakar.charger(RACINE / "data" / "reseau_dakar.npz")
    lignes = []
    for n in args.clients:
        for part in args.parts:
            for g in range(args.graines):
                inst = generer_journee(d, n, "Hann Maristes", capacite=20, part_creneaux=part, graine=g)
                inst.meta["objectif"] = "duree"
                sol = ruine_reconstruction(inst, clarke_wright(inst), duree=args.duree, graine=g)
                assert not verifier(inst, sol)
                glouton = affecter_livreurs(inst, sol, equilibrer=False)
                t = time.perf_counter()
                equi = affecter_livreurs(inst, sol)
                temps = time.perf_counter() - t
                assert not verifier_affectation(inst, equi, sol, 480, 5, 10)
                a, b = resume(glouton), resume(equi)
                assert a["livreurs"] == b["livreurs"] and abs(a["total"] - b["total"]) < 1e-6
                ligne = dict(clients=n, part_creneaux=part, graine=g, tournees=len(sol),
                             glouton=a, equilibre=b, temps_s=temps)
                lignes.append(ligne)
                print(f"n={n} part={part} g={g} : {a['livreurs']} livreurs, {len(sol)} tournées | "
                      f"journée max {a['max']:.0f} -> {b['max']:.0f} min | écart {a['max'] - a['min']:.0f} -> "
                      f"{b['max'] - b['min']:.0f} min | {temps:.2f} s", flush=True)

    sortie = RACINE / "resultats" / "equite.json"
    sortie.write_text(json.dumps(lignes, indent=1, ensure_ascii=False))
    print("->", sortie)


if __name__ == "__main__":
    main()
