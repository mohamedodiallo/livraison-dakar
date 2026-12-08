"""Compare les temps du modèle (voiture) aux temps « habituels » de Google Maps
(mardi 15 décembre 2026, départ 14:00 = heure creuse, 18:30 = heure de pointe)."""
import json, re, sys
from pathlib import Path
import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from livraison.dakar import DonneesDakar

ICI = Path(__file__).resolve().parent
P = json.load(open(ICI / "paires.json"))
G = {}
for l in open(ICI / "google_brut.txt"):
    m = re.match(r"(\w+)#(\d+): (\d+)[–-](\d+) min \| ([\d,]+) km", l.strip())
    per, i, a, b, km = m.group(1), int(m.group(2)), int(m.group(3)), int(m.group(4)), float(m.group(5).replace(",", "."))
    G[(per, i)] = dict(min=a, max=b, milieu=(a + b) / 2, km=km)

def comparer(R):
    nd_o, _ = R.noeud_le_plus_proche(np.array([p["o_lon"] for p in P]), np.array([p["o_lat"] for p in P]))
    nd_d, _ = R.noeud_le_plus_proche(np.array([p["d_lon"] for p in P]), np.array([p["d_lat"] for p in P]))
    noeuds = np.unique(np.concatenate([nd_o, nd_d])); k = {n: i for i, n in enumerate(noeuds)}
    res = {}
    for per in ("creuse", "pointe"):
        T = R.matrice(noeuds, "temps", "voiture", per)
        res[per] = np.array([T[k[o], k[d]] for o, d in zip(nd_o, nd_d)])
    Dk = R.matrice(noeuds, "distance", "voiture", "creuse")
    res["km"] = np.array([Dk[k[o], k[d]] for o, d in zip(nd_o, nd_d)])
    return res

if __name__ == "__main__":
    D = DonneesDakar.charger(ICI.parents[0] / "data" / "reseau_dakar.npz")
    r = comparer(D.reseau)
    gk = np.array([G[("creuse", i)]["km"] for i in range(len(P))])
    print(f"distances : modèle / Google = {np.median(r['km'] / gk):.2f} (médiane)")
    for per in ("creuse", "pointe"):
        g = np.array([G[(per, i)]["milieu"] for i in range(len(P))])
        lo = np.array([G[(per, i)]["min"] for i in range(len(P))]); hi = np.array([G[(per, i)]["max"] for i in range(len(P))])
        ratio = r[per] / g
        dans = np.mean((r[per] >= lo) & (r[per] <= hi))
        print(f"{per}: modèle / Google = {np.median(ratio):.2f} (médiane), écart absolu médian "
              f"{np.median(np.abs(r[per] - g)):.1f} min, {100*dans:.0f} % dans la fourchette Google")
