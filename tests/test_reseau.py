"""Tests du réseau routier, sur le petit extrait OSM fourni avec pyrosm."""

import numpy as np
import pytest

pyrosm = pytest.importorskip("pyrosm")

from livraison.dakar import DonneesDakar, generer_journee  # noqa: E402
from livraison.instance import verifier  # noqa: E402
from livraison.reseau import Reseau  # noqa: E402
from livraison.solveurs.constructifs import clarke_wright  # noqa: E402
from livraison.solveurs.recherche_locale import descente  # noqa: E402

MONDE = (-180, -90, 180, 90)


@pytest.fixture(scope="module")
def donnees():
    return DonneesDakar.depuis_osm(pyrosm.get_data("test_pbf"), emprise=MONDE)


def test_reseau_fortement_connexe(donnees):
    r = donnees.reseau
    noeuds = np.arange(0, r.nb_noeuds, max(1, r.nb_noeuds // 40))
    m = r.matrice(noeuds, critere="distance")
    assert np.isfinite(m).all()                 # tout point atteint tout point
    assert (np.diag(m) == 0).all()


def test_sens_uniques_rendent_la_matrice_asymetrique(donnees):
    r = donnees.reseau
    noeuds = np.arange(0, r.nb_noeuds, max(1, r.nb_noeuds // 60))
    m = r.matrice(noeuds, critere="distance")
    assert not np.allclose(m, m.T)


def test_inegalite_triangulaire(donnees):
    """Des plus courts chemins vérifient d(i,k) <= d(i,j) + d(j,k)."""
    r = donnees.reseau
    noeuds = np.arange(0, r.nb_noeuds, max(1, r.nb_noeuds // 25))
    m = r.matrice(noeuds, critere="temps")
    assert (m[:, None, :] <= m[:, :, None] + m[None, :, :] + 1e-9).all()


def test_chemin_reconstruit_coherent(donnees):
    r = donnees.reseau
    noeuds = np.array([0, r.nb_noeuds // 2, r.nb_noeuds - 1])
    dist, pred = r.matrice(noeuds, critere="distance", avec_chemins=True)
    chemin = Reseau.chemin(pred, 0, noeuds[2])
    assert chemin[0] == noeuds[0] and chemin[-1] == noeuds[2]
    # la longueur du chemin reconstruit égale la distance calculée
    g = r._graphe(r.poids("distance")).tocsr()
    assert sum(g[a, b] for a, b in zip(chemin, chemin[1:])) == pytest.approx(dist[0, 2])


def test_heure_de_pointe_plus_lente(donnees):
    r = donnees.reseau
    noeuds = np.array([0, r.nb_noeuds // 3, 2 * r.nb_noeuds // 3])
    creuse = r.matrice(noeuds, "temps", "voiture", "creuse")
    pointe = r.matrice(noeuds, "temps", "voiture", "pointe")
    assert (pointe >= creuse).all() and pointe.sum() > creuse.sum()


def test_journee_generee_et_resolue(donnees):
    centre = (float(np.median(donnees.adresses_lon)), float(np.median(donnees.adresses_lat)))
    inst = generer_journee(donnees, 20, centre, capacite=10, zone=None, graine=3)
    assert inst.nb_clients == 20
    sol = descente(inst, clarke_wright(inst))
    assert not verifier(inst, sol)
