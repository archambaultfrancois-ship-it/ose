# Découvrir la frise de simulation d’OSE

**Pourquoi le récepteur affiche-t-il une valeur différente alors que les messages arrivent exactement aux mêmes instants ?** Tu vas reproduire cet écart, l’expliquer en suivant un message, puis créer un test qui détecte un changement de comportement.

Prévois **30 minutes** pour les cinq ateliers. Les intitulés en anglais correspondent aux boutons de l’éditeur. Pour chaque défi, fais une prédiction avant de déplier la réponse. Si tu suis le parcours à deux, l’un pilote et l’autre prédit, puis vous échangez les rôles après le troisième atelier.

| Durée | Atelier | Ce que tu sauras faire |
| --- | --- | --- |
| 4 min | [1. Lire le temps](#atelier-1) | Distinguer une vague de calcul d’un instant virtuel |
| 5 min | [2. Suivre un message](#atelier-2) | Identifier qui a lu une publication et à quel moment |
| 6 min | [3. Comparer deux essais](#atelier-3) | Localiser le premier écart et lire le champ qui a changé |
| 8 min | [4. Provoquer une interruption](#atelier-4) | Suspendre un composant et vérifier sa reprise |
| 7 min | [5. Faire échouer le test](#atelier-5) | Retrouver la preuve, exporter le cas et le rejouer en CI |

## Préparer le laboratoire

Crée un répertoire vide avec le [SDK installé ou le dépôt source](../README.md#timeline-starter).
Dans **New project**, choisis **Runnable example** et garde Python pour les deux composants. Clique sur **Preview project files**, applique les changements, puis clique sur **Save**.

Le graphe contient un producteur réveillé par une minuterie toutes les 500 ms et un récepteur qui affiche le compteur reçu. Le lien entre les deux porte le nom `ticks`.

1. Dans la barre du graphe, ouvre **Simulate**. Garde le déploiement local et saisis `2.2` dans **Duration**.
2. Saisis `producer.out` dans **Record topics**. La trace décrit les événements. La capture PCAPNG conserve en plus les valeurs des messages sur ce port.
3. Lance **Start simulation**. Attends la fin et choisis **Open timeline**. Agrandis le panneau inférieur en remontant sa séparation si nécessaire.

Garde cet onglet ouvert pour les quatre premières étapes. La référence de comparaison est conservée dans la page. Pour recommencer en cours de parcours, rétablis le code initial, sauvegarde et lance une simulation ordinaire avec les mêmes réglages.

<a id="atelier-1"></a>
## 1. Comment deux composants peuvent-ils agir à 500 ms ?

**Avant de regarder** — À quels instants le compteur doit-il s’afficher pendant les 2,2 secondes ? Le récepteur pourra-t-il déjà afficher une valeur à 500 ms ?

Dans la frise, sélectionne **500 ms**. Repère la piste de `producer` et clique sur son activation par l’entrée `clock`. Utilise **Next wave →**, puis **← Previous wave**. Surveille à la fois le composant actif et l’heure indiquée en haut du panneau.

```text
Temps virtuel     0        500 ms        1 s       1,5 s       2 s      2,2 s
                            │
                Vague 1     producer : expiration de clock → publication
                            │
                Vague 2     receiver : lecture de la mesure → affichage
                            │
                    Les deux vagues ont lieu à 500 ms.
```

<details>
<summary>Vérifier ma prédiction</summary>

Le journal contient quatre lignes utiles, de `Tick 1` à `Tick 4`. La première expiration survient à 500 ms. À cet instant, la première vague publie le message. La vague suivante active le récepteur avec ce message. L’horloge virtuelle indique toujours 500 ms. Cette observation ne mesure pas le temps de calcul sur ta machine.

Sur un graphe plus large, plusieurs composants d’une même vague peuvent s’exécuter en parallèle. L’ordre de leurs noms à l’écran ne permet pas de décider lequel a fini le premier.

</details>

<a id="atelier-2"></a>
## 2. Le message a-t-il vraiment été lu ?

**Avant de regarder** — La mention `accepted` sur la liaison suffit-elle pour savoir que le récepteur a lu le message ?

1. À **500 ms**, clique sur **Publish producer.out**. Dans le chemin du message, repère la décision d’admission de `ticks`.
2. Choisis **Next observed read →**. Note le composant, le port et **Age at read**. Choisis **Go to publication** pour remonter à la source.
3. Clique sur **Inspect recorded values**, puis sur le champ `count` pour l’épingler. Sélectionne ensuite la publication à **1 s** et lis la nouvelle valeur.
4. Utilise le bouton **Show … in graph** pour retrouver le composant dans le modèle. Clique sur son nom de piste pour chercher son activation suivante.

<details>
<summary>Vérifier le chemin et la valeur</summary>

L’admission indique que la liaison a accepté la publication. La preuve de lecture est l’activation de `receiver` sur `input` avec l’identité de ce même message. Son âge virtuel est de **0 ms**. Le champ `count` passe de **1** à **2** entre les deux publications. Si les valeurs sont indisponibles, vérifie le sujet enregistré avant de relancer. La trace seule permet toujours de suivre le message.

</details>

**Petit calcul** — Clique sur **500 ms**, choisis **Set A**, puis place le curseur à **1 s**. Combien d’activations et de publications vois-tu entre A et B ?

<details>
<summary>Réponse et piège à retenir pour les tests</summary>

La mesure de la frise inclut les deux bornes. Elle affiche **500 ms, 4 activations et 2 publications**. Une règle de test sur la fenêtre `[500 ms, 1 s)` inclut la première publication et exclut celle de 1 s. Elle comptera donc **1** publication. Clique sur **Clear A**.

</details>

### Défi bonus · À une nanoseconde près

Sans repère A, ouvre **Create test or variant**. Sur le même sujet
`producer.out`, ajoute deux règles **Maximum silence** avec les limites
`500000000` puis `499999999` ns. Prédis les deux verdicts et lance **Run from start**.

<details>
<summary>Pourquoi une seule règle passe-t-elle ?</summary>

Le premier silence dure 500 ms, entre le démarrage et le premier tick. Les
trois intervalles suivants durent aussi 500 ms. Le dernier silence, entre 2 s
et 2,2 s, dure 200 ms. Le maximum atteint donc **500 000 000 ns**. Il respecte
la première limite et dépasse la deuxième d’une nanoseconde.

</details>

Si tu fais ce défi, relance une simulation ordinaire de `2.2` secondes avec
`producer.out` enregistré et rouvre la frise avant l’atelier 3.

<a id="atelier-3"></a>
## 3. Même cadence, résultat différent

**Avant de modifier le code** — Si le producteur ajoute 5 au compteur, quel sera le premier événement différent : minuterie, publication, admission ou lecture ?

1. Choisis **Set as reference** sur la frise courante. Dans **Sources**, ouvre `components/producer/handler.py`.
2. Dans l’appel à `Tick`, ajoute `+ 5` à la valeur de `count` :

   ```python
   ctx.publish_out(Tick(count=ctx.activation_index + 5))
   ```

3. Applique la modification et sauvegarde. Relance **Simulate** avec la même durée et `producer.out` comme sujet enregistré.
4. Ouvre la nouvelle frise. Clique sur **Go to first difference**, déplie **First divergence** et examine les deux événements. Ouvre **Inspect recorded values** pour comparer les champs.

<details>
<summary>Où se trouve le premier écart ?</summary>

À **500 ms**, la minuterie déclenche le même calcul. La publication sur `producer.out` porte une empreinte différente. La capture explique pourquoi : **Reference** affiche `count = 1` et **Current** affiche `count = 6`. Les deux journaux contiennent toujours quatre ticks. Compter les messages aurait laissé passer ce changement.

Une différence de révision est attendue après la sauvegarde. L’empreinte signale un changement du contenu encodé. La valeur décodée permet de nommer le champ concerné.

</details>

**Pour préparer la suite**, retire le `+ 5`, applique et sauvegarde. Relance une simulation ordinaire de `2.2` secondes. Ouvre sa frise et vérifie que la première valeur est revenue à `1`. Le reste du parcours fonctionne aussi sans PCAPNG.

<a id="atelier-4"></a>
## 4. Que se passe-t-il si le producteur manque son premier réveil ?

**Avant de lancer la variante** — Le premier message publié après la reprise contiendra-t-il `1` ou `2` ? Note aussi l’heure à laquelle tu l’attends.

1. Place **A** à **500 ms** avec **Set A**, puis déplace le curseur à **1 s**. Ce curseur est **B**.
2. Ouvre **Create test or variant**. Choisis `producer.out` et lis **Source run**. Dans cette fenêtre, la simulation d’origine contient une publication.
3. Choisis **Exact publication count**, saisis `0` dans **Count** et clique sur **Add check**. Tu viens d’écrire ce que tu attends de la variante.
4. Dans **Suspend component**, choisis `producer` puis **Suspend A → B**. Vérifie que le résumé affiche la suspension de 500 ms à 1 s.
5. Clique sur **Clear A**. La première règle garde ses bornes. La nouvelle règle couvre désormais toute la simulation. Sélectionne **Read every message within**, choisis `receiver` comme lecteur, saisis `0` dans **Limit (ns)**, puis **Add check**.
6. Clique sur **Run from start**. Quand la simulation est terminée, ouvre sa frise. Repère les changements d’état du producteur et suis la première publication disponible.

<details>
<summary>Résultat attendu et explication</summary>

| Observation | Référence | Avec suspension |
| --- | --- | --- |
| Publications dans la fenêtre [500 ms, 1 s) | 1 | 0 |
| Première publication | 500 ms | 1 s |
| Valeur du premier compteur | 1 | 1 |
| Publications sur les 2,2 s | 4 | 3 |
| Messages lus par le récepteur au même instant virtuel | 4 | 3 |

Le producteur est suspendu avant son premier réveil et réactivé à 1 s. Sa première activation porte encore le numéro 1. Les trois publications sont lues dans une vague ultérieure au même instant virtuel. **Les deux vérifications passent.**

Si tu as conservé la capture, compare les valeurs à 1 s. En temps absolu, la référence a déjà atteint `2` et la variante commence à `1`. Dans **Align values on**, choisis **First producer.out**. Tu compares maintenant les deux premiers messages : `1` et `1`. L’écart de départ est de **500 ms**. Le premier écart de trace reste calculé sur les temps absolus.

</details>

<a id="atelier-5"></a>
## 5. Prouver que le test détecte la régression

**Avant de relancer** — Quelle règle doit échouer si le producteur reste actif pendant tout l’essai ? À quel instant trouveras-tu la preuve ?

1. Dans la frise de la variante, télécharge **Download JUnit**. Ouvre **Create test or variant**, puis choisis **Export case.json** et **Download CLI runner**. Conserve le cas qui passe avant de poursuivre.
2. Clique sur **Remove suspension**, garde les deux vérifications et choisis **Run from start**.
3. Ouvre la frise du nouvel essai. Lis les deux verdicts, puis clique sur **Show evidence** à côté de l’échec.

<details>
<summary>Diagnostic attendu</summary>

Le premier contrôle échoue. Il attendait zéro publication entre 500 ms inclus et 1 s exclue. La frise pointe sur le message inattendu à **500 ms**. Le deuxième contrôle passe : le récepteur a bien lu les quatre messages dans les délais. Tu as isolé un problème d’émission dans la fenêtre étudiée.

Si les deux contrôles passent, vérifie que la suspension a bien été retirée et que le premier contrôle porte toujours sur `producer.out` avec une limite de zéro.

</details>

### Rejouer hors de l’éditeur

Place le lanceur et le cas exportés dans le dossier du projet. Tu peux aussi
utiliser [le cas fourni avec ce parcours](timeline-pause.json). Dans un terminal
où `ose` est disponible, lance les commandes depuis ce dossier avec le code initial :

```sh
ose build --model model.json --deployment deployment.json --build-dir build
python3 timeline_case.py case.json --plan build/plan.json --junit junit.xml
```

Avec le fichier fourni, remplace `case.json` par `timeline-pause.json`. Le lanceur
renvoie `0` quand les deux contrôles passent. Dans une copie du JSON, remplace
la valeur de la clé `pause` par `null` et garde le reste. Le lanceur renvoie alors `1` et
le rapport JUnit contient un échec. Le code `2` signale un problème de configuration
ou d’exécution. [Format du cas](api.md#timeline-cases) · [Lanceur Python](../src/ose_editor/timeline_case.py)

## Défi autonome · Transposer le raisonnement à une autre application

Dans une copie du dépôt, ouvre [la boucle Pull](../../ose/examples/feedback-pull-v2/README.md)
avec `ose editor --root ose/examples/feedback-pull-v2` depuis la racine du dépôt.
Utilise le déploiement Python local et simule `0.025` seconde
(25 ms). Cette durée laisse le temps à la deuxième minuterie de se déclencher
et se termine avant que le modèle n’ait épuisé ses événements. La trace logique suffit.

**Question** — La publication de `b.out` est acceptée à 10 ms. Quelle opération
permet d’affirmer que `a` a lu ce message ? Quel délai maximal choisir pour le
premier message ?

<details>
<summary>Indice, puis solution</summary>

Sélectionne la première publication de `b.out` et clique sur **Next observed read**.
Tu arrives sur la lecture Pull du port `feedback` de `a` à **20 ms**.
Le message a donc **10 ms** d’âge virtuel. Le port conserve la donnée jusqu’à la
lecture déclenchée par la minuterie suivante. La souscription avait accepté le
message dès 10 ms.

Crée une règle **Read every message within** sur `b.out`, avec `a` comme lecteur,
entre 10 ms et 20 ms, limite `10000000` ns. Elle passe. Pourquoi la lecture à
20 ms est-elle valide alors que B est exclu ? La fenêtre sélectionne les
**publications** à vérifier. La date limite de lecture, elle, est incluse.

</details>

## Aide au diagnostic

| Ce que tu observes | Où regarder |
| --- | --- |
| **Open timeline** est absent | Vérifie la fin de la simulation et les erreurs de compilation dans **Simulate**. |
| Le champ `count` est inaccessible | Vérifie **Record topics** avant de relancer et sélectionne une publication du port enregistré. |
| **Go to first difference** est absent | Vérifie la référence. Si les traces sont identiques, la frise le signale. Une actualisation de la page efface la référence. |
| **Run from start** reste grisé | Vérifie que des règles ou une suspension sont définies, que les sources sont sauvegardées et que la révision correspond à celle de la frise. |
| L’écart A/B est nul malgré plusieurs événements | Regarde les vagues au même instant. Le temps virtuel peut rester fixe pendant plusieurs activations. |

**Pour valider tes acquis**, explique à quelqu’un pourquoi une donnée peut être
admise puis lue plus tard, pourquoi deux essais de même cadence peuvent produire
des résultats différents, et comment démontrer qu’un test détecte réellement
la panne pour laquelle tu l’as écrit.
