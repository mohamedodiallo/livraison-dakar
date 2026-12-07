# Modélisation : tournées de livraison avec capacité (CVRP)

## 1. Le problème

Un dépôt, $n$ clients et des livreurs aux véhicules identiques de capacité $Q$.
On cherche des tournées qui partent du dépôt et y reviennent, servent chaque client
exactement une fois, ne dépassent jamais la capacité et minimisent le coût total
(distance ou temps de trajet).

Le problème se résout en deux étapes :

1. **Plus courts chemins sur le réseau routier réel.** Le graphe d'OpenStreetMap
   compte des dizaines de milliers d'intersections. Dijkstra calcule, pour chaque
   paire de lieux à visiter (dépôt et clients), le coût du meilleur trajet.
   On obtient la matrice $c_{ij}$.
2. **Tournées sur le graphe complet.** On résout le CVRP sur cette matrice.
   Chaque arc $(i,j)$ y représente le meilleur trajet routier de $i$ à $j$.

La matrice n'est **pas forcément symétrique** : avec les sens uniques,
$c_{ij} \neq c_{ji}$. Tous les algorithmes du projet gèrent ce cas.

## 2. Notations

| Symbole | Signification |
|---|---|
| $V = \{0, 1, \dots, n\}$ | nœuds ; $0$ = dépôt, $V_c = \{1,\dots,n\}$ = clients |
| $c_{ij}$ | coût du meilleur trajet de $i$ à $j$ (km ou minutes) |
| $q_i$ | demande du client $i$ (colis), $q_0 = 0$ |
| $Q$ | capacité d'un véhicule |
| $K$ | nombre de véhicules disponibles |
| $x_{ij} \in \{0,1\}$ | vaut 1 si un véhicule va directement de $i$ à $j$ |
| $u_i \in [q_i, Q]$ | charge cumulée du véhicule en quittant le client $i$ |

## 3. Formulation (PLNE à deux indices, contraintes MTZ)

$$\min \sum_{i \in V} \sum_{j \in V,\, j \neq i} c_{ij}\, x_{ij}$$

sous les contraintes :

$$\sum_{i \in V,\, i \neq j} x_{ij} = 1 \quad \forall j \in V_c \qquad \text{(un seul arc entrant par client)}$$

$$\sum_{j \in V,\, j \neq i} x_{ij} = 1 \quad \forall i \in V_c \qquad \text{(un seul arc sortant par client)}$$

$$\sum_{j \in V_c} x_{0j} = \sum_{i \in V_c} x_{i0} \le K \qquad \text{(autant de retours que de départs, flotte limitée)}$$

$$u_j \ge u_i + q_j - Q\,(1 - x_{ij}) \quad \forall i \ne j \in V_c \qquad \text{(MTZ : charge et sous-tours)}$$

$$q_i \le u_i \le Q \quad \forall i \in V_c, \qquad x_{ij} \in \{0,1\}$$

**Pourquoi la contrainte MTZ suffit.** Si $j$ suit $i$, la charge augmente d'au moins
$q_j > 0$. Un cycle qui ne passe pas par le dépôt ferait croître la charge
indéfiniment, ce qui est impossible puisque $u \le Q$. Elle élimine donc les
sous-tours **et** impose la capacité en même temps.

Le code utilise la version renforcée de Desrochers & Laporte (1991). Elle ajoute
le terme $+ (Q - q_i - q_j)\,x_{ji}$ au membre de droite, ce qui donne une meilleure
borne en relaxation linéaire. On ajoute aussi la coupe
$\sum_j x_{0j} \ge \lceil \sum_i q_i / Q \rceil$.

**Pourquoi deux indices et pas trois ($x_{ijk}$).** Les véhicules sont identiques.
Indexer par véhicule multiplie les variables par $K$ et crée $K!$ solutions
équivalentes, qui ne diffèrent que par la numérotation des véhicules. Cela
ralentit énormément la résolution exacte. Le numéro du véhicule ne sert que pour
des flottes hétérogènes.

## 4. Corrections par rapport au rapport de janvier

| Rapport initial | Problème | Correction |
|---|---|---|
| Aucune contrainte d'élimination des sous-tours | Le modèle admet des cycles qui ne passent pas par le dépôt | Contraintes MTZ (section 3) |
| « OR-Tools détecte et élimine les sous-tours dynamiquement » | Le solveur de tournées d'OR-Tools ne résout pas cette PLNE : il manipule directement des tournées | Les deux approches sont séparées : la PLNE est résolue par SCIP ; OR-Tools sert de solveur heuristique de référence |
| $\sum_j x_{0jk} = 1$ pour tout $k$ | Oblige à utiliser **tous** les véhicules | $\le K$ |
| $x_{iik}$ non exclus | Boucles sur un même nœud | $j \neq i$ dans toutes les sommes |
| Capacité écrite sans lien à l'ordre de visite | Correcte mais redondante avec MTZ | Portée par $u_i$ |
| « Path Cheapest Arc : on choisit l'arc le moins coûteux de la matrice » | Ce n'est pas ce que fait l'heuristique | Depuis le dépôt, on prolonge la tournée par l'arc le moins cher vers un client non servi |
| « Tournées optimales » | Une heuristique ne garantit pas l'optimum | Écart mesuré : à l'optimum connu (CVRPLIB) ou à la borne inférieure de la PLNE |
| Distances « exactes » du réseau de Dakar | Graphe de 15 nœuds inventé | Réseau OpenStreetMap complet |

## 5. Méthodes de résolution

Le CVRP est NP-difficile : la résolution exacte n'est possible que pour de petites
instances. Le projet compare plusieurs familles de méthodes.

| Méthode | Type | Rôle |
|---|---|---|
| Plus proche voisin | constructive | ce que ferait un livreur « au feeling » |
| Balayage (sweep) | constructive | proche d'une planification manuelle « un livreur par zone » |
| Clarke & Wright | constructive | algorithme des économies, la référence classique |
| Descente (2-opt, relocate, swap, 2-opt*) | recherche locale | atteint un optimum local |
| Ruine et reconstruction + recuit simulé | métaheuristique | notre méthode principale |
| OR-Tools (Guided Local Search) | métaheuristique | référence industrielle |
| PLNE (SCIP) | exacte | optimum prouvé sur les petites instances, borne inférieure au-delà |

## 6. Du modèle à la réalité de Dakar

**Temps de trajet.** Chaque tronçon a une vitesse qui dépend du type de route et
du véhicule (moto ou voiture). En heure de pointe, un facteur multiplie le temps
de trajet, et ce facteur dépend lui aussi du type de route : les grands axes
saturent (×1,8 en moto, ×2,8 en voiture), les rues de quartier beaucoup moins
(×1,1 et ×1,3). Un facteur unique pour tout le réseau ne ferait que changer
l'échelle des temps : les tournées optimales resteraient les mêmes. Toutes ces
valeurs sont des hypothèses, à calibrer.

**Tournées et livreurs.** Le CVRP produit des tournées limitées par la capacité du
véhicule. Un livreur peut en enchaîner plusieurs dans sa journée : il rentre au
dépôt, recharge et repart. Une seconde étape répartit donc les tournées entre
livreurs sans dépasser la durée d'une journée de travail. C'est un problème de bin
packing, résolu par l'heuristique First Fit Decreasing. Cette décomposition en
deux temps est une approximation du VRP multi-voyages (*multi-trip VRP*).

**Coût fixe par livreur.** `Instance.avec_cout_fixe(F)` ajoute $F$ aux arcs qui
partent du dépôt. Chaque tournée quitte le dépôt une seule fois, donc cela revient
à payer $F$ par tournée. Tous les solveurs en tiennent compte sans modification.

## 7. Créneaux horaires (VRPTW)

Chaque client $i$ a un créneau $[a_i, b_i]$ et un temps de service $s_i$ (5 min
pour une livraison). Le dépôt a des horaires $[a_0, b_0]$, qui forment la journée
de travail : 9 h à 19 h. Le livreur peut arriver en avance et attendre, mais jamais
en retard.

**Formulation.** On ajoute l'heure de début de service $t_i$ :

$$t_j \ge t_i + s_i + \tau_{ij} - M\,(1 - x_{ij}) \quad \forall i \ne j, \qquad a_i \le t_i \le b_i$$

**Quel objectif ?** Avec des créneaux, minimiser la somme des trajets est un piège.
Les premiers essais sur Dakar donnaient des tournées courtes en kilomètres, mais
avec 1 000 à 2 000 minutes d'attente cumulée. Il fallait parfois plus de livreurs
qu'avec un simple découpage par zones. Le bon objectif est le **temps de travail** :
la somme des durées des tournées, entre le départ et le retour au dépôt, attentes
comprises.

$$\min \sum_{\text{tournées } r} \big(\text{retour}_r - \text{départ}_r\big)$$

L'heure de départ de chaque tournée est libre. Pour une suite de clients donnée, on
la retarde au maximum sans retarder le retour, ce qui supprime les attentes
inutiles. C'est le *forward time slack* de Savelsbergh (1992), en $O(L)$ par tournée.

**Résolution.**
- La métaheuristique évalue chaque mouvement par la durée exacte des tournées
  modifiées.
- OR-Tools utilise une dimension « temps » avec coût de *span*.
- La PLNE ne gère pas encore les créneaux.

**Des tournées aux livreurs.** Chaque tournée occupe maintenant un intervalle de
temps fixe. Un livreur enchaîne des tournées qui ne se chevauchent pas, avec
10 min de rechargement entre deux. Trouver le nombre minimal de livreurs revient à
colorier un graphe d'intervalles. Traiter les tournées par heure de départ et les
confier au premier livreur libre donne l'optimum.

**Validation.** Le projet utilise les instances de Solomon (C101, RC208) et de
Gehring & Homberger (C1_2_1, 200 clients), dont les meilleures solutions sont
publiées, ainsi que des tests contre la force brute pour les deux objectifs.

## 8. Équité entre livreurs

Le coloriage glouton de la section 7 minimise le nombre de livreurs, mais il donne
au premier livreur toutes les tournées qu'il peut enchaîner. Sur la journée de
démonstration, un livreur passe 6 h 25 en tournée et un autre 1 h 20, pour le même
travail total. La répartition devient donc un problème d'optimisation à part
entière.

**Données.** $T$ tournées, de durée $d_t$ et d'intervalle $[\text{dép}_t, \text{ret}_t]$ ;
$K$ livreurs, le nombre minimal trouvé par le coloriage ; $\rho$ = 10 min de
rechargement.

**Variables.** $y_{tk} \in \{0,1\}$ vaut 1 si la tournée $t$ est confiée au livreur $k$ ;
$W \ge 0$ est la charge du livreur le plus chargé.

**Étape 1 : minimiser la journée la plus chargée.**

$$\min W \quad \text{s.c.} \quad \sum_k y_{tk} = 1 \;\; \forall t, \qquad \sum_t d_t\, y_{tk} \le W \;\; \forall k,$$

$$\sum_{t \in C} y_{tk} \le 1 \quad \forall k,\; \forall C \in \mathcal{C}$$

où $\mathcal{C}$ est l'ensemble des cliques maximales du graphe des chevauchements
(intervalles $[\text{dép}_t, \text{ret}_t + \rho)$). C'est un graphe d'intervalles :
chaque clique maximale est l'ensemble des tournées en cours au départ de l'une
d'elles. Il y a donc au plus $T$ cliques, et ces contraintes sont plus fortes que les
contraintes par paires $y_{tk} + y_{uk} \le 1$. Sans créneaux, les cliques sont
remplacées par la durée de la journée :
$\sum_t (d_t + \rho)\, y_{tk} \le J + \rho$. On impose $y_{1,1} = 1$ pour casser la
symétrie entre livreurs.

**Étape 2 : à charge égale, raccourcir les journées.** Avec $W \le W^* + 0{,}5$ min,
on minimise $\sum_k (f_k - e_k)$, où $e_k \le \text{dép}_t + M(1 - y_{tk})$ et
$f_k \ge \text{ret}_t - M(1 - y_{tk})$. On évite ainsi « une tournée le matin, une le
soir » quand une autre répartition aussi équitable existe.

**Résolution et garanties.**
- Le problème est petit (quelques dizaines de variables binaires) : HiGHS le résout
  exactement en moins de 0,2 s.
- Le résultat est revérifié par un contrôle indépendant du modèle : chaque tournée
  affectée une fois, aucun chevauchement. Il n'est retenu que s'il est au moins
  aussi bon que la répartition gloutonne.
- Les tests comparent l'étape 1 à une énumération exhaustive des répartitions
  (`tests/test_equite.py`).

**Limite.** Les tournées sont fixées avant la répartition. Quand les créneaux
imposent des tournées à heure fixe, un écart peut rester parce qu'aucun partage de
ces tournées ne fait mieux. La vraie réponse est le VRP multi-voyages intégré
(section 9).

## 9. Extensions prévues

- **Temps de trajet qui dépendent de l'heure de départ**, au lieu de deux périodes
  fixes. C'est la suite naturelle maintenant qu'on connaît l'heure de passage.
- **Flotte hétérogène :** motos et voitures n'ont ni la même capacité ni la même vitesse.
- **VRP multi-voyages intégré :** optimiser tournées et affectation aux livreurs ensemble.
- **Créneaux dans la PLNE**, pour des preuves d'optimalité sur les petites instances.
