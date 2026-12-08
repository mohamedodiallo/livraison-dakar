"""Tests de l'équilibrage des journées : le modèle linéaire contre une
énumération exhaustive de toutes les répartitions possibles."""

import itertools
import random
from pathlib import Path

import pytest

from livraison.equite import repartir


def _charges(d, choix, K):
    ch = [0.0] * K
    for t, k in enumerate(choix):
        ch[k] += d[t]
    return ch


def _valide(intervalles, choix, K, recharge, d=None, journee=None):
    for k in range(K):
        mes = sorted(intervalles[t] for t, kk in enumerate(choix) if kk == k) if intervalles else []
        for (a1, r1), (a2, _) in zip(mes, mes[1:]):
            if a2 < r1 + recharge - 1e-9:
                return False
        if journee is not None:
            mes_d = [d[t] for t, kk in enumerate(choix) if kk == k]
            if not mes_d:
                return False
            if len(mes_d) > 1 and sum(mes_d) + recharge * (len(mes_d) - 1) > journee + 1e-9:
                return False
    return True


def _optimum(d, intervalles, K, recharge, journee=None):
    meilleur = None
    for choix in itertools.product(range(K), repeat=len(d)):
        if _valide(intervalles, choix, K, recharge, d, journee):
            w = max(_charges(d, choix, K))
            meilleur = w if meilleur is None else min(meilleur, w)
    return meilleur


def _intervalles_aleatoires(rng, T):
    res = []
    for _ in range(T):
        a = rng.uniform(0, 480)
        res.append((a, a + rng.uniform(40, 160)))
    return res


@pytest.mark.parametrize("graine", range(25))
def test_creneaux_charge_max_optimale(graine):
    rng = random.Random(graine)
    T = rng.randint(3, 7)
    inter = _intervalles_aleatoires(rng, T)
    inter.sort()
    d = [r - a for a, r in inter]
    # nombre minimal de livreurs (affectation gloutonne par heure de départ)
    libres = []
    for a, r in inter:
        libres.sort()
        if libres and libres[0] <= a:
            libres[0] = r + 10
        else:
            libres.append(r + 10)
    K = len(libres)
    choix = repartir(d, inter, K, 600, 10)
    assert choix is not None
    assert _valide(inter, choix, K, 10)
    assert max(_charges(d, choix, K)) == pytest.approx(_optimum(d, inter, K, 10), abs=0.5 + 1e-6)


@pytest.mark.parametrize("graine", range(15))
def test_sans_creneaux_charge_max_optimale(graine):
    rng = random.Random(100 + graine)
    T = rng.randint(3, 7)
    d = [rng.uniform(30, 200) for _ in range(T)]
    K = rng.randint(2, min(3, T))
    journee = 480
    opt = _optimum(d, None, K, 10, journee)
    choix = repartir(d, None, K, journee, 10)
    if opt is None:
        return
    assert choix is not None
    assert _valide(None, choix, K, 10, d, journee)
    assert max(_charges(d, choix, K)) == pytest.approx(opt, abs=1e-6)


def test_amplitude_reduite_a_charge_egale():
    # Deux livreurs, quatre tournées : matin, matin, soir, soir. Charges toutes
    # égales : n'importe quelle répartition « un matin + un soir » est optimale
    # en charge ; l'étape 2 ne doit pas allonger inutilement les journées.
    inter = [(0, 60), (5, 65), (400, 460), (405, 465)]
    d = [60, 60, 60, 60]
    choix = repartir(d, inter, 2, 600, 10)
    assert _valide(inter, choix, 2, 10)
    assert max(_charges(d, choix, 2)) == pytest.approx(120)


@pytest.mark.skipif(not (Path(__file__).parent.parent / "data" / "reseau_dakar.npz").exists(),
                    reason="réseau de Dakar absent")
def test_journee_dakar_equilibree_sans_changer_le_total():
    from livraison.dakar import DonneesDakar, generer_journee
    from livraison.equite import verifier_affectation
    from livraison.planning import affecter_livreurs
    from livraison.solveurs.constructifs import clarke_wright
    from livraison.solveurs.recherche_locale import ruine_reconstruction

    d = DonneesDakar.charger(Path(__file__).parent.parent / "data" / "reseau_dakar.npz")
    inst = generer_journee(d, 40, "Hann Maristes", capacite=20, part_creneaux=0.3, graine=3)
    sol = ruine_reconstruction(inst, clarke_wright(inst), duree=2.0, graine=0)
    glouton = affecter_livreurs(inst, sol, equilibrer=False)
    equi = affecter_livreurs(inst, sol)
    assert not verifier_affectation(inst, equi, sol, 480, 5, 10)
    assert len(equi) == len(glouton)
    assert sum(l.travail for l in equi) == pytest.approx(sum(l.travail for l in glouton))
    assert max(l.travail for l in equi) <= max(l.travail for l in glouton) + 1e-6


@pytest.mark.skipif(not (Path(__file__).parent.parent / "data" / "reseau_dakar.npz").exists(),
                    reason="réseau de Dakar absent")
@pytest.mark.parametrize("part_creneaux", [0.0, 0.3])
def test_livreurs_en_plus_raccourcissent_les_journees(part_creneaux):
    from livraison.dakar import DonneesDakar, generer_journee
    from livraison.equite import verifier_affectation
    from livraison.planning import affecter_livreurs
    from livraison.solveurs.constructifs import clarke_wright
    from livraison.solveurs.recherche_locale import ruine_reconstruction

    d = DonneesDakar.charger(Path(__file__).parent.parent / "data" / "reseau_dakar.npz")
    inst = generer_journee(d, 40, "Hann Maristes", capacite=10, part_creneaux=part_creneaux, graine=5)
    sol = ruine_reconstruction(inst, clarke_wright(inst), duree=2.0, graine=0)
    mini = affecter_livreurs(inst, sol)
    plus = affecter_livreurs(inst, sol, nb_livreurs=len(mini) + 2)
    assert not verifier_affectation(inst, plus, sol, 480, 5, 10)
    assert len(mini) <= len(plus) <= min(len(mini) + 2, len(sol))
    assert sum(l.travail for l in plus) == pytest.approx(sum(l.travail for l in mini))
    assert max(l.travail for l in plus) <= max(l.travail for l in mini) + 1e-6
    # moins de livreurs que nécessaire : on garde le minimum (l'interface le signale)
    assert len(affecter_livreurs(inst, sol, nb_livreurs=1)) == len(mini)
    # plus de livreurs que de tournées : un livreur par tournée au plus
    assert len(affecter_livreurs(inst, sol, nb_livreurs=len(sol) + 5)) <= len(sol)
