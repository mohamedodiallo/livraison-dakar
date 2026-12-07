"""Données de Dakar : quartiers et adresses tirés d'OpenStreetMap, génération
de journées de livraison réalistes.

Une « instance Dakar » = un dépôt + des adresses de livraison réelles
(bâtiments OSM), avec la matrice des temps (ou distances) calculée par
Dijkstra sur le vrai réseau routier.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .instance import Instance
from .reseau import EMPRISE_DAKAR, Reseau

# Zone de livraison par défaut : Dakar, Pikine, Guédiawaye, Keur Massar (sans Rufisque)
ZONE_LIVRAISON = (-17.54, 14.66, -17.30, 14.80)
TYPES_RUES_ADRESSES = ["residential", "unclassified", "living_street", "tertiary"]
TYPES_QUARTIER = ["suburb", "neighbourhood", "quarter", "town", "village", "commune", "locality", "hamlet"]


@dataclass
class DonneesDakar:
    reseau: Reseau
    quartiers_nom: list[str]
    quartiers_lon: np.ndarray
    quartiers_lat: np.ndarray
    adresses_lon: np.ndarray       # centres des bâtiments : adresses candidates
    adresses_lat: np.ndarray

    @classmethod
    def depuis_osm(cls, fichier_pbf: str | Path, emprise=EMPRISE_DAKAR) -> "DonneesDakar":
        import pyrosm

        reseau = Reseau.depuis_osm(fichier_pbf, emprise)
        osm = pyrosm.OSM(str(fichier_pbf), bounding_box=list(emprise))

        lieux = osm.get_pois(custom_filter={"place": TYPES_QUARTIER})
        noms, q_lon, q_lat = [], [], []
        if lieux is not None:
            for tags, geom in zip(lieux["tags"], lieux.geometry):
                if isinstance(tags, str):
                    tags = json.loads(tags)
                if not isinstance(tags, dict):
                    tags = {}
                nom = tags.get("name:fr") or tags.get("name")
                if nom and geom is not None:
                    pt = geom.representative_point()
                    noms.append(nom); q_lon.append(pt.x); q_lat.append(pt.y)
        q_lon, q_lat = np.array(q_lon), np.array(q_lat)

        batiments = osm.get_buildings()
        centres = batiments.geometry.representative_point()
        return cls(
            reseau=reseau,
            quartiers_nom=noms, quartiers_lon=q_lon, quartiers_lat=q_lat,
            adresses_lon=centres.x.to_numpy(), adresses_lat=centres.y.to_numpy(),
        )

    def sauver(self, chemin: str | Path) -> None:
        """Sauvegarde. En .npz (recommandé) : format portable, rechargeable sur
        n'importe quelle machine sans pyrosm. Sinon : pickle Python."""
        chemin = Path(chemin)
        if chemin.suffix == ".npz":
            r = self.reseau
            np.savez_compressed(
                chemin,
                lon=r.lon, lat=r.lat, osm_ids=r.osm_ids, origine=r.origine, destination=r.destination,
                longueur_m=r.longueur_m, type_route=np.asarray(r.type_route, dtype=str),
                noms_rues=np.asarray(r.noms_rues, dtype=str),
                quartiers_nom=np.asarray(self.quartiers_nom, dtype=str),
                quartiers_lon=self.quartiers_lon, quartiers_lat=self.quartiers_lat,
                adresses_lon=self.adresses_lon, adresses_lat=self.adresses_lat,
            )
            return
        import pickle
        self.reseau._arbre = None
        with open(chemin, "wb") as f:
            pickle.dump(self, f)

    @staticmethod
    def charger(chemin: str | Path) -> "DonneesDakar":
        chemin = Path(chemin)
        if chemin.suffix == ".npz":
            from .reseau import VITESSES, _vitesse
            z = dict(np.load(chemin, allow_pickle=False))
            # Le réseau peut être découpé en plusieurs fichiers (reseau_dakar-part2.npz…)
            # pour rester sous les limites de taille des hébergeurs.
            for partie in sorted(chemin.parent.glob(f"{chemin.stem}-part*.npz")):
                z.update(np.load(partie, allow_pickle=False))
            types = z["type_route"]
            vitesse = {veh: np.array([_vitesse(h, veh) for h in types], dtype=float) for veh in VITESSES}
            reseau = Reseau(lon=z["lon"], lat=z["lat"], osm_ids=z["osm_ids"], origine=z["origine"],
                            destination=z["destination"], longueur_m=z["longueur_m"], vitesse=vitesse,
                            noms_rues=z["noms_rues"].tolist(), type_route=types)
            return DonneesDakar(reseau, z["quartiers_nom"].tolist(), z["quartiers_lon"], z["quartiers_lat"],
                                z["adresses_lon"], z["adresses_lat"])
        import pickle
        with open(chemin, "rb") as f:
            return pickle.load(f)

    # ------------------------------------------------------------------
    def quartier(self, lon: float, lat: float) -> str:
        """Nom du lieu-dit OSM le plus proche (approximation du quartier)."""
        if len(self.quartiers_nom) == 0:
            return "?"
        d = (self.quartiers_lon - lon) ** 2 * np.cos(np.deg2rad(lat)) ** 2 + (self.quartiers_lat - lat) ** 2
        return self.quartiers_nom[int(np.argmin(d))]

    def position_quartier(self, nom: str) -> tuple[float, float]:
        k = [i for i, n in enumerate(self.quartiers_nom) if n.lower() == nom.lower()]
        if not k:
            k = [i for i, n in enumerate(self.quartiers_nom) if nom.lower() in n.lower()]
        if not k:
            raise KeyError(f"Lieu « {nom} » introuvable dans OSM")
        return float(self.quartiers_lon[k[0]]), float(self.quartiers_lat[k[0]])


def generer_journee(
    donnees: DonneesDakar,
    nb_clients: int,
    depot: tuple[float, float] | str,
    capacite: int = 20,
    nb_vehicules: int | None = None,
    demande: tuple[int, int] = (1, 3),
    critere: str = "temps",
    vehicule: str = "moto",
    periode: str = "creuse",
    zone: tuple[float, float, float, float] | None = ZONE_LIVRAISON,
    source: str = "rues",
    part_creneaux: float | None = None,
    duree_journee_min: float = 600.0,
    service_min: float = 5.0,
    graine: int = 0,
) -> Instance:
    """Une journée de livraisons : `nb_clients` adresses tirées au hasard.

    source = "rues" : intersections de rues de quartier (couverture homogène
    de l'agglomération, plus nombreuses là où le bâti est dense) ;
    source = "batiments" : bâtiments OSM (mais la banlieue est peu
    cartographiée, d'où un biais vers Dakar-ville).

    depot : (lon, lat) ou nom d'un lieu OSM (ex. "Plateau").
    part_creneaux : None = pas de créneaux (CVRP). Sinon, la journée dure
        `duree_journee_min` (600 min = 9 h à 19 h), chaque livraison prend
        `service_min`, et cette proportion de clients a choisi un créneau de
        2 h (9-11 h, 11-13 h, 13-15 h, 15-17 h ou 17-19 h) ; les autres
        acceptent toute la journée.
    zone  : (lon_min, lat_min, lon_max, lat_max) pour restreindre les adresses.
    """
    rng = np.random.default_rng(graine)
    if isinstance(depot, str):
        nom_depot = f"Dépôt ({depot})"
        depot = donnees.position_quartier(depot)
    else:
        nom_depot = "Dépôt"

    reseau = donnees.reseau
    noeud_depot = int(reseau.noeud_le_plus_proche(depot[0], depot[1])[0][0])

    if source == "rues":
        # Intersections des rues de quartier : couvrent toute l'agglomération
        rues = np.isin(reseau.type_route, TYPES_RUES_ADRESSES)
        cand = np.unique(np.concatenate([reseau.origine[rues], reseau.destination[rues]]))
        lon, lat = reseau.lon[cand], reseau.lat[cand]
    elif source == "batiments":
        cand, lon, lat = None, donnees.adresses_lon, donnees.adresses_lat
    else:
        raise ValueError("source doit valoir 'rues' ou 'batiments'")

    garde = np.ones(len(lon), dtype=bool)
    if zone is not None:
        garde = (lon >= zone[0]) & (lon <= zone[2]) & (lat >= zone[1]) & (lat <= zone[3])

    choisis, noeuds, deja = [], [], {noeud_depot}
    for k in rng.permutation(np.flatnonzero(garde)):
        if cand is not None:
            n = int(cand[k])
        else:  # bâtiment : rattaché à l'intersection la plus proche (< 300 m)
            idx, d = reseau.noeud_le_plus_proche(lon[k], lat[k])
            if d[0] > 300:
                continue
            n = int(idx[0])
        if n in deja:
            continue
        deja.add(n)
        choisis.append(k)
        noeuds.append(n)
        if len(choisis) == nb_clients:
            break

    tous = np.array([noeud_depot, *noeuds])
    matrice = reseau.matrice(tous, critere, vehicule, periode)
    if not np.isfinite(matrice).all():
        raise RuntimeError("Certains points ne sont pas reliés par la route")

    coords = np.column_stack([[depot[0], *lon[choisis]], [depot[1], *lat[choisis]]])
    noms = [nom_depot] + [f"C{i} ({donnees.quartier(*coords[i])})" for i in range(1, len(coords))]
    demandes = np.concatenate([[0], rng.integers(demande[0], demande[1] + 1, size=len(choisis))])

    fenetres = service = temps = None
    suffixe = ""
    if part_creneaux is not None:
        nb = len(choisis)
        fenetres = np.tile([0.0, duree_journee_min], (nb + 1, 1))
        avec = rng.random(nb) < part_creneaux
        debuts = rng.integers(0, int(duree_journee_min // 120), size=nb) * 120.0
        fenetres[1:][avec] = np.column_stack([debuts[avec], debuts[avec] + 120.0])
        service = np.concatenate([[0.0], np.full(nb, service_min)])
        temps = matrice if critere == "temps" else reseau.matrice(tous, "temps", vehicule, periode)
        suffixe = f"-creneaux{int(round(100 * part_creneaux))}"

    return Instance(
        nom=f"dakar-{len(choisis)}c-{vehicule}-{periode}{suffixe}-g{graine}",
        cout=matrice, demandes=demandes, capacite=capacite, nb_vehicules=nb_vehicules,
        noms_noeuds=noms, coords=coords, unite="min" if critere == "temps" else "km",
        meta={"noeuds_reseau": tous.tolist(), "critere": critere, "vehicule": vehicule,
              "periode": periode, "graine": graine, "part_creneaux": part_creneaux,
              # avec créneaux, on minimise le temps de travail (attentes comprises)
              "objectif": "duree" if part_creneaux is not None else "trajet"},
        fenetres=fenetres, service=service, temps=temps,
    )


def construire_instance(
    donnees: DonneesDakar,
    depot: tuple[float, float],
    clients: list[dict],
    capacite: int,
    nb_vehicules: int | None = None,
    vehicule: str = "moto",
    periode: str = "creuse",
    duree_journee_min: float = 600.0,
    service_min: float = 5.0,
    nom_depot: str = "Dépôt",
) -> tuple[Instance, np.ndarray]:
    """Instance à partir de VRAIES adresses (par exemple un fichier Excel).

    clients : liste de dicts {nom, lon, lat, colis, creneau} où creneau vaut
    None ou (début, fin) en minutes depuis le début de la journée.
    Retourne l'instance et la distance (m) entre chaque point et la route la
    plus proche, pour signaler les adresses suspectes.

    S'il y a au moins un créneau, on passe en mode « créneaux » (objectif :
    temps de travail) ; sinon, simple problème avec capacité.
    """
    reseau = donnees.reseau
    lon = np.array([depot[0]] + [c["lon"] for c in clients], dtype=float)
    lat = np.array([depot[1]] + [c["lat"] for c in clients], dtype=float)
    noeuds, ecarts = reseau.noeud_le_plus_proche(lon, lat)
    matrice = reseau.matrice(noeuds, "temps", vehicule, periode)
    if not np.isfinite(matrice).all():
        raise RuntimeError("Certains points ne sont pas reliés par la route")

    demandes = np.array([0] + [int(c.get("colis", 1)) for c in clients])
    noms = [nom_depot] + [str(c.get("nom") or f"Client {k}") for k, c in enumerate(clients, 1)]
    a_creneaux = any(c.get("creneau") for c in clients)
    fenetres = service = None
    if a_creneaux:
        fenetres = np.tile([0.0, duree_journee_min], (len(clients) + 1, 1))
        for k, c in enumerate(clients, 1):
            if c.get("creneau"):
                fenetres[k] = c["creneau"]
        service = np.concatenate([[0.0], np.full(len(clients), service_min)])

    inst = Instance(
        nom=f"journee-{len(clients)}c-{vehicule}-{periode}",
        cout=matrice, demandes=demandes, capacite=capacite, nb_vehicules=nb_vehicules,
        noms_noeuds=noms, coords=np.column_stack([lon, lat]), unite="min",
        meta={"noeuds_reseau": noeuds.tolist(), "critere": "temps", "vehicule": vehicule,
              "periode": periode, "objectif": "duree" if a_creneaux else "trajet"},
        fenetres=fenetres, service=service, temps=matrice if a_creneaux else None,
    )
    return inst, ecarts
