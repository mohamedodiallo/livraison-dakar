# Waajal : tournées de livraison à Dakar

*Waajal* veut dire « préparer » en wolof : l'outil prépare la journée de livraison avant le départ des livreurs. (Nom provisoire.)

Planifier les tournées de plusieurs livreurs à Dakar : qui livre quoi, dans quel ordre,
en minimisant le temps ou la distance, sans dépasser la capacité des véhicules.

Le projet reprend le sujet du cours de Recherche Opérationnelle (DIC 1, EPT) et le
refait en entier : modélisation corrigée, vrai réseau routier, algorithmes validés
contre des optimums publiés.

## Utiliser l'outil

1. Double-cliquer sur **`lancer.bat`**. Au premier lancement, les bibliothèques
   s'installent, ce qui prend quelques minutes. Il faut Python ou Anaconda.
2. La page s'ouvre dans le navigateur (`http://localhost:8501`).
3. Donner les livraisons du jour, de trois façons au choix :
   - **Fichier** : déposer un fichier Excel ou CSV (le **modèle** se télécharge depuis la page) ;
   - **Saisir** : taper les livraisons dans le tableau de la page, ou les y coller depuis un tableur ;
   - **Exemple** : essayer sur une journée inventée, toujours la même pour un nombre de
     livraisons donné.
4. Régler le dépôt, le véhicule, le nombre de livreurs disponibles et les horaires, puis
   cliquer sur **Préparer la journée**. Avec plus de livreurs que le minimum, les
   journées sont plus courtes ; avec moins, l'outil dit combien il en manque. Si l'on
   change ensuite les livraisons ou les réglages, la page demande de relancer le calcul
   plutôt que d'afficher des tournées périmées.
5. Récupérer :
   - les points à régler avant le départ (position douteuse, créneau serré, retour tardif…) ;
   - la journée de chaque livreur et la carte des tournées, une couleur par livreur ;
   - la feuille de route de chaque livreur (heures de passage, liens Google Maps), avec
     un bouton qui ouvre WhatsApp, message déjà rédigé ;
   - l'export Excel et l'ensemble des messages en texte.

Dans le fichier, chaque livraison a besoin d'une **position**. Ce peut être un lien
Google Maps, complet ou court (`maps.app.goo.gl/…`, celui du bouton « Partager »),
des coordonnées « 14.69, -17.45 », ou deux colonnes Latitude et Longitude. Les liens
courts sont ouverts par l'application, ce qui demande une connexion. Les colonnes Client, Téléphone, Colis, Créneau (« 9h-11h ») et Adresse
sont facultatives.

Sans le lanceur : `pip install -e .` puis `streamlit run app.py`.

## Méthode

1. **Réseau routier réel.** Le graphe de Dakar vient d'OpenStreetMap, avec les sens
   uniques et des vitesses par type de route pour la moto et la voiture.
2. **Plus courts chemins.** Dijkstra calcule le meilleur trajet entre chaque paire de
   lieux à visiter. On obtient une matrice de distances ou de temps.
3. **Tournées.** On résout le CVRP sur cette matrice, avec plusieurs méthodes comparées.

La formulation mathématique et les corrections par rapport au rapport initial sont
détaillées dans [docs/modelisation.md](docs/modelisation.md).

## Résultats sur le vrai réseau de Dakar

**Le réseau.** OpenStreetMap (extrait du 5 décembre 2026), sur Dakar, Pikine,
Guédiawaye et Keur Massar : 153 000 intersections, 360 000 tronçons orientés avec
les sens uniques. Les distances obtenues sont réalistes : Plateau → Almadies
13,3 km, Plateau → Yoff 12,9 km, Plateau → Keur Massar 22,8 km.

**Le scénario.** Un dépôt au Plateau, des livreurs à moto portant 20 colis chacun,
1 à 3 colis par client. Les adresses sont tirées au hasard parmi les rues de
l'agglomération. On compare à une planification « par zones » : chaque livreur prend
un secteur, comme le ferait un dispatcher à la main.

Gain de temps de trajet par rapport à la planification par zones (moyenne sur
3 journées simulées) :

| Livraisons | Clarke-Wright | OR-Tools (15 s) | **Ruine-reconstruction (15 s)** |
|---:|---:|---:|---:|
| 30 | 2,5 % | 8,6 % | **8,6 %** (7,1 à 10,8) |
| 60 | 4,8 % | 9,5 % | **10,3 %** (7,9 à 13,6) |
| 120 | 10,0 % | 11,8 % | **15,8 %** (15,1 à 17,0) |

**Référence plus exigeante.** Si l'on donne en plus au découpage par zones le
meilleur ordre de passage dans chaque zone (2-opt), le gain restant est de 6 %
(30 livraisons), 7,5 % (60) et 14 % (120, heure de pointe). Avec créneaux, face
à un dispatcher qui regroupe d'abord par créneau puis par secteur, le temps de
travail baisse de 21 à 29 %. Ces chiffres viennent de
`scripts/verification_independante.py`, qui contrôle aussi chaque solution avec
un vérificateur écrit séparément. Toutes ces journées sont **simulées** : les
gains restent à confirmer sur des données réelles d'entreprise.

Le gain augmente avec le nombre de livraisons. Sur 120 livraisons :
- notre métaheuristique fait 4,5 % mieux qu'OR-Tools ;
- en heure de pointe, le travail tient en **4 livreurs au lieu de 5** avec la
  planification par zones (journée de 8 h, 5 min par livraison).

Le plus proche voisin, la logique « au feeling », fait jusqu'à 22 % moins bien que
la planification par zones.

Deux analyses complémentaires, détaillées dans [resultats/dakar/analyses.md](resultats/dakar/analyses.md) :
- **Emplacement du dépôt.** À clients égaux, un dépôt à Hann plutôt qu'au Plateau
  réduit le temps de trajet de 12 %. Au Plateau, le dépôt est au bout de la presqu'île,
  loin de la majorité des clients.
- **Heures de pointe.** Planifier avec les temps de pointe plutôt qu'en ignorant le
  trafic fait gagner environ 1 % en moto et 2 % en voiture. C'est peu, parce que le
  modèle de trafic est encore simple (un facteur par type de route).

Sorties produites : cartes interactives (`carte_*.html`), comparaisons en image
(`comparaison_*.png`) et feuilles de route par livreur avec liens Google Maps
(`feuilles_*.txt`).

## Avec créneaux horaires

Scénario : une part des clients a choisi un créneau de 2 h (9-11 h, 11-13 h…). La
journée de travail va de 9 h à 19 h, chaque livraison prend 5 min, et l'objectif
est le **temps de travail des livreurs** : trajets, livraisons et attentes.
Moyennes sur 3 journées, 20 s de calcul :

| Livraisons | Clients avec créneau | Par zones | **Optimisé (ruine-reconstruction)** | OR-Tools |
|---:|---:|---|---|---|
| 60 | 30 % | 1 344 min, 465 min d'attente, 5 livreurs | **760 min, 0 attente, 3-4 livreurs** | 765 min |
| 60 | 70 % | 2 104 min, 952 min d'attente, 6-8 livreurs | **841 min, 0 attente, 3 livreurs** | 855 min |
| 120 | 30 % | 2 527 min, 729 min d'attente, 7-9 livreurs | **1 423 min, 0 attente, 5-6 livreurs** | 1 460 min |
| 120 | 70 % | 4 547 min, 2 186 min d'attente, 14-17 livreurs | **1 572 min, 0 attente, 4-6 livreurs** | 1 605 min |

À lire avec prudence : la planification « par zones » gère les créneaux naïvement
(au plus proche client dont le créneau est encore tenable). Un dispatcher
expérimenté ferait mieux. Les gains de 40 à 65 % sont donc un plafond, pas une
promesse. En revanche, le résultat qualitatif est robuste : **planifier en
connaissant les créneaux supprime presque toute l'attente et réduit nettement le
nombre de livreurs.**

Une leçon de modélisation en chemin : minimiser seulement les kilomètres avec des
créneaux donne des tournées courtes mais pleines d'attentes. C'est pourquoi
l'objectif est le temps de travail (voir [docs/modelisation.md](docs/modelisation.md),
section 7).

Les feuilles de route indiquent l'heure de passage prévue chez chaque client
(`resultats/creneaux/feuilles_*.txt`).

## Équité entre livreurs

Une fois les tournées calculées, il faut dire quel livreur fait quelle tournée. La
règle simple, « chaque tournée au premier livreur libre », utilise le moins de
livreurs possible mais charge toujours le premier. Sur la journée de démonstration
(60 livraisons, 3 livreurs), un livreur passait 6 h 25 en tournée et un autre 1 h 20.

La répartition est maintenant un petit programme linéaire en nombres entiers
(`src/livraison/equite.py`, résolu exactement par HiGHS) : avec le même nombre de
livreurs et les mêmes tournées, minimiser la journée la plus chargée, sans jamais
donner à un livreur deux tournées qui se chevauchent (rechargement compris), puis,
à charge égale, raccourcir les amplitudes. Le temps de travail total ne change pas.
Sur la journée de démonstration : **3 h 35, 3 h 56 et 4 h 10** au lieu de 6 h 25,
3 h 56 et 1 h 20.

Sur 24 journées variées (40 à 90 livraisons, 30 ou 60 % de créneaux,
`scripts/experience_equite.py`) :

| | Règle simple | **Répartition équilibrée** |
|---|---:|---:|
| Écart moyen entre le livreur le plus et le moins chargé | 121 min | **52 min** |
| Journée la plus chargée | référence | **plus courte dans 17 cas sur 24** (−14 % en moyenne, jusqu'à −37 %), jamais plus longue |
| Temps de travail total, nombre de livreurs | référence | identiques |
| Temps de calcul | – | 0,15 s au plus |

Limites : quand les créneaux imposent des tournées à heure fixe, un écart peut
rester (jusqu'à 2 h dans un cas) parce qu'aucun partage de ces tournées ne fait
mieux. Le réduire demanderait de calculer les tournées et leur répartition
ensemble. Dans 8 cas sur 24, l'amplitude la plus longue (premier départ, dernier
retour) s'allonge un peu, de 3 min en moyenne. Le modèle est vérifié contre une
énumération exhaustive de toutes les répartitions (`tests/test_equite.py`).

## Validation sur les instances de référence (CVRPLIB)

Sur des instances dont l'optimum est publié, avec 10 s de calcul, écart à l'optimum :

| Instance | Clients | Plus proche voisin | Clarke-Wright | **Ruine-reconstruction** | OR-Tools |
|---|---:|---:|---:|---:|---:|
| E-n13-k4 | 12 | 53,9 % | 11,3 % | **0,00 %** | 0,00 % |
| P-n16-k8 | 15 | 10,4 % | 6,2 % | **0,00 %** | 0,00 % |
| A-n32-k5 | 31 | 46,1 % | 7,0 % | **0,00 %** | 0,00 % |
| X-n101-k25 | 100 | 52,0 % | 5,5 % | **0,00 à 1,1 %** | 5,4 à 5,7 % |

Avec créneaux horaires (instances de Solomon et Gehring & Homberger, 30 s de calcul),
écart à la meilleure solution publiée :

| Instance | Clients | Clarke-Wright | **Ruine-reconstruction** | OR-Tools |
|---|---:|---:|---:|---:|
| C101 | 100 | 12,2 % | **0,00 %** | 0,00 % |
| RC208 | 100 | 13,2 % | **0,45 à 0,66 %** | 3,94 % |
| C1_2_1 | 200 | 11,8 % | **0,00 à 0,10 %** | 3,53 % |

Tableau complet : [resultats/solomon.md](resultats/solomon.md).

La PLNE (formulation MTZ résolue par SCIP) prouve l'optimum jusqu'à environ 15 clients.
Au-delà, la borne inférieure de MTZ est trop faible : sur A-n32-k5, il reste un écart
de 2,7 % après 60 s.

## Hypothèses à valider

Les vitesses par type de route et les facteurs d'embouteillage sont des hypothèses
raisonnables, pas des mesures. Elles sont regroupées en tête de
`src/livraison/reseau.py` pour être calibrées avec de vraies traces GPS de livreurs.
Le temps passé chez chaque client (5 min) et la journée de travail (8 h) se
règlent dans `src/livraison/planning.py`.

## Organisation

```
src/livraison/
  instance.py          structures de données, coût, vérification d'une solution
  io_vrplib.py         lecture des instances de référence CVRPLIB
  reseau.py            réseau OpenStreetMap, vitesses, trafic, Dijkstra, matrices
  dakar.py             quartiers et adresses de Dakar, génération de journées
  planning.py          répartition des tournées entre livreurs, horaires, attentes
  equite.py            répartition équitable des tournées (programme linéaire en nombres entiers)
  interface.py         écran « Aujourd'hui » : points à régler, journée de chaque livreur, chiffres
  carte.py             cartes interactives, figures, feuilles de route
  fichier_livraisons.py  lecture du fichier Excel/CSV, modèle, export des tournées
app.py                 interface web (Streamlit)
lancer.bat             lancement en double-clic sous Windows
  solveurs/
    constructifs.py    plus proche voisin, balayage, Clarke-Wright
    recherche_locale.py  descente (2-opt, relocate, swap, 2-opt*) + ruine-reconstruction
    exact.py           PLNE MTZ (SCIP)
    ortools_vrp.py     OR-Tools (référence industrielle)
data/
  cvrplib/             instances de référence avec solutions optimales
  solomon/             instances de référence avec créneaux horaires
  raw/                 extrait OpenStreetMap (à télécharger, voir ci-dessous)
  reseau_dakar.npz     réseau de Dakar prétraité (5,8 Mo), utilisé par l'interface
  cache/               fichiers intermédiaires des scripts
docs/modelisation.md   formulation mathématique
scripts/               scripts d'expérimentation
tests/                 tests de justesse (dont comparaison à la force brute)
```

## Installation

```bash
pip install -e ".[dev]"
pytest                                       # 100 tests, environ 1 min
python scripts/benchmark_cvrplib.py          # environ 4 min
python scripts/experience_dakar.py           # environ 10 min
python scripts/analyses_dakar.py             # environ 6 min
python scripts/experience_creneaux.py        # environ 10 min
python scripts/benchmark_solomon.py          # environ 6 min
python scripts/experience_equite.py          # environ 4 min
```

L'interface n'a besoin que de `data/reseau_dakar.npz`. Pour le reconstruire depuis
OpenStreetMap, par exemple avec une carte plus récente, il faut :
- télécharger `https://download.geofabrik.de/africa/senegal-and-gambia-latest.osm.pbf`
  dans `data/raw/` ;
- installer `pip install -e ".[osm]"`.

Données cartographiques © contributeurs OpenStreetMap, sous licence ODbL.

## Feuille de route

- [x] Modélisation corrigée (CVRP, MTZ)
- [x] Heuristiques, recherche locale, métaheuristique, PLNE, OR-Tools
- [x] Validation sur CVRPLIB
- [x] Réseau routier de Dakar et instances réalistes
- [x] Heures de pointe (par type de route), répartition des tournées entre livreurs
- [ ] Calibrer les vitesses avec de vraies traces GPS
- [x] Créneaux horaires des clients, objectif « temps de travail », horaires par livreur
- [x] Équité : répartition des tournées qui équilibre les journées des livreurs
- [ ] Calculer tournées et répartition ensemble (équité intégrée au routage)
- [ ] Temps de trajet qui dépendent de l'heure de départ
- [ ] Flotte mixte motos et voitures
- [x] Interface : fichier de livraisons en entrée, feuilles de route et carte en sortie
