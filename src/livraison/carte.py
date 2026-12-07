"""Carte interactive des tournées (HTML, fond OpenStreetMap).

Chaque tournée suit le vrai tracé routier : entre deux arrêts consécutifs,
on reconstruit le chemin de Dijkstra intersection par intersection.
"""

from __future__ import annotations

from pathlib import Path

import folium

from .instance import Instance, charge, cout_tournee, nettoyer
from .reseau import Reseau

COULEURS = ["#e6194b", "#3cb44b", "#4363d8", "#f58231", "#911eb4", "#42d4f4", "#f032e6",
            "#9a6324", "#469990", "#800000", "#808000", "#000075", "#bfef45", "#fabed4"]


def carte_tournees(reseau: Reseau, inst: Instance, solution: list[list[int]],
                   fichier: str | Path, titre: str = "") -> Path:
    """Enregistre la carte interactive dans un fichier HTML."""
    fichier = Path(fichier)
    carte_folium(reseau, inst, solution, titre).save(str(fichier))
    return fichier


def carte_folium(reseau: Reseau, inst: Instance, solution: list[list[int]], titre: str = "",
                 etiquettes: list[str] | None = None, couleurs: list[str] | None = None,
                 tuiles: str = "OpenStreetMap", fond_attenue: bool = False) -> folium.Map:
    """Carte interactive (objet folium). `etiquettes` : nom de chaque tournée
    dans la légende (par défaut « Tournée k ») ; `couleurs` : couleur de chaque
    tournée (par exemple celle de son livreur) ; `tuiles` : fond de carte ;
    `fond_attenue` : fond en gris clair, pour que les tournées ressortent."""
    noeuds = inst.meta["noeuds_reseau"]
    _, pred = reseau.matrice(noeuds, inst.meta.get("critere", "temps"),
                             inst.meta.get("vehicule", "moto"), inst.meta.get("periode", "creuse"),
                             avec_chemins=True)
    lon, lat = inst.coords[:, 0], inst.coords[:, 1]
    # Molette désactivée : sinon, dans une page, la carte « capture » le défilement.
    m = folium.Map(location=[float(lat.mean()), float(lon.mean())], zoom_start=12, tiles=tuiles,
                   scrollWheelZoom=False)
    m.fit_bounds([[float(lat.min()), float(lon.min())], [float(lat.max()), float(lon.max())]], padding=(20, 20))

    for k, t in enumerate(nettoyer(solution)):
        couleur = couleurs[k] if couleurs else COULEURS[k % len(COULEURS)]
        nom = etiquettes[k] if etiquettes else f"Tournée {k + 1}"
        groupe = folium.FeatureGroup(
            name=f"{nom} : {len(t)} arrêts, {cout_tournee(inst, t):.0f} {inst.unite}")
        etapes = [0, *t, 0]
        trace = []
        for a, b in zip(etapes, etapes[1:]):
            chemin = Reseau.chemin(pred, a, noeuds[b])
            trace.extend((float(reseau.lat[n]), float(reseau.lon[n])) for n in chemin)
        folium.PolyLine(trace, color=couleur, weight=4, opacity=0.8).add_to(groupe)
        for rang, i in enumerate(t, 1):
            folium.CircleMarker(
                [float(lat[i]), float(lon[i])], radius=7, color=couleur, fill=True, fill_opacity=0.9,
                tooltip=f"{nom}, arrêt {rang} : {inst.nom_noeud(i)} ({inst.demandes[i]} colis)",
            ).add_to(groupe)
        groupe.add_to(m)

    folium.Marker([float(lat[0]), float(lon[0])], tooltip=inst.nom_noeud(0),
                  icon=folium.Icon(color="black", icon="home")).add_to(m)
    folium.LayerControl(collapsed=True).add_to(m)
    if fond_attenue:
        m.get_root().header.add_child(folium.Element(
            "<style>.leaflet-tile-pane{filter:grayscale(1) contrast(.85) brightness(1.06)}</style>"))
    if titre:
        m.get_root().html.add_child(folium.Element(
            f'<div style="position:fixed;top:10px;left:60px;z-index:9999;background:white;'
            f'padding:6px 10px;border-radius:6px;font:14px sans-serif;box-shadow:0 1px 4px #0004">'
            f"{titre}</div>"))
    return m


def _hhmm(minutes: float, debut_journee_h: float) -> str:
    total = int(round(debut_journee_h * 60 + minutes))
    return f"{total // 60}h{total % 60:02d}"


def feuilles_de_route(inst: Instance, solution: list[list[int]], journee_min: float = 480.0,
                      service_min: float = 5.0, debut_journee_h: float = 9.0) -> str:
    """Texte prêt à envoyer à chaque livreur (WhatsApp...), avec liens Google
    Maps. Les tournées sont d'abord réparties entre livreurs (un livreur peut
    en enchaîner plusieurs dans sa journée). Avec créneaux, chaque arrêt
    indique l'heure de passage prévue et le créneau du client."""
    from .instance import horaires
    from .planning import affecter_livreurs, duree_tournee

    livreurs = affecter_livreurs(inst, solution, journee_min, service_min)
    tw = inst.a_des_creneaux
    entete = f"{len(nettoyer(solution))} tournées, {len(livreurs)} livreurs"
    entete += (" (horaires prévus)" if tw else
               f" (journée de {journee_min / 60:.0f} h, {service_min:.0f} min par livraison)")
    blocs = [entete]
    for k, liv in enumerate(livreurs, 1):
        lignes = [f"*Livreur {k}* : {len(liv.tournees)} tournée(s), environ {liv.duree / 60:.1f} h"]
        for r, t in enumerate(liv.tournees, 1):
            if tw:
                dep, ret = liv.horaires[r - 1]
                passages, _ = horaires(inst, t, depart=dep)
                lignes.append(f"\n_Tournée {r}_ : départ {_hhmm(dep, debut_journee_h)}, retour "
                              f"{_hhmm(ret, debut_journee_h)}, {len(t)} arrêts, {charge(inst, t)} colis à charger")
            else:
                lignes.append(f"\n_Tournée {r}_ : {len(t)} arrêts, {charge(inst, t)} colis à charger, "
                              f"environ {duree_tournee(inst, t, service_min):.0f} min")
            for rang, i in enumerate(t, 1):
                ligne = f"{rang}. "
                if tw:
                    a, b = inst.fenetres[i]
                    ligne += f"{_hhmm(passages[rang - 1], debut_journee_h)} "
                    if b - a < inst.fenetres[0, 1] - inst.fenetres[0, 0]:
                        ligne += f"[créneau {_hhmm(a, debut_journee_h)}-{_hhmm(b, debut_journee_h)}] "
                ligne += (f"{inst.nom_noeud(i)} : {inst.demandes[i]} colis "
                          f"({inst.coords[i][1]:.5f}, {inst.coords[i][0]:.5f})")
                lignes.append(ligne)
            # Google Maps accepte une dizaine d'étapes par lien : on découpe si besoin
            pts = [inst.coords[i] for i in [0, *t, 0]]
            for debut in range(0, len(pts) - 1, 10):
                morceau = pts[debut: debut + 11]
                url = "https://www.google.com/maps/dir/" + "/".join(f"{p[1]:.5f},{p[0]:.5f}" for p in morceau)
                lignes.append(f"Itinéraire : {url}")
        blocs.append("\n".join(lignes))
    return "\n\n".join(blocs)


def figure_tournees(reseau: Reseau, inst: Instance, solution: list[list[int]],
                    fichier: str | Path, titre: str = "", ax=None) -> Path | None:
    """Image statique (PNG) : grands axes en fond, tournées en couleur.
    Ne dépend d'aucun service en ligne, utile pour un rapport."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np
    from matplotlib.collections import LineCollection

    noeuds = inst.meta["noeuds_reseau"]
    _, pred = reseau.matrice(noeuds, inst.meta.get("critere", "temps"),
                             inst.meta.get("vehicule", "moto"), inst.meta.get("periode", "creuse"),
                             avec_chemins=True)
    propre = ax is None
    if propre:
        fig, ax = plt.subplots(figsize=(11, 8))
    lon_min, lat_min = inst.coords.min(axis=0) - 0.01
    lon_max, lat_max = inst.coords.max(axis=0) + 0.01

    fond = np.isin(reseau.type_route, ["motorway", "trunk", "primary", "secondary", "tertiary"])
    segs = np.stack([np.column_stack([reseau.lon[reseau.origine[fond]], reseau.lat[reseau.origine[fond]]]),
                     np.column_stack([reseau.lon[reseau.destination[fond]], reseau.lat[reseau.destination[fond]]])],
                    axis=1)
    ax.add_collection(LineCollection(segs, colors="#cfcfcf", linewidths=0.6, zorder=1))

    for k, t in enumerate(nettoyer(solution)):
        couleur = COULEURS[k % len(COULEURS)]
        etapes = [0, *t, 0]
        xs, ys = [], []
        for a, b in zip(etapes, etapes[1:]):
            chemin = Reseau.chemin(pred, a, noeuds[b])
            xs.extend(reseau.lon[chemin]); ys.extend(reseau.lat[chemin])
        ax.plot(xs, ys, color=couleur, lw=1.8, alpha=0.85, zorder=2,
                label=f"Tournée {k + 1} : {len(t)} arrêts, {cout_tournee(inst, t):.0f} {inst.unite}")
        ax.scatter(inst.coords[t, 0], inst.coords[t, 1], s=22, color=couleur, edgecolor="white",
                   linewidth=0.6, zorder=3)
    ax.scatter(*inst.coords[0], marker="s", s=120, color="black", zorder=4, label=inst.nom_noeud(0))
    ax.set_xlim(lon_min, lon_max); ax.set_ylim(lat_min, lat_max)
    ax.set_aspect(1 / np.cos(np.deg2rad(14.72)))
    ax.set_xticks([]); ax.set_yticks([])
    ax.set_title(titre, fontsize=12)
    ax.legend(loc="lower right", fontsize=7, framealpha=0.9)
    if propre:
        fichier = Path(fichier)
        fig.tight_layout(); fig.savefig(fichier, dpi=140); plt.close(fig)
        return fichier
    return None
