"""Heuristiques constructives : elles fabriquent une première solution.

- plus_proche_voisin : ce que ferait un livreur « au feeling » ;
- balayage (sweep, Gillett & Miller 1974) : découpage en secteurs angulaires
  autour du dépôt, proche de la planification manuelle « un livreur par zone » ;
- clarke_wright : algorithme des économies (Clarke & Wright 1964), la
  référence classique pour construire des tournées de bonne qualité.
"""

from __future__ import annotations

import math

import numpy as np

from ..instance import Instance, cout_solution, horaires, nettoyer


def faisable(inst: Instance, tournee: list[int]) -> bool:
    """Capacité et, s'il y en a, créneaux horaires respectés."""
    if inst.demandes[tournee].sum() > inst.capacite:
        return False
    if not inst.a_des_creneaux:
        return True
    arrivees, retour = horaires(inst, tournee)
    b = inst.fenetres[:, 1]
    return all(h <= b[c] + 1e-9 for c, h in zip(tournee, arrivees)) and retour <= b[0] + 1e-9


def plus_proche_voisin(inst: Instance) -> list[list[int]]:
    """Depuis la position courante, aller au client non servi le plus proche
    qui tient encore dans le véhicule ; sinon rentrer au dépôt et repartir."""
    c, q, Q = inst.cout, inst.demandes, inst.capacite
    restants = set(inst.clients)
    solution = []
    while restants:
        tournee, pos, ch = [], 0, 0
        while True:
            candidats = [j for j in restants if ch + q[j] <= Q
                         and (not inst.a_des_creneaux or faisable(inst, tournee + [j]))]
            if not candidats:
                break
            j = min(candidats, key=lambda k: c[pos, k])
            tournee.append(j)
            restants.remove(j)
            ch += q[j]
            pos = j
        solution.append(tournee)
    return solution


def _ordonner_ppv(inst: Instance, groupe: list[int]) -> list[int]:
    """Ordonne un groupe de clients par plus proche voisin depuis le dépôt."""
    c = inst.cout
    restants, pos, ordre = set(groupe), 0, []
    while restants:
        j = min(restants, key=lambda k: c[pos, k])
        ordre.append(j)
        restants.remove(j)
        pos = j
    return ordre


def _ppv_groupe(inst: Instance, groupe: list[int]) -> list[list[int]]:
    """Plus proche voisin réalisable (capacité, créneaux) limité à un groupe."""
    restants, tournees = set(groupe), []
    while restants:
        tournee, pos = [], 0
        while True:
            cand = [j for j in restants if faisable(inst, tournee + [j])]
            if not cand:
                break
            j = min(cand, key=lambda k: inst.cout[pos, k])
            tournee.append(j)
            restants.remove(j)
            pos = j
        if not tournee:  # client impossible à servir seul : on le force
            tournee = [restants.pop()]
        tournees.append(tournee)
    return tournees


def balayage(inst: Instance) -> list[list[int]]:
    """Trie les clients par angle autour du dépôt et remplit les véhicules
    secteur par secteur. Nécessite des coordonnées."""
    if inst.coords is None:
        raise ValueError("Le balayage nécessite les coordonnées des nœuds")
    x0, y0 = inst.coords[0]
    angle = {i: math.atan2(inst.coords[i][1] - y0, inst.coords[i][0] - x0) for i in inst.clients}
    ordre = sorted(inst.clients, key=angle.get)

    # On essaie chaque point de départ du balayage et on garde le meilleur
    meilleure, meilleur_cout = None, math.inf
    for depart in range(len(ordre)):
        tourne = ordre[depart:] + ordre[:depart]
        groupes, courant, ch = [], [], 0
        for i in tourne:
            if ch + inst.demandes[i] > inst.capacite:
                groupes.append(courant)
                courant, ch = [], 0
            courant.append(i)
            ch += inst.demandes[i]
        groupes.append(courant)
        if inst.a_des_creneaux:
            # Dans chaque zone, le dispatcher enchaîne au plus proche client dont
            # le créneau peut encore être tenu, et repart du dépôt sinon.
            sol = []
            for g in groupes:
                sol.extend(_ppv_groupe(inst, g))
            sol = nettoyer(sol)
        else:
            sol = [_ordonner_ppv(inst, g) for g in groupes]
        cout = cout_solution(inst, sol)
        if cout < meilleur_cout:
            meilleure, meilleur_cout = sol, cout
    return meilleure


def clarke_wright(inst: Instance) -> list[list[int]]:
    """Algorithme des économies, version parallèle.

    On part d'une tournée aller-retour par client (0 -> i -> 0). Fusionner la
    tournée qui finit par i avec celle qui commence par j économise
        s(i, j) = c(i, 0) + c(0, j) - c(i, j).
    On examine les paires par économie décroissante et on fusionne dès que la
    capacité le permet. Si la matrice est symétrique, on autorise aussi à
    retourner une tournée pour que i soit en fin et j en début.
    """
    c, q, Q = inst.cout, inst.demandes, inst.capacite
    # Avec créneaux, retourner une tournée la rendrait souvent infaisable : interdit.
    symetrique = np.allclose(c, c.T) and not inst.a_des_creneaux
    n = len(q)

    tournee_de = {i: [i] for i in inst.clients}          # client -> sa tournée (liste partagée)
    charge = {id(t): int(q[t[0]]) for t in tournee_de.values()}

    economies = [
        (c[i, 0] + c[0, j] - c[i, j], i, j)
        for i in range(1, n) for j in range(1, n) if i != j
    ]
    economies.sort(reverse=True)

    for s, i, j in economies:
        if s <= 0:
            break
        A, B = tournee_de[i], tournee_de[j]
        if A is B or charge[id(A)] + charge[id(B)] > Q:
            continue
        # i doit être en fin de A, j en début de B
        if A[-1] != i:
            if symetrique and A[0] == i:
                A.reverse()
            else:
                continue
        if B[0] != j:
            if symetrique and B[-1] == j:
                B.reverse()
            else:
                continue
        if inst.a_des_creneaux and not faisable(inst, A + B):
            continue
        nouvelle_charge = charge.pop(id(A)) + charge.pop(id(B))
        A.extend(B)
        for k in B:
            tournee_de[k] = A
        charge[id(A)] = nouvelle_charge

    vues, solution = set(), []
    for t in tournee_de.values():
        if id(t) not in vues:
            vues.add(id(t))
            solution.append(t)
    return nettoyer(solution)


def _two_opt_tournee(inst: Instance, tournee: list[int]) -> list[int]:
    """Ordre de passage amélioré par 2-opt dans une tournée (sans créneaux).
    Le coût complet est recalculé à chaque essai : avec les sens uniques, la
    matrice n'est pas symétrique et inverser un segment change son coût."""
    c = inst.cout
    r = [0, *tournee, 0]
    cout = lambda s: sum(c[x, y] for x, y in zip(s, s[1:]))  # noqa: E731
    actuel = cout(r)
    ameliore = True
    while ameliore:
        ameliore = False
        for i in range(1, len(r) - 2):
            for j in range(i + 1, len(r) - 1):
                nv = r[:i] + r[i:j + 1][::-1] + r[j + 1:]
                cn = cout(nv)
                if cn < actuel - 1e-9:
                    r, actuel, ameliore = nv, cn, True
    return r[1:-1]


def planification_manuelle(inst: Instance) -> list[list[int]]:
    """Référence « dispatcher soigneux », pour mesurer honnêtement le gain.

    Sans créneaux : découpage en zones (balayage), puis le meilleur ordre de
    passage possible dans chaque zone (2-opt).
    Avec créneaux : on regroupe d'abord par créneau (les clients sans créneau
    à part), puis par secteur, et on enchaîne au plus proche client dont le
    créneau peut encore être tenu.
    """
    if not inst.a_des_creneaux:
        return [_two_opt_tournee(inst, t) for t in nettoyer(balayage(inst))]
    if inst.coords is None:
        raise ValueError("La planification par secteurs nécessite les coordonnées des nœuds")
    x0, y0 = inst.coords[0]
    a, b = inst.fenetres[:, 0], inst.fenetres[:, 1]
    classes: dict[float | None, list[int]] = {}
    for c in inst.clients:
        libre = a[c] <= a[0] + 1e-6 and b[c] >= b[0] - 1e-6
        classes.setdefault(None if libre else float(a[c]), []).append(c)
    solution = []
    for groupe_creneau in classes.values():
        groupe_creneau.sort(key=lambda i: math.atan2(inst.coords[i][1] - y0, inst.coords[i][0] - x0))
        zone, charge = [], 0
        for c in groupe_creneau:
            if charge + inst.demandes[c] > inst.capacite:
                solution.extend(_ppv_groupe(inst, zone))
                zone, charge = [], 0
            zone.append(c)
            charge += inst.demandes[c]
        solution.extend(_ppv_groupe(inst, zone))
    return nettoyer(solution)
