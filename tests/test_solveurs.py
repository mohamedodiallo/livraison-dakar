"""Tests de justesse : lancer `pytest` à la racine du projet."""

import itertools
import math
from pathlib import Path

import numpy as np
import pytest

from livraison.instance import Instance, cout_solution, horaires, verifier
from livraison.io_vrplib import lire_instance, lire_solution
from livraison.solveurs.constructifs import balayage, clarke_wright, plus_proche_voisin
from livraison.solveurs.exact import resoudre_exact
from livraison.solveurs.ortools_vrp import resoudre_ortools
from livraison.solveurs.recherche_locale import descente, ruine_reconstruction

CVRPLIB = Path(__file__).parent.parent / "data" / "cvrplib"
INSTANCES = sorted(CVRPLIB.glob("*.vrp"))


# --------------------------------------------------------------------------
# Référence : optimum par force brute (petites instances uniquement)
# --------------------------------------------------------------------------
def optimum_force_brute(inst: Instance) -> float:
    """Pour chaque sous-ensemble de clients tenant dans un véhicule, meilleure
    tournée (toutes les permutations) ; puis meilleur découpage des clients
    en sous-ensembles (programmation dynamique sur les sous-ensembles)."""
    clients = list(inst.clients)
    n = len(clients)
    tour = {}
    for masque in range(1, 1 << n):
        sous = [clients[k] for k in range(n) if masque >> k & 1]
        if inst.demandes[sous].sum() > inst.capacite:
            continue
        if inst.meta.get("objectif") == "duree":
            from livraison.planning import intervalle_tournee
            couts = [r - d for p in itertools.permutations(sous)
                     if not verifier_tournee_tw(inst, list(p))
                     for d, r in [intervalle_tournee(inst, list(p))]]
        else:
            couts = [
                inst.cout[0, p[0]] + sum(inst.cout[a, b] for a, b in zip(p, p[1:])) + inst.cout[p[-1], 0]
                for p in itertools.permutations(sous)
                if not inst.a_des_creneaux or not verifier_tournee_tw(inst, list(p))
            ]
        if couts:
            tour[masque] = min(couts)
    K = inst.nb_vehicules or n
    # meilleur[m][k] = coût minimal pour servir m avec k tournées
    meilleur = {0: {0: 0.0}}
    for masque in range(1, 1 << n):
        bas = masque & -masque          # le plus petit client de m est dans la 1re tournée
        res = {}
        sous = masque
        while sous:
            if sous & bas and sous in tour:
                for k, v in meilleur.get(masque ^ sous, {}).items():
                    if k + 1 <= K:
                        res[k + 1] = min(res.get(k + 1, math.inf), v + tour[sous])
            sous = (sous - 1) & masque
        meilleur[masque] = res
    return min(meilleur[(1 << n) - 1].values())


def verifier_tournee_tw(inst, tournee):
    arrivees, retour = horaires(inst, tournee)
    b = inst.fenetres[:, 1]
    return [c for c, h in zip(tournee, arrivees) if h > b[c] + 1e-9] or retour > b[0] + 1e-9


def instance_creneaux(n: int, graine: int) -> Instance:
    """Petite instance avec créneaux serrés : de nombreux ordres de visite sont interdits."""
    base = instance_aleatoire(n, graine, asymetrique=True)
    rng = np.random.default_rng(100 + graine)
    # chaque client est atteignable seul depuis le dépôt (instance réalisable)
    debut = base.cout[0] + rng.uniform(0, 150, size=n + 1)
    fen = np.column_stack([debut, debut + rng.uniform(30, 90, size=n + 1)])
    fen[0] = [0, 1000]
    service = np.concatenate([[0], rng.uniform(5, 15, size=n)])
    return Instance(f"tw-{n}-{graine}", base.cout, base.demandes, 15, coords=base.coords,
                    fenetres=fen, service=service)


def instance_aleatoire(n: int, graine: int, asymetrique: bool) -> Instance:
    rng = np.random.default_rng(graine)
    xy = rng.uniform(0, 100, size=(n + 1, 2))
    c = np.sqrt(((xy[:, None] - xy[None]) ** 2).sum(-1))
    if asymetrique:  # sens uniques : certains trajets rallongés dans un sens
        c = c * rng.uniform(1.0, 1.6, size=c.shape)
        np.fill_diagonal(c, 0)
    d = np.concatenate([[0], rng.integers(1, 10, size=n)])
    return Instance(f"alea-{n}-{graine}", c.round(2), d, capacite=15, coords=xy)


# --------------------------------------------------------------------------
@pytest.mark.parametrize("chemin", INSTANCES, ids=lambda p: p.stem)
def test_lecture_et_cout_optimal(chemin):
    inst = lire_instance(chemin)
    sol = lire_solution(chemin.with_suffix(".sol"))
    assert cout_solution(inst, sol) == pytest.approx(inst.meta["optimum"])


@pytest.mark.parametrize("chemin", INSTANCES, ids=lambda p: p.stem)
def test_constructifs_et_descente(chemin):
    inst = lire_instance(chemin)
    for algo in (plus_proche_voisin, clarke_wright):
        sol = algo(inst)
        assert not [e for e in verifier(inst, sol) if "véhicules" not in e]
        amelioree = descente(inst, sol)
        assert not [e for e in verifier(inst, amelioree) if "véhicules" not in e]
        assert cout_solution(inst, amelioree) <= cout_solution(inst, sol) + 1e-6


@pytest.mark.parametrize("graine", range(4))
@pytest.mark.parametrize("asym", [False, True])
def test_tous_les_solveurs_contre_force_brute(graine, asym):
    inst = instance_aleatoire(7, graine, asym)
    opt = optimum_force_brute(inst)

    exact = resoudre_exact(inst, duree=30)
    assert exact.optimal and exact.valeur == pytest.approx(opt, abs=1e-4)
    assert not verifier(inst, exact.solution)

    rr = ruine_reconstruction(inst, clarke_wright(inst), duree=1.0, graine=graine)
    assert not verifier(inst, rr)
    assert cout_solution(inst, rr) == pytest.approx(opt, abs=1e-4)

    ot = resoudre_ortools(inst, duree=1.0)
    assert not verifier(inst, ot)
    assert cout_solution(inst, ot) >= opt - 1e-3

    for sol in (plus_proche_voisin(inst), balayage(inst), clarke_wright(inst)):
        assert cout_solution(inst, sol) >= opt - 1e-6


def test_exact_sur_reference():
    inst = lire_instance(CVRPLIB / "E-n13-k4.vrp")
    res = resoudre_exact(inst, duree=60)
    assert res.optimal and res.valeur == pytest.approx(247)


def test_flotte_limitee_respectee():
    inst = lire_instance(CVRPLIB / "P-n16-k8.vrp")   # Clarke-Wright y produit 9 tournées
    sol = ruine_reconstruction(inst, clarke_wright(inst), duree=2.0)
    assert not verifier(inst, sol)
    assert len(sol) <= 8


def test_affectation_livreurs_respecte_la_journee():
    from livraison.planning import affecter_livreurs, duree_tournee
    inst = instance_aleatoire(40, 5, False)
    sol = clarke_wright(inst)
    livreurs = affecter_livreurs(inst, sol, journee_min=600, service_min=5, rechargement_min=10)
    assert sorted(c for l in livreurs for t in l.tournees for c in t) == list(inst.clients)
    for l in livreurs:
        attendu = sum(duree_tournee(inst, t, 5) for t in l.tournees) + 10 * (len(l.tournees) - 1)
        assert l.duree == pytest.approx(attendu)
        assert l.duree <= 600 or len(l.tournees) == 1


def test_cout_fixe_par_tournee():
    inst = instance_aleatoire(12, 2, True)
    sol = clarke_wright(inst)
    avec = inst.avec_cout_fixe(100)
    assert cout_solution(avec, sol) == pytest.approx(cout_solution(inst, sol) + 100 * len(sol))


@pytest.mark.parametrize("graine", range(5))
def test_creneaux_contre_force_brute(graine):
    inst = instance_creneaux(7, graine)
    opt = optimum_force_brute(inst)
    cw = clarke_wright(inst)
    assert not verifier(inst, cw)
    rr = ruine_reconstruction(inst, cw, duree=1.0, graine=graine)
    assert not verifier(inst, rr)
    assert cout_solution(inst, rr) == pytest.approx(opt, abs=1e-4)
    ot = resoudre_ortools(inst, duree=1.0)
    assert not verifier(inst, ot)
    assert cout_solution(inst, ot) >= opt - 1e-3


@pytest.mark.parametrize("nom", ["C101.txt", "RC208.vrp", "C1_2_1.txt"])
def test_lecture_solomon(nom):
    from livraison.io_vrplib import lire_instance_creneaux
    chemin = CVRPLIB.parent / "solomon" / nom
    inst = lire_instance_creneaux(chemin)
    sol = lire_solution(chemin.with_suffix(".sol"))
    assert not verifier(inst, sol)
    assert cout_solution(inst, sol) == pytest.approx(inst.meta["optimum"], abs=0.05)
    # Les heuristiques de construction rendent des tournées réalisables
    assert not verifier(inst, clarke_wright(inst))


@pytest.mark.parametrize("graine", range(5))
def test_objectif_duree_contre_force_brute(graine):
    """Avec créneaux, minimiser le temps de travail (attentes comprises)."""
    from livraison.planning import temps_travail
    base = instance_creneaux(7, graine)
    inst = Instance(base.nom, base.cout, base.demandes, base.capacite, coords=base.coords,
                    fenetres=base.fenetres, service=base.service, meta={"objectif": "duree"})
    opt = optimum_force_brute(inst)
    rr = ruine_reconstruction(inst, clarke_wright(inst), duree=1.0, graine=graine)
    assert not verifier(inst, rr)
    assert temps_travail(inst, rr) == pytest.approx(opt, abs=1e-4)
    ot = resoudre_ortools(inst, duree=1.0)
    assert not verifier(inst, ot)
    assert temps_travail(inst, ot) >= opt - 1e-2
