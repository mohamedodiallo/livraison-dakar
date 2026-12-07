"""Amélioration de solutions : recherche locale + métaheuristique.

1. Recherche locale (descente) sur quatre voisinages classiques :
   - 2-opt intra-tournée : inverser un morceau de tournée ;
   - relocate : déplacer un client dans une autre position / tournée ;
   - swap : échanger deux clients de tournées différentes ;
   - 2-opt* : échanger les « queues » de deux tournées.
   Pour rester rapide, on ne teste que les mouvements qui rapprochent un
   client de l'un de ses k plus proches voisins (voisinage granulaire,
   Toth & Vigo 2003).

2. Ruine et reconstruction (inspirée de SISR, Christiaens & Vanden Berghe
   2020) : on retire un groupe de clients géographiquement proches, on les
   réinsère au meilleur endroit, on améliore par recherche locale, et on
   accepte la nouvelle solution selon un critère de recuit simulé. On garde
   la meilleure solution rencontrée.

Si le nombre de véhicules est limité, chaque tournée au-delà de la limite
coûte une forte pénalité : la recherche est poussée vers des solutions
respectant la flotte.
"""

from __future__ import annotations

import math
import random
import time

import numpy as np

from ..instance import Instance, nettoyer

EPS = 1e-9


class _Etat:
    """Solution en cours de modification + structures d'accès rapide."""

    def __init__(self, inst: Instance, solution: list[list[int]], nb_voisins: int = 20):
        self.inst = inst
        self.c = inst.cout.tolist()
        self.q = inst.demandes.tolist()
        self.Q = inst.capacite
        self.K = inst.nb_vehicules
        self.sym = bool(np.allclose(inst.cout, inst.cout.T))
        self.P = 10.0 * float(inst.cout.max())  # pénalité par tournée en trop

        n = len(self.q)
        d = np.minimum(inst.cout, inst.cout.T).astype(float)
        np.fill_diagonal(d, np.inf)
        d[:, 0] = np.inf
        ordre = np.argsort(d, axis=1)
        self.proches = [[]] + [ordre[i, : n - 2].tolist() for i in range(1, n)]
        k = min(nb_voisins, n - 2)
        self.voisins = [[]] + [ordre[i, :k].tolist() for i in range(1, n)]

        # Créneaux horaires (VRPTW) : chaque mouvement candidat est vérifié
        self.tw = inst.a_des_creneaux
        self.mode_duree = False
        if self.tw:
            self.T = inst.temps.tolist()
            self.a = inst.fenetres[:, 0].tolist()
            self.b = inst.fenetres[:, 1].tolist()
            self.s = inst.service.tolist()
        # Objectif « durée » : on minimise le temps de travail (trajets + livraisons
        # + attentes), et non plus la seule somme des trajets.
        self.mode_duree = self.tw and inst.meta.get("objectif") == "duree"

        self.routes: list[list[int]] = [list(t) for t in solution if t]
        self.recalculer()

    # ----- outils ---------------------------------------------------------
    def recalculer(self) -> None:
        self.routes = [r for r in self.routes if r]
        self.charges = [sum(self.q[i] for i in r) for r in self.routes]
        self.couts = [self.cout_route(r) for r in self.routes] if self.mode_duree else []
        self.route_de = [-1] * len(self.q)
        self.indice = [-1] * len(self.q)
        for k, r in enumerate(self.routes):
            for idx, i in enumerate(r):
                self.route_de[i] = k
                self.indice[i] = idx

    def _maj_routes(self, *ks: int) -> None:
        for k in ks:
            r = self.routes[k]
            self.charges[k] = sum(self.q[i] for i in r)
            if self.mode_duree:
                self.couts[k] = self.cout_route(r)
            for idx, i in enumerate(r):
                self.route_de[i] = k
                self.indice[i] = idx
        if any(not self.routes[k] for k in ks):
            self.recalculer()

    def ok(self, r: list[int]) -> bool:
        """Vrai si la tournée respecte les créneaux (toujours vrai sans créneaux)."""
        if not self.tw:
            return True
        T, a, b, s = self.T, self.a, self.b, self.s
        t, prec = a[0], 0
        for j in r:
            t = t + s[prec] + T[prec][j]
            if t < a[j]:
                t = a[j]
            elif t > b[j]:
                return False
            prec = j
        return t + s[prec] + T[prec][0] <= b[0]

    def duree(self, r: list[int]) -> float:
        """Durée de la tournée (trajets + livraisons + attentes), départ du
        dépôt le plus tard possible sans retarder le retour ; inf si un
        créneau est dépassé."""
        if not r:
            return 0.0
        T, a, b, s = self.T, self.a, self.b, self.s
        t, prec, attente, marge = a[0], 0, 0.0, math.inf
        for j in r:
            arrivee = t + s[prec] + T[prec][j]
            if arrivee > b[j]:
                return math.inf
            if arrivee < a[j]:
                attente += a[j] - arrivee
                t = a[j]
            else:
                t = arrivee
            m = attente + b[j] - t
            if m < marge:
                marge = m
            prec = j
        retour = t + s[prec] + T[prec][0]
        if retour > b[0]:
            return math.inf
        marge = min(marge, attente + b[0] - retour)
        return retour - a[0] - max(0.0, min(marge, attente))

    def cout_route(self, r: list[int]) -> float:
        if self.mode_duree:
            return self.duree(r)
        if not r:
            return 0.0
        c = self.c
        s = c[0][r[0]] + c[r[-1]][0]
        for a, b in zip(r, r[1:]):
            s += c[a][b]
        return s

    def exces(self, nb_routes: int | None = None) -> int:
        if self.K is None:
            return 0
        nb = len(self.routes) if nb_routes is None else nb_routes
        return max(0, nb - self.K)

    def objectif(self) -> float:
        return sum(self.cout_route(r) for r in self.routes) + self.P * self.exces()

    def peut_ouvrir(self) -> bool:
        return self.K is None or len(self.routes) < self.K

    def bonus_fermeture(self) -> float:
        """Gain (pénalité évitée) si une tournée disparaît."""
        return self.P if self.exces() > 0 else 0.0

    def pred(self, i: int) -> int:
        r, k = self.routes[self.route_de[i]], self.indice[i]
        return r[k - 1] if k > 0 else 0

    def succ(self, i: int) -> int:
        r, k = self.routes[self.route_de[i]], self.indice[i]
        return r[k + 1] if k + 1 < len(r) else 0

    # ----- voisinages -----------------------------------------------------
    def two_opt_intra(self, k: int) -> bool:
        r, c = self.routes[k], self.c
        L = len(r)
        if L < 3:
            return False
        meilleur, best = -EPS, None
        base = None if self.sym else self.cout_route(r)
        for i in range(L - 1):
            a = r[i - 1] if i > 0 else 0
            for j in range(i + 1, L):
                b = r[j + 1] if j + 1 < L else 0
                if self.sym:
                    delta = c[a][r[j]] + c[r[i]][b] - c[a][r[i]] - c[r[j]][b]
                else:
                    nr = r[:i] + r[i : j + 1][::-1] + r[j + 1 :]
                    delta = self.cout_route(nr) - base
                if delta < meilleur and (not self.tw or self.ok(r[:i] + r[i : j + 1][::-1] + r[j + 1 :])):
                    meilleur, best = delta, (i, j)
        if best is None:
            return False
        i, j = best
        r[i : j + 1] = r[i : j + 1][::-1]
        self._maj_routes(k)
        return True

    def relocate(self, u: int) -> bool:
        c, q = self.c, self.q
        ku, iu = self.route_de[u], self.indice[u]
        ru = self.routes[ku]
        p, s = self.pred(u), self.succ(u)
        gain = c[p][u] + c[u][s] - c[p][s]
        if len(ru) == 1:
            gain += self.bonus_fermeture()
        meilleur, best = -EPS, None

        for v in self.voisins[u]:
            kv = self.route_de[v]
            if kv == ku:
                continue
            if self.charges[kv] + q[u] > self.Q:
                continue
            iv = self.indice[v]
            pv, sv = self.pred(v), self.succ(v)
            rv = self.routes[kv]
            d1 = c[pv][u] + c[u][v] - c[pv][v] - gain   # avant v
            if d1 < meilleur and (not self.tw or self.ok(rv[:iv] + [u] + rv[iv:])):
                meilleur, best = d1, (kv, iv)
            d2 = c[v][u] + c[u][sv] - c[v][sv] - gain   # après v
            if d2 < meilleur and (not self.tw or self.ok(rv[:iv + 1] + [u] + rv[iv + 1:])):
                meilleur, best = d2, (kv, iv + 1)

        if len(ru) > 1 and self.peut_ouvrir():
            d = c[0][u] + c[u][0] - gain
            if d < meilleur and self.ok([u]):
                meilleur, best = d, ("nouvelle", 0)

        # Déplacement à l'intérieur de la même tournée (or-opt d'un client)
        if len(ru) > 2:
            base = self.cout_route(ru)
            reste = ru[:iu] + ru[iu + 1 :]
            for pos in range(len(reste) + 1):
                if pos == iu:
                    continue
                nr = reste[:pos] + [u] + reste[pos:]
                d = self.cout_route(nr) - base
                if d < meilleur and self.ok(nr):
                    meilleur, best = d, ("intra", pos)

        if best is None:
            return False
        kv, pos = best
        if kv == "intra":
            del ru[iu]
            ru.insert(pos, u)
            self._maj_routes(ku)
            return True
        del ru[iu]
        if kv == "nouvelle":
            self.routes.append([u])
            self.charges.append(0)
            self._maj_routes(ku, len(self.routes) - 1)
        else:
            self.routes[kv].insert(pos, u)
            self._maj_routes(ku, kv)
        return True

    def swap(self, u: int) -> bool:
        c, q = self.c, self.q
        ku = self.route_de[u]
        pu, su = self.pred(u), self.succ(u)
        meilleur, best = -EPS, None
        for v in self.voisins[u]:
            kv = self.route_de[v]
            if kv == ku:
                continue
            if self.charges[ku] - q[u] + q[v] > self.Q or self.charges[kv] - q[v] + q[u] > self.Q:
                continue
            pv, sv = self.pred(v), self.succ(v)
            delta = (c[pu][v] + c[v][su] - c[pu][u] - c[u][su]
                     + c[pv][u] + c[u][sv] - c[pv][v] - c[v][sv])
            if delta < meilleur and self.tw:
                iu_, iv_ = self.indice[u], self.indice[v]
                r1, r2 = list(self.routes[ku]), list(self.routes[kv])
                r1[iu_], r2[iv_] = v, u
                if not (self.ok(r1) and self.ok(r2)):
                    continue
            if delta < meilleur:
                meilleur, best = delta, v
        if best is None:
            return False
        v = best
        kv, iu, iv = self.route_de[v], self.indice[u], self.indice[v]
        self.routes[ku][iu], self.routes[kv][iv] = v, u
        self._maj_routes(ku, kv)
        return True

    def two_opt_star(self, u: int) -> bool:
        c, q = self.c, self.q
        ku, iu = self.route_de[u], self.indice[u]
        ru = self.routes[ku]
        su = self.succ(u)
        tete_u = sum(q[i] for i in ru[: iu + 1])
        meilleur, best = -EPS, None
        for v in self.voisins[u]:
            kv, iv = self.route_de[v], self.indice[v]
            if kv == ku:
                continue
            rv = self.routes[kv]
            pv, sv = self.pred(v), self.succ(v)
            tete_v_avant = sum(q[i] for i in rv[:iv])  # rv[:iv], v exclu

            # (a) u suivi de v :  ru[:iu+1] + rv[iv:]   et   rv[:iv] + ru[iu+1:]
            ch1 = tete_u + (self.charges[kv] - tete_v_avant)
            ch2 = tete_v_avant + (self.charges[ku] - tete_u)
            if ch1 <= self.Q and ch2 <= self.Q:
                delta = c[u][v] + c[pv][su] - c[u][su] - c[pv][v]
                if iv == 0 and su == 0:
                    delta -= self.bonus_fermeture()
                if delta < meilleur and (not self.tw or (self.ok(ru[: iu + 1] + rv[iv:])
                                                         and self.ok(rv[:iv] + ru[iu + 1:]))):
                    meilleur, best = delta, ("a", v)

            # (b) symétrique seulement : u relié à v en retournant des morceaux
            #     ru[:iu+1] + reversed(rv[:iv+1])  et  reversed(ru[iu+1:]) + rv[iv+1:]
            if self.sym:
                tete_v = tete_v_avant + q[v]
                ch1 = tete_u + tete_v
                ch2 = (self.charges[ku] - tete_u) + (self.charges[kv] - tete_v)
                if ch1 <= self.Q and ch2 <= self.Q:
                    delta = c[u][v] + c[su][sv] - c[u][su] - c[v][sv]
                    if su == 0 and sv == 0:
                        delta -= self.bonus_fermeture()
                    if delta < meilleur and (not self.tw or (
                            self.ok(ru[: iu + 1] + rv[: iv + 1][::-1])
                            and self.ok(ru[iu + 1:][::-1] + rv[iv + 1:]))):
                        meilleur, best = delta, ("b", v)
        if best is None:
            return False
        typ, v = best
        kv, iv = self.route_de[v], self.indice[v]
        rv = self.routes[kv]
        if typ == "a":
            n1, n2 = ru[: iu + 1] + rv[iv:], rv[:iv] + ru[iu + 1 :]
        else:
            n1, n2 = ru[: iu + 1] + rv[: iv + 1][::-1], ru[iu + 1 :][::-1] + rv[iv + 1 :]
        self.routes[ku], self.routes[kv] = n1, n2
        self._maj_routes(ku, kv)
        return True

    # ----- voisinages en mode « durée » : deltas calculés exactement ----------
    def _delta(self, anciennes: list[int], nouvelles: list[list[int]]) -> float:
        d = sum(self.duree(r) for r in nouvelles) - sum(self.couts[k] for k in anciennes)
        fermees = sum(1 for r in nouvelles if not r)
        if fermees and self.exces() > 0:
            d -= self.P * min(fermees, self.exces())
        return d

    def mouvement_duree(self, u: int) -> bool:
        ku, iu = self.route_de[u], self.indice[u]
        ru = self.routes[ku]
        reste = ru[:iu] + ru[iu + 1:]
        meilleur, best = -EPS, None
        # déplacement dans la même tournée
        for pos in range(len(reste) + 1):
            if pos != iu:
                nr = reste[:pos] + [u] + reste[pos:]
                d = self._delta([ku], [nr])
                if d < meilleur:
                    meilleur, best = d, {ku: nr}
        # nouvelle tournée
        if len(ru) > 1 and self.peut_ouvrir():
            d = self._delta([ku], [reste, [u]]) 
            if d < meilleur:
                meilleur, best = d, {ku: reste, "nouvelle": [u]}
        q = self.q
        for v in self.voisins[u]:
            kv, iv = self.route_de[v], self.indice[v]
            if kv == ku:
                continue
            rv = self.routes[kv]
            # relocate : avant ou après v
            if self.charges[kv] + q[u] <= self.Q:
                for pos in (iv, iv + 1):
                    nv = rv[:pos] + [u] + rv[pos:]
                    d = self._delta([ku, kv], [reste, nv])
                    if d < meilleur:
                        meilleur, best = d, {ku: reste, kv: nv}
            # swap
            if (self.charges[ku] - q[u] + q[v] <= self.Q
                    and self.charges[kv] - q[v] + q[u] <= self.Q):
                n1, n2 = list(ru), list(rv)
                n1[iu], n2[iv] = v, u
                d = self._delta([ku, kv], [n1, n2])
                if d < meilleur:
                    meilleur, best = d, {ku: n1, kv: n2}
            # 2-opt* : u suivi de v
            n1, n2 = ru[: iu + 1] + rv[iv:], rv[:iv] + ru[iu + 1:]
            if (sum(q[i] for i in n1) <= self.Q and sum(q[i] for i in n2) <= self.Q):
                d = self._delta([ku, kv], [n1, n2])
                if d < meilleur:
                    meilleur, best = d, {ku: n1, kv: n2}
        if best is None:
            return False
        nouvelle = best.pop("nouvelle", None)
        for k, r in best.items():
            self.routes[k] = r
        ks = list(best)
        if nouvelle is not None:
            self.routes.append(nouvelle)
            self.charges.append(0)
            self.couts.append(0.0)
            ks.append(len(self.routes) - 1)
        self._maj_routes(*ks)
        return True

    def two_opt_intra_duree(self, k: int) -> bool:
        r = self.routes[k]
        meilleur, best = -EPS, None
        for i in range(len(r) - 1):
            for j in range(i + 1, len(r)):
                nr = r[:i] + r[i: j + 1][::-1] + r[j + 1:]
                d = self.duree(nr) - self.couts[k]
                if d < meilleur:
                    meilleur, best = d, nr
        if best is None:
            return False
        self.routes[k] = best
        self._maj_routes(k)
        return True

    def descente(self, rng: random.Random | None = None) -> None:
        """Applique les mouvements améliorants jusqu'à un optimum local."""
        rng = rng or random.Random(0)
        clients = list(self.inst.clients)
        ameliore = True
        if self.mode_duree:
            while ameliore:
                ameliore = False
                for k in range(len(self.routes)):
                    while k < len(self.routes) and self.two_opt_intra_duree(k):
                        ameliore = True
                rng.shuffle(clients)
                for u in clients:
                    if self.mouvement_duree(u):
                        ameliore = True
            return
        while ameliore:
            ameliore = False
            for k in range(len(self.routes)):
                while k < len(self.routes) and self.two_opt_intra(k):
                    ameliore = True
            rng.shuffle(clients)
            for u in clients:
                if self.relocate(u) or self.swap(u) or self.two_opt_star(u):
                    ameliore = True

    # ----- ruine et reconstruction ---------------------------------------
    def ruiner(self, rng: random.Random, nb_moyen: int, long_max: int) -> list[int]:
        """Retire des « chaînes » de clients consécutifs dans les tournées
        proches d'un client graine (retrait géographiquement cohérent)."""
        n = len(self.q) - 1
        cible = max(1, min(n - 1, int(rng.uniform(1, 2 * nb_moyen))))
        graine = rng.randint(1, n)
        retires, touchees = [], set()
        for v in [graine] + self.proches[graine]:
            if len(retires) >= cible:
                break
            k = self.route_de[v]
            if k < 0 or k in touchees:
                continue
            touchees.add(k)
            r = self.routes[k]
            L = rng.randint(1, min(len(r), long_max))
            iv = self.indice[v]
            debut = rng.randint(max(0, iv - L + 1), min(iv, len(r) - L))
            chaine = r[debut : debut + L]
            del r[debut : debut + L]
            retires.extend(chaine)
            for i in chaine:
                self.route_de[i] = -1
        # Avec créneaux, retirer un client ne retarde normalement personne (inégalité
        # triangulaire des temps). Par sécurité, une tournée devenue infaisable
        # (temps arrondis...) est vidée et ses clients seront réinsérés.
        if self.tw:
            for k in touchees:
                if self.routes[k] and not self.ok(self.routes[k]):
                    retires.extend(self.routes[k])
                    self.routes[k] = []
        self.recalculer()
        return retires

    def reconstruire(self, rng: random.Random, retires: list[int], clignement: float = 0.01) -> None:
        """Réinsère chaque client au meilleur endroit réalisable."""
        c, q = self.c, self.q
        mode = rng.random()
        if mode < 0.4:
            rng.shuffle(retires)
        elif mode < 0.7:
            retires.sort(key=lambda i: -q[i])
        elif mode < 0.9:
            retires.sort(key=lambda i: -c[0][i])
        else:
            retires.sort(key=lambda i: c[0][i])
        for u in retires:
            meilleur, best = math.inf, None
            if self.mode_duree:
                for k, r in enumerate(self.routes):
                    if self.charges[k] + q[u] > self.Q:
                        continue
                    base = self.cout_route(r)
                    for pos in range(len(r) + 1):
                        if rng.random() >= clignement:
                            d = self.duree(r[:pos] + [u] + r[pos:]) - base
                            if d < meilleur:
                                meilleur, best = d, (k, pos)
                seul = self.duree([u])
                if best is None or (self.peut_ouvrir() and seul < meilleur):
                    self.routes.append([u])
                    self.charges.append(q[u])
                    continue
                k, pos = best
                self.routes[k].insert(pos, u)
                self.charges[k] += q[u]
                continue
            for k, r in enumerate(self.routes):
                if self.charges[k] + q[u] > self.Q:
                    continue
                prec = 0
                for pos in range(len(r) + 1):
                    suiv = r[pos] if pos < len(r) else 0
                    if rng.random() >= clignement:
                        d = c[prec][u] + c[u][suiv] - c[prec][suiv]
                        if d < meilleur and (not self.tw or self.ok(r[:pos] + [u] + r[pos:])):
                            meilleur, best = d, (k, pos)
                    prec = suiv
            # Nouvelle tournée si c'est moins cher et autorisé, ou si aucune
            # place n'existe (la tournée en trop sera alors pénalisée).
            if best is None or (self.peut_ouvrir() and c[0][u] + c[u][0] < meilleur):
                self.routes.append([u])
                self.charges.append(q[u])
                continue
            k, pos = best
            self.routes[k].insert(pos, u)
            self.charges[k] += q[u]
        self.recalculer()


def descente(inst: Instance, solution: list[list[int]], graine: int = 0) -> list[list[int]]:
    """Recherche locale seule : optimum local à partir d'une solution."""
    e = _Etat(inst, solution)
    e.descente(random.Random(graine))
    return nettoyer(e.routes)


def ruine_reconstruction(
    inst: Instance,
    solution: list[list[int]],
    duree: float = 10.0,
    graine: int = 0,
    nb_moyen_retrait: int | None = None,
    long_max_chaine: int | None = None,
    temperature_initiale: float = 0.004,
    temperature_finale: float = 0.00004,
    historique: list | None = None,
) -> list[list[int]]:
    """Métaheuristique : ruine et reconstruction + recuit simulé.

    `duree` est le temps de calcul en secondes. Les températures sont
    exprimées en fraction du coût de la solution de départ. Par défaut, la
    taille des destructions s'adapte à la longueur moyenne des tournées :
    10 clients au moins, davantage quand les tournées sont longues
    (sinon on ne casse jamais assez une tournée de 30 clients).
    """
    rng = random.Random(graine)
    courant = _Etat(inst, solution)
    courant.descente(rng)
    longueur_moy = inst.nb_clients / max(1, len(courant.routes))
    if long_max_chaine is None:
        long_max_chaine = max(10, round(longueur_moy))
    if nb_moyen_retrait is None:
        nb_moyen_retrait = max(10, round(0.75 * longueur_moy))
    obj_courant = courant.objectif()
    meilleur_routes, meilleur_obj = [list(r) for r in courant.routes], obj_courant
    T0 = temperature_initiale * obj_courant
    Tf = temperature_finale * obj_courant

    debut = time.perf_counter()
    iteration = 0
    while True:
        ecoule = time.perf_counter() - debut
        if ecoule >= duree:
            break
        T = T0 * (Tf / T0) ** (ecoule / duree)
        iteration += 1

        essai = _Etat.__new__(_Etat)
        essai.__dict__.update(courant.__dict__)
        essai.routes = [list(r) for r in courant.routes]
        essai.recalculer()

        retires = essai.ruiner(rng, nb_moyen_retrait, long_max_chaine)
        essai.reconstruire(rng, retires)
        essai.descente(rng)
        obj = essai.objectif()

        if obj < obj_courant - T * math.log(rng.random()):
            courant, obj_courant = essai, obj
        if obj < meilleur_obj - EPS:
            meilleur_routes, meilleur_obj = [list(r) for r in essai.routes], obj
            if historique is not None:
                historique.append((time.perf_counter() - debut, iteration, obj))

    return nettoyer(meilleur_routes)
