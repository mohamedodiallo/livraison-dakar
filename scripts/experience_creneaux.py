"""Livraisons avec créneaux horaires sur le réseau de Dakar.

Une part des clients a choisi un créneau de 2 h ; la journée va de 9 h à 19 h ;
5 min par livraison. On minimise le temps de travail des livreurs (trajets +
livraisons + attentes). On compare à la planification par zones, et on compte
les livreurs nécessaires (les tournées s'enchaînent dans la journée sans se
chevaucher).

Usage : python scripts/experience_creneaux.py [--clients 60 120] [--parts 0.3 0.7]
"""

from __future__ import annotations

import argparse
import csv
import sys
import time
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE / "src"))

from livraison.carte import carte_tournees, feuilles_de_route  # noqa: E402
from livraison.dakar import DonneesDakar  # noqa: E402
from livraison.dakar import generer_journee  # noqa: E402
from livraison.instance import cout_solution, verifier  # noqa: E402
from livraison.planning import affecter_livreurs, attente_totale, temps_travail  # noqa: E402
from livraison.solveurs.constructifs import balayage, clarke_wright  # noqa: E402
from livraison.solveurs.ortools_vrp import resoudre_ortools  # noqa: E402
from livraison.solveurs.recherche_locale import ruine_reconstruction  # noqa: E402

CACHE = RACINE / "data" / "reseau_dakar.npz"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--clients", type=int, nargs="+", default=[60, 120])
    ap.add_argument("--parts", type=float, nargs="+", default=[0.3, 0.7])
    ap.add_argument("--graines", type=int, default=3)
    ap.add_argument("--duree", type=float, default=20.0)
    args = ap.parse_args()

    if not CACHE.exists():
        sys.exit("Réseau absent : lancer scripts/experience_dakar.py pour le reconstruire")
    donnees = DonneesDakar.charger(CACHE)
    sortie = RACINE / "resultats" / "creneaux"
    sortie.mkdir(parents=True, exist_ok=True)

    lignes = []
    for n in args.clients:
        for part in args.parts:
            for g in range(args.graines):
                inst = generer_journee(donnees, n, "Dakar-Plateau", part_creneaux=part, graine=g)
                print(f"\n== {inst.nom}")
                res = {}
                t = time.perf_counter(); res["Par zones"] = (balayage(inst), time.perf_counter() - t)
                t = time.perf_counter(); res["Clarke-Wright"] = (clarke_wright(inst), time.perf_counter() - t)
                t = time.perf_counter()
                res["Ruine-reconstruction"] = (ruine_reconstruction(inst, res["Clarke-Wright"][0],
                                                                    duree=args.duree, graine=g),
                                               time.perf_counter() - t)
                t = time.perf_counter()
                res["OR-Tools"] = (resoudre_ortools(inst, duree=args.duree), time.perf_counter() - t)
                ref = temps_travail(inst, res["Par zones"][0])
                for nom, (sol, duree) in res.items():
                    trajet = cout_solution(inst, sol)
                    travail = temps_travail(inst, sol)
                    ok = not verifier(inst, sol)
                    liv = len(affecter_livreurs(inst, sol))
                    att = attente_totale(inst, sol)
                    gain = 100 * (ref - travail) / ref
                    print(f"  {nom:22s} travail {travail:6.0f} min  trajets {trajet:6.0f}  attente {att:5.0f}  "
                          f"{len(sol):2d} tournées  {liv} livreurs  gain vs zones {gain:5.1f} %  "
                          f"{'OK' if ok else 'INVALIDE'}")
                    lignes.append(dict(clients=n, part_creneaux=part, graine=g, methode=nom,
                                       temps_travail_min=round(travail), temps_trajet_min=round(trajet),
                                       attente_min=round(att), tournees=len(sol), livreurs=liv,
                                       gain_travail_vs_zones_pct=round(gain, 1), calcul_s=round(duree, 1),
                                       realisable=ok))
                if g == 0:
                    best = res["Ruine-reconstruction"][0]
                    base = f"{n}clients_creneaux{int(part * 100)}"
                    carte_tournees(donnees.reseau, inst, best, sortie / f"carte_{base}.html",
                                   f"{n} livraisons, {int(part * 100)} % avec créneau : "
                                   f"{temps_travail(inst, best):.0f} min de travail")
                    (sortie / f"feuilles_{base}.txt").write_text(feuilles_de_route(inst, best),
                                                                 encoding="utf-8")

    with open(sortie / "resultats.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(lignes[0]))
        w.writeheader()
        w.writerows(lignes)
    print(f"\nRésultats dans {sortie}")


if __name__ == "__main__":
    main()
