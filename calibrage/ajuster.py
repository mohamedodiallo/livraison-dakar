"""Ajuste les facteurs de temps par catégorie de route (voiture) sur les temps
« habituels » de Google Maps, avec validation croisée. Imprime les facteurs."""
import sys
from pathlib import Path
import numpy as np
from scipy.optimize import lsq_linear
from scipy.sparse.csgraph import dijkstra
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from analyse import P, G, ICI
from livraison.dakar import DonneesDakar
from livraison.reseau import _categorie

CATS = ("autoroute", "grands_axes", "axes_moyens", "defaut")
D = DonneesDakar.charger(ICI.parents[0] / "data" / "reseau_dakar.npz"); R = D.reseau
cat = np.array([CATS.index(_categorie(h)) for h in R.type_route])
base = R.longueur_m / 1000 / R.vitesse["voiture"] * 60           # minutes aux vitesses de base
nd_o, _ = R.noeud_le_plus_proche(np.array([p["o_lon"] for p in P]), np.array([p["o_lat"] for p in P]))
nd_d, _ = R.noeud_le_plus_proche(np.array([p["d_lon"] for p in P]), np.array([p["d_lat"] for p in P]))

def decomposer(f):
    """Plus courts chemins avec les facteurs f ; temps de base par catégorie sur chaque trajet."""
    poids = base * f[cat]
    g = R._graphe(poids)
    _, pred = dijkstra(g, directed=True, indices=nd_o, return_predecessors=True)
    # arc le moins cher pour chaque couple (o, d)
    ordre = np.lexsort((poids, R.destination, R.origine))
    o, d = R.origine[ordre], R.destination[ordre]
    premier = np.ones(len(o), bool); premier[1:] = (o[1:] != o[:-1]) | (d[1:] != d[:-1])
    arc = {(int(a), int(b)): int(i) for a, b, i in zip(o[premier], d[premier], ordre[premier])}
    X = np.zeros((len(P), len(CATS)))
    for j, (s, t) in enumerate(zip(nd_o, nd_d)):
        ch = R.chemin(pred, j, t)
        for a, b in zip(ch[:-1], ch[1:]):
            i = arc[(a, b)]
            X[j, cat[i]] += base[i]
    return X

def ajuster(lignes, per, constante, iterations=4):
    f = np.ones(len(CATS)); c = 0.0
    g = np.array([G[(per, i)]["milieu"] for i in range(len(P))])
    for _ in range(iterations):
        X = decomposer(f)
        A = X / g[:, None]; y = np.ones(len(P))
        if constante:
            A = np.hstack([A, (1 / g)[:, None]])
        lb = [0.5] * len(CATS) + ([0] if constante else []); ub = [6] * len(CATS) + ([10] if constante else [])
        sol = lsq_linear(A[lignes], y[lignes], bounds=(lb, ub))
        f = sol.x[:len(CATS)]; c = sol.x[len(CATS)] if constante else 0.0
    return f, c

def predire(f, c):
    return decomposer(f) @ f + c

if __name__ == "__main__":
    tout = np.arange(len(P))
    plis = [tout[k::4] for k in range(4)]
    for per in ("creuse", "pointe"):
        g = np.array([G[(per, i)]["milieu"] for i in range(len(P))])
        lo = np.array([G[(per, i)]["min"] for i in range(len(P))]); hi = np.array([G[(per, i)]["max"] for i in range(len(P))])
        for constante in (False, True):
            pred = np.zeros(len(P))
            for pli in plis:
                f, c = ajuster(np.setdiff1d(tout, pli), per, constante)
                pred[pli] = predire(f, c)[pli]
            f, c = ajuster(tout, per, constante)
            err = np.abs(pred - g) / g
            print(f"{per} constante={constante}: facteurs {np.round(f, 2)} c={c:.1f} | validation croisée : "
                  f"erreur relative médiane {100*np.median(err):.0f} %, ratio médian {np.median(pred/g):.2f}, "
                  f"{100*np.mean((pred>=lo)&(pred<=hi)):.0f} % dans la fourchette")
