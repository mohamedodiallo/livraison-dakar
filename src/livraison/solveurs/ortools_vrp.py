"""Solveur de référence industriel : la bibliothèque de tournées d'OR-Tools.

OR-Tools ne résout pas la PLNE : il construit une première solution par une
heuristique (ici PATH_CHEAPEST_ARC : depuis le dépôt, on prolonge la tournée
par l'arc le moins cher vers un client non servi), puis l'améliore par
recherche locale guidée (Guided Local Search) pendant le temps imparti.
Les créneaux horaires, s'il y en a, sont gérés par une « dimension » temps.
"""

from __future__ import annotations

from ortools.constraint_solver import pywrapcp, routing_enums_pb2

from ..instance import Instance, nettoyer

ECHELLE = 1000  # OR-Tools travaille en entiers : coûts multipliés par 1000


def resoudre_ortools(
    inst: Instance,
    duree: float = 10.0,
    premiere_solution: str = "PATH_CHEAPEST_ARC",
    metaheuristique: str = "GUIDED_LOCAL_SEARCH",
) -> list[list[int]] | None:
    n = len(inst.demandes)
    nb_veh = inst.nb_vehicules or max(inst.nb_vehicules_min * 2, inst.nb_vehicules_min + 5)
    gestionnaire = pywrapcp.RoutingIndexManager(n, nb_veh, 0)
    modele = pywrapcp.RoutingModel(gestionnaire)

    cout = (inst.cout * ECHELLE).round().astype(int).tolist()

    def rappel_cout(a, b):
        return cout[gestionnaire.IndexToNode(a)][gestionnaire.IndexToNode(b)]

    idx_cout = modele.RegisterTransitCallback(rappel_cout)
    modele.SetArcCostEvaluatorOfAllVehicles(idx_cout)

    demandes = inst.demandes.tolist()
    idx_dem = modele.RegisterUnaryTransitCallback(lambda a: demandes[gestionnaire.IndexToNode(a)])
    modele.AddDimensionWithVehicleCapacity(idx_dem, 0, [inst.capacite] * nb_veh, True, "Charge")

    if inst.a_des_creneaux:
        # Dimension « Temps » : cumul = heure d'arrivée ; l'attente est autorisée
        # (slack) ; chaque nœud doit être atteint dans son créneau.
        temps = ((inst.temps + inst.service[:, None]) * ECHELLE).round().astype(int).tolist()
        idx_t = modele.RegisterTransitCallback(
            lambda a, b: temps[gestionnaire.IndexToNode(a)][gestionnaire.IndexToNode(b)])
        horizon = int(round(inst.fenetres[0, 1] * ECHELLE))
        modele.AddDimension(idx_t, horizon, horizon, False, "Temps")
        dim = modele.GetDimensionOrDie("Temps")
        for noeud in range(1, n):
            a, b = (inst.fenetres[noeud] * ECHELLE).round().astype(int)
            dim.CumulVar(gestionnaire.NodeToIndex(noeud)).SetRange(int(a), int(b))
        a0 = int(round(inst.fenetres[0, 0] * ECHELLE))
        for v in range(nb_veh):
            dim.CumulVar(modele.Start(v)).SetRange(a0, horizon)
            dim.CumulVar(modele.End(v)).SetRange(a0, horizon)
        if inst.meta.get("objectif") == "duree":
            # Objectif = durée totale des tournées (trajets + livraisons + attentes) :
            # coût « span » de la dimension temps, arcs gratuits. Le départ du
            # dépôt est libre, le solveur le choisit pour éviter les attentes.
            idx_zero = modele.RegisterTransitCallback(lambda a, b: 0)
            modele.SetArcCostEvaluatorOfAllVehicles(idx_zero)
            dim.SetSpanCostCoefficientForAllVehicles(1)
            premiere_solution = "PARALLEL_CHEAPEST_INSERTION"
            for v in range(nb_veh):
                modele.AddVariableMinimizedByFinalizer(dim.CumulVar(modele.Start(v)))

    params = pywrapcp.DefaultRoutingSearchParameters()
    params.first_solution_strategy = getattr(routing_enums_pb2.FirstSolutionStrategy, premiere_solution)
    params.local_search_metaheuristic = getattr(routing_enums_pb2.LocalSearchMetaheuristic, metaheuristique)
    params.time_limit.FromMilliseconds(int(duree * 1000))

    resultat = modele.SolveWithParameters(params)
    if resultat is None:
        return None

    solution = []
    for v in range(nb_veh):
        idx, tournee = modele.Start(v), []
        while not modele.IsEnd(idx):
            noeud = gestionnaire.IndexToNode(idx)
            if noeud != 0:
                tournee.append(noeud)
            idx = resultat.Value(modele.NextVar(idx))
        solution.append(tournee)
    return nettoyer(solution)
