"""Expérience sur le vrai réseau de Dakar.

Pour plusieurs journées simulées (adresses = intersections de rues tirées au hasard),
compare la planification « par zones » (proche de ce que fait un
dispatcher à la main) aux algorithmes d'optimisation.

Usage :
    python scripts/experience_dakar.py                      # tout
    python scripts/experience_dakar.py --clients 50 100 --duree 20

Utilise le réseau prétraité data/reseau_dakar.npz ; s'il manque, le
reconstruit depuis le fichier OSM de data/raw/ (quelques minutes, pyrosm requis).
"""

from __future__ import annotations

import argparse
import csv
import sys
import time
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE / "src"))

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

from livraison.carte import carte_tournees, feuilles_de_route, figure_tournees  # noqa: E402
from livraison.dakar import DonneesDakar, generer_journee  # noqa: E402
from livraison.instance import cout_solution, decrire, verifier  # noqa: E402
from livraison.planning import affecter_livreurs  # noqa: E402
from livraison.solveurs.constructifs import balayage, clarke_wright, plus_proche_voisin  # noqa: E402
from livraison.solveurs.ortools_vrp import resoudre_ortools  # noqa: E402
from livraison.solveurs.recherche_locale import ruine_reconstruction  # noqa: E402

PBF = RACINE / "data" / "raw" / "senegal-and-gambia-latest.osm.pbf"
CACHE = RACINE / "data" / "reseau_dakar.npz"


def charger_donnees() -> DonneesDakar:
    if CACHE.exists():
        return DonneesDakar.charger(CACHE)
    if not PBF.exists():
        sys.exit(f"Fichier OSM manquant : {PBF}")
    print("Lecture d'OpenStreetMap (une seule fois, quelques minutes)...")
    t = time.perf_counter()
    d = DonneesDakar.depuis_osm(PBF)
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    d.sauver(CACHE)
    print(f"  {d.reseau.nb_noeuds} intersections, {d.reseau.nb_arcs} tronçons orientés, "
          f"{len(d.adresses_lon)} bâtiments, {len(d.quartiers_nom)} lieux-dits "
          f"({time.perf_counter() - t:.0f} s)")
    return d


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--clients", type=int, nargs="+", default=[30, 60, 120])
    ap.add_argument("--periodes", nargs="+", default=["creuse", "pointe"])
    ap.add_argument("--graines", type=int, default=3, help="journées simulées par taille")
    ap.add_argument("--duree", type=float, default=20.0, help="secondes par métaheuristique")
    ap.add_argument("--depot", default="Dakar-Plateau", help="nom d'un lieu OSM ou 'lon,lat'")
    ap.add_argument("--capacite", type=int, default=20, help="colis par moto")
    args = ap.parse_args()

    donnees = charger_donnees()
    depot = tuple(map(float, args.depot.split(","))) if "," in args.depot else args.depot
    sortie = RACINE / "resultats" / "dakar"
    sortie.mkdir(parents=True, exist_ok=True)

    lignes = []
    for n in args.clients:
        for periode in args.periodes:
            for g in range(args.graines):
                inst = generer_journee(donnees, n, depot, capacite=args.capacite,
                                       periode=periode, graine=g)
                print(f"\n== {inst.nom}")
                res = {}
                for nom, algo in [("Plus proche voisin", plus_proche_voisin),
                                  ("Par zones (balayage)", balayage),
                                  ("Clarke-Wright", clarke_wright)]:
                    t = time.perf_counter(); res[nom] = (algo(inst), time.perf_counter() - t)
                t = time.perf_counter()
                res["Ruine-reconstruction"] = (
                    ruine_reconstruction(inst, res["Clarke-Wright"][0], duree=args.duree, graine=g),
                    time.perf_counter() - t)
                t = time.perf_counter()
                res["OR-Tools"] = (resoudre_ortools(inst, duree=args.duree), time.perf_counter() - t)

                reference = cout_solution(inst, res["Par zones (balayage)"][0])
                for nom, (sol, duree) in res.items():
                    cout = cout_solution(inst, sol)
                    gain = 100 * (reference - cout) / reference
                    ok = not verifier(inst, sol)
                    nb_liv = len(affecter_livreurs(inst, sol))
                    print(f"  {nom:24s} {cout:8.1f} min  {len(sol):2d} tournées  {nb_liv} livreurs  "
                          f"gain vs zones {gain:6.1f} %  {duree:5.1f} s  {'OK' if ok else 'INVALIDE'}")
                    lignes.append(dict(clients=n, periode=periode, graine=g, methode=nom,
                                       temps_trajet_min=round(cout, 1), tournees=len(sol), livreurs=nb_liv,
                                       gain_vs_zones_pct=round(gain, 1), calcul_s=round(duree, 1),
                                       realisable=ok))

                if g == 0:
                    best = res["Ruine-reconstruction"][0]
                    base = f"{n}clients_{periode}"
                    carte_tournees(donnees.reseau, inst, best, sortie / f"carte_{base}_optimise.html",
                                   f"{n} livraisons, heure {periode} : optimisé "
                                   f"({cout_solution(inst, best):.0f} min)")
                    carte_tournees(donnees.reseau, inst, res["Par zones (balayage)"][0],
                                   sortie / f"carte_{base}_zones.html",
                                   f"{n} livraisons, heure {periode} : par zones ({reference:.0f} min)")
                    fig, ax = plt.subplots(1, 2, figsize=(20, 8))
                    figure_tournees(donnees.reseau, inst, res["Par zones (balayage)"][0], None,
                                    f"Par zones : {reference:.0f} min", ax=ax[0])
                    figure_tournees(donnees.reseau, inst, best, None,
                                    f"Optimisé : {cout_solution(inst, best):.0f} min", ax=ax[1])
                    fig.suptitle(f"{n} livraisons à moto, heure {periode}", fontsize=14)
                    fig.tight_layout(); fig.savefig(sortie / f"comparaison_{base}.png", dpi=130)
                    plt.close(fig)
                    (sortie / f"feuilles_{base}.txt").write_text(
                        decrire(inst, best) + "\n\n" + feuilles_de_route(inst, best), encoding="utf-8")

    with open(sortie / "resultats.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(lignes[0]))
        w.writeheader()
        w.writerows(lignes)
    print(f"\nRésultats dans {sortie}")


if __name__ == "__main__":
    main()
