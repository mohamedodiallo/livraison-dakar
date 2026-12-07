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
import streamlit.components.v1 as components

RACINE = Path(__file__).resolve().parent
sys.path.insert(0, str(RACINE / "src"))

from livraison.carte import carte_folium  # noqa: E402
from livraison.dakar import DonneesDakar, construire_instance, generer_journee  # noqa: E402
from livraison.fichier_livraisons import lire_livraisons, modele_excel, tableau_tournees  # noqa: E402
from livraison.instance import cout_solution, nettoyer, verifier  # noqa: E402
from livraison.planning import affecter_livreurs, programme_journee, temps_travail  # noqa: E402
from livraison.solveurs.constructifs import balayage, clarke_wright  # noqa: E402
from livraison.solveurs.recherche_locale import ruine_reconstruction  # noqa: E402

RESEAU = RACINE / "data" / "reseau_dakar.npz"

st.set_page_config(page_title="Tournées de livraison · Dakar", page_icon="🛵", layout="wide")


@st.cache_resource(show_spinner="Chargement du réseau routier de Dakar…")
def donnees() -> DonneesDakar:
    return DonneesDakar.charger(RESEAU)


def hhmm(minutes: float, debut_h: float) -> str:
    total = int(round(debut_h * 60 + minutes))
    return f"{total // 60:02d}h{total % 60:02d}"   # 09h05 : se trie correctement dans Excel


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
    capacite = st.number_input("Colis par véhicule et par tournée", 1, 500, 20 if vehicule == "moto" else 60)
    pointe = st.toggle("Circulation d'heure de pointe", value=False,
                       help="Ralentit surtout les grands axes (VDN, autoroute, Corniche…)")
    c1, c2 = st.columns(2)
    debut_h = c1.number_input("Début (h)", 5.0, 14.0, 9.0, 0.5)
    fin_h = c2.number_input("Fin (h)", 10.0, 23.0, 19.0, 0.5)
    service = st.number_input("Minutes par livraison", 1, 30, 5)
    duree_calcul = st.slider("Temps de calcul (s)", 5, 60, 15,
                             help="Plus long = tournées un peu meilleures, surtout au-delà de 100 livraisons")
    st.caption("Réseau routier © contributeurs OpenStreetMap (ODbL). Vitesses et embouteillages : "
               "estimations à calibrer.")

journee_min = (fin_h - debut_h) * 60
periode = "pointe" if pointe else "creuse"

# ---------------------------------------------------------------------------
# 1. Les livraisons
# ---------------------------------------------------------------------------
st.title("🛵 Tournées de livraison à Dakar")
st.write("Déposez la liste des livraisons du jour : l'outil répartit les colis entre les livreurs, "
         "choisit l'ordre de passage sur le vrai réseau routier et prépare la feuille de route de chacun.")

st.subheader("1. Les livraisons du jour")
col_a, col_b, col_c = st.columns([2, 1, 1])
fichier = col_a.file_uploader("Fichier Excel ou CSV (une ligne par livraison)", type=["xlsx", "xls", "csv"])
col_b.download_button("📄 Télécharger le modèle Excel", modele_excel(), "modele_livraisons.xlsx",
                      use_container_width=True)
nb_exemple = col_c.number_input("Livraisons de la journée d'exemple", 10, 200, 60, 10)
if col_c.button("🎲 Essayer avec une journée d'exemple", use_container_width=True):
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
        st.error(e)
    for a in lecture.avertissements:
        st.warning(a)

livraisons = st.session_state.get("livraisons", [])
if not livraisons:
    st.info("Pas encore de livraisons : déposez un fichier, ou essayez la journée d'exemple.")
    st.stop()

apercu = pd.DataFrame([{
    "Client": l["nom"], "Colis": l["colis"],
    "Créneau": (f"{hhmm(0, l['creneau_h'][0])}-{hhmm(0, l['creneau_h'][1])}" if l["creneau_h"] else "journée"),
    "Latitude": round(l["lat"], 5), "Longitude": round(l["lon"], 5), "Adresse": l["adresse"],
} for l in livraisons])
st.write(f"**{len(livraisons)} livraisons**, {int(apercu['Colis'].sum())} colis, "
         f"{int((apercu['Créneau'] != 'journée').sum())} avec un créneau.")
with st.expander("Voir la liste"):
    st.dataframe(apercu, use_container_width=True, hide_index=True)

hors_journee = [l for l in livraisons if l["creneau_h"] and (l["creneau_h"][1] <= debut_h or l["creneau_h"][0] >= fin_h)]
if hors_journee:
    st.error(f"{len(hors_journee)} créneau(x) en dehors de la journée de travail ({debut_h:g} h – {fin_h:g} h) : "
             + ", ".join(l["nom"] for l in hors_journee[:5]))
    st.stop()

# ---------------------------------------------------------------------------
# 2. Calcul
# ---------------------------------------------------------------------------
st.subheader("2. Calcul des tournées")
if st.button("🚀 Calculer les tournées", type="primary"):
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
        reference = balayage(inst)
        statut.update(label="Tournées calculées", state="complete", expanded=False)
    st.session_state["resultat"] = dict(inst=inst, solution=solution, reference=reference, ecarts=ecarts,
                                        trop_gros=trop_gros, debut_h=debut_h, service=float(service),
                                        journee_min=journee_min)

res = st.session_state.get("resultat")
if res is None:
    st.stop()

inst, solution = res["inst"], nettoyer(res["solution"])
erreurs = verifier(inst, solution)
if erreurs:
    st.error("Solution incomplète : " + " ; ".join(erreurs[:3]) +
             ". Essayez une journée plus longue, plus de colis par véhicule ou moins de créneaux serrés.")

loin = [(inst.nom_noeud(i), int(res["ecarts"][i])) for i in inst.clients if res["ecarts"][i] > 300]
if loin:
    st.warning(f"{len(loin)} adresse(s) à plus de 300 m d'une route : vérifiez leur position. "
               + ", ".join(f"{n} ({d} m)" for n, d in loin[:5]))
if res["trop_gros"]:
    st.warning("Commandes plus grosses que la capacité d'un véhicule, ramenées à la capacité : "
               + ", ".join(res["trop_gros"][:5]))

programme = programme_journee(inst, solution, res["service"], 10.0, res["journee_min"])
travail = (temps_travail(inst, solution) if inst.a_des_creneaux
           else sum(t["retour"] - t["depart"] for liv in programme for t in liv))
dist = D.reseau.matrice(np.array(inst.meta["noeuds_reseau"]), "distance")
km = sum(dist[a, b] for t in solution for a, b in zip([0, *t], [*t, 0]))

ref = nettoyer(res["reference"])
ref_liv = len(affecter_livreurs(inst, ref, res["journee_min"], res["service"]))
ref_travail = (temps_travail(inst, ref) if inst.a_des_creneaux
               else sum(t["retour"] - t["depart"] for liv in programme_journee(inst, ref, res["service"], 10.0,
                                                                                res["journee_min"]) for t in liv))

# ---------------------------------------------------------------------------
# 3. Résultat
# ---------------------------------------------------------------------------
st.subheader("3. Résultat")
k1, k2, k3, k4 = st.columns(4)
k1.metric("Livreurs nécessaires", len(programme), delta=f"{len(programme) - ref_liv:+d} vs par zones"
          if ref_liv != len(programme) else None, delta_color="inverse")
k2.metric("Tournées", len(solution))
k3.metric("Temps de travail total", duree_txt(travail),
          delta=f"{100 * (travail - ref_travail) / ref_travail:+.0f} % vs par zones" if ref_travail else None,
          delta_color="inverse")
k4.metric("Distance totale", f"{km:.0f} km")
st.caption("« Par zones » : chaque livreur prend un secteur autour du dépôt et enchaîne au plus proche, "
           "comme une planification faite à la main.")

etiquettes = []
for k, liv in enumerate(programme, 1):
    for r, _ in enumerate(liv, 1):
        etiquettes.append(f"Livreur {k}" + (f" · tournée {r}" if len(liv) > 1 else ""))
ordre = [[c for c, _ in t["arrets"]] for liv in programme for t in liv]
components.html(carte_folium(D.reseau, inst, ordre, etiquettes=etiquettes).get_root().render(), height=560)

# Feuilles de route
lignes_excel, textes = [], []
for k, liv in enumerate(programme, 1):
    texte = [f"*Livreur {k}* · {sum(len(t['arrets']) for t in liv)} livraisons"]
    with st.expander(f"Livreur {k} : {len(liv)} tournée(s), {sum(len(t['arrets']) for t in liv)} livraisons, "
                     f"{hhmm(liv[0]['depart'], res['debut_h'])} → {hhmm(liv[-1]['retour'], res['debut_h'])}"):
        for r, t in enumerate(liv, 1):
            arrets = t["arrets"]
            colis = sum(int(inst.demandes[c]) for c, _ in arrets)
            st.markdown(f"**Tournée {r}** : départ {hhmm(t['depart'], res['debut_h'])}, "
                        f"retour {hhmm(t['retour'], res['debut_h'])}, {colis} colis à charger")
            texte.append(f"\n_Tournée {r}_ · départ {hhmm(t['depart'], res['debut_h'])} · {colis} colis")
            tab = []
            for rang, (c, h) in enumerate(arrets, 1):
                l = livraisons[c - 1]
                cren = (f"{hhmm(0, l['creneau_h'][0])}-{hhmm(0, l['creneau_h'][1])}" if l["creneau_h"] else "")
                tab.append({"#": rang, "Heure prévue": hhmm(h, res["debut_h"]), "Client": l["nom"],
                            "Téléphone": l["telephone"], "Colis": l["colis"], "Créneau": cren,
                            "Adresse": l["adresse"]})
                lignes_excel.append({"Livreur": k, "Tournée": r, "Ordre": rang,
                                     "Heure prévue": hhmm(h, res["debut_h"]), "Client": l["nom"],
                                     "Téléphone": l["telephone"], "Colis": l["colis"], "Créneau": cren,
                                     "Adresse": l["adresse"], "Latitude": round(l["lat"], 6),
                                     "Longitude": round(l["lon"], 6),
                                     "Google Maps": f"https://www.google.com/maps?q={l['lat']:.6f},{l['lon']:.6f}"})
                texte.append(f"{rang}. {hhmm(h, res['debut_h'])} {l['nom']}"
                             + (f" ({l['telephone']})" if l["telephone"] else "")
                             + f" · {l['colis']} colis" + (f" · créneau {cren}" if cren else "")
                             + (f" · {l['adresse']}" if l["adresse"] else ""))
            st.dataframe(pd.DataFrame(tab), use_container_width=True, hide_index=True)
            points = [(inst.coords[0, 1], inst.coords[0, 0])] + \
                     [(inst.coords[c, 1], inst.coords[c, 0]) for c, _ in arrets] + \
                     [(inst.coords[0, 1], inst.coords[0, 0])]
            for n, url in enumerate(lien_maps(points), 1):
                st.markdown(f"[🗺️ Itinéraire Google Maps{f' (partie {n})' if len(points) > 11 else ''}]({url})")
                texte.append(f"Itinéraire : {url}")
        st.code("\n".join(texte), language=None)
    textes.append("\n".join(texte))

d1, d2 = st.columns(2)
d1.download_button("⬇️ Tournées (Excel)", tableau_tournees(lignes_excel), "tournees.xlsx",
                   use_container_width=True)
d2.download_button("⬇️ Messages WhatsApp (texte)", "\n\n".join(textes).encode("utf-8"), "feuilles_de_route.txt",
                   use_container_width=True)
