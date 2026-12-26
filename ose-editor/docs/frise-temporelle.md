# Frise temporelle de simulation dans ose-editor

**Pour essayer la frise dans l’éditeur**, suis le [parcours guidé en cinq ateliers](parcours-frise.md). Il comprend une variante qui passe et un contre-exemple à diagnostiquer.

## Avis de pertinence

La première version devrait répondre à trois questions sur une simulation terminée. **Qu’est-ce qui a réveillé ce composant ? Qu’est devenu ce message ? Que s’est-il passé entre ces deux instants ?** Ces questions s’appliquent à un calcul périodique, à un échange requête-réponse et à une boucle de régulation. Leur réponse repose sur le modèle exécuté et sur les événements du moteur. Elle reste possible quand aucun champ métier n’a été enregistré.

La valeur didactique attendue est élevée dès cette première version. Pour le diagnostic, le gain principal serait de localiser le premier point où le comportement observé s’écarte de l’attente. Pour les tests, le gain dépend surtout de la capacité à transformer une observation en règle explicite, reproductible hors de l’éditeur. Ces appréciations constituent des hypothèses à valider auprès des utilisateurs.

La première étape est disponible dans **Simulate → Open timeline**. Les pistes, les vagues, le suivi des publications, la navigation vers le graphe et les repères A/B exploitent la trace JSONL. Les étapes suivantes décrivent les évolutions envisagées. [Mode d’emploi](../README.md#explore-virtual-time)

## État de la deuxième étape

La frise propose la capture ciblée avant exécution, un aperçu des champs SDL
épinglables et une référence conservée dans la session de l’éditeur. Pour
comparer deux essais, ouvrir le premier, choisir **Set as reference**, puis
ouvrir la frise du second. **Go to first difference** positionne le curseur
au premier écart de trace logique. **Align values on** permet de comparer
les champs à partir de la première publication sur un topic commun.

Les comptes d’admission portent sur les décisions observées par souscription.
Une file qui remplace son plus ancien message peut signaler une admission
réussie sans identifier le message remplacé. La reconstitution complète des
files reste conditionnée à la présence de ces événements dans le moteur.
L’éditeur signale les publications simultanées ambiguës et les valeurs manquantes.
[Exemple et limites](../README.md#compare-two-simulations-and-inspect-values)

## Troisième étape · Reproduire un incident

Dans la frise d’une simulation arrivée à son terme, choisir un instant A et
déplacer le curseur vers B. **Create test or variant** permet de vérifier un
nombre de publications, une durée maximale de silence ou un délai de lecture.
La fenêtre de test inclut son début et exclut sa fin. Chaque vérification
conserve ses propres bornes. Une variante peut suspendre un composant sur
un intervalle et le réactiver avant la fin. Le calcul repart de zéro.

Le scénario exporté en JSON et son lanceur Python servent à rejouer les mêmes
vérifications dans la CI à partir du plan compilé. Un échec renvoie à la ligne
de trace concernée quand elle existe. Le délai mesure la lecture d’une même
publication par le destinataire. Une exigence métier liant une requête à une
réponse distincte demanderait encore une règle de corrélation.
[Exercice reproductible](../README.md#turn-a-timeline-window-into-a-regression-test)

## Expérience commune à toutes les applications

Le graphe conserve la topologie. La frise partage avec lui la sélection du composant, du port ou de la souscription. L’axe horizontal porte le temps virtuel et chaque piste représente un composant ou un sous-système replié. Un curseur commun synchronise frise, graphe et inspecteur. Déplacer ce curseur dans une trace terminée consulte le passé de l’exécution. Suspendre un processus, changer un paramètre ou relancer une variante demande une action distincte.

| Geste proposé | Apport didactique | Apport au diagnostic | Usage en test |
|---|---|---|---|
| Déplier un instant et avancer d’une vague | Voir plusieurs calculs au même temps virtuel et les composants éligibles ensemble | Repérer une activation inattendue, une minuterie ou une boucle immédiate | Vérifier un ordre causal requis entre deux événements |
| Remonter au déclencheur d’une activation | Distinguer réception Push, expiration et minuterie | Retrouver la publication d’origine, le port ou l’échéance | Vérifier qu’une stimulation déclenche la réponse attendue |
| Suivre une publication, choisir une branche, aller à la prochaine lecture | Distinguer publication, admission et consommation, notamment en Pull | Identifier la souscription qui refuse le message ou le lecteur qui le retire | Vérifier une livraison sur le bon port ou l’absence de lecture dans une fenêtre |
| Déplier une file et chercher la prochaine anomalie | Comprendre les effets d’une FIFO ou d’une politique de dernière valeur | Isoler une admission refusée, un remplacement ou un délai expiré | Vérifier une politique de réception sous une charge définie |
| Poser deux repères et épingler une piste témoin | Mesurer un délai virtuel, une cadence ou un nombre d’événements | Repérer où apparaît un retard entre deux points observables | Définir une fenêtre, une borne ou un nombre attendu |
| Épingler une valeur décodée et consulter les dernières valeurs observées | Relier la structure SDL au comportement visible | Comparer entrée et sortie, avec âge de chaque observation | Vérifier une valeur ou une séquence avec une tolérance explicite |
| Aligner deux exécutions et ouvrir leur première divergence | Étudier l’effet d’un seul changement | Localiser le premier écart de déclenchement, de contenu ou de livraison | Comparer deux exécutions déterministes ou une propriété entre variantes |
| Créer une variante au curseur | Prédire le résultat d’une suspension, d’une injection ou d’un changement autorisé | Reproduire une hypothèse avec les mêmes conditions initiales | Conserver le scénario d’incident et ses attentes |
| Transformer une sélection en vérification | Passer de « j’ai vu » à « je m’attends à » | Rattacher un échec au message, à la clé et à l’instant concernés | Exécuter la même assertion depuis l’éditeur et en CI |

### Quatre règles pour interpréter correctement la frise

1. **Temps et ordre.** Déplier un instant révèle les vagues et, lorsque le mode correspondant est activé, les microsteps. Présenter ensemble les activations d’une même vague. Leur ordre d’affichage ne mesure ni leur durée CPU ni une dépendance entre elles. Une durée nulle en temps simulé peut recouvrir un calcul réel coûteux. [Horloge et vagues](../../ose/docs/simulation.md#virtual-time-and-waves)
2. **Identité et causalité.** Pour une publication donnée, suivre son identifiant moteur sur chacune des souscriptions. Pour relier deux publications distinctes, offrir une clé choisie par l’utilisateur, éventuellement composée. Un identifiant applicatif peut manquer ou se répéter. En cas d’ambiguïté, afficher les candidats. Une entrée lue pendant un calcul établit une lecture observée ; elle ne prouve pas à elle seule qu’elle a déterminé la valeur de sortie. [Publications et admissions](../../ose/src/ose/execution/simulation/router.py) · [Identifiants au rejeu](../../ose/docs/replay.md)
3. **Disponibilité des données.** La trace JSONL décrit notamment les activations, publications, empreintes et admissions. Les opérations de lecture peuvent référencer un message par son identifiant. Pour décoder une valeur, prévoir avant l’exécution une capture PCAPNG ou MCAP des points sélectionnés. La jointure doit être vérifiable, surtout en cas de doublons. Afficher « valeur non enregistrée », « lecture non observée » ou « identité du message remplacé inconnue » lorsque les données l’exigent. Une vue exhaustive de l’état interne, des paramètres lus ou du contenu d’une file exige des observations supplémentaires. [Trace du coordinateur](../../ose/src/ose/execution/simulation/coordinator.py) · [Opérations sur les entrées](../../ose/src/ose/execution/input_ipc.py) · [Captures](../../ose/docs/recording.md#batch-capture-with-run-and-replay)
4. **Révision et comparabilité.** Rattacher une session au modèle et au plan exécutés. Pour la comparer, conserver aussi le déploiement, le scénario, la configuration initiale et le mode de simulation. Offrir deux comparaisons explicites : trace logique exacte dans des conditions reproductibles, ou événements sélectionnés alignés par origine ou déclencheur. L’alignement conserve les horodatages originaux et rend visible le décalage. [Conditions de reproductibilité](../../ose/docs/simulation.md#bounds-failures-and-observations)

## Trois parcours de référence

### Apprendre à lire une simulation

Un élève ouvre une trace contenant une minuterie, une publication et un lecteur Pull. Avant de déplacer le curseur, il prédit ce qui activera le lecteur. Il sélectionne la publication, repère son admission, puis utilise « prochaine lecture ». Il relève enfin le véritable déclencheur du calcul qui a lu le message. **Critère didactique :** sur une seconde application inconnue, l’élève distingue de lui-même les instants de disponibilité et de lecture et peut justifier sa réponse à partir de la trace.

### Diagnostiquer une réponse manquante

À partir d’une requête, le développeur suit ses branches. Sur la première, il observe l’admission puis l’activation du destinataire. Sur la seconde, il trouve un refus. Le rapport donne l’instant, le port, la souscription et le résultat exact du moteur. Si la trace s’arrête après une admission, le rapport borne la conclusion à cette dernière observation. **Critère de diagnostic :** sur un incident provoqué et connu du testeur, identifier la bonne branche et le premier écart observable, puis retrouver ces événements directement dans la trace source.

### Construire un test de régression

L’utilisateur sélectionne deux ports, désigne une clé présente dans leurs données et formule « pour chaque requête, observer une réponse portant la même clé sous 20 ms de temps simulé ». Les 20 ms sont un exemple de contrainte choisie par l’auteur. L’éditeur montre les correspondances et demande de préciser la règle en cas de clés répétées. Une variante retarde volontairement la réponse au-delà de l’échéance. Le test doit passer sur la référence et échouer sur la variante avec le déclencheur, la clé et l’échéance. Une capture incomplète ou une fenêtre tronquée doit être signalée.

Le harnais OSE de sous-systèmes sait déjà compter les sorties, vérifier des séquences et des tolérances, corréler déclencheur et réponse et produire un résultat exploitable en CI. Réutiliser ces règles pour les entrées et sorties publiques prises en charge. Leur extension aux points internes d’une application complète est un chantier distinct. **Critère de test :** rejouer les mêmes stimuli et attentes hors interface et obtenir le même verdict et le même contre-exemple. [Assertions existantes et limites de collecte](../../ose/docs/subsystems.md#scenario-and-assertions)

## Livraison et qualification proposées

| Étape | Périmètre | Condition de passage |
|---|---|---|
| 1 · Lire et expliquer | Frise après exécution, sélection liée au graphe, vagues, déclencheur, parcours d’une publication, repères et filtres | Sur trois modèles distincts, retrouver les événements sources et expliquer les informations manquantes, y compris sans capture ni identifiant applicatif |
| 2 · Diagnostiquer et comparer | Captures ciblées, valeurs épinglées, deux exécutions, comparaison de files selon les événements disponibles | Une divergence connue est localisée. Les égalités d’horodatage, clés dupliquées et changements de modèle produisent un résultat explicite |
| 3 · Expérimenter et automatiser | Variantes rejouées depuis l’état initial, attentes exportables, exécution hors interface et rapport CI | Une référence passe et une variante échoue pour la raison attendue. Consulter la trace d’origine reste possible |

Pour qualifier la généricité, utiliser au moins trois formes de graphe du dépôt : la [calculatrice C](../../ose/examples/calculatrice-c), la [boucle avec lecture Pull](../../ose/examples/feedback-pull-v2) et [Vibration Watch](../../vibration-watch). Ajouter un essai à plusieurs abonnés, un sans charge utile capturée et un avec identifiants applicatifs répétés. Réserver Thermal Workshop à la démonstration d’une hiérarchie plus large. Les mêmes gestes doivent fonctionner après renommage des composants et ports. Les champs et unités métier viennent du schéma, de la capture ou d’un choix utilisateur.

Avant une qualification sur de longues traces, mesurer le temps d’ouverture, la réactivité du curseur et la mémoire avec une capture représentative. Prévoir des pistes repliables, le regroupement des événements au dézoom et une navigation clavier qui conserve la sélection. Évaluer séparément le temps nécessaire à un novice pour expliquer un déclenchement, à un développeur pour localiser un défaut et à un auteur de test pour reproduire un échec en CI. Ces trois mesures permettront de décider de la suite sur des usages observés.
