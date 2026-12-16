
# Plan d'implémentation du trieur de photos
2026-12-14 · 
## Résumé et décisions clés
L'application est écrite en Python 3.12 avec PySide6, autour d'un moteur sans interface graphique qui est construit et validé en premier. Le travail est découpé en 14 lots ordonnés : 9 pour le moteur, 3 pour l'interface, 2 pour le packaging et la recette.
- Un moteur indépendant de Qt. Il s'utilise en ligne de commande et se teste sans écran. L'interface ne fait que l'appeler.
- SQLite comme source de vérité. Le cache de métadonnées, le plan issu de l'aperçu, le journal d'exécution et l'historique vivent dans une base locale. La table de l'interface lit cette base par pages, ce qui tient avec 500 000 fichiers.
- Un plan figé entre l'aperçu et l'exécution. Le dry run produit un plan lié à une empreinte de la configuration. Copier ou déplacer n'accepte qu'un plan dont l'empreinte correspond encore, sinon un nouvel aperçu est exigé.
- Une seule porte pour écrire sur le disque. Seul le module d'exécution peut créer, renommer ou supprimer un fichier. Le dry run ne peut donc rien modifier, par construction et par test.
- Aucune suppression sans preuve. Une source n'est retirée qu'après relecture de la copie et comparaison SHA-256, avec l'état écrit au journal avant la suppression.
- ExifTool en lecture seule. Des processus persistants traitent les fichiers par lots. L'application n'expose aucune commande d'écriture de métadonnées.
- Développement sans accès à la vraie collection. Les fils de code travaillent dans des conteneurs Linux et des dossiers temporaires. C:\Photos n'est jamais lu ni modifié avant la recette finale, qui se fait d'abord en dry run.
Tout reste local : aucune requête réseau n'est émise par l'application.
## Choix technique : Python 3.12 et PySide6
Python avec PySide6 est retenu, parce que le moteur et l'interface peuvent être développés et testés automatiquement sous Linux, là où tournent les fils de code. Une application C# en WPF ou WinUI ne se compile et ne se teste que sous Windows, ce qui laisserait l'interface sans test avant la toute fin.

| Critère | Python 3.12 + PySide6 | C# + .NET (WPF ou WinUI) |
|---|---|---|
| Développement et tests hors Windows | Oui, y compris l'interface en mode offscreen avec pytest-qt | Non pour l'interface |
| Débit sur 300 000 fichiers | Limité par le disque et par ExifTool, pas par le langage. hashlib libère le GIL, donc le hachage se parallélise par threads | Équivalent en pratique |
| Table de 500 000 lignes | QTableView avec modèle paginé sur SQLite | DataGrid virtualisé, équivalent |
| Exécutable autonome | PyInstaller, dossier d'environ 100 à 150 Mo (estimation) | Publication autonome, environ 70 à 150 Mo (estimation) |
| Démarrage | 1 à 3 secondes en mode dossier (estimation) | Plus rapide |
| Vitesse d'itération par des fils de code | Élevée, écosystème de test riche (pytest, Hypothesis) | Correcte |

Le coût accepté est un exécutable plus lourd et un démarrage un peu plus lent.
### Dépendances

| Rôle | Choix |
|---|---|
| Langage | Python 3.12 ou plus récent, annotations de type partout, mypy --strict sur le moteur |
| Interface | PySide6 (Qt 6, licence LGPL, liaison dynamique conservée par le mode dossier) |
| Métadonnées | ExifTool, version figée, embarqué dans l'exécutable, piloté par un wrapper maison (pas de bibliothèque tierce) |
| Stockage local | sqlite3 de la bibliothèque standard, mode WAL |
| Gestion des dépendances | uv avec pyproject.toml et fichier de verrouillage |
| Tests | pytest, pytest-qt, Hypothesis ; Pillow, pillow-heif et ffmpeg uniquement pour fabriquer les jeux de données |
| Qualité | ruff (lint et format), mypy, import-linter pour faire respecter les frontières entre modules |
| Packaging | PyInstaller en mode dossier, archive zip et installateur Inno Setup |

Les versions exactes sont celles qui sont stables au moment du lot 0 et sont figées dans le fichier de verrouillage. Le moteur n'utilise que la bibliothèque standard en production, ce qui réduit la surface de risque.
## Architecture et modules
Le code se divise en trois couches : core (moteur, sans Qt), gui (PySide6, n'appelle que l'API publique du moteur) et cli (même API, pour les tests et le diagnostic). Les dépendances ne vont que de gui et cli vers core.
### Règles d'architecture, vérifiées en CI
- core n'importe jamais PySide6. gui n'importe que core.api, core.models, core.config et core.events.
- Les fonctions qui modifient le disque (os.rename, os.remove, os.mkdir, open en écriture hors du dossier de données de l'application) n'existent que dans fsops.py. Seuls executor.py et undo.py importent fsops. Un contrat import-linter et un test qui parcourt l'AST le garantissent.
- exiftool.py construit ses commandes à partir d'une liste blanche d'options de lecture. Aucune option d'écriture (-TAG=, -overwrite_original, -tagsFromFile) ne peut être produite.
- Le moteur communique par événements (events.py) et reçoit un jeton de contrôle. L'interface les relaie en signaux Qt depuis un QThread.
### Données locales
Tout l'état est dans %LOCALAPPDATA%\TrieurPhoto\ : state.db (SQLite), config.json, logs\ (rotation), reports\<run_id>\. Rien n'est écrit dans les dossiers source, ni dans la destination pendant un dry run.

| Table | Contenu | Clé |
|---|---|---|
| file_cache | Métadonnées ExifTool utiles, SHA-256 complet et partiel, version d'ExifTool | chemin normalisé + taille + mtime en ns |
| runs | Une ligne par exécution : mode, configuration, empreinte, état, totaux, dates | run_id |
| plan_items | Une ligne par fichier du plan : toutes les colonnes de l'aperçu, exclusion manuelle, date corrigée | run_id + item_id |
| journal | État de chaque opération réelle et dossiers créés | run_id + item_id |

Les index couvrent les colonnes triables et filtrables de l'aperçu. La recherche plein texte sur nom et chemin utilise FTS5.
## Pipeline d'aperçu : scan, ExifTool par lots, cache
Un aperçu enchaîne six étapes, chacune en flux pour ne jamais tenir toute la collection en mémoire. Aucune n'écrit hors de state.db.
- Scan. Parcours itératif avec os.scandir, un thread par racine source. Les dossiers exclus et la destination sont élagués sans y descendre. Les liens symboliques et les jonctions (points d'analyse NTFS) ne sont pas suivis par défaut.
- Classification. L'extension détermine photo, vidéo, sidecar ou ignoré, selon la liste configurable. Les sidecars sont rattachés à leur fichier maître.
- Cache. Si chemin, taille et mtime sont inchangés et que la version d'ExifTool est la même, les métadonnées et le hash en cache sont réutilisés.
- ExifTool. Les fichiers restants partent par lots vers les processus persistants.
- Date. Les candidats sont validés et la priorité appliquée (section suivante).
- Doublons et plan. Tailles, hachages, destinations, conflits, puis écriture de plan_items et des statistiques.
### ExifTool par lots
- Processus persistants. Chaque worker lance exiftool -stay_open True -@ - une seule fois, ce qui évite le coût de démarrage de Perl à chaque fichier. Nombre de workers configurable, défaut min(4, cœurs / 2).
- Lots. 200 fichiers par lot par défaut (configurable). Chaque lot se termine par -execute<n> et le wrapper lit la sortie jusqu'à {ready<n>}.
- Options de lecture. -json -G1 -a -s -charset filename=utf8 -api largefilesupport=1 -api QuickTimeUTC=1, plus la liste explicite des balises utiles pour limiter le volume de sortie. Les chemins sont passés en UTF-8, un par ligne. L'option de chemins longs d'ExifTool (-api WindowsLongPath=1) est activée si la version embarquée la propose ; le lot 3 le vérifie sous Windows.
- Balises demandées. Dates : DateTimeOriginal, CreateDate, SubSecDateTimeOriginal, OffsetTimeOriginal, DateCreated, TimeCreated, DateTimeCreated, CreationDate, MediaCreateDate, TrackCreateDate, CreationTime. Contexte : FileType, MIMEType, Make, Model, ImageWidth, ImageHeight, Duration, Error, Warning.
- Robustesse. Délai par lot proportionnel à sa taille. En cas de délai dépassé, de sortie JSON invalide ou de processus mort, le worker redémarre ExifTool et coupe le lot en deux jusqu'à isoler le fichier fautif, qui reçoit une erreur sans bloquer les autres.
- Pause et annulation. Le jeton de contrôle est consulté entre deux lots. À l'arrêt, les processus reçoivent -stay_open False puis sont terminés.
- Sidecars XMP. Ils sont lus dans le même lot, pour servir de source de date de niveau 3 à leur fichier maître.
### Cache et scan incrémental
La clé de cache est le chemin normalisé, la taille et le mtime en nanosecondes. Une tolérance de 2 secondes sur le mtime s'applique aux volumes FAT, exFAT et réseau. Une entrée est invalidée si l'un des trois change ou si la version d'ExifTool change.
Le SHA-256 est mis en cache avec la même clé, parce que c'est l'opération la plus coûteuse. Les écritures dans le cache se font par transactions de 1 000 lignes. Un second aperçu d'une collection inchangée ne relance ni ExifTool ni le hachage. Les entrées de fichiers disparus sont purgées sur demande depuis les réglages.
### Parallélisme et débit

| Étape | Parallélisme par défaut | Réglable |
|---|---|---|
| Scan | 1 thread par racine | Non |
| ExifTool | min(4, cœurs / 2) processus | Oui |
| Hachage | 2 threads (bon compromis sur disque dur), blocs de 1 Mio | Oui |
| Copie et déplacement | 1 worker par volume de destination | Oui, jusqu'à 4 |

La progression expose fichiers par seconde, Mio par seconde et temps restant, calculés sur une moyenne glissante de 30 secondes. Le débit réel d'ExifTool sur le disque F: n'est pas connu : le lot 8 le mesure sur un jeu synthétique de 200 000 fichiers.
### Chemins Windows
paths.py convertit tout chemin absolu en forme longue (\\?\C:\..., \\?\UNC\serveur\partage\...) avant chaque appel système, et en forme lisible pour l'affichage. Les comparaisons de chemins sont insensibles à la casse et normalisées en NFC. Les noms réservés (CON, NUL...), les points et espaces en fin de nom sont gérés. Les fichiers « en ligne uniquement » de OneDrive (attribut hors ligne) sont signalés et ignorés par défaut, pour ne pas déclencher un téléchargement massif.
## Détermination de la date
dates.py est une fonction pure : elle reçoit les balises ExifTool, le nom du fichier et le mtime, et rend une DateDecision. Celle-ci contient la date retenue, sa source exacte, son niveau de fiabilité, les candidats rejetés avec leur motif et les avertissements.
### Priorité
Le premier candidat valide dans cet ordre est retenu.

| Niveau | Source | Balises ExifTool (groupe -G1) | Fiabilité |
|---|---|---|---|
| 1 | EXIF DateTimeOriginal | ExifIFD:DateTimeOriginal, précisé par SubSecTimeOriginal et OffsetTimeOriginal | Élevée |
| 2 | EXIF CreateDate | ExifIFD:CreateDate | Élevée |
| 3 | XMP et IPTC | XMP-exif:DateTimeOriginal, XMP-photoshop:DateCreated, XMP-xmp:CreateDate, IPTC:DateCreated + IPTC:TimeCreated, PNG:CreationTime, puis les mêmes balises du sidecar .xmp | Bonne |
| 4 | Métadonnées vidéo | Keys:CreationDate (heure locale avec décalage), QuickTime:CreateDate, MediaCreateDate, TrackCreateDate, Matroska:DateTimeOriginal, RIFF:DateTimeOriginal, H264:DateTimeOriginal, ASF:CreationDate | Bonne |
| 5 | Nom de fichier | Motifs ci-dessous | Moyenne |
| 6 | Date de modification du système de fichiers | mtime | Faible |
| — | Aucune date valide |  | Aucune |

La date de création du système de fichiers n'est jamais utilisée : elle change à chaque copie.
### Validation
Un candidat est rejeté, avec son motif conservé, dans les cas suivants :
- Valeur non analysable ou nulle : 0000:00:00 00:00:00, chaîne vide, espaces.
- Date de calendrier impossible (mois 13, 30 février, heure 25).
- Valeurs sentinelles : 1904-01-01 (zéro QuickTime), 1970-01-01 (zéro Unix), 1980-01-01 (zéro FAT).
- Date antérieure à l'année minimale (défaut 1990, réglable) ou postérieure à maintenant + 24 heures.
Deux avertissements ne changent pas la priorité mais apparaissent dans l'aperçu et les rapports. « Incohérent » signale plus de 48 heures d'écart entre la date retenue et une date de niveau inférieur valide (métadonnées contre nom de fichier). « Horloge suspecte » signale une date retenue égale au 1er janvier à 00:00:00, typique d'un appareil réinitialisé.
### Fuseaux horaires
Le classement se fait sur l'heure locale de prise de vue, celle que l'appareil affichait.
- Les dates EXIF sont déjà en heure locale et sont utilisées telles quelles. OffsetTimeOriginal est conservé dans le rapport, sans conversion.
- Keys:CreationDate des vidéos contient un décalage : son heure locale est utilisée.
- Les autres dates QuickTime et MP4 sont en UTC d'après la norme. Elles sont converties vers le fuseau configuré (défaut : celui de Windows, avec heure d'été à la date concernée), et l'avertissement « Converti depuis UTC » est posé.
- Une date IPTC ou XMP avec décalage explicite garde son heure locale.
Une vidéo filmée en voyage près de minuit peut donc tomber sur le jour voisin. Ce cas est documenté et corrigible à la main dans l'aperçu.
### Motifs de noms de fichiers
filename_dates.py applique une liste ordonnée d'expressions régulières sur le nom sans extension. Une suite de chiffres n'est reconnue que si elle n'est pas collée à d'autres chiffres, pour ne pas lire une date dans un numéro de série.

| Motif | Exemple | Heure |
|---|---|---|
| AAAAMMJJ_HHMMSS avec préfixe facultatif | IMG_20240824_143256.jpg, VID_20240824_143256.mp4, PXL_20240824_143256123.jpg | Oui |
| AAAA-MM-JJ avec heure facultative séparée par -, _, . ou espace | 2024-08-24.jpg, Screenshot_2024-08-24-14-32-56.png, WhatsApp Image 2024-08-24 at 14.32.56.jpeg | Si présente |
| AAAAMMJJ seul | 20240824.jpg | Non |
| IMG-AAAAMMJJ-WAnnnn | IMG-20240824-WA0001.jpg | Non |

Sans heure, la date est fixée à 12:00:00 et marquée « heure inconnue ». La date extraite passe la même validation que les métadonnées. Les motifs sont une table de données, extensible sans toucher à la logique.
### Dossier « Unknown Date »
Un réglage « fiabilité minimale acceptée » décide du sort des dates faibles. Par défaut il vaut « Moyenne » : les fichiers datés seulement par le système de fichiers, ou sans date, vont dans Unknown Date\ à la racine de la destination. L'utilisateur peut l'abaisser à « Faible » pour classer aussi par mtime.
### Correction manuelle
Une date saisie dans l'aperçu est enregistrée dans plan_items avec la source « Manuel » et la fiabilité « Élevée ». Elle ne modifie jamais le fichier. La destination de la ligne et les conflits concernés sont recalculés aussitôt.
## Doublons et conflits de noms
Deux fichiers sont des doublons exacts si et seulement si leurs SHA-256 complets sont égaux. Le nom, la date et les métadonnées ne suffisent jamais à conclure.
### Détection en trois passes
- Taille. Les fichiers sont groupés par taille en octets. Une taille unique n'est jamais hachée pour la détection.
- Hachage partiel. Dans chaque groupe de même taille, SHA-256 du premier et du dernier Mio. Les fichiers dont le hachage partiel est unique sortent du groupe.
- Hachage complet. SHA-256 en flux, par blocs de 1 Mio, pour les candidats restants. Le résultat va au cache.
La destination existante participe à la détection. Si elle existe déjà, son arborescence est indexée par taille (lecture seule), pour reconnaître un fichier déjà trié lors d'une exécution précédente, même sous un autre nom.
### Trois situations distinctes

| Statut dans l'aperçu | Définition | Traitement |
|---|---|---|
| Identique | Même SHA-256 qu'un autre fichier source ou qu'un fichier déjà en destination | Selon l'option de doublons |
| Conflit de nom | Même chemin de destination, contenu différent | Renommage automatique avec suffixe |
| Variante probable | Même date à la seconde, même appareil et mêmes dimensions, contenu différent | Toujours conservée, signalée pour information |

Dans un groupe d'identiques, l'original est choisi de façon déterministe : le fichier déjà en destination s'il existe, sinon la meilleure fiabilité de date, puis le chemin le plus court, puis l'ordre alphabétique. Le même aperçu donne donc toujours le même plan.
### Options de traitement des doublons

| Option | Effet sur les doublons identiques |
|---|---|
| Ignorer les identiques (défaut) | Seul l'original est copié ou déplacé. Les autres restent à leur place d'origine, intacts |
| Tout conserver | Chaque doublon est copié ou déplacé, avec un suffixe si le nom est déjà pris |
| Dossier séparé | Les doublons vont dans _Duplicates\AAAA\MM\ à la racine de la destination |

Le renommage automatique des conflits de noms est toujours actif, car l'autre choix serait d'écraser. Aucune option ne supprime un fichier source en double.
### Renommage
Le suffixe est _001, _002, etc., inséré avant l'extension : IMG_1234.jpg, IMG_1234_001.jpg, IMG_1234_002.jpg. L'attribution suit l'ordre déterministe du plan. Elle tient compte des fichiers déjà présents en destination et compare les noms sans tenir compte de la casse.
Le plan réserve chaque chemin de destination. À l'exécution, le renommage final refuse quand même d'écraser : si un fichier est apparu entre-temps, l'opération échoue proprement pour ce fichier et le signale.
### Sidecars et fichiers associés
Un sidecar est un fichier non média du même dossier, portant le même nom de base que son maître : photo.xmp, photo.jpg.xmp, photo.aae, photo.thm (liste d'extensions configurable). Il suit son maître : même dossier de destination, même suffixe de renommage, même décision d'ignorer ou de traiter. Un sidecar sans maître est listé comme orphelin et laissé en place.
Les paires RAW + JPEG et photo + vidéo (Live Photo) de même nom de base sont datées séparément, mais reçoivent le même suffixe quand elles arrivent dans le même dossier, pour rester côte à côte.
## Modèle de sécurité
L'invariant du projet est le suivant : à tout instant, y compris après une coupure de courant, chaque fichier source d'origine existe intact à sa place d'origine ou à sa destination vérifiée. Tous les mécanismes ci-dessous servent cet invariant, et un test dédié le vérifie.
### Dry run par défaut
- L'application démarre toujours en mode Dry Run, quel que soit le mode de la session précédente.
- Un aperçu n'appelle jamais fsops. Il ne crée aucun dossier de destination et n'ouvre les fichiers source qu'en lecture.
- Un test d'intégration prend un instantané complet de l'arborescence (noms, tailles, mtime, SHA-256) avant et après un aperçu et exige l'égalité, ainsi que l'absence du dossier de destination.
### Du plan à l'exécution
- L'aperçu enregistre un plan avec l'empreinte de la configuration (sources, exclusions, destination, hiérarchie, options de doublons, extensions, fiabilité minimale).
- Tout changement de configuration invalide le plan : les boutons Copier et Déplacer se désactivent jusqu'au nouvel aperçu. Les exclusions de fichiers et les corrections de date faites dans l'aperçu modifient le plan lui-même et ne l'invalident pas.
- Avant l'exécution, une fenêtre de confirmation résume le mode, le nombre de fichiers, le volume, la destination, l'espace libre, les doublons ignorés et les conflits renommés. Le mode Déplacer demande en plus de cocher une case explicite.
- L'espace libre de chaque volume de destination est vérifié avec une marge de 5 % ou 1 Gio. L'exécution est refusée s'il manque de la place.
- Avant chaque fichier, sa taille et son mtime sont comparés à ceux du plan. Un fichier modifié depuis l'aperçu est ignoré avec le statut « modifié depuis l'aperçu ».
### Copie vérifiée
- Créer le dossier de destination si nécessaire et le noter au journal.
- Copier en flux vers un fichier temporaire du même dossier, <nom>.trieur-part, en calculant le SHA-256 de ce qui est lu à la source.
- Vider les tampons vers le disque (flush puis fsync).
- Relire le fichier temporaire depuis le disque et calculer son SHA-256. Comparer la taille et le hash à ceux de la source.
- Reporter le mtime de la source (et la date de création sous Windows).
- Renommer vers le nom final avec une primitive qui échoue si la cible existe. os.replace et shutil.move sont interdits dans le projet.
- Écrire l'état « copié et vérifié » au journal.
En cas d'échec à une étape, le fichier temporaire est supprimé, la source n'est pas touchée et l'erreur est consignée. Le contenu n'est jamais transformé : la copie est binaire, donc les métadonnées intégrées sont conservées à l'identique.
### Déplacement
- Même volume. Renommage atomique sans écrasement. Aucune donnée n'est réécrite, et le journal enregistre l'opération avant et après.
- Volumes différents. Copie vérifiée complète, puis écriture de l'état « copié et vérifié » au journal, puis nouveau contrôle que la source n'a pas changé, et seulement alors suppression de la source.
- La suppression d'une source n'existe qu'en une seule fonction de fsops. Elle exige la preuve de vérification (hash source, hash destination, identifiant de journal) et relit le journal avant d'agir.
- Un fichier source en lecture seule ou verrouillé provoque une erreur consignée. La copie vérifiée reste en destination, la source reste en place et rien n'est forcé.
### Journal et reprise après interruption
Chaque opération passe par des états écrits dans journal en mode de synchronisation complet, avant l'action correspondante.

| État au redémarrage | Signification | Reprise |
|---|---|---|
| PLANNED | Rien n'a commencé | Exécuter normalement |
| COPYING | Coupure pendant la copie | Supprimer le fichier .trieur-part noté au journal, puis recommencer |
| COPIED_VERIFIED | Copie finale en place, source encore là | Copie : terminé. Déplacement : revérifier le hash de la destination, puis retirer la source |
| DONE | Terminé | Rien |
| FAILED | Erreur consignée | Proposé à nouveau, sur demande |

Au lancement, l'application détecte une exécution inachevée et propose de la reprendre ou de la clôturer. Clôturer laisse tous les fichiers où ils sont. Seuls les fichiers temporaires inscrits au journal sont nettoyés, jamais d'autres fichiers.
### Pause et annulation
La pause prend effet entre deux fichiers. L'annulation termine ou abandonne proprement le fichier en cours (suppression du temporaire, source intacte), puis s'arrête. Ce qui est déjà fait reste fait et figure au journal et au manifeste.
### Manifeste et annulation d'un déplacement
Chaque exécution produit manifest.jsonl : source, destination, taille, SHA-256, mtime, action, dossiers créés. L'annulation le parcourt en sens inverse. Pour chaque entrée :
- Vérifier que le fichier en destination existe et que son SHA-256 est celui du manifeste. Sinon, ignorer et signaler.
- Vérifier que le chemin d'origine est libre. S'il est occupé, ne rien écraser : ignorer et signaler.
- Remettre le fichier à sa place avec la même procédure vérifiée que le déplacement.
- Supprimer les dossiers créés par l'exécution s'ils sont vides.
L'annulation est elle-même journalisée et produit un rapport. Elle porte sur les déplacements. Pour une copie, rien n'est à défaire côté source ; le retrait des copies n'est pas automatisé dans cette version.
### Garde-fous sur les dossiers
- Destination située dans une source : son sous-arbre est exclu du scan automatiquement, et l'interface l'affiche.
- Source située dans la destination, ou destination égale à une source : configuration refusée.
- Exclusions appliquées au scan, puis revérifiées par l'exécuteur avant chaque opération.
- Liens symboliques et jonctions non suivis par défaut.
- Les fichiers .trieur-part et le dossier _Duplicates sont ignorés par le scan.
### Règle de développement
Aucun test ni aucun fil de code ne lit ou n'écrit C:\Photos. Tous les tests utilisent des dossiers temporaires. La suite de tests positionne TRIEUR_TEST_MODE=1, et l'exécuteur refuse alors toute opération réelle hors du dossier temporaire du système.
## Interface graphique
L'interface est une fenêtre unique en trois étapes, Configurer, Aperçu, Exécuter, plus un onglet Historique. Le thème Qt Fusion suit le mode clair ou sombre de Windows. Les textes sont en français, avec l'anglais disponible par les traductions Qt.
### Étape 1 : Configurer

| Panneau | Contenu |
|---|---|
| Dossiers source | Liste avec Ajouter (sélecteur multi-dossiers), saisie manuelle d'un chemin, Retirer. C:\Photos est préconfiguré. Validation immédiate : existence, lisibilité, recouvrements |
| Exclusions | Liste de dossiers exclus (ajout, modification, retrait) et liste de motifs : noms de dossiers, jokers (*cache*, .thumbnails), extensions |
| Destination | Chemin avec sélecteur, défaut C:\Photos_sorted, espace libre affiché et rafraîchi, alerte si la destination recoupe une source |
| Organisation | Année / Mois (défaut), Année / Mois / Jour, Année / Mois avec nom du mois. Exemple de chemin affiché en direct |
| Dates | Fiabilité minimale acceptée, année minimale, fuseau horaire des vidéos |
| Doublons | Ignorer les identiques (défaut), tout conserver, dossier séparé |
| Avancé | Extensions prises en charge, extensions de sidecars, nombre de workers, suivi des liens (désactivé), langue des noms de mois |

Le mode (Dry Run, Copier, Déplacer) est un sélecteur visible en permanence, toujours sur Dry Run à l'ouverture. Le bouton principal est « Lancer l'aperçu ».
### Étape 2 : Aperçu
- Tableau de bord. Les 13 indicateurs de la spécification, en tuiles : fichiers, photos, vidéos, volume, dates EXIF, dates par autres métadonnées, par nom, par système de fichiers, sans date fiable, doublons, conflits, erreurs, espace requis en destination.
- Table. QTableView sur un QAbstractTableModel qui lit plan_items par fenêtres de 500 lignes. Tri, recherche et filtres sont traduits en SQL, donc instantanés sur 500 000 lignes. Colonnes : nom, chemin d'origine, type, taille, date détectée, source de la date, fiabilité, destination proposée, statut de doublon, action proposée, statut de traitement.
- Filtres rapides. Par source de date, fiabilité, statut de doublon, type, action, erreurs, avertissements.
- Actions par ligne ou sélection. Exclure ou réintégrer, corriger la date (sélecteur de date et heure), ouvrir le dossier, voir le détail : tous les candidats de date, les rejets et leurs motifs, le groupe de doublons.
- Arbre de destination. QTreeView de la hiérarchie proposée, avec nombre de fichiers et volume par dossier. Un clic filtre la table sur ce dossier.
- Export. Rapport CSV et HTML de l'aperçu.
### Étape 3 : Exécuter
- Activée seulement avec un plan valide et un mode Copier ou Déplacer choisi explicitement.
- Fenêtre de confirmation avec le résumé. Le mode Déplacer exige une case à cocher.
- Pendant l'exécution : barre de progression en fichiers et en volume, débit, temps restant, fichier en cours, compteurs réussis, ignorés, en erreur. Boutons Pause, Reprendre, Annuler.
- À la fin : bilan, liens vers les rapports et le dossier de destination.
### Historique
Liste des exécutions (date, mode, totaux, état) avec ouverture des rapports, annulation d'un déplacement et reprise d'une exécution interrompue.
### Réactivité
Aucun travail du moteur ne tourne dans le thread de l'interface. Un QThread par opération relaie les événements du moteur en signaux, regroupés à 10 mises à jour par seconde au plus. La fermeture de la fenêtre pendant une exécution demande confirmation et déclenche une annulation propre.
## Stratégie de test et jeux de données synthétiques
La suite de tests tourne sur Linux et sur Windows à chaque commit, et aucune n'utilise de vraie photo. Les fichiers de test sont fabriqués par un générateur, dans des dossiers temporaires.
### Générateur de jeux de données
tests/datasets/ expose build_dataset(tmp_path, spec), qui crée une arborescence à partir d'une description déclarative et rend la vérité attendue pour chaque fichier : date, source, fiabilité, destination, statut de doublon.

| Famille | Fabrication |
|---|---|
| JPEG, PNG, TIFF, WebP, GIF | Pillow, images de 16 × 16 pixels |
| HEIC, HEIF, AVIF | pillow-heif ; à défaut, petits fichiers prégénérés versionnés dans le dépôt |
| RAW à base TIFF (DNG, CR2, NEF, ARW, ORF, RW2) | TIFF minimal portant l'extension RAW, métadonnées écrites par ExifTool |
| CR3, RAF | Conteneurs minimaux prégénérés ; à défaut, sorties ExifTool simulées au niveau du wrapper |
| MP4, MOV, MKV, AVI, WMV, MTS, M2TS | ffmpeg, clips d'une seconde en 16 × 16, avec creation_time |
| Sidecars | Fichiers .xmp écrits par ExifTool, .aae et .thm factices |

ExifTool sert ici à écrire des métadonnées dans des fichiers de test. Ce code vit sous tests/ et n'est pas importable par l'application, dont le wrapper reste en lecture seule.
### Scénarios couverts
- Chaque niveau de priorité de date pris isolément, puis en concurrence deux à deux.
- Dates invalides : zéros, 1904, 1970, 1980, futur, mois 13, texte aléatoire, métadonnées tronquées, fichier vide, fichier de 1 octet, faux JPEG.
- Fuseaux : vidéo UTC à 23:30 qui change de jour, EXIF avec décalage, changement d'heure d'été.
- Les cinq motifs de noms de la spécification et leurs faux positifs (numéros de téléphone, numéros de série).
- Doublons : identiques sous même nom, identiques sous noms différents, même nom et contenu différent, même taille et contenu différent, variante probable, doublon déjà présent en destination.
- Conflits : trois fichiers du même nom le même mois, casse différente (IMG.JPG et img.jpg), suffixe déjà pris en destination.
- Sidecars : avec maître, orphelin, maître renommé, paire RAW + JPEG.
- Arborescence : exclusions par dossier et par motif, destination dans la source, lien symbolique, jonction (Windows), chemin de plus de 260 caractères, noms Unicode (accents, cyrillique, japonais, emoji), nom réservé, fichier en lecture seule.
### Niveaux de test

| Niveau | Objet | Outils |
|---|---|---|
| Unitaire | Fonctions pures : dates, motifs, chemins, nommage, planification | pytest, Hypothesis |
| Intégration | Aperçu complet et exécutions réelles sur jeux synthétiques, comparés à la vérité attendue | pytest, ExifTool réel |
| Pannes | Arrêt brutal du processus à chaque état du journal, disque plein, permission refusée, source modifiée en cours, corruption simulée de la copie | Sous-processus tué, points d'injection dans fsops |
| Interface | Modèles Qt, enchaînement des étapes, activation des boutons, fenêtre de confirmation | pytest-qt, mode offscreen |
| Échelle | 200 000 petits fichiers : débit, mémoire, fluidité de la table | Marqué slow, lancé à la demande et avant livraison |

### Tests d'invariants
- Aucun octet perdu. Après toute exécution, y compris interrompue puis reprise ou annulée, chaque SHA-256 de l'instantané initial se retrouve à la source ou en destination.
- Aucun écrasement. Tout fichier présent en destination avant l'exécution est inchangé après.
- Dry run inerte. Instantané identique avant et après, destination non créée.
- Aller-retour. Déplacer puis annuler rend une arborescence identique à l'instantané initial.
- Déterminisme. Deux aperçus de la même arborescence donnent le même plan.
- Idempotence. Relancer une copie déjà faite ne copie rien et ne crée aucun suffixe.
### Intégration continue
GitHub Actions exécute ruff, mypy, import-linter et pytest sur ubuntu-latest et windows-latest. Le job Windows couvre ce que Linux ne peut pas montrer : chemins longs, jonctions, insensibilité à la casse, attributs de fichiers, ExifTool en version Windows. Il construit aussi l'exécutable et le lance en test de fumée. L'objectif de couverture est de 90 % sur core, et 100 % des branches de fsops, executor et undo.
## Packaging et livrables
L'exécutable est construit par GitHub Actions sur une machine Windows, puis publié en téléchargement. Personne n'a besoin d'installer Python.
- PyInstaller en mode dossier, fenêtré (sans console). Le mode fichier unique est écarté : il se décompresse à chaque lancement et déclenche plus de faux positifs antivirus.
- ExifTool embarqué. scripts/fetch_exiftool.py télécharge la version Windows figée depuis exiftool.org, vérifie son SHA-256 et la place dans resources/exiftool/. L'application utilise cette copie en priorité et affiche sa version dans « À propos ».
- Deux formats de livraison. TrieurPhoto-<version>-win64.zip (portable) et TrieurPhoto-<version>-setup.exe (Inno Setup, installation par utilisateur, sans droits administrateur).
- scripts/build.ps1 régénère tout en une commande : environnement uv, ExifTool, PyInstaller, zip, installateur. Le workflow release.yml appelle ce même script.
- scripts/setup.ps1 prépare un poste de développement : uv sync, ExifTool, vérifications.
- Test de fumée du binaire. TrieurPhoto.exe --self-test lance un aperçu, une copie et un déplacement suivi d'une annulation sur un petit jeu synthétique en dossier temporaire, puis rend un code de sortie. La CI l'exécute sur l'exécutable construit.
- Signature. L'exécutable n'est pas signé. Windows SmartScreen affichera un avertissement au premier lancement ; le README explique comment le passer.
### Correspondance avec les livrables demandés

| Livrable | Où |
|---|---|
| Code source complet | Dépôt GitHub privé trieur-photo |
| Exécutable Windows autonome | Artefacts de la release GitHub (zip et installateur) |
| Gestion des dépendances et scripts d'installation | pyproject.toml, uv.lock, scripts/setup.ps1 |
| Tests unitaires et d'intégration | tests/, exécutés en CI sur Linux et Windows |
| Jeux de données synthétiques | tests/datasets/ (générateur) et quelques fichiers prégénérés |
| README d'installation et d'usage | README.md, en français |
| Script de build | scripts/build.ps1 |
| Documentation de la logique | docs/dates.md, docs/doublons.md, docs/securite.md |

## Lots de travail pour les fils de code
Le travail tient en 14 lots, à lancer dans l'ordre. Chaque lot est autonome : un fil de code reçoit son prompt, les consignes communes et ce plan, et livre du code testé.

| Lot | Titre | Phase | Dépend de |
|---|---|---|---|
| 0 | Socle du dépôt et contrats | Moteur | — |
| 1 | Jeux de données synthétiques | Moteur | 0 |
| 2 | Scanner et exclusions | Moteur | 0, 1 |
| 3 | ExifTool par lots et cache | Moteur | 0, 1 |
| 4 | Détermination de la date | Moteur | 0, 1 |
| 5 | Doublons, planificateur et aperçu complet | Moteur | 2, 3, 4 |
| 6 | Exécution vérifiée, journal, reprise, annulation | Moteur | 5 |
| 7 | Rapports et historique | Moteur | 6 |
| 8 | Validation du moteur | Moteur | 7 |
| 9 | Interface : socle et étape Configurer | Interface | 8 |
| 10 | Interface : étape Aperçu | Interface | 9 |
| 11 | Interface : étape Exécuter et Historique | Interface | 10 |
| 12 | Packaging, README et documentation | Packaging | 11 |
| 13 | Recette finale et release 1.0.0 | Packaging | 12 |

Les lots 2, 3 et 4 ne dépendent pas les uns des autres et peuvent tourner en parallèle. Le lot 8 est une barrière : l'interface ne commence pas tant que ses critères ne sont pas tous verts.
### Consignes communes à tous les lots
À joindre à chaque prompt.
- Lis d'abord docs/PLAN.md (copie de ce plan dans le dépôt) et le code existant. Le plan fait autorité ; si tu dois t'en écarter, écris pourquoi dans docs/decisions.md.
- Travaille sur une branche lot-NN-nom. Ne livre que si ruff, mypy, import-linter et pytest passent sur Linux et sur Windows en CI.
- N'utilise aucune vraie photo. Tous les tests écrivent dans tmp_path. Ne lis et n'écris jamais C:\Photos.
- Respecte les frontières : core sans Qt, écritures disque seulement dans fsops.py, ExifTool en lecture seule.
- Ne change pas une interface publique d'un lot précédent sans mettre à jour ses tests et docs/decisions.md.
- Code, identifiants et commentaires en anglais. Textes visibles par l'utilisateur en français, passés par tr() côté interface.
- Chaque fonction publique a ses annotations de type et un test. Pas de except Exception silencieux : toute erreur est rattachée à un fichier et consignée.
- Termine par un compte rendu : ce qui est fait, critères d'acceptation vérifiés un par un avec la commande ou le test qui le prouve, écarts, points laissés ouverts.
### Lot 0 : Socle du dépôt et contrats
Prompt. Crée le squelette du projet trieur-photo décrit dans la section « Architecture et modules ». Mets en place pyproject.toml avec uv, ruff, mypy strict sur core, import-linter avec les contrats de frontières, et la CI GitHub Actions sur ubuntu-latest et windows-latest (installation d'ExifTool et de ffmpeg comprise). Écris scripts/fetch_exiftool.py (version figée, SHA-256 vérifié). Implémente entièrement core/models.py, core/config.py (validation et empreinte), core/paths.py, core/events.py et core/store.py (schéma des quatre tables, migrations versionnées). Écris core/api.py avec les signatures finales de preview, execute, resume, undo et history, non implémentées. Copie ce plan dans docs/PLAN.md.
Critères d'acceptation.
- uv sync puis uv run pytest passent sur les deux systèmes, et la CI est verte.
- paths : tests de la forme longue, des chemins UNC, de la comparaison insensible à la casse et NFC, des noms réservés et des points ou espaces finaux.
- config : refuse destination égale à une source et source dans la destination ; exclut automatiquement une destination située dans une source ; l'empreinte est stable et change pour chaque option de tri.
- store : création, migration et relecture testées ; mode WAL actif.
- Le contrat import-linter échoue si un module autre que executor ou undo importe fsops, ou si core importe PySide6.
### Lot 1 : Jeux de données synthétiques
Prompt. Écris tests/datasets/ selon la section « Stratégie de test ». build_dataset(tmp_path, spec) fabrique une arborescence à partir d'une description déclarative et rend la vérité attendue par fichier. Fournis le jeu standard (environ 150 fichiers couvrant tous les scénarios listés), scale(n) pour les tests de volume, et snapshot_tree(path) qui rend noms, tailles, mtime et SHA-256. Couvre tous les formats de la spécification ; pour ceux que les outils ne savent pas produire, versionne de petits fichiers prégénérés de moins de 50 Ko.
Critères d'acceptation.
- Chaque format de la spécification a au moins un fichier, et ExifTool y relit les balises attendues.
- Le jeu standard est déterministe (graine fixe) et se construit en moins de 30 secondes.
- Les cas Windows (jonction, chemin de plus de 260 caractères, noms Unicode, lecture seule) se construisent sur le job Windows et sont proprement ignorés ailleurs.
- Le code d'écriture de métadonnées n'est importable que depuis tests/.
### Lot 2 : Scanner et exclusions
Prompt. Implémente core/scanner.py : parcours itératif en flux des sources, élagage des dossiers exclus, des motifs d'exclusion et de la destination, non-suivi des liens et jonctions, classification par extension configurable, rattachement des sidecars, détection des fichiers hors ligne, pause et annulation par le jeton de contrôle, événements de progression. Les erreurs d'accès à un dossier sont consignées et le scan continue.
Critères d'acceptation.
- Sur le jeu standard, la liste des fichiers trouvés, leur classe et leurs sidecars correspondent à la vérité attendue.
- Aucun fichier d'un dossier exclu, d'un motif exclu ou de la destination n'est émis ; un test prouve que ces dossiers ne sont même pas listés.
- Liens et jonctions non suivis par défaut, suivis sans boucle infinie quand l'option est activée.
- 200 000 fichiers scannés avec une mémoire qui ne croît pas avec le nombre de fichiers (test slow).
- Chemins longs et noms Unicode gérés sur le job Windows.
### Lot 3 : ExifTool par lots et cache
Prompt. Implémente core/exiftool.py et la partie cache de core/store.py selon la section « Pipeline d'aperçu ». Pool de processus -stay_open, lots, liste blanche d'options de lecture, délais, redémarrage et bissection sur erreur, arrêt propre. Localise ExifTool dans resources/ puis dans le PATH. Vérifie sous Windows le comportement des chemins longs et Unicode, et active l'option adéquate de la version embarquée.
Critères d'acceptation.
- Les balises relues sur le jeu standard correspondent à la vérité attendue, pour tous les formats.
- Un fichier corrompu, un fichier vide et un faux JPEG donnent une erreur rattachée au fichier, sans perdre les autres fichiers du lot.
- Un processus ExifTool tué en plein lot est relancé et le lot aboutit.
- Second passage sur un jeu inchangé : zéro appel à ExifTool (compteur vérifié). Un fichier modifié ou une version d'ExifTool différente invalide son entrée.
- Aucune commande d'écriture ne peut être construite ; un test tente de le faire et échoue.
- Aucun processus ExifTool ne survit à la fin des tests.
### Lot 4 : Détermination de la date
Prompt. Implémente core/dates.py et core/filename_dates.py selon la section « Détermination de la date » : candidats, validation, priorité, fiabilité, fuseaux, avertissements, motifs de noms. Ce sont des fonctions pures, sans accès disque. Chaque décision garde la source retenue et les candidats rejetés avec leur motif.
Critères d'acceptation.
- Un test paramétré par niveau de priorité, et un test par paire de niveaux en concurrence.
- Tous les cas de rejet listés sont testés, et le candidat suivant est bien retenu.
- Les cinq motifs de la spécification sont reconnus ; les faux positifs listés ne le sont pas.
- Tests Hypothesis : aucune entrée ne lève d'exception ; toute date rendue est dans l'intervalle valide.
- Cas de fuseaux : vidéo UTC proche de minuit, heure d'été, EXIF avec décalage.
- Couverture de branches de 100 % sur ces deux modules.
### Lot 5 : Doublons, planificateur et aperçu complet
Prompt. Implémente core/hashing.py, core/duplicates.py, core/planner.py et api.preview() selon les sections « Pipeline d'aperçu » et « Doublons et conflits de noms ». L'aperçu enchaîne scan, cache, ExifTool, dates, doublons et plan, écrit runs et plan_items, calcule les 13 indicateurs du tableau de bord et l'arbre de destination. Ajoute les opérations sur le plan : exclure ou réintégrer un fichier, corriger une date, avec recalcul local des destinations et des conflits. Ajoute la commande trieur preview qui affiche le résumé et exporte le plan.
Critères d'acceptation.
- Sur le jeu standard, chaque ligne du plan (date, source, fiabilité, destination, statut de doublon, action) correspond à la vérité attendue, pour les trois hiérarchies de dossiers.
- Les trois situations (identique, conflit de nom, variante probable) sont distinguées et testées, ainsi que les trois options de doublons.
- Un fichier de taille unique n'est jamais haché (compteur vérifié). Le hachage lit par blocs, mémoire constante sur un fichier de 2 Gio creux.
- Les suffixes _001, _002 tiennent compte de la destination existante et de la casse. Sidecars et paires gardent le même suffixe.
- Test du dry run inerte : instantané identique avant et après, destination non créée, aucun import de fsops.
- Test de déterminisme : deux aperçus donnent des plans identiques.
- « Unknown Date » respecte le réglage de fiabilité minimale.
- Exclure un fichier ou corriger une date met à jour le plan et les indicateurs sans relancer le scan.
### Lot 6 : Exécution vérifiée, journal, reprise, annulation
Prompt. Implémente core/fsops.py, core/executor.py, core/undo.py, api.execute(), api.resume() et api.undo() selon la section « Modèle de sécurité », à la lettre. C'est le lot le plus sensible : en cas de doute, choisis toujours l'option qui ne touche pas à la source. Fournis la primitive de renommage sans écrasement pour Windows et pour POSIX, la copie vérifiée, la suppression de source conditionnée à la preuve de vérification, la machine à états du journal, la reprise au démarrage, le manifeste, la pause et l'annulation, le contrôle d'espace libre et la garde TRIEUR_TEST_MODE. Ajoute des points d'injection de pannes dans fsops, utilisables seulement par les tests.
Critères d'acceptation.
- Copie et déplacement du jeu standard : l'arborescence obtenue est exactement celle du plan ; mtime conservés ; SHA-256 identiques.
- execute() refuse un plan dont l'empreinte ne correspond plus à la configuration, et refuse le mode Dry Run.
- Aucun écrasement : un fichier apparu en destination après l'aperçu fait échouer proprement la seule opération concernée.
- Corruption simulée de la copie : l'écart de hash est détecté, le temporaire est supprimé, la source reste intacte.
- Déplacement entre volumes simulés : la source n'est supprimée qu'après l'état COPIED_VERIFIED ; un test prouve qu'aucun autre chemin de code ne supprime un fichier.
- Arrêt brutal du processus à chaque état du journal, puis resume() : l'invariant « aucun octet perdu » tient et l'exécution se termine.
- Déplacer puis annuler rend l'instantané initial. Annuler n'écrase jamais un fichier réapparu à l'emplacement d'origine et ignore un fichier modifié en destination.
- Fichier source modifié depuis l'aperçu : ignoré avec le bon statut.
- Disque plein et permission refusée : erreurs consignées par fichier, exécution poursuivie ou arrêtée proprement, sources intactes.
- Pause, reprise et annulation testées en cours d'exécution.
- Couverture de branches de 100 % sur fsops, executor et undo.
### Lot 7 : Rapports et historique
Prompt. Implémente core/reports.py et api.history(). Chaque aperçu et chaque exécution produit dans reports\<run_id>\ un CSV complet (UTF-8 avec BOM, séparateur point-virgule par défaut, configurable) et un rapport HTML autonome. Colonnes : chemin source, chemin de destination, date retenue, source de la date, taille, résultat de la détection de doublons, action proposée ou exécutée, statut de vérification, erreurs et avertissements. Le HTML contient le résumé, les indicateurs, et les tables des erreurs, avertissements et doublons ; il renvoie au CSV pour la liste complète. L'historique liste les exécutions avec leur état et leurs fichiers de rapport. Ajoute trieur report et trieur history.
Critères d'acceptation.
- Le CSV d'un aperçu et celui d'une exécution du jeu standard contiennent une ligne par fichier et toutes les colonnes, et se relisent avec le module csv.
- Les chemins Unicode et les valeurs contenant séparateurs ou guillemets sont correctement échappés ; le HTML échappe tout contenu issu des noms de fichiers.
- L'écriture se fait en flux : 200 000 lignes sans croissance mémoire (test slow).
- Le HTML s'ouvre sans ressource externe ni requête réseau.
- L'historique persiste entre deux lancements et reflète l'état réel : terminé, interrompu, annulé.
### Lot 8 : Validation du moteur
Prompt. Aucun nouveau module : ce lot prouve que le moteur est prêt. Complète les tests d'invariants, de pannes et d'échelle de la section « Stratégie de test ». Mesure sur 200 000 fichiers synthétiques le débit de chaque étape et la mémoire maximale, puis règle les valeurs par défaut (taille de lot, nombre de workers) d'après les mesures. Termine la CLI (scan, preview, execute, resume, undo, report, history). Relis fsops, executor et undo comme un auditeur hostile et corrige ce que tu trouves. Rédige docs/dates.md, docs/doublons.md et docs/securite.md. Fige l'API publique dans docs/api.md.
Critères d'acceptation.
- Les six tests d'invariants passent sur Linux et Windows.
- Scénario complet en CLI sur le jeu standard : aperçu, copie, nouvel aperçu (tout est reconnu comme déjà présent), déplacement, annulation.
- Sur 200 000 fichiers : mémoire maximale inférieure à 1 Gio, second aperçu au moins 10 fois plus rapide que le premier, chiffres consignés dans docs/performance.md.
- Couverture d'au moins 90 % sur core.
- Tableau de traçabilité dans docs/exigences.md : chaque exigence des sections 3 à 10 de la spécification pointe vers le test qui la couvre.
- Aucune anomalie ouverte sur la sécurité des fichiers.
### Lot 9 : Interface, socle et étape Configurer
Prompt. Crée gui/ selon la section « Interface graphique » : fenêtre principale à trois étapes plus Historique, thème clair ou sombre, traductions, persistance de la configuration, et le worker générique qui exécute une opération du moteur dans un QThread en relayant événements, pause et annulation. Implémente entièrement l'étape Configurer, avec ses sept panneaux et la validation en direct. Le mode est toujours Dry Run à l'ouverture.
Critères d'acceptation.
- Tests pytest-qt en mode offscreen : ajout par sélecteur et par saisie, retrait d'une source ; ajout, modification et retrait d'une exclusion et d'un motif ; choix de la destination avec espace libre affiché.
- C:\Photos et C:\Photos_sorted sont préremplis au premier lancement, et la hiérarchie Année / Mois est sélectionnée.
- Destination dans une source : avertissement visible et exclusion automatique. Source dans la destination : aperçu bloqué avec message clair.
- La configuration est restaurée au relancement, sauf le mode, qui revient à Dry Run.
- L'interface reste réactive pendant un aperçu de 200 000 fichiers (aucun appel moteur dans le thread principal, vérifié par test).
- gui n'importe du moteur que les modules autorisés.
### Lot 10 : Interface, étape Aperçu
Prompt. Implémente l'étape Aperçu : tableau de bord des 13 indicateurs, table paginée sur plan_items avec tri, recherche et filtres traduits en SQL, filtres rapides, panneau de détail d'un fichier, exclusion et réintégration, correction de date, arbre de destination navigable qui filtre la table, export des rapports. Tout changement de configuration invalide visiblement l'aperçu.
Critères d'acceptation.
- Les 13 indicateurs et les 11 colonnes de la spécification sont présents et exacts sur le jeu standard.
- Avec 500 000 lignes synthétiques dans plan_items : ouverture, tri et filtre en moins d'une seconde, défilement fluide, mémoire stable.
- Exclure des fichiers ou corriger une date met à jour la ligne, les indicateurs et l'arbre, et persiste dans le plan.
- Le panneau de détail montre la source retenue et chaque candidat rejeté avec son motif.
- Modifier une option de tri après l'aperçu désactive Copier et Déplacer et affiche « Nouvel aperçu requis ».
- Tests pytest-qt des modèles (table et arbre) et des interactions principales.
### Lot 11 : Interface, étape Exécuter et Historique
Prompt. Implémente l'étape Exécuter et l'onglet Historique : fenêtre de confirmation avec résumé, case obligatoire pour Déplacer, progression (fichiers, volume, débit, temps restant), pause, reprise, annulation, bilan final avec liens vers les rapports. Au démarrage, détecte une exécution interrompue et propose de la reprendre ou de la clôturer. L'historique permet d'ouvrir les rapports et d'annuler un déplacement, avec confirmation et bilan.
Critères d'acceptation.
- Aucune copie ni aucun déplacement ne peut démarrer sans plan valide, sans choix explicite du mode et sans confirmation ; testé chemin par chemin.
- Parcours complet en pytest-qt sur le jeu standard : aperçu, copie, bilan ; puis aperçu, déplacement, annulation depuis l'historique, retour à l'instantané initial.
- Pause, reprise et annulation fonctionnent depuis l'interface ; fermer la fenêtre en cours d'exécution demande confirmation et laisse un état propre.
- Exécution interrompue simulée : la proposition de reprise apparaît au relancement et aboutit.
- Les erreurs par fichier sont visibles et filtrables dans le bilan ; aucune exception non gérée n'atteint l'utilisateur sans message.
### Lot 12 : Packaging, README et documentation
Prompt. Mets en place le packaging de la section « Packaging et livrables » : spécification PyInstaller en mode dossier avec ExifTool embarqué, scripts/build.ps1, scripts/setup.ps1, script Inno Setup, option --self-test de l'exécutable, workflow release.yml qui construit, teste et publie le zip et l'installateur. Rédige README.md en français : installation, premier lancement, avertissement SmartScreen, utilisation pas à pas, annulation, emplacement des données, dépannage. Ajoute les licences des composants embarqués.
Critères d'acceptation.
- Le workflow Windows produit le zip et l'installateur, et TrieurPhoto.exe --self-test y rend le code 0.
- L'exécutable démarre sur une machine Windows sans Python ni ExifTool installés (job CI sur une image propre).
- L'ExifTool embarqué est celui de la version figée, vérifié par SHA-256.
- scripts/build.ps1 reconstruit tout à partir d'un clone neuf, en une commande.
- Le README couvre chaque fonction visible de l'interface.
### Lot 13 : Recette finale et release 1.0.0
Prompt. Fais la recette complète sans écrire de nouvelle fonction. Lance toute la suite, tests slow compris, sur Linux et Windows. Reprends la spécification d'origine ligne par ligne et complète docs/exigences.md : chaque exigence pointe vers un test ou une vérification faite. Corrige les écarts. Vérifie que l'application n'émet aucune requête réseau. Publie la release v1.0.0 avec notes de version, zip et installateur, puis écris le guide de première utilisation sur la vraie collection.
Critères d'acceptation.
- CI verte sur les deux systèmes, tests slow et --self-test compris.
- docs/exigences.md complet, sans exigence non couverte ; tout écart restant est écrit noir sur blanc.
- Release v1.0.0 publiée avec ses deux fichiers et leurs SHA-256.
- Le guide de première utilisation prescrit l'ordre suivant : aperçu sur C:\Photos, lecture du tableau de bord, mode Copier vers C:\Photos_sorted, contrôle du résultat, et seulement ensuite un éventuel mode Déplacer.
## Décisions prises et risques
Les points que la spécification laissait ouverts ont été tranchés ici, sans attendre de réponse. Chacun est un réglage ou un choix réversible.
### Décisions par défaut

| Sujet | Décision | Modifiable |
|---|---|---|
| Langue de l'interface | Français, anglais disponible | Réglage |
| Noms de dossiers | Unknown Date et noms de mois en anglais (08 - August), comme dans la spécification | Langue des mois réglable |
| Fichiers datés seulement par le système de fichiers | Envoyés dans Unknown Date | Réglage « fiabilité minimale » |
| Doublons identiques | Ignorés : seul l'original est traité, les autres restent à la source | Trois options |
| Année minimale acceptée | 1990 | Réglage |
| Fuseau des vidéos en UTC | Celui de Windows | Réglage |
| Fichiers OneDrive en ligne uniquement | Ignorés et signalés | Réglage |
| Annulation | Déplacements seulement | — |
| Séparateur CSV | Point-virgule, lisible directement par Excel en français | Réglage |
| Signature de l'exécutable | Aucune | Nécessite un certificat payant |

### Prérequis avant le lot 0
Le code a besoin d'un dépôt GitHub, trieur-photo, avec GitHub Actions actif. La CI Windows et la construction de l'exécutable en dépendent, car les fils de code tournent sous Linux.
### Risques

| Risque | Effet | Parade |
|---|---|---|
| Les fils de code ne voient jamais Windows directement | Un défaut propre à Windows peut passer | Job CI Windows obligatoire à chaque lot, test de fumée de l'exécutable, lot 13 de recette |
| Pas de test manuel de l'interface sur un vrai écran avant la livraison | Défaut visuel possible (alignement, taille de police) | pytest-qt couvre le comportement ; l'aspect visuel est à juger au premier lancement |
| Débit réel sur F: inconnu (disque dur ou SSD, taille des vidéos) | Premier aperçu de plusieurs dizaines de minutes à quelques heures (estimation) | Progression, pause, cache persistant : l'aperçu interrompu reprend là où il en était |
| RAW propriétaires impossibles à synthétiser fidèlement (CR3, RAF) | Lecture testée sur des fichiers minimaux seulement | ExifTool gère ces formats nativement ; toute erreur de lecture retombe sur le nom puis sur Unknown Date, sans risque pour le fichier |
| Avertissement SmartScreen ou antivirus sur un exécutable non signé | Un clic de plus au premier lancement | Mode dossier, README, SHA-256 publiés |
| Téléchargement d'ExifTool ou de ffmpeg bloqué dans un conteneur | Tests d'intégration impossibles localement | Ils tournent en CI ; le fil de code s'appuie sur la CI pour ces tests |
| Vidéos sans fuseau filmées en voyage | Jour décalé d'un cran près de minuit | Avertissement « Converti depuis UTC », correction manuelle dans l'aperçu |

### Première utilisation sur la vraie collection
L'application livrée s'ouvre en Dry Run avec C:\Photos préconfiguré, et rien ne bouge tant que l'aperçu n'a pas été lu et confirmé. L'ordre conseillé est un aperçu, puis une copie vers C:\Photos_sorted, puis un contrôle du résultat. Le mode Déplacer ne vient qu'ensuite, s'il est souhaité.