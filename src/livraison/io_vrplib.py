"""Lecture des instances de référence CVRPLIB (format VRPLIB).

Ces instances académiques ont des solutions optimales publiées : elles servent
à vérifier que nos algorithmes sont justes et à mesurer leur écart à l'optimum.
Convention CVRPLIB : les distances euclidiennes sont arrondies à l'entier le
plus proche.
"""

from __future__ import annotations

import re
from pathlib import Path

import numpy as np
import vrplib

from .instance import Instance


def lire_instance(chemin: str | Path) -> Instance:
    chemin = Path(chemin)
    brut = vrplib.read_instance(str(chemin), compute_edge_weights=False)
    depot = int(np.atleast_1d(brut["depot"])[0])
    if depot != 0:
        raise ValueError("Seules les instances avec le dépôt en première position sont gérées")

    coords = brut.get("node_coord")
    if "edge_weight" in brut and brut.get("edge_weight_type", "").strip() == "EXPLICIT":
        cout = np.asarray(brut["edge_weight"], dtype=float)
    else:
        diff = coords[:, None, :] - coords[None, :, :]
        cout = np.round(np.sqrt((diff ** 2).sum(axis=2)))

    # Séries A, B, E, P (Augerat, Eilon...) : le nombre de véhicules est imposé
    # et donné dans le nom (A-n32-k5 -> 5). Série X (Uchoa et al.) : flotte
    # illimitée, k n'est que le minimum théorique.
    m = re.search(r"-k(\d+)", brut["name"])
    nb_veh = int(m.group(1)) if m and not brut["name"].startswith("X-") else None

    optimum = None
    sol = chemin.with_suffix(".sol")
    if sol.exists():
        optimum = float(vrplib.read_solution(str(sol))["cost"])

    return Instance(
        nom=brut["name"],
        cout=cout,
        demandes=np.asarray(brut["demand"], dtype=int),
        capacite=int(brut["capacity"]),
        nb_vehicules=nb_veh,
        coords=None if coords is None else np.asarray(coords, dtype=float),
        meta={"optimum": optimum, "source": "CVRPLIB"},
    )


def lire_solution(chemin: str | Path) -> list[list[int]]:
    return [list(map(int, r)) for r in vrplib.read_solution(str(chemin))["routes"]]


def lire_instance_creneaux(chemin: str | Path) -> Instance:
    """Instances avec créneaux horaires (VRPTW) : format Solomon (.txt) ou
    VRPLIB (.vrp). Convention de la littérature : distance euclidienne
    tronquée à une décimale, temps de trajet = distance."""
    chemin = Path(chemin)
    fmt = "solomon" if chemin.suffix == ".txt" else "vrplib"
    brut = vrplib.read_instance(str(chemin), instance_format=fmt, compute_edge_weights=False)
    coords = np.asarray(brut["node_coord"], dtype=float)
    diff = coords[:, None, :] - coords[None, :, :]
    cout = np.floor(np.sqrt((diff ** 2).sum(axis=2)) * 10) / 10
    service = np.asarray(brut["service_time"], dtype=float)
    if service.ndim == 0:
        service = np.full(len(coords), float(service))
    service[0] = 0.0
    nb_veh = brut.get("vehicles")
    optimum = None
    sol = chemin.with_suffix(".sol")
    if sol.exists():
        optimum = float(vrplib.read_solution(str(sol))["cost"])
    return Instance(
        nom=str(brut["name"]), cout=cout, demandes=np.asarray(brut["demand"], dtype=int),
        capacite=int(np.atleast_1d(brut["capacity"])[0]),
        nb_vehicules=int(nb_veh) if nb_veh is not None else None,
        coords=coords, fenetres=np.asarray(brut["time_window"], dtype=float), service=service,
        meta={"optimum": optimum, "source": "Solomon / VRPLIB"},
    )
