"""Lecture du fichier de livraisons (Excel ou CSV) et export des tournées.

Le fichier d'entrée a une ligne par livraison. Les colonnes sont reconnues
de façon souple (majuscules, accents et variantes de nom ignorés) :

- client / nom                      : nom du client (facultatif)
- telephone / tel                   : numéro à appeler (facultatif)
- latitude + longitude              : position GPS
  OU position / lien / localisation : lien Google Maps ou texte « 14.69, -17.45 »
- colis / quantite                  : nombre de colis (1 par défaut)
- creneau                           : « 9h-11h », « 14:00-16:00 »… (facultatif)
  OU debut + fin                    : début et fin du créneau
- adresse / commentaire             : texte libre recopié sur la feuille de route
"""

from __future__ import annotations

import io
import re
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, time
from urllib.parse import unquote

import pandas as pd

from .reseau import EMPRISE_DAKAR

# ---------------------------------------------------------------------------
# Reconnaissance des colonnes
# ---------------------------------------------------------------------------
SYNONYMES = {
    "nom": ["client", "nom", "name", "destinataire", "nom client"],
    "telephone": ["telephone", "tel", "phone", "numero", "contact", "portable"],
    "lat": ["latitude", "lat"],
    "lon": ["longitude", "lon", "lng", "long"],
    "position": ["position", "lien", "localisation", "location", "maps", "lien maps", "google maps",
                 "coordonnees", "gps", "lien google maps"],
    "colis": ["colis", "quantite", "nb colis", "nombre de colis", "qte", "articles"],
    "creneau": ["creneau", "creneau horaire", "plage", "plage horaire", "horaire"],
    "debut": ["debut", "heure debut", "creneau debut", "debut creneau", "de"],
    "fin": ["fin", "heure fin", "creneau fin", "fin creneau", "a"],
    "adresse": ["adresse", "commentaire", "repere", "indication", "precision", "note", "remarque"],
}


def _normaliser(texte: str) -> str:
    texte = unicodedata.normalize("NFKD", str(texte)).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", " ", texte.lower()).strip()


def _associer_colonnes(colonnes) -> dict[str, str]:
    trouve = {}
    norm = {c: _normaliser(c) for c in colonnes}
    for cle, variantes in SYNONYMES.items():
        for c, n in norm.items():
            if c in trouve.values():
                continue
            if n in variantes or (len(n) > 3 and any(n.startswith(v) for v in variantes if len(v) > 3)):
                trouve[cle] = c
                break
    return trouve


# ---------------------------------------------------------------------------
# Positions GPS et heures
# ---------------------------------------------------------------------------
_MOTIFS_GPS = [
    r"!3d(-?\d+\.\d+)!4d(-?\d+\.\d+)",     # lieu épinglé : .../data=!3d14.69!4d-17.45 (prioritaire)
    r"@(-?\d+\.\d+),(-?\d+\.\d+)",         # centre de la vue : .../@14.69,-17.45,17z
    r"[?&](?:q|query|ll|destination|daddr)=(-?\d+\.\d+)(?:,|%2C)\s*(-?\d+\.\d+)",
    r"(-?\d{1,2}\.\d{2,})\s*[,; ]\s*(-?\d{1,3}\.\d{2,})",            # texte « 14.69, -17.45 »
]


def extraire_gps(texte) -> tuple[float, float] | None:
    """(lat, lon) depuis un lien Google Maps complet ou un texte ; None si introuvable.
    Ne lit pas les liens courts (maps.app.goo.gl/...), qui ne contiennent pas
    la position : voir `trouver_lien_court` et `resoudre_lien_court`."""
    if texte is None or (isinstance(texte, float) and pd.isna(texte)):
        return None
    texte = str(texte)
    for motif in _MOTIFS_GPS:
        m = re.search(motif, texte)
        if m:
            return float(m.group(1)), float(m.group(2))
    return None


# Liens courts produits par le bouton « Partager » de Google Maps.
_LIEN_COURT = re.compile(r"https?://(?:maps\.app\.goo\.gl|goo\.gl/maps|g\.co/kgs)/[A-Za-z0-9_\-]+")

# Position dans la page d'un lieu Google Maps, quand l'adresse finale n'en contient pas.
_MOTIFS_PAGE = [
    r"center=(-?\d+\.\d+)(?:%2C|,)(-?\d+\.\d+)",          # aperçu de la carte (balise og:image)
    r"markers=(-?\d+\.\d+)(?:%2C|,)(-?\d+\.\d+)",
]
_ETAT_INITIAL = re.compile(r"APP_INITIALIZATION_STATE=\[\[\[-?[\d.]+,(-?\d+\.\d+),(-?\d+\.\d+)\]")  # lon, lat


def trouver_lien_court(texte) -> str | None:
    if texte is None or (isinstance(texte, float) and pd.isna(texte)):
        return None
    m = _LIEN_COURT.search(str(texte))
    return m.group(0) if m else None


_DEJA_RESOLUS: dict[str, tuple[float, float]] = {}   # seuls les succès sont gardés : un échec se retente


def resoudre_lien_court(url: str, delai_s: float = 8.0) -> tuple[float, float] | None:
    """Ouvre un lien court Google Maps et lit la position : d'abord dans
    l'adresse finale après redirection, sinon dans la page. None si le lien
    est mort, expiré ou injoignable (pas de connexion)."""
    if url not in _DEJA_RESOLUS:
        gps = _ouvrir_lien_court(url, delai_s)
        if gps is None:
            return None
        _DEJA_RESOLUS[url] = gps
    return _DEJA_RESOLUS[url]


def _ouvrir_lien_court(url: str, delai_s: float) -> tuple[float, float] | None:
    import requests

    try:
        rep = requests.get(url, timeout=delai_s, allow_redirects=True,
                           headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                                    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
                                    "Accept-Language": "fr-FR,fr;q=0.9"})
    except Exception:
        return None
    for etape in [*(r.headers.get("Location", "") for r in rep.history), rep.url]:
        gps = extraire_gps(unquote(etape))
        if gps:
            return gps
    page = rep.text[:2_000_000] if rep.ok else ""
    for motif in _MOTIFS_PAGE:
        m = re.search(motif, page)
        if m:
            return float(m.group(1)), float(m.group(2))
    m = _ETAT_INITIAL.search(page)
    return (float(m.group(2)), float(m.group(1))) if m else None


def resoudre_liens_courts(liens, resoudre=resoudre_lien_court) -> dict[str, tuple[float, float] | None]:
    """Résout plusieurs liens courts en parallèle (8 à la fois)."""
    liens = list(dict.fromkeys(liens))
    if not liens:
        return {}
    with ThreadPoolExecutor(max_workers=8) as pool:
        return dict(zip(liens, pool.map(resoudre, liens)))


def lire_heure(valeur) -> float | None:
    """Heure en heures décimales (9h30 -> 9.5) ; None si vide ou illisible."""
    if valeur is None or (isinstance(valeur, float) and pd.isna(valeur)) or str(valeur).strip() == "":
        return None
    if isinstance(valeur, (datetime, pd.Timestamp)):
        return valeur.hour + valeur.minute / 60
    if isinstance(valeur, time):
        return valeur.hour + valeur.minute / 60
    if isinstance(valeur, (int, float)):
        return float(valeur) * 24 if 0 < float(valeur) < 1 else float(valeur)  # fraction de jour Excel
    m = re.fullmatch(r"\s*(\d{1,2})\s*(?:[h:]\s*(\d{0,2}))?\s*", str(valeur).lower())
    if not m:
        return None
    return int(m.group(1)) + (int(m.group(2)) if m.group(2) else 0) / 60


def lire_creneau(valeur) -> tuple[float, float] | None:
    """« 9h-11h », « 09:00 - 11:00 », « 14h à 16h » -> (9.0, 11.0)."""
    if valeur is None or (isinstance(valeur, float) and pd.isna(valeur)):
        return None
    morceaux = re.split(r"\s*(?:-|–|à|a|to|/)\s*", str(valeur).strip().lower())
    if len(morceaux) != 2:
        return None
    d, f = lire_heure(morceaux[0]), lire_heure(morceaux[1])
    return (d, f) if d is not None and f is not None and 0 <= d < f <= 24 else None


# ---------------------------------------------------------------------------
# Lecture
# ---------------------------------------------------------------------------
@dataclass
class Lecture:
    livraisons: list[dict] = field(default_factory=list)   # lignes valides
    erreurs: list[str] = field(default_factory=list)       # lignes rejetées
    avertissements: list[str] = field(default_factory=list)
    colonnes: dict = field(default_factory=dict)


def lire_livraisons(fichier, nom_fichier: str = "", resoudre=resoudre_lien_court) -> Lecture:
    """Lit un fichier Excel (.xlsx) ou CSV. `fichier` : chemin ou flux binaire.
    `resoudre` ouvre les liens courts Google Maps (remplaçable dans les tests)."""
    nom = (nom_fichier or str(getattr(fichier, "name", fichier))).lower()
    res = Lecture()
    try:
        if nom.endswith(".csv"):
            brut = fichier.read() if hasattr(fichier, "read") else open(fichier, "rb").read()
            texte = brut.decode("utf-8-sig", errors="replace")
            sep = ";" if texte.count(";") > texte.count(",") else ","
            df = pd.read_csv(io.StringIO(texte), sep=sep, dtype=str)
        else:
            df = pd.read_excel(fichier)
    except Exception:   # fichier abîmé, mauvais format, ancien .xls sans lecteur installé…
        res.erreurs.append("Fichier illisible. Ouvrez-le dans Excel et enregistrez-le au format .xlsx "
                           "(ou .csv), puis déposez-le à nouveau.")
        return res
    return lire_tableau(df, resoudre, res)


def lire_tableau(df: pd.DataFrame, resoudre=resoudre_lien_court, res: Lecture | None = None,
                 premiere_ligne: int = 2) -> Lecture:
    """Lit un tableau de livraisons déjà chargé (fichier, ou saisie dans l'application).
    `premiere_ligne` : numéro affiché pour la première ligne (2 dans Excel, sous les en-têtes)."""
    res = res or Lecture()
    df = df.reset_index(drop=True).replace(r"^\s*$", None, regex=True).dropna(how="all")
    if df.empty:
        res.erreurs.append("Aucune livraison : le tableau est vide.")
        return res

    col = _associer_colonnes(df.columns)
    res.colonnes = col
    def cellule_position(ligne):
        """Texte qui porte la position : la colonne « position » d'abord, sinon toute autre
        cellule contenant un lien ou des coordonnées (colonne mal nommée, ou case décalée)."""
        cellules = ([ligne[col["position"]]] if "position" in col else []) + [
            ligne[c] for c in df.columns if c not in (col.get("position"), col.get("lat"), col.get("lon"))]
        for v in cellules:
            if extraire_gps(v) is not None or trouver_lien_court(v):
                return v
        return None

    positions = {k: cellule_position(ligne) for k, ligne in df.iterrows()}
    if not ("lat" in col and "lon" in col) and all(v is None for v in positions.values()):
        res.erreurs.append("Aucune position trouvée : il faut un lien Google Maps ou des coordonnées "
                           "(« 14.69, -17.45 ») pour chaque livraison, ou deux colonnes Latitude et Longitude.")
        return res

    # Liens courts : une requête par lien, toutes en parallèle, avant de parcourir les lignes.
    a_ouvrir = [trouver_lien_court(v) for v in positions.values() if v is not None and extraire_gps(v) is None]
    courts = resoudre_liens_courts([u for u in a_ouvrir if u], resoudre)

    lon_min, lat_min, lon_max, lat_max = EMPRISE_DAKAR
    for k, ligne in df.iterrows():
        numero = k + premiere_ligne
        gps = None
        if "lat" in col and "lon" in col:
            try:
                gps = (float(str(ligne[col["lat"]]).replace(",", ".")),
                       float(str(ligne[col["lon"]]).replace(",", ".")))
                if gps[0] != gps[0] or gps[1] != gps[1]:   # NaN : cellules vides
                    gps = None
            except ValueError:
                gps = None
        if gps is None and positions[k] is not None:
            gps = extraire_gps(positions[k])
            court = trouver_lien_court(positions[k]) if gps is None else None
            if court:
                gps = courts.get(court)
                if gps is None:
                    res.erreurs.append(f"Ligne {numero} : le lien {court} n'a pas pu être ouvert (lien expiré, "
                                       "ou pas de connexion). Ouvrez-le dans Google Maps et copiez l'adresse "
                                       "complète de la page, ou les coordonnées.")
                    continue
        if gps is None:
            res.erreurs.append(f"Ligne {numero} : position introuvable (cellule vide ou texte sans coordonnées)")
            continue
        lat, lon = gps
        if not (lat_min <= lat <= lat_max and lon_min <= lon <= lon_max):
            if lon_min <= lat <= lon_max and lat_min <= lon <= lat_max:
                lat, lon = lon, lat   # latitude et longitude inversées
                res.avertissements.append(f"Ligne {numero} : latitude et longitude inversées, corrigé")
            else:
                res.erreurs.append(f"Ligne {numero} : position ({lat:.5f}, {lon:.5f}) hors de la zone de Dakar")
                continue

        colis = 1
        if "colis" in col and str(ligne[col["colis"]]).strip() not in ("", "nan"):
            try:
                colis = max(1, int(float(str(ligne[col["colis"]]).replace(",", "."))))
            except ValueError:
                res.avertissements.append(f"Ligne {numero} : nombre de colis illisible, 1 retenu")

        creneau = None
        if "creneau" in col:
            creneau = lire_creneau(ligne[col["creneau"]])
            brut = ligne[col["creneau"]]
            if creneau is None and not (brut is None or (isinstance(brut, float) and pd.isna(brut))
                                        or str(brut).strip() in ("", "nan")):
                res.avertissements.append(f"Ligne {numero} : créneau « {brut} » illisible, ignoré")
        elif "debut" in col and "fin" in col:
            d, f = lire_heure(ligne[col["debut"]]), lire_heure(ligne[col["fin"]])
            if d is not None and f is not None and f > d:
                creneau = (d, f)

        def texte(cle):
            if cle not in col:
                return ""
            v = ligne[col[cle]]
            return "" if v is None or (isinstance(v, float) and pd.isna(v)) else str(v).strip()

        res.livraisons.append(dict(
            ligne=numero, nom=texte("nom") or f"Client ligne {numero}", telephone=texte("telephone"),
            adresse=texte("adresse"), lat=lat, lon=lon, colis=colis, creneau_h=creneau,
        ))
    return res


# ---------------------------------------------------------------------------
# Modèle à remplir et export
# ---------------------------------------------------------------------------
def modele_excel() -> bytes:
    exemple = pd.DataFrame([
        {"Client": "Awa Ndiaye", "Téléphone": "77 000 00 01",
         "Position": "https://www.google.com/maps/@14.69240,-17.46310,17z", "Colis": 2,
         "Créneau": "9h-11h", "Adresse": "Point E, rue 3, en face de la boulangerie"},
        {"Client": "Moussa Diop", "Téléphone": "78 000 00 02", "Position": "14.74430, -17.51560",
         "Colis": 1, "Créneau": "", "Adresse": "Almadies, immeuble bleu"},
        {"Client": "Fatou Sarr", "Téléphone": "76 000 00 03", "Position": "14.76350, -17.43890",
         "Colis": 3, "Créneau": "14h-16h", "Adresse": "Parcelles U17"},
    ])
    aide = pd.DataFrame({"Colonne": ["Client", "Téléphone", "Position", "Colis", "Créneau", "Adresse"],
                         "Obligatoire": ["non", "non", "OUI", "non (1 par défaut)", "non", "non"],
                         "Comment la remplir": [
                             "Nom du client",
                             "Numéro à appeler à l'arrivée",
                             "Lien Google Maps (bouton « Partager », lien court accepté) ou « latitude, longitude ». "
                             "On peut aussi mettre deux colonnes Latitude et Longitude.",
                             "Nombre de colis à livrer",
                             "Plage horaire voulue par le client, ex. 9h-11h. Vide = toute la journée.",
                             "Repère, précision : recopié sur la feuille de route du livreur"]})
    tampon = io.BytesIO()
    with pd.ExcelWriter(tampon, engine="openpyxl") as w:
        exemple.to_excel(w, sheet_name="Livraisons", index=False)
        aide.to_excel(w, sheet_name="Aide", index=False)
        for feuille, largeurs in (("Livraisons", [18, 15, 55, 8, 10, 40]), ("Aide", [12, 20, 90])):
            for i, l in enumerate(largeurs):
                w.sheets[feuille].column_dimensions[chr(65 + i)].width = l
    return tampon.getvalue()


def tableau_tournees(lignes: list[dict]) -> bytes:
    """Export Excel des tournées : une ligne par arrêt, une feuille de résumé."""
    df = pd.DataFrame(lignes)
    resume = (df.groupby("Livreur")
                .agg(Tournées=("Tournée", "nunique"), Arrêts=("Client", "count"), Colis=("Colis", "sum"),
                     Début=("Heure prévue", "min"), Fin=("Heure prévue", "max"))
                .reset_index())
    tampon = io.BytesIO()
    with pd.ExcelWriter(tampon, engine="openpyxl") as w:
        resume.to_excel(w, sheet_name="Résumé", index=False)
        df.to_excel(w, sheet_name="Tournées", index=False)
        for i, l in enumerate([9, 9, 7, 12, 24, 15, 7, 12, 35, 11, 11, 50]):
            w.sheets["Tournées"].column_dimensions[chr(65 + i)].width = l
    return tampon.getvalue()
