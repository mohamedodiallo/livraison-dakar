"""Deux questions concrètes sur le réseau de Dakar.

1. Planifier avec les temps de pointe change-t-il quelque chose ?
   On optimise les tournées avec les temps d'heure creuse (ce que donnerait
   un outil qui ignore le trafic), puis on mesure leur durée réelle en heure
   de pointe, et on compare aux tournées optimisées directement en pointe.

2. Où placer le dépôt ?
   Mêmes clients, plusieurs emplacements de dépôt candidats.

Usage : python scripts/analyses_dakar.py [--duree 15] [--graines 3]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE / "src"))

from livraison.dakar import DonneesDakar, generer_journee  # noqa: E402
from livraison.instance import cout_solution  # noqa: E402
from livraison.solveurs.constructifs import clarke_wright  # noqa: E402
from livraison.solveurs.recherche_locale import ruine_reconstruction  # noqa: E402

CACHE = RACINE / "data" / "reseau_dakar.npz"
DEPOTS = ["Dakar-Plateau", "Hann Equip", "Grand Yoff", "Parcelles Assainies", "Keur Massar"]


def optimiser(inst, duree, graine):
    return ruine_reconstruction(inst, clarke_wright(inst), duree=duree, graine=graine)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--duree", type=float, default=15.0)
    ap.add_argument("--graines", type=int, default=3)
    ap.add_argument("--clients", type=int, default=60)
    args = ap.parse_args()
    d = DonneesDakar.charger(CACHE)
    lignes = ["# Analyses sur le réseau de Dakar\n"]

    # ---- 1. Trafic ----------------------------------------------------
    lignes.append(f"## 1. Planifier en tenant compte de l'heure de pointe ({args.clients} livraisons)\n")
    lignes.append("| Véhicule | Journée | Planifié sans le trafic | Planifié avec le trafic | Gain |")
    lignes.append("|---|---|---:|---:|---:|")
    for vehicule in ("moto", "voiture"):
        gains = []
        for g in range(args.graines):
            creuse = generer_journee(d, args.clients, "Dakar-Plateau", vehicule=vehicule,
                                     periode="creuse", graine=g)
            pointe = generer_journee(d, args.clients, "Dakar-Plateau", vehicule=vehicule,
                                     periode="pointe", graine=g)
            assert creuse.meta["noeuds_reseau"] == pointe.meta["noeuds_reseau"]
            naif = cout_solution(pointe, optimiser(creuse, args.duree, g))
            malin = cout_solution(pointe, optimiser(pointe, args.duree, g))
            gain = 100 * (naif - malin) / naif
            gains.append(gain)
            lignes.append(f"| {vehicule} | {g} | {naif:.0f} min | {malin:.0f} min | {gain:.1f} % |")
            print(lignes[-1])
        lignes.append(f"| **{vehicule}** | **moyenne** | | | **{np.mean(gains):.1f} %** |")

    # ---- 2. Dépôt -----------------------------------------------------
    lignes.append(f"\n## 2. Emplacement du dépôt ({args.clients} livraisons, moto, heure creuse)\n")
    lignes.append("| Dépôt | Temps total moyen | Écart au meilleur |")
    lignes.append("|---|---:|---:|")
    moyennes = {}
    for depot in DEPOTS:
        couts = []
        for g in range(args.graines):
            inst = generer_journee(d, args.clients, depot, graine=g)
            couts.append(cout_solution(inst, optimiser(inst, args.duree, g)))
        moyennes[depot] = float(np.mean(couts))
        print(depot, round(moyennes[depot]))
    meilleur = min(moyennes.values())
    for depot, m in sorted(moyennes.items(), key=lambda kv: kv[1]):
        lignes.append(f"| {depot} | {m:.0f} min | +{100 * (m - meilleur) / meilleur:.1f} % |")

    sortie = RACINE / "resultats" / "dakar"
    sortie.mkdir(parents=True, exist_ok=True)
    (sortie / "analyses.md").write_text("\n".join(lignes) + "\n", encoding="utf-8")
    print(f"\nÉcrit dans {sortie / 'analyses.md'}")


if __name__ == "__main__":
    main()
