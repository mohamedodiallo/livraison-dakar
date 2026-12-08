"""Interface : planifier les tournées de livraison d'une journée à Dakar.

Lancement :  streamlit run app.py
Puis ouvrir l'adresse affichée (http://localhost:8501) dans le navigateur.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
import streamlit as st

RACINE = Path(__file__).resolve().parent
sys.path.insert(0, str(RACINE / "src"))

from livraison.carte import carte_folium  # noqa: E402
from livraison.dakar import DonneesDakar, construire_instance, generer_journee  # noqa: E402
from livraison.fichier_livraisons import lire_livraisons, modele_excel, tableau_tournees  # noqa: E402
from livraison.instance import nettoyer, verifier  # noqa: E402
from livraison.interface import (COULEURS_LIVREURS, STYLE, a_regler, charges_livreurs, html_chiffres,  # noqa: E402
                                 html_entete, html_frise, html_points, html_titre, lien_whatsapp, numero_whatsapp,
                                 resume_livreur)
from livraison.planning import affecter_livreurs, programme_journee, temps_travail  # noqa: E402
from livraison.solveurs.constructifs import clarke_wright, planification_manuelle  # noqa: E402
from livraison.solveurs.recherche_locale import ruine_reconstruction  # noqa: E402

RESEAU = RACINE / "data" / "reseau_dakar.npz"

st.set_page_config(page_title="Waajal · tournées de livraison à Dakar", page_icon="🛵", layout="wide")

# Retouches : textes du dépôt de fichier en français, boutons sur une ligne, action
# principale en jaune (comme dans la maquette), styles de l'écran « Aujourd'hui ».
st.markdown("""<style>
[data-testid="stFileUploaderDropzoneInstructions"] {display: none;}
[data-testid="stFileUploaderDropzone"] button [data-testid="stMarkdownContainer"] p {display: none;}
[data-testid="stFileUploaderDropzone"] button [data-testid="stMarkdownContainer"]::after {content: "Choisir un fichier";}
.stButton button p, .stDownloadButton button p {white-space: nowrap;}
[data-testid="stBaseButton-primary"] {background: #F3C943; color: #171717; border: none; box-shadow: 0 3px 0 #171717;
  font-weight: 700;}
[data-testid="stBaseButton-primary"]:hover {background: #E8B92C; color: #171717; border: none;}
[data-testid="stBaseButton-primary"] p {font-weight: 700;}
[data-testid="stBaseLinkButton-primary"] {background: #F3C943; color: #171717; border: none; box-shadow: 0 3px 0 #171717;}
[data-testid="stBaseLinkButton-primary"]:hover {background: #E8B92C; color: #171717;}
[data-testid="stBaseLinkButton-primary"] p {font-weight: 700; color: #171717;}
.block-container {padding-top: 2.2rem;}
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
    """Liens d'itinéraire Google Maps (une dizaine d'étapes maximum par lien)."""
    liens = []
    for debut in range(0, len(points) - 1, 10):
        morceau = points[debut: debut + 11]
        liens.append("https://www.google.com/maps/dir/" + "/".join(f"{la:.5f},{lo:.5f}" for la, lo in morceau))
    return liens


# ---------------------------------------------------------------------------
# Barre latérale : réglages
# ---------------------------------------------------------------------------
D = donnees()
with st.sidebar:
    st.header("Réglages")
    lieux = sorted(set(D.quartiers_nom))
    choix_depot = st.selectbox("Dépôt (point de départ des livreurs)", ["Coordonnées GPS…"] + lieux,
                               index=1 + lieux.index("Dakar-Plateau") if "Dakar-Plateau" in lieux else 0)
    if choix_depot == "Coordonnées GPS…":
        gps = st.text_input("Latitude, longitude du dépôt", "14.66732, -17.43797")
        try:
            lat_d, lon_d = (float(x) for x in gps.replace(";", ",").split(","))
        except ValueError:
            st.error("Format attendu : 14.6673, -17.4380")
            st.stop()
        depot, nom_depot = (lon_d, lat_d), "Dépôt"
    else:
        depot, nom_depot = D.position_quartier(choix_depot), f"Dépôt ({choix_depot})"

    vehicule = st.radio("Véhicule", ["moto", "voiture"], horizontal=True)
    c1, c2 = st.columns(2)
    debut_h = c1.number_input("Début (h)", 5.0, 14.0, 9.0, 0.5)
    fin_h = c2.number_input("Fin (h)", 10.0, 23.0, 19.0, 0.5)
    with st.expander("Réglages avancés"):
        capacite = st.number_input("Colis par véhicule et par tournée", 1, 500, 20 if vehicule == "moto" else 60)
        service = st.number_input("Minutes passées par livraison", 1, 30, 5)
        pointe = st.toggle("Circulation d'heure de pointe", value=False,
                           help="Ralentit surtout les grands axes (VDN, autoroute, Corniche…)")
        duree_calcul = st.slider("Temps de calcul (s)", 5, 60, 15,
                                 help="Plus long = tournées un peu meilleures, surtout au-delà de 100 livraisons")
    st.caption("Réseau routier © contributeurs OpenStreetMap (ODbL). Vitesses et embouteillages : "
               "estimations à calibrer.")

journee_min = (fin_h - debut_h) * 60
periode = "pointe" if pointe else "creuse"

# ---------------------------------------------------------------------------
# 1. Les livraisons
# ---------------------------------------------------------------------------
st.markdown(html_entete("Tournées de livraison à Dakar"), unsafe_allow_html=True)
st.write("Déposez la liste des livraisons du jour : l'outil répartit les colis entre les livreurs, "
         "choisit l'ordre de passage sur le vrai réseau routier et prépare la feuille de route de chacun.")

deja_calcule = st.session_state.get("resultat") is not None
section1 = st.expander("1. Les livraisons du jour", expanded=not deja_calcule)
col_a, col_b = section1.columns(2, gap="large")
with col_a.container(border=True):
    st.markdown("**Vos livraisons**")
    st.caption("Fichier Excel ou CSV, une ligne par livraison, avec un lien Google Maps ou un point GPS.")
    fichier = st.file_uploader("Fichier des livraisons", type=["xlsx", "xls", "csv"], label_visibility="collapsed")
    st.download_button("Télécharger le modèle Excel", modele_excel(), "modele_livraisons.xlsx")
with col_b.container(border=True):
    st.markdown("**Pas de fichier sous la main ?**")
    st.caption("Essayez avec une journée inventée : des adresses tirées au hasard dans Dakar, "
               "dont certaines avec un créneau horaire.")
    nb_exemple = st.slider("Nombre de livraisons", 10, 200, 60, 10)
    essai = st.button("Essayer avec un exemple", type="primary")
if essai:
    inst_ex = generer_journee(D, int(nb_exemple), depot, part_creneaux=0.3,
                              duree_journee_min=journee_min, graine=int(time.time()) % 10_000)
    st.session_state["livraisons"] = [
        dict(ligne=i + 1, nom=inst_ex.nom_noeud(i), telephone="", adresse="",
             lat=float(inst_ex.coords[i, 1]), lon=float(inst_ex.coords[i, 0]), colis=int(inst_ex.demandes[i]),
             creneau_h=(None if inst_ex.fenetres[i, 1] - inst_ex.fenetres[i, 0] >= journee_min
                        else (debut_h + inst_ex.fenetres[i, 0] / 60, debut_h + inst_ex.fenetres[i, 1] / 60)))
        for i in inst_ex.clients]
    st.session_state.pop("resultat", None)

if fichier is not None and st.session_state.get("fichier") != (fichier.name, fichier.size):
    lecture = lire_livraisons(fichier, fichier.name)
    st.session_state["fichier"] = (fichier.name, fichier.size)
    st.session_state["livraisons"] = lecture.livraisons
    st.session_state["lecture"] = lecture
    st.session_state.pop("resultat", None)

lecture = st.session_state.get("lecture")
if lecture is not None and fichier is not None:
    for e in lecture.erreurs:
        section1.error(e)
    for a in lecture.avertissements:
        section1.warning(a)

livraisons = st.session_state.get("livraisons", [])
if not livraisons:
    st.caption("Déposez votre fichier, ou cliquez sur « Essayer avec un exemple ».")
    st.stop()

apercu = pd.DataFrame([{
    "Client": l["nom"], "Colis": l["colis"],
    "Créneau": (f"{hhmm(0, l['creneau_h'][0])}-{hhmm(0, l['creneau_h'][1])}" if l["creneau_h"] else "journée"),
    "Latitude": round(l["lat"], 5), "Longitude": round(l["lon"], 5), "Adresse": l["adresse"],
} for l in livraisons])
section1.write(f"**{len(livraisons)} livraisons**, {int(apercu['Colis'].sum())} colis, "
               f"{int((apercu['Créneau'] != 'journée').sum())} avec un créneau.")
section1.dataframe(apercu, width="stretch", hide_index=True, height=220)

hors_journee = [l for l in livraisons if l["creneau_h"] and (l["creneau_h"][1] <= debut_h or l["creneau_h"][0] >= fin_h)]
if hors_journee:
    st.error(f"{len(hors_journee)} créneau(x) en dehors de la journée de travail ({debut_h:g} h – {fin_h:g} h) : "
             + ", ".join(l["nom"] for l in hors_journee[:5]))
    st.stop()

# ---------------------------------------------------------------------------
# 2. Calcul
# ---------------------------------------------------------------------------
st.subheader("2. Calcul des tournées")
st.write(f"**{len(livraisons)} livraisons** prêtes. Le calcul prend environ {duree_calcul + 5} secondes.")
if st.button("Préparer la journée", type="primary"):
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
                                        journee_min=journee_min, nom_depot=nom_depot)
    st.rerun()  # réaffiche la page avec la liste repliée : le résultat remonte sous les yeux

res = st.session_state.get("resultat")
if res is None:
    st.stop()

inst, solution = res["inst"], nettoyer(res["solution"])
erreurs = verifier(inst, solution)
debut_r, journee_r = res["debut_h"], res["journee_min"]

programme = programme_journee(inst, solution, res["service"], 10.0, journee_r)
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
st.markdown(html_titre(len(livraisons), len(programme), hhmm(dernier, debut_r),
                       "TOURNÉES DU JOUR · " + res.get("nom_depot", "Dépôt").replace(" (", " ").rstrip(")").upper()
                       + f" · {colis} COLIS"),
            unsafe_allow_html=True)

gauche, droite = st.columns([1.25, 1], gap="large")
with gauche:
    points = a_regler(inst, programme, noms, res["ecarts"], res["trop_gros"], erreurs, debut_r, journee_r)
    st.markdown(html_points(points), unsafe_allow_html=True)
with droite:
    st.markdown(html_chiffres(travail, ref_travail, charges, km, inst.a_des_creneaux, len(solution)),
                unsafe_allow_html=True)

st.markdown(html_frise(inst, programme, noms, [resume_livreur(inst, liv) for liv in programme],
                       debut_r, journee_r), unsafe_allow_html=True)
if len(programme) > 1:
    simple = affecter_livreurs(inst, solution, journee_r, res["service"], 10.0, equilibrer=False)
    max_simple = max(l.travail for l in simple)
    if max(charges) < max_simple - 1:
        st.caption(f"Tournées réparties pour équilibrer les journées : la plus chargée fait "
                   f"{duree_txt(max(charges))} en tournée, contre {duree_txt(max_simple)} en donnant "
                   "chaque tournée au premier livreur libre. Même nombre de livreurs, même travail total.")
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
st.markdown('<div class="yo-frise-tete" style="margin:8px 0 12px"><div class="yo-h2" role="heading" aria-level="2">FEUILLES DE ROUTE</div>'
            '<span class="yo-legende">nommez chaque livreur, puis envoyez-lui sa journée sur WhatsApp</span></div>',
            unsafe_allow_html=True)
lignes_excel, textes = [], []
for k, liv in enumerate(programme):
    nom = noms[k]
    nb = sum(len(t["arrets"]) for t in liv)
    texte = [f"Bonjour {nom}, voici ta journée : {nb} livraisons."]
    with st.expander(f"{nom} · {len(liv)} tournée(s), {nb} livraisons, "
                     f"{hhmm(liv[0]['depart'], debut_r)} → {hhmm(liv[-1]['retour'], debut_r)}", key=f"feuille_{k}"):
        c_nom, c_tel = st.columns(2)
        c_nom.text_input("Nom du livreur", key=f"nom_liv_{k}", placeholder=f"Livreur {k + 1}")
        c_tel.text_input("Son numéro WhatsApp (facultatif)", key=f"tel_liv_{k}", placeholder="77 123 45 67")
        for r, t in enumerate(liv, 1):
            arrets = t["arrets"]
            colis_t = sum(int(inst.demandes[c]) for c, _ in arrets)
            st.markdown(f"**Tournée {r}** : départ {hhmm(t['depart'], debut_r)}, "
                        f"retour {hhmm(t['retour'], debut_r)}, {colis_t} colis à charger")
            texte.append(f"\n*Tournée {r}* · départ du dépôt à {hhmm(t['depart'], debut_r)} · {colis_t} colis")
            tab = []
            for rang, (c, h) in enumerate(arrets, 1):
                l = livraisons[c - 1]
                cren = (f"{hhmm(0, l['creneau_h'][0])}-{hhmm(0, l['creneau_h'][1])}" if l["creneau_h"] else "")
                tab.append({"#": rang, "Heure prévue": hhmm(h, debut_r), "Client": l["nom"],
                            "Téléphone": l["telephone"], "Colis": l["colis"], "Créneau": cren,
                            "Adresse": l["adresse"]})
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
            tab = pd.DataFrame(tab)
            vides = [col for col in ("Téléphone", "Créneau", "Adresse") if (tab[col] == "").all()]
            st.dataframe(tab.drop(columns=vides), width="stretch", hide_index=True)
            points_gps = [(inst.coords[0, 1], inst.coords[0, 0])] + \
                         [(inst.coords[c, 1], inst.coords[c, 0]) for c, _ in arrets] + \
                         [(inst.coords[0, 1], inst.coords[0, 0])]
            for n, url in enumerate(lien_maps(points_gps), 1):
                st.markdown(f"[Itinéraire Google Maps{f' (partie {n})' if len(points_gps) > 11 else ''}]({url})")
                texte.append(f"Itinéraire : {url}")
        texte.append("\nBonne route !")
        message = "\n".join(texte)
        st.markdown("**Message à envoyer**")
        st.code(message, language=None, wrap_lines=True)
        st.link_button("Ouvrir dans WhatsApp", lien_whatsapp(message, tels[k]), type="primary")
        if tels[k] and not numero_whatsapp(tels[k]):
            st.caption("Numéro non reconnu : WhatsApp vous demandera à qui envoyer le message.")
    textes.append(message)

d1, d2 = st.columns(2)
d1.download_button("Tournées (Excel)", tableau_tournees(lignes_excel), "tournees.xlsx", width="stretch")
d2.download_button("Messages WhatsApp (texte)", "\n\n".join(textes).encode("utf-8"), "feuilles_de_route.txt",
                   width="stretch")
