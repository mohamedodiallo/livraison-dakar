"""Interface : planifier les tournées de livraison d'une journée à Dakar.

Lancement :  streamlit run app.py
Puis ouvrir l'adresse affichée (http://localhost:8501) dans le navigateur.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import random
import re
import sys
from html import escape
from pathlib import Path

import numpy as np
import pandas as pd
import streamlit as st

RACINE = Path(__file__).resolve().parent
sys.path.insert(0, str(RACINE / "src"))

from livraison.carte import carte_folium  # noqa: E402
from livraison.dakar import DonneesDakar, construire_instance, generer_journee  # noqa: E402
from livraison.fichier_livraisons import (lire_livraisons, lire_tableau, modele_excel,  # noqa: E402
                                          tableau_tournees)
from livraison.instance import nettoyer, verifier  # noqa: E402
from livraison.interface import (COULEURS_LIVREURS, STYLE, Point, a_regler, charges_livreurs,  # noqa: E402
                                 html_arrets, html_chiffres, html_entete, html_etape, html_frise, html_points,
                                 html_titre, lien_whatsapp, numero_whatsapp, resume_livreur)
from livraison.planning import affecter_livreurs, programme_journee, temps_travail  # noqa: E402
from livraison.solveurs.constructifs import clarke_wright, planification_manuelle  # noqa: E402
from livraison.solveurs.recherche_locale import ruine_reconstruction  # noqa: E402

RESEAU = RACINE / "data" / "reseau_dakar.npz"

st.set_page_config(page_title="Waajal · tournées de livraison à Dakar", page_icon="🛵", layout="centered")

# Retouches : textes du dépôt de fichier en français, boutons sur une ligne, action
# principale en jaune (comme dans la maquette), styles de l'écran « Aujourd'hui ».
st.markdown("""<style>
@import url('https://fonts.googleapis.com/css2?family=Archivo:wdth,wght@62..125,400..900&display=swap');
.stApp {background: #FBFAF6;}
.stApp p, .stApp li, .stApp label, .stApp input, .stApp textarea, .stApp button, .stApp summary, .stApp td, .stApp th,
.stApp [data-testid="stMarkdownContainer"], .stApp code, .stApp pre {font-family: 'Archivo', sans-serif;}
.stApp code, .stApp pre {font-size: 14px; line-height: 1.55;}
[data-testid="stFileUploaderDropzoneInstructions"] {display: none;}
[data-testid="stFileUploaderDropzone"] button [data-testid="stMarkdownContainer"] p {display: none;}
[data-testid="stFileUploaderDropzone"] button [data-testid="stMarkdownContainer"]::after {content: "Choisir un fichier";}
.stButton button p, .stDownloadButton button p {white-space: nowrap;}
[data-testid="stBaseButton-primary"] {background: #F4C21B; color: #1B1B19; border: none; box-shadow: 0 3px 0 #1B1B19;
  font-weight: 700;}
[data-testid="stBaseButton-primary"]:hover {background: #E2B00F; color: #1B1B19; border: none;}
[data-testid="stBaseButton-primary"] p {font-weight: 700;}
[data-testid="stBaseLinkButton-primary"] {background: #F4C21B; color: #1B1B19; border: none; box-shadow: 0 3px 0 #1B1B19;}
[data-testid="stBaseLinkButton-primary"]:hover {background: #E2B00F; color: #1B1B19;}
[data-testid="stBaseLinkButton-primary"] p {font-weight: 700; color: #1B1B19;}
.block-container {padding-top: 2.2rem; max-width: 980px;}
[data-testid="stExpander"] summary p {font-weight: 600;}
@media (max-width: 640px) {[data-testid="stHorizontalBlock"] {row-gap: 0.4rem !important;}}
</style>""" + STYLE, unsafe_allow_html=True)


@st.cache_resource(show_spinner="Chargement du réseau routier de Dakar…")
def donnees() -> DonneesDakar:
    return DonneesDakar.charger(RESEAU)


def hhmm(minutes: float, debut_h: float) -> str:
    total = int(round(debut_h * 60 + minutes))
    return f"{total // 60:02d}:{total % 60:02d}"   # 09:05 : se lit et se trie bien, y compris dans Excel


def duree_txt(minutes: float) -> str:
    h, m = divmod(int(round(minutes)), 60)
    return f"{h} h {m:02d}" if h else f"{m} min"


def lien_maps(points: list[tuple[float, float]]) -> list[str]:
    """Liens d'itinéraire Google Maps : départ + 10 étapes au plus par lien
    (limite de Google Maps), morceaux de taille égale, chaque lien repartant
    du dernier arrêt du précédent."""
    n_liens = max(1, -(-(len(points) - 1) // 10))
    taille = -(-(len(points) - 1) // n_liens)
    liens = []
    for debut in range(0, len(points) - 1, taille):
        morceau = points[debut: debut + taille + 1]
        liens.append("https://www.google.com/maps/dir/" + "/".join(f"{la:.5f},{lo:.5f}" for la, lo in morceau))
    return liens


def pluriel(n: int, mot: str) -> str:
    return f"{n} {mot}" + ("s" if n > 1 else "")


PRENOMS = ["Awa", "Fatou", "Aminata", "Mariama", "Khady", "Ndèye", "Aïssatou", "Coumba", "Astou", "Bineta",
           "Moussa", "Mamadou", "Ibrahima", "Cheikh", "Ousmane", "Abdoulaye", "Modou", "Pape", "Babacar", "Aliou",
           "Saliou", "Assane", "Lamine", "Seynabou", "Rokhaya", "Adama", "Yacine", "Mame Diarra"]
NOMS = ["Diop", "Ndiaye", "Fall", "Sow", "Ba", "Gueye", "Faye", "Sarr", "Diallo", "Mbaye", "Ndao", "Cissé",
        "Thiam", "Seck", "Kane", "Diouf", "Sy", "Niang", "Sall", "Camara", "Touré", "Dieng"]
COMMERCES = ["Boutique", "Pharmacie", "Salon", "Quincaillerie", "Atelier", "Restaurant"]


def nom_exemple(rng: random.Random) -> str:
    if rng.random() < 0.15:
        return f"{rng.choice(COMMERCES)} {rng.choice(NOMS)}"
    return f"{rng.choice(PRENOMS)} {rng.choice(NOMS)}"


def heures(t: dt.time) -> float:
    return t.hour + t.minute / 60


def pied_de_page() -> None:
    st.markdown('<p style="margin-top:42px;font-size:13px;color:#5F5D56">Réseau routier © contributeurs '
                'OpenStreetMap (ODbL). Temps de trajet en voiture calibrés sur les temps habituels de Google Maps ; '
                'temps à moto estimés à partir de ceux de la voiture.</p>', unsafe_allow_html=True)


# ---------------------------------------------------------------------------
# Parcours en trois étapes, de haut en bas : 1. vos livraisons, 2. votre
# journée, 3. le plan. Les réglages de l'étape 2 sont lus en premier (ils
# servent aussi à fabriquer l'exemple) mais affichés après l'étape 1.
# ---------------------------------------------------------------------------
D = donnees()
st.markdown(html_entete("Tournées de livraison à Dakar"), unsafe_allow_html=True)
st.markdown("Donnez la liste des livraisons du jour. Waajal répartit les colis entre vos livreurs, choisit "
            "l'ordre de passage sur le vrai réseau routier de Dakar et prépare la feuille de route de chacun, "
            "prête à envoyer sur WhatsApp.")

zone_livraisons = st.container()
zone_journee = st.container()

with zone_journee:
    st.markdown(html_etape(2, "Votre journée", "d'où partent les livreurs, et quand"), unsafe_allow_html=True)
    cadre_journee = st.container(border=True)
with cadre_journee:
    lieux = sorted(set(D.quartiers_nom))
    c1, c2, c3 = st.columns([1.5, 1, 1.1])
    choix_depot = c1.selectbox("Dépôt, d'où partent les livreurs", ["Coordonnées GPS…"] + lieux,
                               index=1 + lieux.index("Dakar-Plateau") if "Dakar-Plateau" in lieux else 0)
    if choix_depot == "Coordonnées GPS…":
        gps = c1.text_input("Latitude, longitude du dépôt", "14.66732, -17.43797")
        try:
            lat_d, lon_d = (float(x) for x in gps.replace(";", ",").split(","))
        except ValueError:
            st.error("Écrivez la position du dépôt sous la forme 14.6673, -17.4380.")
            st.stop()
        depot, nom_depot = (lon_d, lat_d), "Dépôt"
    else:
        depot, nom_depot = D.position_quartier(choix_depot), f"Dépôt ({choix_depot})"
    vehicule = c2.segmented_control("Véhicule", ["moto", "voiture"], default="moto",
                                    format_func=str.capitalize) or "moto"
    choix_livreurs = c3.selectbox("Livreurs disponibles", ["Autant que nécessaire", *range(1, 21)],
                                  help="Avec plus de livreurs que le minimum, les journées sont plus courtes. "
                                       "Avec moins, Waajal vous dit combien il en manque.")
    nb_dispo = None if isinstance(choix_livreurs, str) else int(choix_livreurs)
    d1, d2, d3 = st.columns([0.75, 0.75, 2.1], vertical_alignment="bottom")
    debut_h = heures(d1.time_input("Début", dt.time(9, 0), step=1800))
    fin_h = heures(d2.time_input("Fin", dt.time(19, 0), step=1800))
    pointe = d3.toggle("Circulation d'heure de pointe", value=False,
                       help="Embouteillages du soir : temps de trajet plus longs, surtout en voiture.")
    if fin_h - debut_h < 2:
        st.error("La journée doit durer au moins 2 heures : vérifiez le début et la fin.")
        st.stop()
    with st.expander("Réglages avancés"):
        a1, a2, a3 = st.columns(3)
        capacite = a1.number_input("Colis par tournée", 1, 500, 20 if vehicule == "moto" else 60,
                                   help="Ce qu'un véhicule emporte en une fois.")
        service = a2.number_input("Minutes par livraison", 1, 30, 5,
                                  help="Temps passé chez chaque client : se garer, remettre le colis, encaisser.")
        duree_calcul = a3.slider("Temps de calcul (s)", 5, 60, 15,
                                 help="Plus long donne des tournées un peu meilleures, surtout au-delà de "
                                      "100 livraisons.")

journee_min = (fin_h - debut_h) * 60
periode = "pointe" if pointe else "creuse"

# ---------------------------------------------------------------------------
# 1. Les livraisons
# ---------------------------------------------------------------------------
deja_calcule = st.session_state.get("resultat") is not None
livraisons_avant = st.session_state.get("livraisons", [])
with zone_livraisons:
    resume_1 = (f"{pluriel(len(livraisons_avant), 'livraison')}, "
                f"{sum(l['colis'] for l in livraisons_avant)} colis" if livraisons_avant else
                "un fichier, une saisie ou un exemple")
    st.markdown(html_etape(1, "Vos livraisons", resume_1), unsafe_allow_html=True)
    section1 = st.expander("Liste des livraisons" if livraisons_avant else "Ajouter les livraisons du jour",
                           expanded=not deja_calcule)
onglet_fichier, onglet_saisie, onglet_exemple = section1.tabs(["Fichier", "Saisir", "Exemple"])

with onglet_fichier:
    st.caption("Fichier Excel ou CSV, une ligne par livraison, avec un lien Google Maps (court ou complet) "
               "ou un point GPS.")
    fichier = st.file_uploader("Fichier des livraisons", type=["xlsx", "xls", "csv"], label_visibility="collapsed")
    st.download_button("Télécharger le modèle Excel", modele_excel(), "modele_livraisons.xlsx")

with onglet_saisie:
    st.caption("Tapez les livraisons, ou collez-les depuis un tableur (Ctrl+V sur la première case). "
               "Position : le lien Google Maps envoyé par le client, ou «\u00a014.69,\u00a0-17.45\u00a0».")
    saisie = st.data_editor(
        pd.DataFrame({"Client": [""] * 3, "Position": [""] * 3, "Colis": [""] * 3, "Créneau": [""] * 3,
                      "Téléphone": [""] * 3, "Adresse": [""] * 3}),
        key="saisie", num_rows="dynamic", width="stretch", hide_index=True,
        column_config={
            "Client": st.column_config.TextColumn("Client", width=130),
            "Position": st.column_config.TextColumn("Position", width=190,
                                                    help="Lien Google Maps ou « latitude, longitude »"),
            "Colis": st.column_config.TextColumn("Colis", width=70, help="Nombre de colis ; 1 si vide"),
            "Créneau": st.column_config.TextColumn("Créneau", width=95,
                                                   help="Par exemple 9h-11h. Vide : toute la journée"),
            "Téléphone": st.column_config.TextColumn("Téléphone", width=115),
            "Adresse": st.column_config.TextColumn("Repère", width=152, help="Recopié sur la feuille de route"),
        })
    valider_saisie = st.button("Utiliser ces livraisons", type="primary")

with onglet_exemple:
    st.caption("Une journée inventée : des adresses tirées au hasard dans Dakar, dont certaines avec un "
               "créneau horaire. La même à chaque fois pour un nombre de livraisons donné.")
    nb_exemple = st.slider("Nombre de livraisons", 10, 200, 60, 10)
    essai = st.button("Essayer avec cet exemple")

if valider_saisie:
    with section1:
        with st.spinner("Lecture des livraisons…"):
            lecture = lire_tableau(saisie, premiere_ligne=1)
    st.session_state["lecture"] = lecture
    if lecture.livraisons:   # un tableau vide ou entièrement faux ne remplace pas la liste en cours
        st.session_state["livraisons"] = lecture.livraisons
        st.session_state.pop("resultat", None)
        st.rerun()

if essai:
    # Journée inventée, toujours la même pour un nombre de livraisons donné : la démonstration se refait à l'identique.
    graine = int(nb_exemple)
    inst_ex = generer_journee(D, int(nb_exemple), depot, part_creneaux=0.3,
                              duree_journee_min=journee_min, graine=graine)
    rng = random.Random(graine)
    st.session_state["livraisons"] = [
        dict(ligne=i + 1, nom=nom_exemple(rng), telephone="",
             adresse=(re.search(r"\((.*)\)", inst_ex.nom_noeud(i)) or [None, ""])[1],
             lat=float(inst_ex.coords[i, 1]), lon=float(inst_ex.coords[i, 0]), colis=int(inst_ex.demandes[i]),
             creneau_h=(None if inst_ex.fenetres[i, 1] - inst_ex.fenetres[i, 0] >= journee_min
                        else (debut_h + inst_ex.fenetres[i, 0] / 60, debut_h + inst_ex.fenetres[i, 1] / 60)))
        for i in inst_ex.clients]
    st.session_state.pop("lecture", None)
    st.session_state.pop("resultat", None)
    st.rerun()

if fichier is not None and st.session_state.get("fichier") != (fichier.name, fichier.size):
    with section1:
        with st.spinner("Lecture du fichier…"):
            lecture = lire_livraisons(fichier, fichier.name)
    st.session_state["fichier"] = (fichier.name, fichier.size)
    st.session_state["livraisons"] = lecture.livraisons
    st.session_state["lecture"] = lecture
    st.session_state.pop("resultat", None)
    st.rerun()

lecture = st.session_state.get("lecture")
if lecture is not None:
    for e in lecture.erreurs:
        section1.error(e)
    for a in lecture.avertissements:
        section1.warning(a)

livraisons = st.session_state.get("livraisons", [])
if livraisons:
    apercu = pd.DataFrame([{
        "Client": l["nom"], "Adresse": l["adresse"], "Téléphone": l["telephone"], "Colis": l["colis"],
        "Créneau": (f"{hhmm(0, l['creneau_h'][0])}-{hhmm(0, l['creneau_h'][1])}" if l["creneau_h"] else ""),
        "Latitude": round(l["lat"], 5), "Longitude": round(l["lon"], 5),
    } for l in livraisons])
    nb_creneaux = int((apercu["Créneau"] != "").sum())
    section1.markdown(f"**{pluriel(len(livraisons), 'livraison')}**, {int(apercu['Colis'].sum())} colis, "
                      f"{nb_creneaux} avec un créneau.")
    section1.dataframe(apercu.drop(columns=[c for c in ("Adresse", "Téléphone", "Créneau") if (apercu[c] == "").all()]),
                       width="stretch", hide_index=True, height=min(250, 38 + 35 * len(livraisons)))

# ---------------------------------------------------------------------------
# Fin de l'étape 2 : lancer le calcul
# ---------------------------------------------------------------------------
hors_journee = [l for l in livraisons if l["creneau_h"] and (l["creneau_h"][1] <= debut_h or l["creneau_h"][0] >= fin_h)]
# Ce qui détermine les tournées : si l'un de ces éléments change, le résultat affiché n'est plus valable.
empreinte = hashlib.sha256(repr((depot, vehicule, debut_h, fin_h, int(capacite), float(service), periode,
                                 [(l["lat"], l["lon"], l["colis"], l["creneau_h"]) for l in livraisons]))
                           .encode()).hexdigest()
res = st.session_state.get("resultat")
perime = res is not None and res.get("empreinte") != empreinte
with cadre_journee:
    if hors_journee:
        st.error(f"{pluriel(len(hors_journee), 'créneau')} en dehors de la journée de travail "
                 f"({hhmm(0, debut_h)}–{hhmm(0, fin_h)}) : "
                 + ", ".join(l["nom"] for l in hors_journee[:5]) + ("…" if len(hors_journee) > 5 else "")
                 + ". Élargissez la journée ci-dessus, ou corrigez ces créneaux dans la liste.")
    b1, b2 = st.columns([1, 2.4], vertical_alignment="center")
    if res is None or perime:
        lancer = b1.button("Préparer la journée", type="primary", width="stretch",
                           disabled=not livraisons or bool(hors_journee))
        b2.caption(f"{pluriel(len(livraisons), 'livraison')} à répartir, environ {duree_calcul + 5} secondes de calcul."
                   if livraisons else "Ajoutez d'abord les livraisons du jour, à l'étape 1.")
    else:
        lancer = b1.button("Recalculer", width="stretch")
        b2.caption(f"Journée préparée à {res['calcule_a']} avec ces livraisons et ces réglages.")

if not livraisons or hors_journee:
    pied_de_page()
    st.stop()

if lancer:
    clients = [dict(nom=l["nom"], lon=l["lon"], lat=l["lat"], colis=min(l["colis"], capacite),
                    creneau=None if not l["creneau_h"] else
                    (max(0.0, (l["creneau_h"][0] - debut_h) * 60), min(journee_min, (l["creneau_h"][1] - debut_h) * 60)))
               for l in livraisons]
    trop_gros = [l["nom"] for l in livraisons if l["colis"] > capacite]
    with st.status("Calcul en cours…", expanded=True) as statut:
        st.write("Calcul des trajets sur le réseau routier (plus courts chemins)…")
        inst, ecarts = construire_instance(D, depot, clients, int(capacite), vehicule=vehicule, periode=periode,
                                           duree_journee_min=journee_min, service_min=float(service),
                                           nom_depot=nom_depot)
        st.write("Première solution (algorithme des économies de Clarke et Wright)…")
        initiale = clarke_wright(inst)
        st.write(f"Optimisation ({duree_calcul} s)…")
        solution = ruine_reconstruction(inst, initiale, duree=float(duree_calcul))
        reference = planification_manuelle(inst)
        statut.update(label="Tournées calculées", state="complete", expanded=False)
    st.session_state["resultat"] = dict(inst=inst, solution=solution, reference=reference, ecarts=ecarts,
                                        trop_gros=trop_gros, debut_h=debut_h, service=float(service),
                                        journee_min=journee_min, nom_depot=nom_depot, empreinte=empreinte,
                                        # heure de Dakar = temps universel (GMT, sans heure d'été)
                                        calcule_a=dt.datetime.now(dt.timezone.utc).strftime("%H:%M"))
    st.rerun()  # réaffiche la page avec la liste repliée : le résultat remonte sous les yeux

if res is None or perime:
    if perime:
        st.markdown(html_etape(3, "Le plan de la journée"), unsafe_allow_html=True)
        st.warning("Les livraisons ou les réglages ont changé depuis le dernier calcul : "
                   "cliquez sur « Préparer la journée » pour obtenir des tournées à jour.")
    pied_de_page()
    st.stop()

inst, solution = res["inst"], nettoyer(res["solution"])
erreurs = verifier(inst, solution)
debut_r, journee_r = res["debut_h"], res["journee_min"]

programme = programme_journee(inst, solution, res["service"], 10.0, journee_r, nb_livreurs=nb_dispo)
travail = (temps_travail(inst, solution) if inst.a_des_creneaux
           else sum(t["retour"] - t["depart"] for liv in programme for t in liv))
dist = D.reseau.matrice(np.array(inst.meta["noeuds_reseau"]), "distance")
km = sum(dist[a, b] for t in solution for a, b in zip([0, *t], [*t, 0]))
ref = nettoyer(res["reference"])
ref_travail = (temps_travail(inst, ref) if inst.a_des_creneaux
               else sum(t["retour"] - t["depart"] for liv in programme_journee(inst, ref, res["service"], 10.0,
                                                                                journee_r) for t in liv))

# Noms et numéros des livreurs : saisis plus bas, dans les feuilles de route,
# et gardés d'un calcul à l'autre.
noms = [st.session_state.get(f"nom_liv_{k}", "").strip() or f"Livreur {k + 1}" for k in range(len(programme))]
tels = [st.session_state.get(f"tel_liv_{k}", "").strip() for k in range(len(programme))]
couleurs = [COULEURS_LIVREURS[k % len(COULEURS_LIVREURS)] for k in range(len(programme))]
charges = charges_livreurs(programme)

# ---------------------------------------------------------------------------
# 3. Aujourd'hui : ce qu'il faut régler, la journée de chacun, la carte
# ---------------------------------------------------------------------------
colis = int(inst.demandes[list(inst.clients)].sum())
dernier = max((liv[-1]["retour"] for liv in programme if liv), default=0.0)
depart_txt = res.get("nom_depot", "Dépôt").replace("Dépôt (", "").rstrip(")")
st.markdown(html_etape(3, "Le plan de la journée", f"préparé à {res['calcule_a']}"), unsafe_allow_html=True)
st.markdown(html_titre(len(livraisons), len(programme), hhmm(dernier, debut_r),
                       f"Départ de {depart_txt if depart_txt != 'Dépôt' else 'votre dépôt'}, {colis} colis à "
                       f"{vehicule}" + (", circulation d'heure de pointe." if periode == "pointe" else ".")),
            unsafe_allow_html=True)

points = a_regler(inst, programme, noms, res["ecarts"], res["trop_gros"], erreurs, debut_r, journee_r)
if nb_dispo is not None and len(programme) > nb_dispo:
    manque = len(programme) - nb_dispo
    points.insert(0, Point("bloquant", f"Il manque {pluriel(manque, 'livreur')}",
                           escape(f"Pour tout livrer dans la journée, il faut {len(programme)} livreurs ; "
                                  f"vous en avez {nb_dispo}. Ajoutez des livreurs, allongez la journée "
                                  "ou reportez des livraisons.")))
st.markdown(html_points(points), unsafe_allow_html=True)
st.markdown(html_chiffres(travail, ref_travail, charges, km, inst.a_des_creneaux, len(solution)),
            unsafe_allow_html=True)

st.markdown(html_frise(inst, programme, noms, [resume_livreur(inst, liv) for liv in programme],
                       debut_r, journee_r), unsafe_allow_html=True)
if len(programme) > 1:
    simple = affecter_livreurs(inst, solution, journee_r, res["service"], 10.0, equilibrer=False)
    max_simple = max(l.travail for l in simple)
    en_plus = len(programme) - len(simple)
    if max(charges) < max_simple - 1:
        st.caption(f"Tournées réparties pour équilibrer les journées : la plus chargée fait "
                   f"{duree_txt(max(charges))} en tournée, contre {duree_txt(max_simple)} en donnant "
                   "chaque tournée au premier livreur libre. "
                   + (f"Les {pluriel(en_plus, 'livreur')} en plus du minimum raccourcissent les journées ; "
                      "le travail total ne change pas." if en_plus > 0
                      else "Même nombre de livreurs, même travail total."))
    else:
        st.caption("Tournées réparties pour équilibrer les journées : avec ces tournées, "
                   "aucune autre répartition n'est plus équitable.")

etiquettes, couleurs_tournees, ordre = [], [], []
for k, liv in enumerate(programme):
    for r, t in enumerate(liv, 1):
        etiquettes.append(noms[k] + (f" · tournée {r}" if len(liv) > 1 else ""))
        couleurs_tournees.append(couleurs[k])
        ordre.append([c for c, _ in t["arrets"]])
st.iframe(carte_folium(D.reseau, inst, ordre, etiquettes=etiquettes, couleurs=couleurs_tournees,
                       fond_attenue=True).get_root().render(), height=500)

# ---------------------------------------------------------------------------
# 4. Feuilles de route : une par livreur, prête à envoyer
# ---------------------------------------------------------------------------
st.markdown('<div class="yo-frise-tete" style="margin:26px 0 12px"><div class="yo-h2" role="heading" aria-level="3">'
            'Feuilles de route</div><span class="yo-legende">nommez chaque livreur, puis envoyez-lui sa journée '
            'sur WhatsApp</span></div>', unsafe_allow_html=True)
lignes_excel, textes = [], []
for k, liv in enumerate(programme):
    nom = noms[k]
    nb = sum(len(t["arrets"]) for t in liv)
    texte = [f"Bonjour {nom}, voici ta journée : {pluriel(nb, 'livraison')}."]
    tournees_html = []
    for r, t in enumerate(liv, 1):
        arrets = t["arrets"]
        colis_t = sum(int(inst.demandes[c]) for c, _ in arrets)
        texte.append(f"\n*Tournée {r}* · départ du dépôt à {hhmm(t['depart'], debut_r)} · {colis_t} colis")
        lignes = []
        for rang, (c, h) in enumerate(arrets, 1):
            l = livraisons[c - 1]
            cren = (f"{hhmm(0, l['creneau_h'][0])}-{hhmm(0, l['creneau_h'][1])}" if l["creneau_h"] else "")
            lignes.append(dict(heure=hhmm(h, debut_r), nom=l["nom"], telephone=l["telephone"], colis=l["colis"],
                               creneau=cren, adresse=l["adresse"]))
            lignes_excel.append({"Livreur": nom, "Tournée": r, "Ordre": rang,
                                 "Heure prévue": hhmm(h, debut_r), "Client": l["nom"],
                                 "Téléphone": l["telephone"], "Colis": l["colis"], "Créneau": cren,
                                 "Adresse": l["adresse"], "Latitude": round(l["lat"], 6),
                                 "Longitude": round(l["lon"], 6),
                                 "Google Maps": f"https://www.google.com/maps?q={l['lat']:.6f},{l['lon']:.6f}"})
            texte.append(f"{rang}. {hhmm(h, debut_r)} {l['nom']}"
                         + (f" ({l['telephone']})" if l["telephone"] else "")
                         + f" · {l['colis']} colis" + (f" · créneau {cren}" if cren else "")
                         + (f" · {l['adresse']}" if l["adresse"] else ""))
        # du dépôt au dernier client : le livreur connaît le chemin du retour
        points_gps = [(inst.coords[0, 1], inst.coords[0, 0])] + \
                     [(inst.coords[c, 1], inst.coords[c, 0]) for c, _ in arrets]
        liens = lien_maps(points_gps)
        itin = []
        for n, url in enumerate(liens, 1):
            partie = f" (partie {n} sur {len(liens)})" if len(liens) > 1 else ""
            itin.append(f'<a href="{escape(url)}" target="_blank" rel="noopener">Itinéraire Google Maps{partie}</a>')
            texte.append(f"Itinéraire{partie} : {url}")
        tournees_html.append(
            f'<div class="yo-tournee"><b>Tournée {r}</b><span>départ {hhmm(t["depart"], debut_r)}, retour '
            f'{hhmm(t["retour"], debut_r)}, {colis_t} colis à charger</span></div>'
            + html_arrets(lignes) + f'<div class="yo-itin">{"".join(itin)}</div>')
    texte.append("\nBonne route !")
    message = "\n".join(texte)
    textes.append(message)
    with st.expander(f"{nom} · {pluriel(len(liv), 'tournée')}, {pluriel(nb, 'livraison')}, "
                     f"{hhmm(liv[0]['depart'], debut_r)} → {hhmm(liv[-1]['retour'], debut_r)}", key=f"feuille_{k}"):
        c_nom, c_tel, c_env = st.columns([1, 1, 1], vertical_alignment="bottom")
        c_nom.text_input("Nom du livreur", key=f"nom_liv_{k}", placeholder=f"Livreur {k + 1}")
        c_tel.text_input("Son numéro WhatsApp", key=f"tel_liv_{k}", placeholder="facultatif")
        c_env.link_button("Envoyer sur WhatsApp", lien_whatsapp(message, tels[k]), type="primary", width="stretch")
        if tels[k] and not numero_whatsapp(tels[k]):
            st.caption("Numéro non reconnu : WhatsApp vous demandera à qui envoyer le message.")
        st.markdown("".join(tournees_html), unsafe_allow_html=True)
        st.markdown("**Le message envoyé**")
        st.code(message, language=None, wrap_lines=True)

d1, d2 = st.columns(2)
d1.download_button("Télécharger les tournées (Excel)", tableau_tournees(lignes_excel), "tournees.xlsx",
                   width="stretch")
d2.download_button("Télécharger tous les messages (texte)", "\n\n".join(textes).encode("utf-8"),
                   "feuilles_de_route.txt", width="stretch")
pied_de_page()
