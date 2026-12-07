"""Compare toutes les méthodes sur les instances de référence CVRPLIB.

Usage : python scripts/benchmark_cvrplib.py [--duree 10] [--graines 3]
Écrit resultats/cvrplib.csv et resultats/cvrplib.md
"""

from __future__ import annotations

import argparse
import csv
import statistics
import sys
import time
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE / "src"))

from livraison.instance import cout_solution, verifier  # noqa: E402
from livraison.io_vrplib import lire_instance  # noqa: E402
from livraison.solveurs.constructifs import balayage, clarke_wright, plus_proche_voisin  # noqa: E402
from livraison.solveurs.exact import resoudre_exact  # noqa: E402
from livraison.solveurs.ortools_vrp import resoudre_ortools  # noqa: E402
from livraison.solveurs.recherche_locale import descente, ruine_reconstruction  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--duree", type=float, default=10.0, help="secondes par métaheuristique")
    ap.add_argument("--graines", type=int, default=3)
    ap.add_argument("--duree-exact", type=float, default=60.0)
    args = ap.parse_args()

    lignes = []
    for chemin in sorted((RACINE / "data" / "cvrplib").glob("*.vrp")):
        inst = lire_instance(chemin)
        opt = inst.meta["optimum"]
        print(f"\n== {inst.nom} : {inst.nb_clients} clients, optimum {opt:g}")

        def noter(methode, sol, duree, remarque=""):
            erreurs = verifier(inst, sol) if sol else ["pas de solution"]
            cout = cout_solution(inst, sol) if sol else float("nan")
            ecart = 100 * (cout - opt) / opt
            lignes.append(dict(instance=inst.nom, clients=inst.nb_clients, optimum=opt, methode=methode,
                               cout=round(cout, 1), ecart_pct=round(ecart, 2), tournees=len(sol or []),
                               temps_s=round(duree, 1), realisable=not erreurs, remarque=remarque))
            etat = "OK" if not erreurs else "; ".join(erreurs)
            print(f"  {methode:34s} {cout:9.0f}  {ecart:6.2f} %  {duree:6.1f} s  {etat} {remarque}")

        constructifs = [("Plus proche voisin", plus_proche_voisin), ("Clarke-Wright", clarke_wright)]
        if inst.coords is not None:
            constructifs.insert(1, ("Balayage (zones)", balayage))
        for nom, algo in constructifs:
            t = time.perf_counter(); s = algo(inst); noter(nom, s, time.perf_counter() - t)

        t = time.perf_counter(); s = descente(inst, clarke_wright(inst))
        noter("Clarke-Wright + descente", s, time.perf_counter() - t)

        couts = []
        for g in range(args.graines):
            t = time.perf_counter()
            s = ruine_reconstruction(inst, clarke_wright(inst), duree=args.duree, graine=g)
            noter(f"Ruine-reconstruction (graine {g})", s, time.perf_counter() - t)
            couts.append(cout_solution(inst, s))

        for premiere in ("PATH_CHEAPEST_ARC", "SAVINGS"):
            t = time.perf_counter()
            s = resoudre_ortools(inst, duree=args.duree, premiere_solution=premiere)
            noter(f"OR-Tools GLS ({premiere})", s, time.perf_counter() - t)

        if inst.nb_clients <= 35:
            t = time.perf_counter()
            r = resoudre_exact(inst, duree=args.duree_exact)
            rem = f"{r.statut}, borne inf {r.borne_inf:.0f}" if r.borne_inf is not None else r.statut
            noter("PLNE MTZ (SCIP)", r.solution, time.perf_counter() - t, rem)

    sortie = RACINE / "resultats"
    sortie.mkdir(exist_ok=True)
    with open(sortie / "cvrplib.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(lignes[0]))
        w.writeheader()
        w.writerows(lignes)

    with open(sortie / "cvrplib.md", "w", encoding="utf-8") as f:
        f.write(f"# Résultats sur CVRPLIB (métaheuristiques : {args.duree:g} s, "
                f"{args.graines} graines)\n\n")
        f.write("| Instance | Méthode | Coût | Écart à l'optimum | Temps (s) | Réalisable | Remarque |\n")
        f.write("|---|---|---:|---:|---:|:-:|---|\n")
        for l in lignes:
            f.write(f"| {l['instance']} | {l['methode']} | {l['cout']:g} | {l['ecart_pct']:.2f} % | "
                    f"{l['temps_s']:g} | {'oui' if l['realisable'] else 'non'} | {l['remarque']} |\n")
    print(f"\nRésultats écrits dans {sortie}")


if __name__ == "__main__":
    main()
