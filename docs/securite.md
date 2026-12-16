# Modèle de sécurité

**Invariant :** à tout instant, y compris après une coupure de courant, chaque fichier
source d'origine existe intact à sa place d'origine ou à sa destination vérifiée.

Tout le reste sert cet invariant. Il est vérifié par des tests qui tuent le processus à
chaque étape critique (`tests/test_executor.py::test_crash_*`) puis reprennent.

## Une seule porte vers le disque

`src/trieur/core/fsops.py` est le seul module qui crée, renomme ou supprime un fichier
utilisateur. Seuls `executor.py` et `undo.py` ont le droit de l'importer : la règle est
vérifiée par `import-linter` et par un test d'architecture qui analyse le code
(`tests/test_architecture.py`), qui interdit aussi `os.replace`, `shutil.move`,
`os.remove`, etc. partout ailleurs. L'aperçu ne peut donc rien modifier par construction.

## Dry run

- L'application démarre toujours en Dry Run, quel que soit le mode précédent.
- L'aperçu n'ouvre les fichiers qu'en lecture et ne crée pas la destination.
- Un test prend un instantané complet (noms, tailles, mtime, SHA-256) avant et après un
  aperçu et exige l'égalité, ainsi que l'absence du dossier de destination.

## Du plan à l'exécution

- L'aperçu produit un **plan figé** lié à une empreinte de la configuration. Tout
  changement de réglage invalide le plan : Copier/Déplacer restent grisés jusqu'au nouvel
  aperçu. Le moteur refuse aussi un plan périmé (`PlanOutdated`).
- Une fenêtre de confirmation résume mode, nombre de fichiers, volume, destination, espace
  libre, doublons et conflits. Déplacer exige en plus une case cochée.
- L'espace libre est vérifié (marge de 5 % ou 1 Gio) ; l'exécution est refusée sinon.
- Avant chaque fichier, taille et mtime sont comparés au plan : un fichier modifié depuis
  l'aperçu est ignoré (« modifié depuis l'aperçu »).
- Une source à l'intérieur de la destination est refusée. Une destination à l'intérieur
  d'une source est exclue automatiquement du scan (avec un avertissement), pour ne jamais
  retraiter ce qui vient d'être rangé.

## Copie vérifiée

1. Création du dossier de destination si besoin, notée au journal.
2. Copie en flux vers `<nom>.trieur-part` dans le dossier final, en calculant le SHA-256 de
   la source.
3. `flush` + `fsync`.
4. Relecture du fichier temporaire depuis le disque, SHA-256, comparaison taille + hash.
5. Report des dates de modification et d'accès de la source.
6. Renommage vers le nom final avec une primitive **sans écrasement** (`os.rename` sous
   Windows, `renameat2(RENAME_NOREPLACE)` ou lien + suppression ailleurs).
7. État « copié et vérifié » écrit au journal.

En cas d'échec, le temporaire est supprimé, la source n'est pas touchée. La copie est
binaire : les métadonnées intégrées sont conservées à l'identique, et ExifTool n'écrit
jamais rien.

## Déplacement

- **Même volume** : renommage atomique sans écrasement, encadré par le journal.
- **Volumes différents** : copie vérifiée complète, état écrit au journal, nouveau contrôle
  que la source n'a pas changé, puis seulement suppression de la source.
- La suppression d'une source n'existe qu'à un endroit (`delete_verified_source`). Elle
  exige une preuve (hash source, hash destination, référence au journal) et relit le
  journal avant d'agir.
- Un fichier en lecture seule ou verrouillé : la copie vérifiée reste, la source reste,
  l'erreur est signalée. Rien n'est forcé.

## Journal et reprise

Chaque fichier passe par `PLANNED → COPYING/MOVING → COPIED_VERIFIED → DONE` (ou
`FAILED`), écrits dans SQLite (WAL, `synchronous=FULL`) **avant** l'action. Au
redémarrage, l'application propose de reprendre ou de clôturer :

| État trouvé | Reprise |
|---|---|
| PLANNED | exécution normale |
| COPYING | suppression du `.trieur-part`, puis nouvelle copie |
| MOVING | on regarde où est le fichier (source ou destination) et on complète |
| COPIED_VERIFIED | revérification de la destination puis, en déplacement, suppression de la source |
| DONE / FAILED | rien |

Une coupure de disque (lecteur externe débranché, partage réseau perdu) arrête
l'exécution au lieu d'accumuler des erreurs ; elle se reprend une fois le lecteur revenu.
Un disque plein arrête aussi l'exécution proprement.

## Pause et annulation

Pause et annulation agissent entre deux fichiers : le fichier en cours est terminé ou
abandonné proprement (temporaire supprimé). Une exécution annulée peut être reprise.

## Manifeste et annulation

Chaque déplacement réussi est ajouté au manifeste `manifest.jsonl` (avant l'état DONE du
journal). L'annulation lit le manifeste à l'envers et remet chaque fichier à sa place
d'origine, avec le même renommage sans écrasement. Un fichier modifié depuis (hash
différent) ou dont la place d'origine est occupée est laissé et signalé. Les dossiers
créés par l'exécution et restés vides sont supprimés. L'annulation est elle-même
reprenable et idempotente.

## Développement

`C:\Photos` n'a jamais été lu ni modifié pendant le développement : tous les tests
travaillent dans des dossiers temporaires sur des fichiers synthétiques. En mode test
(`TRIEUR_TEST_MODE=1`), `fsops` refuse toute écriture hors du dossier temporaire.
