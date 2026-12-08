"""Lecture des fichiers de livraisons et construction d'une journée réelle."""

import io
from pathlib import Path

import pandas as pd
import pytest

from livraison.fichier_livraisons import (extraire_gps, lire_creneau, lire_heure, lire_livraisons,
                                          modele_excel, tableau_tournees)


@pytest.mark.parametrize("texte, attendu", [
    ("https://www.google.com/maps/place/X/@14.7167,-17.4677,17z/data=!3m1!4b1!3d14.71671!4d-17.46772",
     (14.71671, -17.46772)),                                   # lieu épinglé prioritaire sur la vue
    ("https://www.google.com/maps/@14.6924,-17.4631,17z", (14.6924, -17.4631)),
    ("https://maps.google.com/?q=14.6928,-17.4467", (14.6928, -17.4467)),
    ("14.69, -17.44", (14.69, -17.44)),
    ("https://maps.app.goo.gl/abcdef", None),                  # lien court : pas de coordonnées
    (None, None),
])
def test_extraire_gps(texte, attendu):
    assert extraire_gps(texte) == attendu


def test_heures_et_creneaux():
    assert lire_heure("9h30") == 9.5 and lire_heure("14:00") == 14 and lire_heure(0.375) == 9
    assert lire_creneau("9h-11h") == (9, 11) and lire_creneau("14h à 16h") == (14, 16)
    assert lire_creneau("11h-9h") is None and lire_creneau("demain") is None


def test_modele_excel_relu():
    lecture = lire_livraisons(io.BytesIO(modele_excel()), "modele.xlsx")
    assert not lecture.erreurs and len(lecture.livraisons) == 3
    assert lecture.livraisons[0]["creneau_h"] == (9, 11) and lecture.livraisons[2]["colis"] == 3


def test_csv_souple_et_erreurs():
    csv = ("nom;lat;lng;quantité;début;fin\n"
           "A;14,70;-17,45;2;09:00;11:00\n"      # virgules décimales, créneau en deux colonnes
           "B;-17.44;14.71;;;\n"                 # latitude et longitude inversées
           "C;48.85;2.35;1;;\n"                  # hors de Dakar
           "D;;;1;;\n")                          # position manquante
    lecture = lire_livraisons(io.BytesIO(csv.encode()), "x.csv")
    assert [l["nom"] for l in lecture.livraisons] == ["A", "B"]
    assert lecture.livraisons[0]["creneau_h"] == (9, 11)
    assert lecture.livraisons[1]["lat"] == 14.71 and len(lecture.avertissements) == 1
    assert len(lecture.erreurs) == 2


def test_export_tournees():
    lignes = [{"Livreur": 1, "Tournée": 1, "Ordre": k, "Heure prévue": h, "Client": f"c{k}", "Téléphone": "",
               "Colis": 1, "Créneau": "", "Adresse": "", "Latitude": 14.7, "Longitude": -17.4, "Google Maps": ""}
              for k, h in enumerate(["09h05", "09h52", "10h07"], 1)]
    resume = pd.read_excel(io.BytesIO(tableau_tournees(lignes)), sheet_name="Résumé")
    assert resume.loc[0, "Début"] == "09h05" and resume.loc[0, "Fin"] == "10h07"


@pytest.mark.skipif(not (Path(__file__).parent.parent / "data" / "reseau_dakar.npz").exists(),
                    reason="réseau de Dakar absent")
def test_journee_reelle_de_bout_en_bout():
    from livraison.dakar import DonneesDakar, construire_instance
    from livraison.instance import verifier
    from livraison.planning import programme_journee
    from livraison.solveurs.constructifs import clarke_wright
    from livraison.solveurs.recherche_locale import ruine_reconstruction

    d = DonneesDakar.charger(Path(__file__).parent.parent / "data" / "reseau_dakar.npz")
    lecture = lire_livraisons(io.BytesIO(modele_excel()), "modele.xlsx")
    clients = [dict(nom=l["nom"], lon=l["lon"], lat=l["lat"], colis=l["colis"],
                    creneau=None if not l["creneau_h"] else ((l["creneau_h"][0] - 9) * 60, (l["creneau_h"][1] - 9) * 60))
               for l in lecture.livraisons]
    inst, ecarts = construire_instance(d, d.position_quartier("Dakar-Plateau"), clients, capacite=20)
    assert inst.a_des_creneaux and (ecarts < 300).all()
    sol = ruine_reconstruction(inst, clarke_wright(inst), duree=1.0)
    assert not verifier(inst, sol)
    prog = programme_journee(inst, sol)
    for liv in prog:
        for t in liv:
            for c, h in t["arrets"]:
                a, b = inst.fenetres[c]
                assert a - 1e-6 <= h <= b + 1e-6          # chaque client servi dans son créneau


def test_fichier_abime_donne_un_message_clair():
    import io
    from livraison.fichier_livraisons import lire_livraisons
    res = lire_livraisons(io.BytesIO(b"pas un classeur \x00\x01"), "abime.xlsx")
    assert not res.livraisons and res.erreurs and "illisible" in res.erreurs[0]


def test_creneau_hors_des_24_heures_ignore():
    from livraison.fichier_livraisons import lire_creneau
    assert lire_creneau("25h-26h") is None
    assert lire_creneau("22h-24h") == (22.0, 24.0)
