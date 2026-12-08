"""Écran « Aujourd'hui » de l'interface : ce qu'il faut régler avant le
départ, la journée de chaque livreur et les chiffres clés.

Fonctions pures qui renvoient du HTML (affiché par app.py avec
st.markdown). Tout texte venant du fichier de l'utilisateur (noms de
clients, de livreurs, adresses) est échappé.
"""

from __future__ import annotations

from dataclasses import dataclass
from html import escape
from urllib.parse import quote

import numpy as np

from .instance import Instance

# Une couleur par livreur (carte et frise). Contrastées sur fond clair,
# lisibles par les daltoniens pour les trois premières.
COULEURS_LIVREURS = ["#171717", "#A33F2B", "#2E5E8C", "#3F7D4E", "#8A5A9E", "#B8741A", "#1E7F86",
                     "#6B6A62", "#C2185B", "#5D4037"]

MARGE_CRENEAU_MIN = 15.0      # en dessous : créneau « serré »
MARGE_RETOUR_MIN = 15.0       # retour à moins de 15 min de la fin de journée
ECART_ROUTE_M = 300.0         # adresse à plus de 300 m d'une route : position douteuse

STYLE = """
<style>
.yo-entete{background:#171717;color:#F1EBDD;display:flex;align-items:center;gap:22px;padding:14px 22px;margin-bottom:8px;flex-wrap:wrap}
.yo-marque{font-family:'Archivo',sans-serif;font-stretch:125%;font-weight:900;font-size:24px;letter-spacing:.02em;display:flex;align-items:baseline;gap:2px}
.yo-marque i{width:8px;height:8px;background:#F3C943;display:inline-block}
.yo-entete .yo-titre{font-size:15px;color:#D6CFBE}
.yo-surtitre{font-family:'IBM Plex Mono',monospace;font-size:13px;letter-spacing:.1em;color:#5E5D55;margin:6px 0 8px}
.yo-h1{font-family:'Archivo',sans-serif;font-stretch:112%;font-weight:800;font-size:clamp(28px,3.4vw,44px);line-height:1.08;margin:0 0 18px;color:#171717}
.yo-h1 .yo-heure{font-family:'IBM Plex Mono',monospace;font-weight:600;background:#171717;color:#F3C943;padding:0 10px;white-space:nowrap}
.yo-bloc{background:#F8F4EA;border-top:3px solid #171717;margin-bottom:22px}
.yo-bloc-tete{display:flex;align-items:baseline;justify-content:space-between;padding:14px 18px 10px;border-bottom:1px solid #D9D0BC}
.yo-h2{font-family:'Archivo',sans-serif;font-stretch:125%;font-weight:800;font-size:15px;letter-spacing:.08em;margin:0;color:#171717}
.yo-compte{font-family:'IBM Plex Mono',monospace;font-weight:600;font-size:26px;color:#A33F2B}
.yo-point{display:grid;grid-template-columns:26px 104px minmax(0,1fr);gap:14px;align-items:start;padding:12px 18px;border-bottom:1px solid #E4DCC9}
.yo-point:last-child{border-bottom:none}
.yo-num{width:24px;height:24px;display:flex;align-items:center;justify-content:center;font-family:'IBM Plex Mono',monospace;font-weight:600;font-size:13px}
.yo-tag{justify-self:start;padding:3px 7px;font-family:'IBM Plex Mono',monospace;font-size:11px;font-weight:600;letter-spacing:.05em;border:1.5px solid}
.yo-point b{display:block;font-size:15px;font-weight:600;color:#171717}
.yo-point small{display:block;font-size:14px;line-height:1.45;color:#4E4D46;margin-top:2px}
.yo-rien{padding:14px 18px;font-size:15px;color:#3F7D4E;font-weight:600}
.yo-frise-tete{display:flex;justify-content:space-between;align-items:baseline;flex-wrap:wrap;gap:10px;padding-bottom:8px;border-bottom:3px solid #171717}
.yo-legende{display:flex;gap:14px;font-size:13px;color:#4E4D46}
.yo-legende span{display:flex;align-items:center;gap:6px}
.yo-ligne{display:grid;grid-template-columns:228px minmax(0,1fr) 92px;gap:16px;align-items:center;padding:12px 0;border-bottom:1px solid #D9D0BC}
.yo-nom{font-family:'Archivo',sans-serif;font-stretch:112%;font-weight:800;font-size:17px;display:flex;align-items:center;gap:8px;color:#171717}
.yo-nom i{width:11px;height:11px;display:inline-block;flex:none}
.yo-resume{font-size:13px;color:#4E4D46;margin-top:3px}
.yo-piste{position:relative;height:32px}
.yo-tour{position:absolute;top:5px;bottom:5px;display:flex;gap:2px;padding:3px;background:#F8F4EA}
.yo-tour span{flex:1 1 0}
.yo-heures{position:relative;height:16px;font-family:'IBM Plex Mono',monospace;font-size:12px;color:#4E4D46}
.yo-heures span{position:absolute;transform:translateX(-50%)}
.yo-retour{text-align:right;font-family:'IBM Plex Mono',monospace;font-size:12px;color:#4E4D46}
.yo-retour b{display:block;font-size:17px;color:#171717}
.yo-chiffres{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:1px;background:#D9D0BC;border-top:3px solid #171717;margin-bottom:22px}
.yo-chiffres>div{background:#F8F4EA;padding:14px 16px}
.yo-lab{font-family:'IBM Plex Mono',monospace;font-size:11px;letter-spacing:.05em;color:#4E4D46;display:block;white-space:nowrap}
.yo-val{font-family:'IBM Plex Mono',monospace;font-size:26px;font-weight:600;color:#171717;white-space:nowrap;display:block}
.yo-barre{color:#6E6A5E;text-decoration:line-through;text-decoration-thickness:2px}
.yo-large{grid-column:span 2;display:flex;align-items:center;gap:16px}
.yo-gain{font-family:'Archivo',sans-serif;font-stretch:112%;font-weight:800;font-size:34px;white-space:nowrap;color:#171717}
.yo-large p{margin:0;font-size:14px;line-height:1.45;color:#3E3D37}
.yo-message{font-family:'IBM Plex Mono',monospace;font-size:13px;line-height:1.6;white-space:pre-wrap;background:#fff;border:1px solid #D9D0BC;padding:12px 14px;max-height:260px;overflow:auto;color:#171717}
.yo-bouton{display:inline-block;padding:10px 16px;background:#171717;color:#F1EBDD !important;font-weight:600;font-size:14px;text-decoration:none !important;margin-top:10px}
.yo-bouton:hover{background:#A33F2B}
@media (max-width:1000px){.yo-val{font-size:21px}.yo-h2{font-size:13px}.yo-gain{font-size:28px}.yo-point{grid-template-columns:24px minmax(0,1fr)}.yo-tag{display:none}}
@media (max-width:640px){.yo-ligne{grid-template-columns:minmax(0,1fr) auto;grid-template-areas:'nom retour' 'piste piste';gap:6px 10px}.yo-ligne>:first-child{grid-area:nom}.yo-ligne>:last-child{grid-area:retour}.yo-piste,.yo-heures{grid-area:piste}.yo-retour b{display:inline;margin-left:4px}.yo-point{grid-template-columns:24px minmax(0,1fr)}.yo-tag{display:none}}
</style>
"""


def hm(minutes: float, debut_h: float) -> str:
    """Heure lisible « 09:05 » à partir de minutes depuis le début de journée."""
    total = int(round(debut_h * 60 + minutes))
    return f"{total // 60:02d}:{total % 60:02d}"


def duree(minutes: float) -> str:
    h, m = divmod(int(round(minutes)), 60)
    return f"{h} h {m:02d}" if h else f"{m} min"


@dataclass
class Point:
    niveau: str          # "bloquant" ou "verifier"
    titre: str
    detail: str


def _liste(noms: list[str], n: int = 3) -> str:
    noms = [escape(x) for x in noms]
    return ", ".join(noms[:n]) + (f" et {len(noms) - n} autre(s)" if len(noms) > n else "")


def a_regler(inst: Instance, programme: list[list[dict]], noms_livreurs: list[str], ecarts,
             trop_gros: list[str], erreurs: list[str], debut_h: float, journee_min: float) -> list[Point]:
    """Points à régler avant le départ, calculés sur le plan réel. Les points
    bloquants viennent en premier."""
    pts: list[Point] = []
    if erreurs:
        pts.append(Point("bloquant", "Plan incomplet",
                         escape("Certaines livraisons n'ont pas pu être placées : "
                                + " ; ".join(erreurs[:2])
                                + ". Allongez la journée ou élargissez les créneaux trop serrés.")))
    if trop_gros:
        pts.append(Point("bloquant", "Commande trop grosse pour un véhicule",
                         f"{_liste(trop_gros)} : ramenée(s) à la capacité d'un véhicule. "
                         "Prévoir un second passage ou un véhicule plus grand."))
    loin = [(inst.nom_noeud(i), float(ecarts[i])) for i in inst.clients if ecarts[i] > ECART_ROUTE_M]
    if loin:
        loin.sort(key=lambda x: -x[1])
        pts.append(Point("verifier", "Position douteuse" + (f" · {len(loin)} adresses" if len(loin) > 1 else ""),
                         f"{_liste([n for n, _ in loin])} : à plus de {ECART_ROUTE_M:.0f} m de toute rue "
                         f"(jusqu'à {loin[0][1]:.0f} m). Appeler le client ou corriger le point."))
    serres = []
    pleine_journee = journee_min - 1
    for k, liv in enumerate(programme):
        for t in liv:
            for c, h in t["arrets"]:
                a, b = inst.fenetres[c]
                if b - a < pleine_journee and b - h < MARGE_CRENEAU_MIN:
                    serres.append((b - h, inst.nom_noeud(c), noms_livreurs[k], h, a, b))
    if serres:
        serres.sort()
        m, nom, liv, h, a, b = serres[0]
        detail = (f"{escape(liv)} arrive chez {escape(nom)} vers {hm(h, debut_h)} pour un créneau "
                  f"{hm(a, debut_h)}‑{hm(b, debut_h)} : {m:.0f} min de marge.")
        if len(serres) > 1:
            detail += f" Aussi : {_liste([s[1] for s in serres[1:]])}."
        pts.append(Point("verifier", "Créneau serré" + (f" · {len(serres)} livraisons" if len(serres) > 1 else ""),
                         detail + " Prévenir le client que le livreur arrive en fin de créneau."))
    tard = [(noms_livreurs[k], liv[-1]["retour"]) for k, liv in enumerate(programme)
            if liv and journee_min - liv[-1]["retour"] < MARGE_RETOUR_MIN]
    if tard:
        pts.append(Point("verifier", "Retour tardif",
                         "; ".join(f"{escape(n)} rentre à {hm(r, debut_h)}" for n, r in tard)
                         + f", pour une fin de journée à {hm(journee_min, debut_h)}. "
                         "Le moindre retard fera dépasser l'horaire."))
    pts.sort(key=lambda p: p.niveau != "bloquant")
    return pts


def html_entete(titre: str) -> str:
    return (f'<div class="yo-entete"><span class="yo-marque">WAAJAL<i></i></span>'
            f'<span class="yo-titre">{escape(titre)}</span></div>')


def html_titre(nb_livraisons: int, nb_livreurs: int, dernier_retour: str, surtitre: str) -> str:
    livreurs = f"{nb_livreurs} livreur" + ("s" if nb_livreurs > 1 else "")
    return (f'<div class="yo-surtitre">{escape(surtitre)}</div>'
            f'<div class="yo-h1" role="heading" aria-level="1">{nb_livraisons} livraisons, {livreurs}.<br>'
            f'Dernier retour à <span class="yo-heure">{dernier_retour}</span></div>')


def html_points(points: list[Point]) -> str:
    lignes = []
    for n, p in enumerate(points, 1):
        if p.niveau == "bloquant":
            num, tag = "background:#A33F2B;color:#F8F4EA", "background:#A33F2B;color:#F8F4EA;border-color:#A33F2B"
            libelle = "BLOQUANT"
        else:
            num, tag = "background:#171717;color:#F1EBDD", "color:#171717;border-color:#171717"
            libelle = "À VÉRIFIER"
        lignes.append(f'<div class="yo-point"><span class="yo-num" style="{num}">{n}</span>'
                      f'<span class="yo-tag" style="{tag}">{libelle}</span>'
                      f'<div><b>{escape(p.titre)}</b><small>{p.detail}</small></div></div>')
    corps = "".join(lignes) if lignes else '<div class="yo-rien">Rien à régler : le plan est prêt à partir.</div>'
    compte = f"{len(points):02d}" if points else "00"
    return (f'<section class="yo-bloc"><div class="yo-bloc-tete"><div class="yo-h2" role="heading" aria-level="2">À RÉGLER AVANT LE DÉPART</div>'
            f'<span class="yo-compte">{compte}</span></div>{corps}</section>')


def html_frise(inst: Instance, programme: list[list[dict]], noms: list[str], resumes: list[str],
               debut_h: float, journee_min: float) -> str:
    """Journée de chaque livreur : une ligne par livreur, un bloc par tournée,
    une case par livraison (jaune si le client a un créneau)."""
    duree_h = journee_min / 60
    pas = 1 if duree_h <= 6 else 2
    graduations = []
    h = 0.0
    while h <= duree_h + 1e-9:
        pos = 100 * h / duree_h
        style = "left:0;transform:none" if h == 0 else ("right:0;left:auto;transform:none" if h >= duree_h - 1e-9
                                                         else f"left:{pos:.2f}%")
        graduations.append(f'<span style="{style}">{int(debut_h + h):02d}h</span>')
        h += pas
    fond = (f"background:repeating-linear-gradient(90deg,transparent 0,transparent "
            f"calc({100 * pas / duree_h:.3f}% - 1px),#D9D0BC calc({100 * pas / duree_h:.3f}% - 1px),"
            f"#D9D0BC {100 * pas / duree_h:.3f}%)")
    pleine = journee_min - 1
    lignes = []
    for k, liv in enumerate(programme):
        couleur = COULEURS_LIVREURS[k % len(COULEURS_LIVREURS)]
        blocs = []
        for t in liv:
            cases = []
            for c, _ in t["arrets"]:
                a, b = inst.fenetres[c]
                if b - a < pleine:
                    cases.append('<span style="background:#F3C943;box-shadow:inset 0 0 0 1.5px #171717"></span>')
                else:
                    cases.append(f'<span style="background:{couleur}"></span>')
            g = 100 * t["depart"] / journee_min
            w = 100 * (t["retour"] - t["depart"]) / journee_min
            blocs.append(f'<div class="yo-tour" style="left:{g:.2f}%;width:{w:.2f}%;'
                         f'box-shadow:inset 0 0 0 1.5px {couleur}">{"".join(cases)}</div>')
        retour = hm(liv[-1]["retour"], debut_h) if liv else "–"
        lignes.append(f'<div class="yo-ligne"><div><div class="yo-nom"><i style="background:{couleur}"></i>'
                      f'{escape(noms[k])}</div><div class="yo-resume">{escape(resumes[k])}</div></div>'
                      f'<div class="yo-piste" style="{fond}">{"".join(blocs)}</div>'
                      f'<div class="yo-retour">retour<b>{retour}</b></div></div>')
    return (f'<section style="margin-bottom:22px"><div class="yo-frise-tete"><div class="yo-h2" role="heading" aria-level="2">'
            f'LA JOURNÉE DE CHAQUE LIVREUR</div><span class="yo-legende">'
            f'<span>une case = une livraison</span>'
            f'<span><i style="width:11px;height:11px;background:#F3C943;box-shadow:inset 0 0 0 1.5px #171717;'
            f'display:inline-block"></i>avec créneau</span></span></div>'
            f'<div class="yo-ligne" style="padding:8px 0 0;border:none"><span></span>'
            f'<div class="yo-heures">{"".join(graduations)}</div><span></span></div>'
            f'{"".join(lignes)}</section>')


def html_chiffres(travail: float, ref_travail: float, charges: list[float], km: float,
                  a_des_creneaux: bool, nb_tournees: int) -> str:
    gain = 100 * (ref_travail - travail) / ref_travail if ref_travail else 0.0
    ref = ("par créneau puis par secteur" if a_des_creneaux
           else "par secteur, avec le meilleur ordre de passage dans chaque secteur")
    if gain >= 0.5:
        phrase = (f"de temps de travail, comparé à une planification à la main soignée {ref}. "
                  "C'est une estimation : le vrai gain dépend de votre façon de faire aujourd'hui.")
        gros = f"−{gain:.0f} %"
    else:
        phrase = f"Ici, la planification à la main soignée ({ref}) fait aussi bien que l'outil."
        gros = "="
    par_livreur = " · ".join(f'<span style="white-space:nowrap">{duree(c)}</span>' for c in charges)
    return (f'<div class="yo-chiffres">'
            f'<div><span class="yo-lab">TEMPS DE TRAVAIL</span><span class="yo-val">{duree(travail)}</span></div>'
            f'<div><span class="yo-lab">À LA MAIN, ESTIMÉ</span>'
            f'<span class="yo-val yo-barre">{duree(ref_travail)}</span></div>'
            f'<div class="yo-large"><span class="yo-gain">{gros}</span><p>{phrase}</p></div>'
            f'<div style="grid-column:span 2"><span class="yo-lab">EN TOURNÉE, PAR LIVREUR</span>'
            f'<span class="yo-val" style="font-size:19px;white-space:normal">{par_livreur}</span></div>'
            f'<div><span class="yo-lab">TOURNÉES</span><span class="yo-val">{nb_tournees}</span></div>'
            f'<div><span class="yo-lab">DISTANCE</span><span class="yo-val">{km:.0f} km</span></div>'
            f'</div>')


def numero_whatsapp(telephone: str) -> str:
    """Chiffres d'un numéro pour wa.me ; ajoute l'indicatif du Sénégal (221)
    aux numéros locaux à 9 chiffres. Vide si le numéro n'est pas exploitable."""
    chiffres = "".join(ch for ch in telephone if ch.isdigit())
    if chiffres.startswith("00"):
        chiffres = chiffres[2:]
    if len(chiffres) == 9:
        chiffres = "221" + chiffres
    return chiffres if 10 <= len(chiffres) <= 15 else ""


def lien_whatsapp(texte: str, telephone: str = "") -> str:
    num = numero_whatsapp(telephone)
    return f"https://wa.me/{num}?text={quote(texte)}" if num else f"https://wa.me/?text={quote(texte)}"


def resume_livreur(inst: Instance, liv: list[dict]) -> str:
    n = sum(len(t["arrets"]) for t in liv)
    colis = int(sum(inst.demandes[c] for t in liv for c, _ in t["arrets"]))
    return (f"{len(liv)} tournée" + ("s" if len(liv) > 1 else "") + f" · {n} livraisons · {colis} colis")


def charges_livreurs(programme: list[list[dict]]) -> list[float]:
    return [float(np.sum([t["retour"] - t["depart"] for t in liv])) for liv in programme]
