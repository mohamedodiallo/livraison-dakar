"""Équité entre livreurs : répartir les tournées pour que personne ne porte
toute la journée.

Les tournées (qui livre quoi, dans quel ordre) sont déjà calculées. Il reste
à dire QUEL livreur fait QUELLE tournée. La règle gloutonne « au premier
livreur libre » utilise le moins de livreurs possible, mais elle charge le
premier : sur la journée de démonstration, un livreur fait 3 tournées
(6 h 25 de route) et un autre une seule (1 h 20).

Modèle (programme linéaire en nombres entiers, K livreurs, T tournées) :

    x[t,k] = 1 si la tournée t est confiée au livreur k
    W      = charge du livreur le plus chargé

    min W
    s.c.  somme_k x[t,k] = 1                     chaque tournée a un livreur
          somme_t d_t x[t,k] <= W                W majore chaque charge
          avec créneaux : les tournées qui se chevauchent (rechargement
          compris) ne vont pas au même livreur. Le graphe des chevauchements
          est un graphe d'intervalles : il suffit d'une contrainte
          « au plus une tournée » par clique maximale, et ces cliques sont
          les tournées en cours au départ de chaque tournée.
          sans créneaux : la journée de chaque livreur (tournées +
          rechargements) tient dans la durée légale.

Puis, avec créneaux, à charge maximale égale (W <= W* + 0,5 min), on
minimise la somme des amplitudes (premier départ -> dernier retour) pour
éviter les journées coupées en deux sans raison.

Le nombre de livreurs reste celui de la règle gloutonne (minimal avec
créneaux) et le temps de travail total ne change pas.
"""

from __future__ import annotations

import numpy as np

from .instance import Instance, nettoyer

TOLERANCE_MIN = 0.5


def _milp(c, A, lb, ub, integralite, bornes, temps_max_s):
    from scipy.optimize import Bounds, LinearConstraint, milp
    res = milp(c=c, constraints=LinearConstraint(A, lb, ub), integrality=integralite,
               bounds=Bounds(*bornes), options={"time_limit": temps_max_s, "presolve": True})
    return res.x if res.x is not None else None


def repartir(d, intervalles, K: int, journee_min: float, rechargement_min: float,
             temps_max_s: float = 5.0, horizon: float = 1440.0):
    """Cœur du modèle, sans dépendance à l'instance.

    d          : durées des tournées (minutes) ;
    intervalles: [(départ, retour)] si créneaux (tournées à heure fixe), sinon None ;
    K          : nombre de livreurs.
    Renvoie la liste, pour chaque tournée, du livreur choisi (0..K-1), ou None
    si le solveur n'a rien trouvé dans le temps imparti.
    """
    d = np.asarray(d, dtype=float)
    T = len(d)
    creneaux = intervalles is not None
    nx = T * K
    X = lambda t, k: t * K + k  # noqa: E731
    lignes, lb, ub = [], [], []

    def ajouter(coefs: dict, bas: float, haut: float, n: int):
        ligne = np.zeros(n)
        for j, v in coefs.items():
            ligne[j] = v
        lignes.append(ligne)
        lb.append(bas)
        ub.append(haut)

    n1 = nx + 1  # + W
    for t in range(T):
        ajouter({X(t, k): 1 for k in range(K)}, 1, 1, n1)
    for k in range(K):
        ajouter({**{X(t, k): d[t] for t in range(T)}, nx: -1}, -np.inf, 0, n1)
    if creneaux:
        fins = [r + rechargement_min for _, r in intervalles]
        vues = set()
        for u in range(T):
            p = intervalles[u][0]
            cl = tuple(t for t in range(T) if intervalles[t][0] <= p < fins[t])
            if len(cl) > 1 and cl not in vues:
                vues.add(cl)
                for k in range(K):
                    ajouter({X(t, k): 1 for t in cl}, -np.inf, 1, n1)
    else:
        plafond = max(journee_min, float(d.max()))
        for k in range(K):
            ajouter({X(t, k): d[t] + rechargement_min for t in range(T)}, -np.inf,
                    plafond + rechargement_min, n1)
            ajouter({X(t, k): 1 for t in range(T)}, 1, np.inf, n1)
    # symétrie : la première tournée va au livreur 0
    ajouter({X(0, 0): 1}, 1, 1, n1)

    c = np.zeros(n1)
    c[nx] = 1
    x = _milp(c, np.array(lignes), lb, ub, np.r_[np.ones(nx), 0],
              (np.zeros(n1), np.r_[np.ones(nx), np.inf]), temps_max_s)
    if x is None:
        return None
    W = x[nx]

    if creneaux:
        # Étape 2 : à charge maximale fixée, minimiser la somme des amplitudes.
        n2 = nx + 2 * K                     # x, puis debut_k, fin_k
        D = lambda k: nx + k                # noqa: E731
        F = lambda k: nx + K + k            # noqa: E731
        base = min(a for a, _ in intervalles)
        M = max(r for _, r in intervalles) - base + 1.0
        anciennes = list(zip(lignes, lb, ub))
        lignes, lb, ub = [], [], []
        for ligne, bas, haut in anciennes:
            nouvelle = np.zeros(n2)
            nouvelle[:nx] = ligne[:nx]
            lignes.append(nouvelle)
            if ligne[nx] != 0:              # contrainte de charge : W remplacé par sa valeur
                lb.append(-np.inf)
                ub.append(W + TOLERANCE_MIN)
            else:
                lb.append(bas)
                ub.append(haut)
        for t in range(T):
            a, r = intervalles[t][0] - base, intervalles[t][1] - base
            for k in range(K):
                # debut_k <= depart_t + M (1 - x)   et   fin_k >= retour_t - M (1 - x)
                ajouter({D(k): 1, X(t, k): M}, -np.inf, a + M, n2)
                ajouter({F(k): 1, X(t, k): -M}, r - M, np.inf, n2)
        for k in range(K):
            ajouter({F(k): 1, D(k): -1}, 0, np.inf, n2)
        x2 = _milp(np.r_[np.zeros(nx), -np.ones(K), np.ones(K)], np.array(lignes), lb, ub,
                   np.r_[np.ones(nx), np.zeros(2 * K)],
                   (np.zeros(n2), np.r_[np.ones(nx), np.full(2 * K, M)]), temps_max_s)
        if x2 is not None:
            x = x2
    affect = np.round(np.asarray(x[:nx])).reshape(T, K)
    return [int(np.argmax(affect[t])) for t in range(T)]


def equilibrer_livreurs(inst: Instance, glouton: list, journee_min: float, service_min: float,
                        rechargement_min: float, temps_max_s: float = 5.0, K: int | None = None) -> list:
    """Renvoie une répartition au moins aussi équitable que `glouton`
    (mêmes tournées). K : livreurs à utiliser au plus (par défaut, autant que
    `glouton`) ; s'il dépasse le nombre de tournées, il est ramené à celui-ci."""
    from .planning import Livreur, duree_tournee, intervalle_tournee

    tournees = [t for l in glouton for t in l.tournees]
    K = min(max(K or 0, len(glouton)), len(tournees))
    if K < 2:
        return glouton
    creneaux = inst.a_des_creneaux
    if creneaux:
        inter = [intervalle_tournee(inst, t) for t in tournees]
        ordre = sorted(range(len(tournees)), key=lambda i: inter[i][0])
        tournees = [tournees[i] for i in ordre]
        inter = [inter[i] for i in ordre]
        d = [r - a for a, r in inter]
    else:
        inter = None
        d = [duree_tournee(inst, t, service_min) for t in tournees]
    choix = repartir(d, inter, K, journee_min, rechargement_min, temps_max_s)
    if choix is None:
        return glouton

    livreurs = []
    for k in range(K):
        mes = [t for t, kk in enumerate(choix) if kk == k]
        if not mes:
            continue
        trav = float(sum(d[t] for t in mes))
        if creneaux:
            hor = [inter[t] for t in mes]
            livreurs.append(Livreur([tournees[t] for t in mes], hor[-1][1] - hor[0][0], hor, trav))
        else:
            mes.sort(key=lambda t: -d[t])
            livreurs.append(Livreur([tournees[t] for t in mes],
                                    trav + rechargement_min * (len(mes) - 1), None, trav))
    livreurs.sort(key=(lambda l: l.horaires[0][0]) if creneaux else (lambda l: -l.travail))

    if verifier_affectation(inst, livreurs, [t for l in glouton for t in l.tournees],
                            journee_min, service_min, rechargement_min):
        return glouton                       # garde-fou : ne jamais rendre une répartition fausse
    cle = lambda ls: (round(max(l.travail for l in ls), 6), sum(l.duree for l in ls))  # noqa: E731
    return livreurs if cle(livreurs) <= cle(glouton) else glouton


def verifier_affectation(inst: Instance, livreurs: list, solution: list[list[int]],
                         journee_min: float, service_min: float, rechargement_min: float) -> list[str]:
    """Liste des erreurs d'une répartition (vide si correcte), vérifiée sans
    réutiliser le modèle : chaque tournée exactement une fois ; avec créneaux,
    pas de chevauchement chez un même livreur (rechargement compris) ; sans
    créneaux, journée respectée."""
    from .planning import duree_tournee, intervalle_tournee

    erreurs = []
    attendu = sorted(tuple(t) for t in nettoyer(solution))
    obtenu = sorted(tuple(t) for l in livreurs for t in l.tournees)
    if attendu != obtenu:
        erreurs.append("les tournées ne sont pas toutes affectées exactement une fois")
    for n, l in enumerate(livreurs):
        if inst.a_des_creneaux:
            hor = sorted(intervalle_tournee(inst, t) for t in l.tournees)
            for (a1, r1), (a2, _) in zip(hor, hor[1:]):
                if a2 < r1 + rechargement_min - 1e-6:
                    erreurs.append(f"livreur {n} : tournées qui se chevauchent")
        else:
            total = sum(duree_tournee(inst, t, service_min) for t in l.tournees) \
                + rechargement_min * (len(l.tournees) - 1)
            if total > journee_min + 1e-6 and len(l.tournees) > 1:
                erreurs.append(f"livreur {n} : journée de {total:.0f} min > {journee_min:.0f}")
    return erreurs
