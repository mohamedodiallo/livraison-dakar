"""Structures de données du problème de tournées (CVRP).

Conventions utilisées dans tout le projet :
- le nœud 0 est toujours le dépôt ; les clients sont numérotés 1..n ;
- une tournée est une liste de clients, SANS le dépôt (il est implicite au
  début et à la fin) : [3, 7, 1] signifie 0 -> 3 -> 7 -> 1 -> 0 ;
- une solution est une liste de tournées ;
- les coûts (distances ou temps) sont stockés dans une matrice numpy
  `cout[i][j]`, éventuellement asymétrique (sens uniques).
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np


@dataclass
class Instance:
    """Une instance de CVRP : un dépôt, des clients, une flotte homogène."""

    nom: str
    cout: np.ndarray                 # matrice (n+1) x (n+1), cout[0] = dépôt
    demandes: np.ndarray             # demande de chaque nœud, demandes[0] = 0
    capacite: int                    # capacité d'un véhicule
    nb_vehicules: int | None = None  # None = autant que nécessaire
    noms_noeuds: list[str] | None = None
    coords: np.ndarray | None = None  # (n+1) x 2, pour l'affichage
    unite: str = ""                  # "km", "min", "" (instances académiques)
    meta: dict = field(default_factory=dict)
    # --- Créneaux horaires (VRPTW), facultatifs -----------------------------
    fenetres: np.ndarray | None = None  # (n+1) x 2 : [ouverture, fermeture] ; ligne 0 = horaires du dépôt
    service: np.ndarray | None = None   # temps passé chez chaque client
    temps: np.ndarray | None = None     # matrice des temps de trajet (par défaut : cout)

    def __post_init__(self) -> None:
        self.cout = np.asarray(self.cout, dtype=float)
        self.demandes = np.asarray(self.demandes, dtype=int)
        n = len(self.demandes)
        if self.cout.shape != (n, n):
            raise ValueError(f"Matrice {self.cout.shape} incompatible avec {n} nœuds")
        if self.demandes[0] != 0:
            raise ValueError("Le dépôt (nœud 0) doit avoir une demande nulle")
        if self.fenetres is not None:
            self.fenetres = np.asarray(self.fenetres, dtype=float)
            if self.service is None:
                self.service = np.zeros(n)
            self.service = np.asarray(self.service, dtype=float)
            if self.temps is None:
                self.temps = self.cout
            self.temps = np.asarray(self.temps, dtype=float)
        if (self.demandes > self.capacite).any():
            i = int(np.argmax(self.demandes > self.capacite))
            raise ValueError(f"Le client {i} demande plus que la capacité d'un véhicule")

    @property
    def a_des_creneaux(self) -> bool:
        return self.fenetres is not None

    @property
    def nb_clients(self) -> int:
        return len(self.demandes) - 1

    @property
    def clients(self) -> range:
        return range(1, len(self.demandes))

    @property
    def nb_vehicules_min(self) -> int:
        """Borne inférieure triviale : demande totale / capacité, arrondie au-dessus."""
        return int(np.ceil(self.demandes.sum() / self.capacite))

    def nom_noeud(self, i: int) -> str:
        return self.noms_noeuds[i] if self.noms_noeuds else str(i)

    def avec_cout_fixe(self, cout_fixe: float) -> "Instance":
        """Copie de l'instance où chaque livreur mobilisé coûte `cout_fixe`
        (dans l'unité de la matrice, ex. 30 min). Astuce classique : chaque
        tournée quitte le dépôt une seule fois, donc ajouter le coût fixe aux
        arcs sortant du dépôt revient à payer cout_fixe par tournée, et tous
        les solveurs en tiennent compte sans modification."""
        cout = self.cout.copy()
        cout[0, 1:] += cout_fixe
        meta = dict(self.meta, cout_fixe=cout_fixe)
        temps = self.temps if self.temps is not None else (self.cout if self.fenetres is not None else None)
        return Instance(self.nom, cout, self.demandes, self.capacite, self.nb_vehicules,
                        self.noms_noeuds, self.coords, self.unite, meta,
                        self.fenetres, self.service, temps)


# ---------------------------------------------------------------------------
# Évaluation et vérification d'une solution
# ---------------------------------------------------------------------------

def cout_tournee(inst: Instance, tournee: list[int]) -> float:
    if not tournee:
        return 0.0
    c = inst.cout
    total = c[0, tournee[0]] + c[tournee[-1], 0]
    for a, b in zip(tournee, tournee[1:]):
        total += c[a, b]
    return float(total)


def cout_solution(inst: Instance, solution: list[list[int]]) -> float:
    return sum(cout_tournee(inst, t) for t in solution)


def charge(inst: Instance, tournee: list[int]) -> int:
    return int(inst.demandes[tournee].sum()) if tournee else 0


def horaires(inst: Instance, tournee: list[int], depart: float | None = None) -> tuple[list[float], float]:
    """Heures de passage chez chaque client (en attendant l'ouverture si on est
    en avance) et heure de retour au dépôt. Départ : ouverture du dépôt, ou
    `depart` si précisé."""
    T, a, s = inst.temps, inst.fenetres[:, 0], inst.service
    t, prec, arrivees = (a[0] if depart is None else depart), 0, []
    for j in tournee:
        t = max(a[j], t + s[prec] + T[prec, j])
        arrivees.append(float(t))
        prec = j
    retour = t + s[prec] + T[prec, 0] if tournee else a[0]
    return arrivees, float(retour)


def verifier(inst: Instance, solution: list[list[int]]) -> list[str]:
    """Retourne la liste des violations (vide si la solution est réalisable)."""
    erreurs = []
    vus = [c for t in solution for c in t]
    if sorted(vus) != list(inst.clients):
        manquants = set(inst.clients) - set(vus)
        doublons = {c for c in vus if vus.count(c) > 1}
        if manquants:
            erreurs.append(f"Clients non servis : {sorted(manquants)}")
        if doublons:
            erreurs.append(f"Clients servis plusieurs fois : {sorted(doublons)}")
        if 0 in vus:
            erreurs.append("Le dépôt apparaît à l'intérieur d'une tournée")
    for k, t in enumerate(solution):
        q = charge(inst, t)
        if q > inst.capacite:
            erreurs.append(f"Tournée {k + 1} : charge {q} > capacité {inst.capacite}")
    if inst.a_des_creneaux:
        b = inst.fenetres[:, 1]
        for k, t in enumerate(solution):
            arrivees, retour = horaires(inst, t)
            retards = [c for c, h in zip(t, arrivees) if h > b[c] + 1e-6]
            if retards:
                erreurs.append(f"Tournée {k + 1} : créneau dépassé pour {retards}")
            if retour > b[0] + 1e-6:
                erreurs.append(f"Tournée {k + 1} : retour au dépôt après sa fermeture")
    non_vides = [t for t in solution if t]
    if inst.nb_vehicules is not None and len(non_vides) > inst.nb_vehicules:
        erreurs.append(f"{len(non_vides)} tournées pour {inst.nb_vehicules} véhicules")
    return erreurs


def nettoyer(solution: list[list[int]]) -> list[list[int]]:
    """Retire les tournées vides."""
    return [list(t) for t in solution if t]


def decrire(inst: Instance, solution: list[list[int]]) -> str:
    """Texte lisible d'une solution (une ligne par tournée)."""
    lignes = []
    for k, t in enumerate(nettoyer(solution), 1):
        etapes = " -> ".join(inst.nom_noeud(i) for i in [0, *t, 0])
        lignes.append(
            f"Tournée {k} ({charge(inst, t)}/{inst.capacite}, "
            f"{cout_tournee(inst, t):.1f} {inst.unite}) : {etapes}"
        )
    lignes.append(f"Total : {cout_solution(inst, solution):.1f} {inst.unite}")
    return "\n".join(lignes)
