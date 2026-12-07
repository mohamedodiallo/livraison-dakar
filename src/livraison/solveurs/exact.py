"""Résolution exacte par programmation linéaire en nombres entiers (PLNE).

Formulation à deux indices avec contraintes MTZ « charge » (voir
docs/modelisation.md). Résoluble à l'optimum jusqu'à ~20-30 clients selon
l'instance ; au-delà, on obtient une solution et une borne inférieure, donc
un écart garanti à l'optimum.

Le solveur utilisé (SCIP, ou CBC à défaut) est fourni avec OR-Tools.
"""

from __future__ import annotations

from dataclasses import dataclass

from ortools.linear_solver import pywraplp

from ..instance import Instance


@dataclass
class ResultatExact:
    solution: list[list[int]] | None
    valeur: float | None          # coût de la meilleure solution trouvée
    borne_inf: float | None       # borne inférieure prouvée
    optimal: bool
    statut: str

    @property
    def ecart(self) -> float | None:
        """Écart garanti entre la solution et l'optimum (en fraction)."""
        if self.valeur is None or self.borne_inf is None or self.valeur == 0:
            return None
        return max(0.0, (self.valeur - self.borne_inf) / self.valeur)


def resoudre_exact(inst: Instance, duree: float = 60.0, verbeux: bool = False) -> ResultatExact:
    if inst.a_des_creneaux:
        raise NotImplementedError("La PLNE ne gère pas encore les créneaux horaires")
    solveur = pywraplp.Solver.CreateSolver("SCIP") or pywraplp.Solver.CreateSolver("CBC")
    if solveur is None:
        raise RuntimeError("Aucun solveur PLNE disponible dans OR-Tools")
    if verbeux:
        solveur.EnableOutput()
    solveur.SetTimeLimit(int(duree * 1000))

    c, q, Q = inst.cout, inst.demandes, inst.capacite
    N = range(len(q))           # 0 = dépôt
    C = list(inst.clients)

    # x[i, j] = 1 si un véhicule va directement de i à j
    x = {(i, j): solveur.BoolVar(f"x_{i}_{j}") for i in N for j in N if i != j}
    # u[i] = charge cumulée du véhicule en quittant le client i
    u = {i: solveur.NumVar(float(q[i]), float(Q), f"u_{i}") for i in C}

    solveur.Minimize(sum(float(c[i, j]) * x[i, j] for (i, j) in x))

    for j in C:   # chaque client a exactement un prédécesseur...
        solveur.Add(sum(x[i, j] for i in N if i != j) == 1)
    for i in C:   # ... et exactement un successeur
        solveur.Add(sum(x[i, j] for j in N if j != i) == 1)

    sorties = sum(x[0, j] for j in C)
    entrees = sum(x[i, 0] for i in C)
    solveur.Add(sorties == entrees)
    solveur.Add(sorties >= inst.nb_vehicules_min)
    if inst.nb_vehicules is not None:
        solveur.Add(sorties <= inst.nb_vehicules)

    # MTZ renforcées (Desrochers & Laporte 1991) : si j suit i, la charge
    # augmente d'au moins q_j. Elles interdisent aussi les sous-tours.
    for i in C:
        for j in C:
            if i != j:
                solveur.Add(
                    u[j] >= u[i] + float(q[j]) - Q * (1 - x[i, j])
                    + (Q - float(q[i]) - float(q[j])) * x[j, i]
                )

    statut = solveur.Solve()
    noms = {
        pywraplp.Solver.OPTIMAL: "optimal",
        pywraplp.Solver.FEASIBLE: "réalisable (temps écoulé)",
        pywraplp.Solver.INFEASIBLE: "infaisable",
        pywraplp.Solver.NOT_SOLVED: "non résolu (temps écoulé)",
    }
    nom = noms.get(statut, f"statut {statut}")
    if statut not in (pywraplp.Solver.OPTIMAL, pywraplp.Solver.FEASIBLE):
        return ResultatExact(None, None, None, False, nom)

    succ = {i: j for (i, j), var in x.items() if var.solution_value() > 0.5}
    solution = []
    for j in C:
        if x[0, j].solution_value() > 0.5:
            tournee, k = [], j
            while k != 0:
                tournee.append(k)
                k = succ[k]
            solution.append(tournee)

    valeur = solveur.Objective().Value()
    borne = solveur.Objective().BestBound()
    return ResultatExact(solution, valeur, borne, statut == pywraplp.Solver.OPTIMAL, nom)
