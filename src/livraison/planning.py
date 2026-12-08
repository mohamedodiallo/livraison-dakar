"""De tournées à livreurs : un livreur peut enchaîner plusieurs tournées dans
sa journée (il rentre au dépôt, recharge, repart).

Le CVRP donne des tournées limitées par la capacité du véhicule. On les
répartit ensuite entre livreurs sans dépasser la durée d'une journée de
travail : c'est un problème de « bin packing », résolu par l'heuristique
First Fit Decreasing (la plus longue tournée d'abord, dans le premier
livreur où elle tient), garantie à 11/9 de l'optimum + 1 livreur au pire.
"""

from __future__ import annotations

from dataclasses import dataclass

from .instance import Instance, cout_tournee, horaires, nettoyer


@dataclass
class Livreur:
    tournees: list[list[int]]
    duree: float               # minutes. Sans créneaux : trajets + livraisons + rechargements.
                               # Avec créneaux : amplitude (premier départ -> dernier retour).
    horaires: list[tuple[float, float]] | None = None   # (départ, retour) de chaque tournée
    travail: float = 0.0       # minutes passées en tournée (somme des durées des tournées)


def intervalle_tournee(inst: Instance, tournee: list[int]) -> tuple[float, float]:
    """Départ et retour au dépôt d'une tournée avec créneaux, en partant le plus
    tard possible sans retarder le retour (on supprime l'attente inutile chez
    les clients : « forward time slack », Savelsbergh 1992)."""
    T, a, b, s = inst.temps, inst.fenetres[:, 0], inst.fenetres[:, 1], inst.service
    t, prec, attente_cumulee, marge = a[0], 0, 0.0, float("inf")
    for j in tournee:
        arrivee = t + s[prec] + T[prec, j]
        attente_cumulee += max(0.0, a[j] - arrivee)
        t = max(a[j], arrivee)
        marge = min(marge, attente_cumulee + b[j] - t)
        prec = j
    retour = t + s[prec] + T[prec, 0]
    marge = min(marge, attente_cumulee + b[0] - retour)
    decalage = max(0.0, min(marge, attente_cumulee))
    return float(a[0] + decalage), float(retour)


def duree_tournee(inst: Instance, tournee: list[int], service_min: float) -> float:
    return cout_tournee(inst, tournee) + service_min * len(tournee)


def affecter_livreurs(inst: Instance, solution: list[list[int]], journee_min: float = 480.0,
                      service_min: float = 5.0, rechargement_min: float = 10.0,
                      equilibrer: bool = True, temps_max_s: float = 5.0,
                      nb_livreurs: int | None = None) -> list[Livreur]:
    """Répartit les tournées entre livreurs.

    Étape 1, nombre de livreurs :
      - sans créneaux : bin packing des durées (First Fit Decreasing) ;
      - avec créneaux : chaque tournée occupe un intervalle de temps fixe ; un
        livreur enchaîne des tournées qui ne se chevauchent pas (rechargement
        compris). Traiter les tournées par heure de départ et les donner au
        livreur libre depuis le plus longtemps donne le nombre MINIMAL de
        livreurs (coloration d'un graphe d'intervalles).

    Étape 2 (equilibrer=True), équité : avec ce même nombre de livreurs, on
    répartit les tournées pour que la journée la plus chargée soit la plus
    courte possible (programme linéaire en nombres entiers, résolu exactement
    par HiGHS). Avec créneaux, à charge égale, on réduit ensuite l'amplitude
    des journées (éviter « une tournée le matin, une le soir »). Le temps de
    travail total ne change pas : ce sont les mêmes tournées, seulement mieux
    distribuées. Si le solveur ne conclut pas à temps, on garde la meilleure
    des deux répartitions.

    nb_livreurs : livreurs disponibles. S'il y en a plus que le minimum
    nécessaire, l'équilibrage se fait sur tous (journées plus courtes). S'il y
    en a moins, on garde le minimum nécessaire : à l'interface de signaler
    qu'il manque des livreurs.
    """
    if inst.a_des_creneaux:
        glouton = _affecter_intervalles(inst, solution, rechargement_min)
    else:
        glouton = _affecter_ffd(inst, solution, journee_min, service_min, rechargement_min)
    K = max(len(glouton), nb_livreurs or 0)
    if not equilibrer or K < 2:
        return glouton
    from .equite import equilibrer_livreurs
    return equilibrer_livreurs(inst, glouton, journee_min, service_min, rechargement_min, temps_max_s, K)


def _affecter_ffd(inst: Instance, solution: list[list[int]], journee_min: float,
                  service_min: float, rechargement_min: float) -> list[Livreur]:
    durees = [(duree_tournee(inst, t, service_min), t) for t in nettoyer(solution)]
    durees.sort(key=lambda x: -x[0])
    livreurs: list[Livreur] = []
    for d, t in durees:
        for l in livreurs:
            if l.duree + rechargement_min + d <= journee_min:
                l.tournees.append(t)
                l.duree += rechargement_min + d
                l.travail += d
                break
        else:
            livreurs.append(Livreur([t], d, None, d))
    return livreurs


def _affecter_intervalles(inst: Instance, solution: list[list[int]],
                          rechargement_min: float) -> list[Livreur]:
    import heapq

    taches = sorted(((*intervalle_tournee(inst, t), t) for t in nettoyer(solution)),
                    key=lambda x: x[0])
    livreurs: list[Livreur] = []
    libres: list[tuple[float, int]] = []     # (heure où le livreur est à nouveau libre, n°)
    for depart, retour, t in taches:
        if libres and libres[0][0] <= depart:
            _, k = heapq.heappop(libres)
        else:
            k = len(livreurs)
            livreurs.append(Livreur([], 0.0, []))
        l = livreurs[k]
        l.tournees.append(t)
        l.horaires.append((depart, retour))
        l.duree = retour - l.horaires[0][0]
        l.travail += retour - depart
        heapq.heappush(libres, (retour + rechargement_min, k))
    return livreurs


def attente_totale(inst: Instance, solution: list[list[int]]) -> float:
    """Temps total passé à attendre l'ouverture d'un créneau (départs optimisés)."""
    if not inst.a_des_creneaux:
        return 0.0
    total = 0.0
    for t in nettoyer(solution):
        depart, retour = intervalle_tournee(inst, t)
        total += (retour - depart) - cout_tournee_temps(inst, t) - float(inst.service[t].sum())
    return total


def cout_tournee_temps(inst: Instance, tournee: list[int]) -> float:
    T = inst.temps
    etapes = [0, *tournee, 0]
    return float(sum(T[a, b] for a, b in zip(etapes, etapes[1:])))


def temps_travail(inst: Instance, solution: list[list[int]]) -> float:
    """Somme des durées des tournées : trajets + livraisons + attentes."""
    if not inst.a_des_creneaux:
        return sum(cout_tournee(inst, t) for t in nettoyer(solution))
    return sum(r - d for d, r in (intervalle_tournee(inst, t) for t in nettoyer(solution)))


def programme_journee(inst: Instance, solution: list[list[int]], service_min: float = 5.0,
                      rechargement_min: float = 10.0, journee_min: float = 600.0,
                      nb_livreurs: int | None = None) -> list[list[dict]]:
    """Programme détaillé : pour chaque livreur, la liste de ses tournées ;
    chaque tournée = {depart, retour, arrets: [(client, heure_prevue)]}.
    Les heures sont en minutes depuis le début de la journée."""
    livreurs = affecter_livreurs(inst, solution, journee_min, service_min, rechargement_min,
                                 nb_livreurs=nb_livreurs)
    programme = []
    for liv in livreurs:
        tournees, libre = [], 0.0
        for r, t in enumerate(liv.tournees):
            if inst.a_des_creneaux:
                depart, retour = liv.horaires[r]
                passages, _ = horaires(inst, t, depart=depart)
            else:
                depart, passages, h, prec = libre, [], libre, 0
                for c in t:
                    h += (service_min if prec else 0.0) + inst.cout[prec, c]
                    passages.append(h)
                    prec = c
                retour = h + service_min + inst.cout[prec, 0]
                libre = retour + rechargement_min
            tournees.append({"depart": float(depart), "retour": float(retour),
                             "arrets": list(zip(t, map(float, passages)))})
        programme.append(tournees)
    return programme
