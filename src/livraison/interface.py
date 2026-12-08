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
COULEURS_LIVREURS = ["#1B1B19", "#A33F2B", "#2E5E8C", "#3F7D4E", "#8A5A9E", "#B8741A", "#1E7F86",
                     "#6B6A62", "#C2185B", "#5D4037"]

MARGE_CRENEAU_MIN = 15.0      # en dessous : créneau « serré »
MARGE_RETOUR_MIN = 15.0       # retour à moins de 15 min de la fin de journée
ECART_ROUTE_M = 300.0         # adresse à plus de 300 m d'une route : position douteuse

STYLE = """
<style>
:root{--goudron:#1B1B19;--taxi:#F4C21B;--chaux:#FBFAF6;--sable:#F1EDE3;--trait:#DDD7CA;--gris:#5F5D56;--brique:#B23A26;--vert:#2E7A4B}
.yo-entete{background:var(--goudron);color:#F4F1E8;display:flex;align-items:center;gap:20px;padding:16px 22px;margin-bottom:14px;flex-wrap:wrap}
.yo-marque{font-family:'Archivo',sans-serif;font-stretch:125%;font-weight:900;font-size:25px;letter-spacing:.02em;display:flex;align-items:baseline;gap:3px}
.yo-marque i{width:9px;height:9px;background:var(--taxi);display:inline-block}
.yo-entete .yo-titre{font-size:15px;color:#CFCAB9}
.yo-etape{display:flex;align-items:center;gap:12px;margin:26px 0 10px}
.yo-etape b{width:28px;height:28px;flex:none;display:flex;align-items:center;justify-content:center;background:var(--goudron);color:var(--taxi);font-family:'Archivo',sans-serif;font-weight:800;font-size:15px}
.yo-etape span{font-family:'Archivo',sans-serif;font-stretch:115%;font-weight:800;font-size:20px;color:var(--goudron)}
.yo-etape small{font-size:14px;color:var(--gris);margin-left:auto;text-align:right}
.yo-h1{font-family:'Archivo',sans-serif;font-stretch:115%;font-weight:800;font-size:clamp(28px,3.6vw,46px);line-height:1.1;margin:4px 0 8px;color:var(--goudron)}
.yo-h1 .yo-heure{font-variant-numeric:tabular-nums;font-stretch:100%;background:var(--goudron);color:var(--taxi);padding:0 12px;white-space:nowrap}
.yo-sous{font-size:16px;color:var(--gris);margin:0 0 20px}
.yo-bloc{background:var(--sable);border-top:3px solid var(--goudron);margin-bottom:22px}
.yo-bloc-tete{display:flex;align-items:center;justify-content:space-between;padding:14px 18px 12px;border-bottom:1px solid var(--trait)}
.yo-h2{font-family:'Archivo',sans-serif;font-stretch:112%;font-weight:800;font-size:17px;margin:0;color:var(--goudron)}
.yo-compte{min-width:28px;height:28px;padding:0 8px;display:flex;align-items:center;justify-content:center;background:var(--brique);color:#fff;font-weight:700;font-size:15px;border-radius:14px;font-variant-numeric:tabular-nums}
.yo-point{display:grid;grid-template-columns:96px minmax(0,1fr);gap:14px;align-items:start;padding:13px 18px;border-bottom:1px solid var(--trait)}
.yo-point:last-child{border-bottom:none}
.yo-tag{justify-self:start;padding:2px 8px;font-size:12px;font-weight:700;border:1.5px solid;border-radius:3px;white-space:nowrap}
.yo-point b{display:block;font-size:15px;font-weight:700;color:var(--goudron)}
.yo-point small{display:block;font-size:14px;line-height:1.5;color:#45443F;margin-top:2px}
.yo-rien{padding:16px 18px;font-size:15px;color:var(--vert);font-weight:700;display:flex;gap:10px;align-items:center}
.yo-rien i{width:20px;height:20px;border-radius:10px;background:var(--vert);color:#fff;font-style:normal;font-size:13px;display:flex;align-items:center;justify-content:center}
.yo-frise-tete{display:flex;justify-content:space-between;align-items:baseline;flex-wrap:wrap;gap:10px;padding-bottom:8px;border-bottom:3px solid var(--goudron)}
.yo-legende{display:flex;gap:14px;font-size:13px;color:var(--gris)}
.yo-legende span{display:flex;align-items:center;gap:6px}
.yo-ligne{display:grid;grid-template-columns:228px minmax(0,1fr) 84px;gap:16px;align-items:center;padding:12px 0;border-bottom:1px solid var(--trait)}
.yo-nom{font-family:'Archivo',sans-serif;font-stretch:112%;font-weight:800;font-size:17px;display:flex;align-items:center;gap:8px;color:var(--goudron)}
.yo-nom i{width:11px;height:11px;display:inline-block;flex:none}
.yo-resume{font-size:13px;color:var(--gris);margin-top:3px}
.yo-piste{position:relative;height:32px}
.yo-tour{position:absolute;top:5px;bottom:5px;display:flex;gap:2px;padding:3px;background:var(--chaux)}
.yo-tour span{flex:1 1 0}
.yo-heures{position:relative;height:16px;font-size:12px;color:var(--gris);font-variant-numeric:tabular-nums}
.yo-heures span{position:absolute;transform:translateX(-50%)}
.yo-retour{text-align:right;font-size:12px;color:var(--gris)}
.yo-retour b{display:block;font-size:18px;color:var(--goudron);font-variant-numeric:tabular-nums}
.yo-chiffres{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:1px;background:var(--trait);border-top:3px solid var(--goudron);margin-bottom:22px}
.yo-chiffres>div{background:var(--sable);padding:14px 16px}
.yo-lab{font-size:13px;color:var(--gris);display:block;white-space:nowrap}
.yo-val{font-family:'Archivo',sans-serif;font-size:26px;font-weight:700;color:var(--goudron);white-space:nowrap;display:block;font-variant-numeric:tabular-nums}
.yo-barre{color:#7A766B;text-decoration:line-through;text-decoration-thickness:2px;font-weight:500}
.yo-large{grid-column:1/-1;display:flex;align-items:center;gap:16px}
.yo-gain{font-family:'Archivo',sans-serif;font-stretch:115%;font-weight:800;font-size:34px;white-space:nowrap;color:var(--goudron);font-variant-numeric:tabular-nums}
.yo-large p{margin:0;font-size:14px;line-height:1.45;color:#3E3D37}
.yo-tournee{margin:14px 0 4px;display:flex;flex-wrap:wrap;align-items:baseline;gap:4px 12px}
.yo-tournee b{font-family:'Archivo',sans-serif;font-stretch:112%;font-weight:800;font-size:16px}
.yo-tournee span{font-size:14px;color:var(--gris)}
.yo-arrets{border-top:1px solid var(--trait)}
.yo-arret{display:grid;grid-template-columns:54px minmax(0,1.4fr) 58px 104px minmax(0,1.6fr);gap:10px;align-items:baseline;padding:8px 2px;border-bottom:1px solid var(--trait);font-size:14px}
.yo-arret .h{font-weight:700;font-variant-numeric:tabular-nums}
.yo-arret .c b{font-weight:600}
.yo-arret .c small{display:block;color:var(--gris);font-size:13px}
.yo-arret .n{color:var(--gris);font-variant-numeric:tabular-nums}
.yo-arret .r{color:#45443F}
.yo-cren{display:inline-block;padding:1px 6px;background:var(--taxi);color:var(--goudron);font-size:12px;font-weight:700;border-radius:3px;font-variant-numeric:tabular-nums;white-space:nowrap}
.yo-itin{display:flex;flex-wrap:wrap;gap:6px 16px;margin:8px 0 6px;font-size:14px}
.yo-itin a{color:var(--goudron) !important;font-weight:600;text-decoration:underline;text-decoration-color:var(--taxi);text-decoration-thickness:3px;text-underline-offset:3px}
@media (max-width:1000px){.yo-val{font-size:21px}.yo-gain{font-size:28px}}
.yo-bloc.yo-ok{border-top-color:#2E7A4B}
@media (max-width:640px){.yo-chiffres{grid-template-columns:repeat(2,minmax(0,1fr))}.yo-ligne{grid-template-columns:minmax(0,1fr) auto;grid-template-areas:'nom retour' 'piste piste';gap:6px 10px}.yo-ligne>:first-child{grid-area:nom}.yo-ligne>:last-child{grid-area:retour}.yo-piste,.yo-heures{grid-area:piste}.yo-retour b{display:inline;margin-left:4px}.yo-point{grid-template-columns:minmax(0,1fr);gap:6px}.yo-etape small{display:none}
.yo-arret{grid-template-columns:50px minmax(0,1fr) auto;grid-template-areas:'h c n' 'h t t' 'h r r';row-gap:2px}.yo-arret .h{grid-area:h}.yo-arret .c{grid-area:c}.yo-arret .n{grid-area:n}.yo-arret .t{grid-area:t}.yo-arret .r{grid-area:r}.yo-arret .t:empty,.yo-arret .r:empty{display:none}}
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


def html_etape(numero: int, titre: str, aide: str = "") -> str:
    """En-tête d'une étape du parcours (1. livraisons, 2. journée, 3. plan)."""
    return (f'<div class="yo-etape" role="heading" aria-level="2"><b>{numero}</b><span>{escape(titre)}</span>'
            + (f'<small>{escape(aide)}</small>' if aide else "") + '</div>')


def html_titre(nb_livraisons: int, nb_livreurs: int, dernier_retour: str, sous_titre: str) -> str:
    livreurs = f"{nb_livreurs} livreur" + ("s" if nb_livreurs > 1 else "")
    livraisons = f"{nb_livraisons} livraison" + ("s" if nb_livraisons > 1 else "")
    return (f'<div class="yo-h1" role="heading" aria-level="2">{livraisons}, {livreurs}.<br>'
            f'Dernier retour à <span class="yo-heure">{dernier_retour}</span></div>'
            f'<p class="yo-sous">{escape(sous_titre)}</p>')


def html_points(points: list[Point]) -> str:
    lignes = []
    for p in points:
        if p.niveau == "bloquant":
            tag, libelle = "background:#B23A26;color:#fff;border-color:#B23A26", "Bloquant"
        else:
            tag, libelle = "color:#1B1B19;border-color:#1B1B19", "À vérifier"
        lignes.append(f'<div class="yo-point"><span class="yo-tag" style="{tag}">{libelle}</span>'
                      f'<div><b>{escape(p.titre)}</b><small>{p.detail}</small></div></div>')
    corps = ("".join(lignes) if lignes else
             '<div class="yo-rien"><i aria-hidden="true">✓</i>Rien à régler : le plan est prêt à partir.</div>')
    compte = f'<span class="yo-compte" aria-label="{len(points)} point(s)">{len(points)}</span>' if points else ""
    if not points:
        return (f'<section class="yo-bloc yo-ok">{corps}</section>')
    return (f'<section class="yo-bloc"><div class="yo-bloc-tete"><div class="yo-h2" role="heading" aria-level="3">'
            f'À régler avant le départ</div>{compte}</div>{corps}</section>')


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
            f"calc({100 * pas / duree_h:.3f}% - 1px),#DDD7CA calc({100 * pas / duree_h:.3f}% - 1px),"
            f"#DDD7CA {100 * pas / duree_h:.3f}%)")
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
                    cases.append('<span style="background:#F4C21B;box-shadow:inset 0 0 0 1.5px #1B1B19"></span>')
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
    return (f'<section style="margin-bottom:22px"><div class="yo-frise-tete"><div class="yo-h2" role="heading" aria-level="3">'
            f'La journée de chaque livreur</div><span class="yo-legende">'
            f'<span>une case = une livraison</span>'
            f'<span><i style="width:11px;height:11px;background:#F4C21B;box-shadow:inset 0 0 0 1.5px #1B1B19;'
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
            f'<div><span class="yo-lab">Temps de travail</span><span class="yo-val">{duree(travail)}</span></div>'
            f'<div><span class="yo-lab">À la main, estimé</span>'
            f'<span class="yo-val yo-barre">{duree(ref_travail)}</span></div>'
            f'<div><span class="yo-lab">Tournées</span><span class="yo-val">{nb_tournees}</span></div>'
            f'<div><span class="yo-lab">Distance</span><span class="yo-val">{km:.0f} km</span></div>'
            f'<div class="yo-large"><span class="yo-gain">{gros}</span><p>{phrase}</p></div>'
            f'<div style="grid-column:1/-1"><span class="yo-lab">En tournée, par livreur</span>'
            f'<span class="yo-val" style="font-size:19px;white-space:normal">{par_livreur}</span></div>'
            f'</div>')


def html_arrets(arrets: list[dict]) -> str:
    """Liste des arrêts d'une tournée (heure, client, colis, créneau, repère),
    lisible sur téléphone. Chaque arrêt : dict(heure, nom, telephone, colis, creneau, adresse)."""
    lignes = []
    for a in arrets:
        tel = f'<small>{escape(a["telephone"])}</small>' if a.get("telephone") else ""
        cren = f'<span class="yo-cren">{escape(a["creneau"])}</span>' if a.get("creneau") else ""
        colis = f'{a["colis"]} colis'
        lignes.append(f'<div class="yo-arret"><span class="h">{escape(a["heure"])}</span>'
                      f'<span class="c"><b>{escape(a["nom"])}</b>{tel}</span><span class="n">{colis}</span>'
                      f'<span class="t">{cren}</span><span class="r">{escape(a.get("adresse") or "")}</span></div>')
    return f'<div class="yo-arrets">{"".join(lignes)}</div>'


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
