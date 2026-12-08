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


# ---------------------------------------------------------------------------
# Liens courts Google Maps (maps.app.goo.gl) : ouverts par l'application
# ---------------------------------------------------------------------------
class _Reponse:
    def __init__(self, url, texte="", historique=(), ok=True):
        self.url, self.text, self.ok = url, texte, ok
        self.history = [type("R", (), {"headers": {"Location": h}})() for h in historique]


@pytest.mark.parametrize("reponse, attendu", [
    # le cas courant : la redirection mène à l'adresse complète du lieu
    (_Reponse("https://www.google.com/maps/place/Boutique/@14.70,-17.46,17z/data=!3d14.71671!4d-17.46772"),
     (14.71671, -17.46772)),
    # position partagée : ?q=lat%2Clon dans une redirection intermédiaire
    (_Reponse("https://www.google.com/maps", historique=["https://maps.google.com/?q=14.6928%2C-17.4467"]),
     (14.6928, -17.4467)),
    # adresse finale sans coordonnées : on lit l'aperçu de la carte dans la page
    (_Reponse("https://www.google.com/maps/place/X/data=!4m2!3m1!1s0x0:0x1",
              '<meta content="https://maps.google.com/maps/api/staticmap?center=14.7645%2C-17.3660&amp;zoom=15">'),
     (14.7645, -17.366)),
    # dernier recours : l'état initial de la page (longitude d'abord)
    (_Reponse("https://www.google.com/maps/place/X", "APP_INITIALIZATION_STATE=[[[2034.5,-17.4467,14.6928],[0,0,0]"),
     (14.6928, -17.4467)),
    (_Reponse("https://www.google.com/maps/place/X", "rien"), None),
])
def test_ouvrir_lien_court(monkeypatch, reponse, attendu):
    import requests
    from livraison import fichier_livraisons as fl
    monkeypatch.setattr(requests, "get", lambda *a, **k: reponse)
    assert fl._ouvrir_lien_court("https://maps.app.goo.gl/x", 1) == attendu


def test_lien_court_sans_connexion_se_retente(monkeypatch):
    import requests
    from livraison import fichier_livraisons as fl
    url = "https://maps.app.goo.gl/RetenteApresPanne"

    def panne(*a, **k):
        raise requests.ConnectionError("pas de réseau")
    monkeypatch.setattr(requests, "get", panne)
    assert fl.resoudre_lien_court(url) is None
    monkeypatch.setattr(requests, "get", lambda *a, **k: _Reponse("https://maps.google.com/?q=14.7,-17.45"))
    assert fl.resoudre_lien_court(url) == (14.7, -17.45)        # l'échec n'a pas été mémorisé


def test_fichier_avec_liens_courts():
    appels = []

    def resoudre(url):
        appels.append(url)
        return {"https://maps.app.goo.gl/Bon1": (14.72, -17.47)}.get(url)
    csv = ("client;position\n"
           "A;Voici ma position https://maps.app.goo.gl/Bon1 merci\n"
           "B;https://maps.app.goo.gl/Bon1\n"                  # même lien : ouvert une seule fois
           "C;https://maps.app.goo.gl/Mort2\n"
           "D;14.70, -17.45\n")
    lecture = lire_livraisons(io.BytesIO(csv.encode()), "x.csv", resoudre=resoudre)
    assert [l["nom"] for l in lecture.livraisons] == ["A", "B", "D"]
    assert (lecture.livraisons[0]["lat"], lecture.livraisons[0]["lon"]) == (14.72, -17.47)
    assert sorted(appels) == ["https://maps.app.goo.gl/Bon1", "https://maps.app.goo.gl/Mort2"]
    assert len(lecture.erreurs) == 1 and "Ligne 4" in lecture.erreurs[0] and "Mort2" in lecture.erreurs[0]


def test_saisie_dans_l_application():
    """Le tableau saisi dans l'application : lignes vides ignorées, colis vide = 1, numéros à partir de 1."""
    from livraison.fichier_livraisons import lire_tableau
    saisie = pd.DataFrame({
        "Client": ["Awa", "", "Moussa", None],
        "Téléphone": ["77 000 00 01", "", "", None],
        "Position": ["14.6924, -17.4631", "", "texte sans position", None],
        "Colis": [2, None, None, None],
        "Créneau": ["9h-11h", "", "", None],
        "Adresse": ["Point E", "", "", None],
    })
    lecture = lire_tableau(saisie, resoudre=lambda u: None, premiere_ligne=1)
    assert len(lecture.livraisons) == 1 and lecture.livraisons[0]["colis"] == 2
    assert lecture.livraisons[0]["creneau_h"] == (9, 11)
    assert lecture.erreurs == ["Ligne 3 : position introuvable (cellule vide ou texte sans coordonnées)"]


def test_saisie_vide():
    from livraison.fichier_livraisons import lire_tableau
    vide = pd.DataFrame({"Client": [""] * 3, "Position": [""] * 3, "Colis": [None] * 3})
    assert lire_tableau(vide).erreurs == ["Aucune livraison : le tableau est vide."]


def test_position_dans_une_autre_colonne():
    """Lien ou coordonnées tapés dans la mauvaise case, ou colonne au nom inconnu : on les retrouve."""
    from livraison.fichier_livraisons import lire_tableau
    df = pd.DataFrame({"Client": ["Awa", "Moussa"], "Où livrer": ["", "https://maps.google.com/?q=14.75,-17.50"],
                       "Remarque": ["14.6924, -17.4631", "portail bleu"]})
    lecture = lire_tableau(df, resoudre=lambda u: None)
    assert [(l["lat"], l["lon"]) for l in lecture.livraisons] == [(14.6924, -17.4631), (14.75, -17.5)]
    assert not lecture.erreurs


def test_aucune_position_nulle_part():
    from livraison.fichier_livraisons import lire_tableau
    lecture = lire_tableau(pd.DataFrame({"Client": ["Awa"], "Quartier": ["Point E"]}))
    assert lecture.erreurs and lecture.erreurs[0].startswith("Aucune position trouvée")
