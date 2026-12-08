"""Réseau routier réel (OpenStreetMap) et calcul des matrices de trajets.

Étape 1 de la méthode : sur le graphe routier complet, on calcule par
Dijkstra le meilleur trajet entre chaque paire de lieux à visiter. Le résultat
(matrice de distances ou de temps) alimente ensuite les algorithmes de
tournées.

Les temps de trajet en voiture sont calibrés sur les temps habituels de Google
Maps (32 trajets, heure creuse et heure de pointe ; dossier calibrage/). Ceux de
la moto restent une hypothèse dérivée de la voiture. Tout est regroupé dans
VITESSES et FACTEUR_TRAFIC ; la vraie référence serait des traces GPS de livreurs.
"""

from __future__ import annotations

import pickle
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import connected_components, dijkstra
from scipy.spatial import cKDTree

# Emprise : Dakar, Pikine, Guédiawaye et Rufisque (lon_min, lat_min, lon_max, lat_max)
EMPRISE_DAKAR = (-17.55, 14.64, -17.20, 14.83)

# Vitesses de base (km/h) par type de route OSM. Les temps réels s'en déduisent
# par les facteurs calibrés de FACTEUR_TRAFIC ci-dessous.
VITESSES = {
    "moto": {
        "motorway": 70, "motorway_link": 40, "trunk": 45, "trunk_link": 30,
        "primary": 35, "primary_link": 25, "secondary": 30, "secondary_link": 25,
        "tertiary": 25, "tertiary_link": 20, "unclassified": 20, "residential": 20,
        "living_street": 10, "service": 12, "road": 20, "track": 10,
    },
    "voiture": {
        "motorway": 70, "motorway_link": 40, "trunk": 40, "trunk_link": 25,
        "primary": 30, "primary_link": 20, "secondary": 25, "secondary_link": 20,
        "tertiary": 22, "tertiary_link": 18, "unclassified": 18, "residential": 18,
        "living_street": 8, "service": 10, "road": 18, "track": 8,
    },
}
VITESSE_DEFAUT = 15

# Multiplicateur des temps de trajet selon la période et le TYPE de route
# (1 = hors pointe). En pointe, ce sont surtout les grands axes qui saturent
# (VDN, Corniche, autoroute à péage aux bretelles, routes de Rufisque...) :
# un détour par les rues de quartier peut alors devenir plus rapide. Un
# facteur unique ne changerait que l'échelle des temps, jamais les tournées.
# La moto se faufile : elle subit moins les embouteillages que la voiture.
_GRANDS_AXES = ("trunk", "trunk_link", "primary", "primary_link")
_AXES_MOYENS = ("secondary", "secondary_link", "tertiary", "tertiary_link")
_AUTOROUTE = ("motorway", "motorway_link")
#
# CALIBRAGE (décembre 2026, dossier calibrage/) : les facteurs « voiture » sont
# ajustés sur les temps « habituels » de Google Maps pour 32 trajets dans
# l'agglomération (2 à 30 km), un mardi à 14 h (creuse) et à 18 h 30 (pointe).
# Validation croisée en 4 plis : erreur relative médiane 9 % en creuse, 15 % en
# pointe. Le facteur « defaut » (rues de quartier) absorbe aussi les arrêts aux
# carrefours, d'où sa valeur élevée.
# Moto : Google ne donne pas de temps pour les deux-roues à Dakar. HYPOTHÈSE :
# hors pointe, mêmes facteurs que la voiture (la moto garde ses vitesses de base
# un peu plus élevées) ; en pointe, la moto ne subit que 45 % du ralentissement
# supplémentaire de la voiture, parce qu'elle remonte les files.
_CAL_VOITURE_CREUSE = {"autoroute": 1.51, "grands_axes": 1.09, "axes_moyens": 1.53, "defaut": 3.06}
_CAL_VOITURE_POINTE = {"autoroute": 5.20, "grands_axes": 1.35, "axes_moyens": 1.60, "defaut": 3.06}
_PART_POINTE_MOTO = 0.45
FACTEUR_TRAFIC = {
    "moto": {
        "nuit": {k: round(0.8 * v, 2) for k, v in _CAL_VOITURE_CREUSE.items()},
        "creuse": dict(_CAL_VOITURE_CREUSE),
        "pointe": {k: round(v + _PART_POINTE_MOTO * (_CAL_VOITURE_POINTE[k] - v), 2)
                   for k, v in _CAL_VOITURE_CREUSE.items()},
    },
    "voiture": {
        "nuit": {k: round(0.8 * v, 2) for k, v in _CAL_VOITURE_CREUSE.items()},
        "creuse": dict(_CAL_VOITURE_CREUSE),
        "pointe": dict(_CAL_VOITURE_POINTE),
    },
}


def _categorie(highway: str) -> str:
    if highway in _AUTOROUTE:
        return "autoroute"
    if highway in _GRANDS_AXES:
        return "grands_axes"
    if highway in _AXES_MOYENS:
        return "axes_moyens"
    return "defaut"


def _vitesse(highway: str, vehicule: str) -> float:
    if isinstance(highway, list):
        highway = highway[0]
    return VITESSES[vehicule].get(str(highway), VITESSE_DEFAUT)


@dataclass
class Reseau:
    """Graphe routier orienté, prêt pour Dijkstra."""

    lon: np.ndarray            # coordonnées des intersections
    lat: np.ndarray
    osm_ids: np.ndarray
    origine: np.ndarray        # arcs : origine, destination, longueur (m), vitesse (km/h)
    destination: np.ndarray
    longueur_m: np.ndarray
    vitesse: dict              # vehicule -> np.ndarray des vitesses par arc
    noms_rues: list
    type_route: np.ndarray     # valeur OSM « highway » de chaque arc

    @property
    def nb_noeuds(self) -> int:
        return len(self.lon)

    @property
    def nb_arcs(self) -> int:
        return len(self.origine)

    # ----- construction --------------------------------------------------
    @classmethod
    def depuis_osm(cls, fichier_pbf: str | Path, emprise=EMPRISE_DAKAR) -> "Reseau":
        import pyrosm

        osm = pyrosm.OSM(str(fichier_pbf), bounding_box=list(emprise))
        noeuds, aretes = osm.get_network(
            network_type="driving", nodes=True, extra_attributes=["junction"]
        )
        ids = noeuds["id"].to_numpy()
        index = {int(i): k for k, i in enumerate(ids)}

        u = aretes["u"].map(index).to_numpy()
        v = aretes["v"].map(index).to_numpy()
        longueur = aretes["length"].to_numpy(dtype=float)
        highway = aretes["highway"].tolist()
        sens = aretes["oneway"].fillna("no").astype(str).str.lower().to_numpy()
        if "junction" in aretes:
            rond_point = aretes["junction"].fillna("").astype(str).str.contains("roundabout").to_numpy()
            sens = np.where(rond_point & (sens == "no"), "yes", sens)
        noms = aretes["name"].fillna("").tolist() if "name" in aretes else [""] * len(u)

        ok = ~(np.isnan(u.astype(float)) | np.isnan(v.astype(float)))
        O, D, L, H, N = [], [], [], [], []
        for a, b, l, h, s, nm, garde in zip(u, v, longueur, highway, sens, noms, ok):
            if not garde:
                continue
            a, b = int(a), int(b)
            if s in ("-1", "reverse"):
                a, b = b, a
            h = h[0] if isinstance(h, list) else str(h)
            O.append(a); D.append(b); L.append(l); H.append(h); N.append(nm)
            if s not in ("yes", "true", "1", "-1", "reverse"):
                O.append(b); D.append(a); L.append(l); H.append(h); N.append(nm)

        vitesse = {veh: np.array([_vitesse(h, veh) for h in H], dtype=float) for veh in VITESSES}
        reseau = cls(
            lon=noeuds["lon"].to_numpy(dtype=float), lat=noeuds["lat"].to_numpy(dtype=float),
            osm_ids=ids, origine=np.array(O), destination=np.array(D),
            longueur_m=np.array(L), vitesse=vitesse, noms_rues=N, type_route=np.array(H),
        )
        return reseau.plus_grande_composante()

    def plus_grande_composante(self) -> "Reseau":
        """Ne garde que la plus grande composante fortement connexe : depuis
        n'importe quel point on peut aller partout et revenir."""
        g = csr_matrix((np.ones(self.nb_arcs), (self.origine, self.destination)),
                       shape=(self.nb_noeuds, self.nb_noeuds))
        _, etiquettes = connected_components(g, directed=True, connection="strong")
        principale = np.bincount(etiquettes).argmax()
        garde = etiquettes == principale
        nouvel_index = -np.ones(self.nb_noeuds, dtype=int)
        nouvel_index[garde] = np.arange(garde.sum())
        arcs = garde[self.origine] & garde[self.destination]
        return Reseau(
            lon=self.lon[garde], lat=self.lat[garde], osm_ids=self.osm_ids[garde],
            origine=nouvel_index[self.origine[arcs]], destination=nouvel_index[self.destination[arcs]],
            longueur_m=self.longueur_m[arcs],
            vitesse={k: v[arcs] for k, v in self.vitesse.items()},
            noms_rues=[n for n, a in zip(self.noms_rues, arcs) if a],
            type_route=self.type_route[arcs],
        )

    def sauver(self, chemin: str | Path) -> None:
        self._arbre = None
        with open(chemin, "wb") as f:
            pickle.dump(self, f)

    @staticmethod
    def charger(chemin: str | Path) -> "Reseau":
        with open(chemin, "rb") as f:
            return pickle.load(f)

    # ----- calculs ---------------------------------------------------------
    def _xy(self, lon, lat) -> np.ndarray:
        """Projection locale en mètres (suffisante à l'échelle d'une ville)."""
        lat0 = np.deg2rad(14.72)
        return np.column_stack([np.asarray(lon) * 111_320 * np.cos(lat0), np.asarray(lat) * 110_540])

    def noeud_le_plus_proche(self, lon, lat) -> tuple[np.ndarray, np.ndarray]:
        """Rattache des points GPS à l'intersection la plus proche.
        Retourne (indices des nœuds, distance de rattachement en mètres)."""
        if not hasattr(self, "_arbre") or self._arbre is None:
            self._arbre = cKDTree(self._xy(self.lon, self.lat))
        dist, idx = self._arbre.query(self._xy(np.atleast_1d(lon), np.atleast_1d(lat)))
        return idx, dist

    def _graphe(self, poids: np.ndarray) -> csr_matrix:
        # Si plusieurs arcs relient les mêmes nœuds, on garde le moins cher
        ordre = np.lexsort((poids, self.destination, self.origine))
        o, d, p = self.origine[ordre], self.destination[ordre], poids[ordre]
        premier = np.ones(len(o), dtype=bool)
        premier[1:] = (o[1:] != o[:-1]) | (d[1:] != d[:-1])
        return csr_matrix((p[premier], (o[premier], d[premier])), shape=(self.nb_noeuds, self.nb_noeuds))

    def poids(self, critere: str = "temps", vehicule: str = "moto", periode: str = "creuse") -> np.ndarray:
        if critere == "distance":
            return self.longueur_m / 1000.0                              # km
        minutes = self.longueur_m / 1000.0 / self.vitesse[vehicule] * 60.0
        facteurs = FACTEUR_TRAFIC[vehicule][periode]
        cats = ("autoroute", "grands_axes", "axes_moyens", "defaut")
        if getattr(self, "_codes_categorie", None) is None:
            code = {c: k for k, c in enumerate(cats)}
            self._codes_categorie = np.array([code[_categorie(h)] for h in self.type_route])
        f = np.array([facteurs.get(c, facteurs["defaut"]) for c in cats])
        return minutes * f[self._codes_categorie]                        # minutes

    def matrice(self, noeuds: np.ndarray, critere: str = "temps", vehicule: str = "moto",
                periode: str = "creuse", avec_chemins: bool = False):
        """Matrice des meilleurs trajets entre les nœuds donnés (Dijkstra
        lancé depuis chaque nœud). Si avec_chemins, renvoie aussi les
        prédécesseurs pour reconstruire les itinéraires détaillés."""
        g = self._graphe(self.poids(critere, vehicule, periode))
        noeuds = np.asarray(noeuds)
        if avec_chemins:
            dist, pred = dijkstra(g, directed=True, indices=noeuds, return_predecessors=True)
            return dist[:, noeuds], pred
        dist = dijkstra(g, directed=True, indices=noeuds)
        return dist[:, noeuds]

    @staticmethod
    def chemin(pred: np.ndarray, ligne_source: int, cible: int) -> list[int]:
        """Reconstruit la suite d'intersections d'un trajet (sortie de Dijkstra)."""
        chemin, k = [], cible
        while k >= 0:
            chemin.append(int(k))
            k = pred[ligne_source, k]
        return chemin[::-1]
