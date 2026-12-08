"""Tests de l'écran « Aujourd'hui » (src/livraison/interface.py)."""

import numpy as np

from livraison.instance import Instance
from livraison.interface import (a_regler, html_frise, html_points, lien_whatsapp, numero_whatsapp)


def _instance(fenetres):
    n = len(fenetres)
    coords = np.zeros((n, 2))
    t = np.full((n, n), 10.0)
    np.fill_diagonal(t, 0)
    inst = Instance(nom="test", coords=coords, demandes=np.array([0] + [1] * (n - 1)), capacite=20,
                    cout=t, temps=t, fenetres=np.array(fenetres, dtype=float),
                    service=np.array([0.0] + [5.0] * (n - 1)), noms_noeuds=["Dépôt", "<b>Awa</b>", "Moussa"])
    return inst


def test_numero_whatsapp():
    assert numero_whatsapp("77 123 45 67") == "221771234567"
    assert numero_whatsapp("+221 77 123 45 67") == "221771234567"
    assert numero_whatsapp("00221771234567") == "221771234567"
    assert numero_whatsapp("12") == ""
    assert lien_whatsapp("Bonjour & bonne route", "").startswith("https://wa.me/?text=Bonjour%20%26")


def test_points_a_regler_et_echappement():
    inst = _instance([[0, 600], [0, 120], [0, 600]])
    # Awa : créneau 9h-11h, arrivée à 10h55 -> 5 min de marge ; retour à 18h55 -> retour tardif
    programme = [[{"depart": 0.0, "retour": 595.0, "arrets": [(1, 115.0), (2, 300.0)]}]]
    ecarts = np.array([0.0, 20.0, 450.0])
    pts = a_regler(inst, programme, ["Mamadou"], ecarts, [], [], 9.0, 600.0)
    titres = [p.titre for p in pts]
    assert any(t.startswith("Créneau serré") for t in titres)
    assert any(t.startswith("Position douteuse") for t in titres)
    assert "Retour tardif" in titres
    html = html_points(pts)
    assert "<b>Awa</b>" not in html and "&lt;b&gt;Awa&lt;/b&gt;" in html   # nom échappé
    # bloquants en premier
    pts2 = a_regler(inst, programme, ["M"], ecarts, ["Grosse commande"], [], 9.0, 600.0)
    assert pts2[0].niveau == "bloquant"


def test_rien_a_regler():
    inst = _instance([[0, 600], [0, 600], [0, 600]])
    programme = [[{"depart": 0.0, "retour": 300.0, "arrets": [(1, 30.0), (2, 60.0)]}]]
    pts = a_regler(inst, programme, ["M"], np.zeros(3), [], [], 9.0, 600.0)
    assert pts == []
    assert "Rien à régler" in html_points(pts)
    assert "yo-compte" not in html_points(pts)          # pas de compteur « 0 » en rouge


def test_frise_echappe_les_noms_et_place_les_tournees():
    inst = _instance([[0, 600], [0, 120], [0, 600]])
    programme = [[{"depart": 60.0, "retour": 180.0, "arrets": [(1, 70.0), (2, 100.0)]}]]
    html = html_frise(inst, programme, ["<script>x</script>"], ["1 tournée"], 9.0, 600.0)
    assert "<script>" not in html
    assert "left:10.00%;width:20.00%" in html          # 60/600 et 120/600
    assert html.count("#F4C21B") >= 2                    # case du client avec créneau + légende


def test_arrets_echappes_et_creneau_signale():
    from livraison.interface import html_arrets
    html = html_arrets([dict(heure="09:12", nom="<b>Awa</b>", telephone="77 000 00 01", colis=2,
                             creneau="09:00-11:00", adresse="Point E & rue 3"),
                        dict(heure="09:30", nom="Moussa", telephone="", colis=1, creneau="", adresse="")])
    assert "<b>Awa</b>" not in html and "&lt;b&gt;Awa&lt;/b&gt;" in html
    assert html.count('class="yo-cren"') == 1 and "Point E &amp; rue 3" in html
