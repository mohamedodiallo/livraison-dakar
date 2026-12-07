"""Validation avec créneaux horaires : instances de Solomon (VRPTW).

Usage : python scripts/benchmark_solomon.py [--duree 30] [--graines 3]
Écrit resultats/solomon.md

Remarque : les meilleures solutions publiées minimisent d'abord le nombre de
véhicules, puis la distance. Nos algorithmes minimisent la distance avec une
flotte limitée, donc ils peuvent parfois descendre sous la valeur publiée en
utilisant plus de véhicules.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE / "src"))

from livraison.instance import cout_solution, verifier  # noqa: E402
from livraison.io_vrplib import lire_instance_creneaux  # noqa: E402
from livraison.solveurs.constructifs import clarke_wright, plus_proche_voisin  # noqa: E402
from livraison.solveurs.ortools_vrp import resoudre_ortools  # noqa: E402
from livraison.solveurs.recherche_locale import descente, ruine_reconstruction  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--duree", type=float, default=30.0)
    ap.add_argument("--graines", type=int, default=3)
    args = ap.parse_args()

    lignes = [f"# Résultats avec créneaux horaires (Solomon), {args.duree:g} s par métaheuristique\n",
              "| Instance | Clients | Méthode | Distance | Écart à la meilleure connue | Véhicules |",
              "|---|---:|---|---:|---:|---:|"]
    dossier = RACINE / "data" / "solomon"
    for chemin in sorted(list(dossier.glob("*.txt")) + list(dossier.glob("*.vrp"))):
        inst = lire_instance_creneaux(chemin)
        ref = inst.meta["optimum"]
        print(f"\n== {inst.nom} ({inst.nb_clients} clients, meilleure connue {ref})")

        def noter(nom, sol):
            assert not verifier(inst, sol), verifier(inst, sol)
            c = cout_solution(inst, sol)
            ligne = (f"| {inst.nom} | {inst.nb_clients} | {nom} | {c:.1f} | "
                     f"{100 * (c - ref) / ref:+.2f} % | {len(sol)} |")
            lignes.append(ligne)
            print(ligne)

        noter("Plus proche voisin", plus_proche_voisin(inst))
        noter("Clarke-Wright", clarke_wright(inst))
        noter("Clarke-Wright + descente", descente(inst, clarke_wright(inst)))
        for g in range(args.graines):
            noter(f"Ruine-reconstruction (graine {g})",
                  ruine_reconstruction(inst, clarke_wright(inst), duree=args.duree, graine=g))
        t = time.perf_counter()
        noter("OR-Tools GLS", resoudre_ortools(inst, duree=args.duree))

    (RACINE / "resultats").mkdir(exist_ok=True)
    (RACINE / "resultats" / "solomon.md").write_text("\n".join(lignes) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
