"""Vérification indépendante des résultats annoncés dans le deck.

- Contrôleur de faisabilité écrit ici, sans réutiliser verifier()/horaires().
- Reproduction des chiffres clés avec de nouveaux lancements.
- Références plus fortes que le découpage par zones, pour mesurer un gain prudent.
"""
import json, math, sys, time
from pathlib import Path

import numpy as np

R = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(R / "src"))

from livraison.dakar import DonneesDakar, generer_journee
from livraison.io_vrplib import lire_instance, lire_instance_creneaux
from livraison.planning import affecter_livreurs, temps_travail, attente_totale
from livraison.solveurs.constructifs import balayage, clarke_wright, faisable, _ppv_groupe
from livraison.solveurs.ortools_vrp import resoudre_ortools
from livraison.solveurs.recherche_locale import ruine_reconstruction

OUT = {}


# ---------- contrôleur indépendant ----------
def controle(inst, sol, eps=1e-6):
    err = []
    vus = [c for t in sol for c in t]
    clients = list(range(1, len(inst.demandes)))
    if sorted(vus) != clients:
        err.append("couverture")
    for t in sol:
        if sum(int(inst.demandes[c]) for c in t) > inst.capacite:
            err.append("capacite")
    if inst.fenetres is not None:
        T, a, b, s = inst.temps, inst.fenetres[:, 0], inst.fenetres[:, 1], inst.service
        for t in sol:
            h, p = float(a[0]), 0
            for c in t:
                arr = h + float(s[p]) + float(T[p, c])
                h = max(arr, float(a[c]))
                if h > b[c] + eps:
                    err.append(f"creneau {c}")
                p = c
            if t and h + float(s[p]) + float(T[p, 0]) > b[0] + eps:
                err.append("retour")
    return err


def cout(inst, sol):
    C = inst.cout
    return float(sum(C[i, j] for t in sol for i, j in zip([0, *t], [*t, 0])))


def two_opt_intra(inst, t):
    """2-opt dans une tournée (sans créneaux) : l'ordre parfait dans chaque zone."""
    C = inst.cout
    r = [0, *t, 0]
    amelio = True
    while amelio:
        amelio = False
        for i in range(1, len(r) - 2):
            for j in range(i + 1, len(r) - 1):
                nv = r[:i] + r[i:j + 1][::-1] + r[j + 1:]
                if sum(C[x, y] for x, y in zip(nv, nv[1:])) < sum(C[x, y] for x, y in zip(r, r[1:])) - 1e-9:
                    r, amelio = nv, True
    return r[1:-1]


def dispatcher_creneaux(inst):
    """Référence « dispatcher soigneux » avec créneaux : on groupe d'abord par
    créneau (les clients sans créneau à part), puis par secteur, et on enchaîne
    au plus proche client encore réalisable."""
    x0, y0 = inst.coords[0]
    a, b = inst.fenetres[:, 0], inst.fenetres[:, 1]
    jour = (a[0], b[0])
    classes = {}
    for c in inst.clients:
        cle = None if (a[c] <= jour[0] + 1e-6 and b[c] >= jour[1] - 1e-6) else float(a[c])
        classes.setdefault(cle, []).append(c)
    sol = []
    for cle, cl in classes.items():
        cl.sort(key=lambda i: math.atan2(inst.coords[i][1] - y0, inst.coords[i][0] - x0))
        groupes, g, q = [], [], 0
        for c in cl:
            if q + inst.demandes[c] > inst.capacite:
                groupes.append(g); g, q = [], 0
            g.append(c); q += inst.demandes[c]
        groupes.append(g)
        for g in groupes:
            sol.extend(_ppv_groupe(inst, g))
    return [t for t in sol if t]


def moy(x):
    return round(float(np.mean(x)), 2)


# ---------- 1. Réseau : cohérence des distances ----------
d = DonneesDakar.charger(R / "data" / "reseau_dakar.npz")
rz = d.reseau
OUT["reseau"] = dict(noeuds=int(len(rz.lon)), arcs=int(len(rz.origine)))
rng = np.random.default_rng(42)
pts = rng.choice(len(rz.lon), 40, replace=False)
D = rz.matrice(list(map(int, pts)), critere="distance")
lon, lat = rz.lon[pts], rz.lat[pts]
hav = np.zeros_like(D)
for i in range(len(pts)):
    dl = np.radians(lat - lat[i]); dn = np.radians(lon - lon[i])
    aa = np.sin(dl / 2) ** 2 + np.cos(np.radians(lat[i])) * np.cos(np.radians(lat)) * np.sin(dn / 2) ** 2
    hav[i] = 2 * 6371000 * np.arcsin(np.sqrt(aa))
m = ~np.eye(len(pts), dtype=bool) & np.isfinite(D)
ratio = D[m] / hav[m]
viol_tri = 0
for k in range(len(pts)):
    viol_tri += int(np.sum(D > D[:, [k]] + D[[k], :] + 1e-6))
OUT["reseau"].update(
    distance_route_sous_vol_oiseau=int(np.sum(ratio < 0.999)),
    detour_median=round(float(np.median(ratio)), 2),
    detour_p95=round(float(np.percentile(ratio, 95)), 2),
    violations_inegalite_triangulaire=viol_tri,
    paires_inaccessibles=int(np.sum(~np.isfinite(D))),
)
print(OUT["reseau"], flush=True)

# ---------- 2. CVRP Dakar : 120 livraisons en pointe ----------
res = []
for g in range(3):
    inst = generer_journee(d, 120, "Dakar-Plateau", capacite=20, periode="pointe", graine=g)
    z = balayage(inst)
    z2 = [two_opt_intra(inst, t) for t in z]
    cw = clarke_wright(inst)
    t0 = time.perf_counter()
    rr = ruine_reconstruction(inst, cw, duree=15, graine=g)
    dt = time.perf_counter() - t0
    for nom, s in [("zones", z), ("zones+2opt", z2), ("rr", rr)]:
        assert not controle(inst, s), (nom, controle(inst, s))
    res.append(dict(graine=g, zones=cout(inst, z), zones_2opt=cout(inst, z2), rr=cout(inst, rr),
                    liv_zones=len(affecter_livreurs(inst, z)), liv_rr=len(affecter_livreurs(inst, rr)),
                    calcul_s=round(dt, 1)))
    print(res[-1], flush=True)
OUT["cvrp_120_pointe"] = dict(
    detail=res,
    gain_vs_zones=moy([100 * (r["zones"] - r["rr"]) / r["zones"] for r in res]),
    gain_vs_zones_2opt=moy([100 * (r["zones_2opt"] - r["rr"]) / r["zones_2opt"] for r in res]),
)
print(OUT["cvrp_120_pointe"], flush=True)

# ---------- 3. Créneaux : 120 livraisons, 70 % avec créneau ----------
res = []
for g in range(3):
    inst = generer_journee(d, 120, "Dakar-Plateau", part_creneaux=0.7, graine=g)
    z = balayage(inst)
    dc = dispatcher_creneaux(inst)
    t0 = time.perf_counter()
    rr = ruine_reconstruction(inst, clarke_wright(inst), duree=20, graine=g)
    dt = time.perf_counter() - t0
    ligne = dict(graine=g, calcul_s=round(dt, 1))
    for nom, s in [("zones", z), ("dispatcher", dc), ("rr", rr)]:
        e = controle(inst, s)
        ligne[f"{nom}_faisable"] = not e
        ligne[f"{nom}_travail"] = round(temps_travail(inst, s))
        ligne[f"{nom}_attente"] = round(attente_totale(inst, s))
        ligne[f"{nom}_livreurs"] = len(affecter_livreurs(inst, s))
    res.append(ligne)
    print(ligne, flush=True)
OUT["creneaux_120_70"] = dict(
    detail=res,
    gain_vs_zones=moy([100 * (r["zones_travail"] - r["rr_travail"]) / r["zones_travail"] for r in res]),
    gain_vs_dispatcher=moy([100 * (r["dispatcher_travail"] - r["rr_travail"]) / r["dispatcher_travail"] for r in res]),
)
print(OUT["creneaux_120_70"], flush=True)

# ---------- 4. Bancs d'essai publics ----------
inst = lire_instance(R / "data/cvrplib/X-n101-k25.vrp")
opt = 27591
gaps = []
for g in range(3):
    s = ruine_reconstruction(inst, clarke_wright(inst), duree=10, graine=g)
    assert not controle(inst, s)
    gaps.append(100 * (cout(inst, s) - opt) / opt)
s = resoudre_ortools(inst, duree=10)
OUT["X-n101-k25"] = dict(rr_gaps=[round(x, 2) for x in gaps], rr_moy=moy(gaps),
                         ortools=round(100 * (cout(inst, s) - opt) / opt, 2), ortools_ok=not controle(inst, s))
print(OUT["X-n101-k25"], flush=True)

inst = lire_instance_creneaux(R / "data/solomon/RC208.vrp")
bks = 776.1
gaps = []
for g in range(2):
    s = ruine_reconstruction(inst, clarke_wright(inst), duree=30, graine=g)
    e = controle(inst, s)
    gaps.append((round(100 * (cout(inst, s) - bks) / bks, 2), not e, len(s)))
s = resoudre_ortools(inst, duree=30)
OUT["RC208"] = dict(rr=gaps, ortools=(round(100 * (cout(inst, s) - bks) / bks, 2), not controle(inst, s)))
print(OUT["RC208"], flush=True)

(R / "resultats" / "verification_independante.json").write_text(json.dumps(OUT, indent=1, ensure_ascii=False))
print("FINI")
