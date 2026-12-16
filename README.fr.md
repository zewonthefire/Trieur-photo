# Trieur Photo

[English](README.md) · **Français**

Trieur Photo est une application Windows 10/11 qui range de grosses collections de photos
et de vidéos dans des dossiers chronologiques, d'après la vraie date de prise de vue lue
dans les métadonnées de chaque fichier avec [ExifTool](https://exiftool.org/).

```
C:\Photos_sorted\
├── 2023\
│   └── 12\           IMG_1234.jpg, IMG_1234.CR2, IMG_1234.xmp, VID_20231224_183005.mp4
├── 2024\
│   └── 08\           IMG_20240824_143256.jpg, IMG_20240824_143256_001.jpg
├── Unknown Date\     fichiers sans date fiable
└── _Duplicates\      seulement si vous choisissez cette politique de doublons
```

Elle est conçue pour des collections de centaines de milliers de fichiers qu'on ne veut
surtout pas abîmer :

- **Dry run par défaut.** Rien n'est écrit tant que vous n'avez pas choisi Copier ou
  Déplacer et confirmé.
- **Copie vérifiée.** Chaque copie est relue sur le disque et comparée en SHA-256 avant
  d'être considérée comme faite.
- **Déplacement prudent.** Une source n'est supprimée qu'après une copie vérifiée et
  inscrite au journal. Un déplacement s'annule depuis l'onglet Historique.
- **Jamais d'écrasement.** Un fichier existant n'est jamais remplacé. Un conflit de nom
  donne `IMG_1234_001.jpg`, `IMG_1234_002.jpg`, etc.
- **Reprise après coupure.** Après une coupure de courant ou un plantage, l'exécution
  reprend là où elle s'est arrêtée, sans perte ni doublon.
- **Rien ne sort du PC.** Aucune connexion réseau. ExifTool est fourni et utilisé en
  lecture seule : les métadonnées de vos fichiers ne sont jamais modifiées.
- **Interface en français ou en anglais**, au choix en haut de la fenêtre.

## Sommaire

- [Installation](#installation)
- [Première utilisation sur votre collection](#première-utilisation-sur-votre-collection)
- [La fenêtre, onglet par onglet](#la-fenêtre-onglet-par-onglet)
- [Trier sur place](#trier-sur-place-source--destination)
- [Supprimer les dossiers vides](#supprimer-les-dossiers-vides)
- [Comment la date est choisie](#comment-la-date-est-choisie)
- [Doublons et conflits de noms](#doublons-et-conflits-de-noms)
- [Pause, annulation, interruptions](#pause-annulation-interruptions)
- [Annuler un déplacement](#annuler-un-déplacement)
- [Langue de l'interface](#langue-de-linterface)
- [Référence des réglages](#référence-des-réglages)
- [Formats pris en charge](#formats-pris-en-charge)
- [Rapports](#rapports)
- [Où sont mes données ?](#où-sont-mes-données-)
- [Nettoyage sûr Google Photos](#nettoyage-sûr-google-photos-nouveau-en-120)
- [Ligne de commande](#ligne-de-commande)
- [Dépannage](#dépannage)
- [Construire depuis les sources](#construire-depuis-les-sources)
- [Documentation](#documentation)
- [Licence](#licence)

## Installation

1. Téléchargez `TrieurPhoto-<version>-win64.zip` depuis la page [Releases](../../releases),
   ou depuis la dernière exécution réussie dans [Actions](../../actions) (artefact
   `TrieurPhoto-win64`).
2. Décompressez-le dans le dossier de votre choix, par exemple `C:\Outils\TrieurPhoto`.
3. Lancez `TrieurPhoto.exe`.
4. Au premier lancement, Windows peut afficher « Windows a protégé votre ordinateur »
   (SmartScreen), car l'exécutable n'est pas signé. Cliquez sur **Informations
   complémentaires**, puis **Exécuter quand même**.

Rien d'autre à installer : Python, Qt et ExifTool sont dans le dossier. Le fichier
`.sha256` fourni avec le zip permet de vérifier le téléchargement
(`certutil -hashfile TrieurPhoto-<version>-win64.zip SHA256`).

Pour vérifier que tout fonctionne, ouvrez une invite de commandes dans ce dossier et
tapez :

```
trieur-cli.exe --self-test
```

L'auto-test travaille dans un dossier temporaire avec 5 fichiers d'exemple (aperçu, copie,
deuxième passage qui ne change rien, déplacement, annulation) et finit par
`Auto-test réussi.` avec le code de sortie 0.

## Première utilisation sur votre collection

Procédez dans cet ordre :

1. **Configurer.** Onglet *1. Configurer* : choisissez le ou les dossiers source (proposé
   par défaut : `C:\Photos`) et la destination (par défaut `C:\Photos_sorted`). Ajoutez
   les dossiers à exclure si besoin. Le panneau du bas signale en rouge ce qui empêche de
   continuer (dossier absent, source dans la destination, etc.).
2. **Aperçu (dry run).** Cliquez sur *Lancer l'aperçu*. L'application lit la date de
   chaque fichier et calcule où il irait. **Aucun fichier n'est modifié.** Le premier
   aperçu d'une grosse collection prend du temps ; les suivants réutilisent le cache des
   métadonnées et sont beaucoup plus rapides.
3. **Lire le tableau de bord.** Onglet *2. Aperçu* : nombre de fichiers, dates trouvées
   par source, fichiers sans date fiable, doublons, conflits, erreurs, espace requis.
   Filtrez la table, parcourez l'arborescence proposée, corrigez une date à la main ou
   excluez un fichier si besoin.
4. **Copier d'abord.** Sélectionnez *Copier* en haut de la fenêtre, puis onglet
   *3. Exécuter*. Les originaux ne sont pas touchés. Vérifiez le résultat dans la
   destination.
5. **Déplacer seulement ensuite, si vous le souhaitez.** *Déplacer* demande une
   confirmation explicite. Cela libère la place dans la source et s'annule depuis l'onglet
   *Historique*. À la fin, l'application propose de supprimer les dossiers restés vides.

Gardez une sauvegarde de vos photos, quel que soit l'outil.

## La fenêtre, onglet par onglet

**Barre du haut.** Mode : *Dry Run* (toujours sélectionné au démarrage), *Copier* ou
*Déplacer*. Sélecteur de langue (🌐). Pendant un aperçu ou une exécution, la barre affiche
aussi la phase en cours, une barre de progression et les boutons *Pause* / *Annuler*.

**1. Configurer.** Sources, exclusions, destination (avec l'espace libre), organisation
des dossiers, options de date, politique de doublons et panneau *Avancé*. Un exemple en
direct montre où irait un fichier. Toute modification rend l'aperçu courant périmé :
Copier et Déplacer restent désactivés jusqu'à un nouvel aperçu.

**2. Aperçu.**
- Tableau de bord : fichiers trouvés, photos, vidéos, volume total, dates EXIF, autres
  métadonnées, nom de fichier, système de fichiers, sans date fiable, doublons, conflits
  de noms, erreurs, espace requis.
- Table : nom, chemin d'origine, type, taille, date détectée, source de la date,
  fiabilité, destination proposée, statut doublon, action proposée, statut. Cliquez sur un
  en-tête pour trier. Recherche par nom ou chemin ; filtres par type, source de date,
  fiabilité, statut doublon, action, erreurs, avertissements ou fichiers renommés.
- Arborescence proposée : cliquez sur un dossier pour ne voir que les fichiers qui y
  iraient.
- Panneau de détail : pourquoi cette date, les candidates écartées, le groupe de doublons.
- Boutons : *Exclure* / réinclure, *Corriger la date…* (le fichier lui-même n'est pas
  modifié, seule sa destination change), *Ouvrir le dossier*, *Exporter les rapports
  (CSV, HTML)*.

**3. Exécuter.** Résumé du plan, puis *Lancer la copie* ou *Lancer le déplacement*. Une
fenêtre de confirmation récapitule le mode, le nombre de fichiers, le volume, la
destination, l'espace libre, les doublons et les conflits renommés (Déplacer demande en
plus de cocher une case). Pendant l'exécution : progression en fichiers et en octets,
débit, temps restant, fichier en cours, *Pause* / *Reprendre* / *Annuler*. À la fin : le
bilan, les erreurs et fichiers ignorés, *Ouvrir le rapport*, *Ouvrir la destination* et
*Supprimer les dossiers vides…*.

**Historique.** Chaque aperçu, copie, déplacement et annulation, avec ses rapports (HTML,
CSV, dossier). *Afficher cet aperçu*, *Annuler ce déplacement…*, et pour une exécution
interrompue *Reprendre* ou *Clôturer*.

## Trier sur place (source = destination)

Vous pouvez utiliser le même dossier comme source et destination, par exemple pour
réorganiser `C:\Photos` en `C:\Photos\2024\08\…`. Le panneau de configuration affiche un
avertissement, puis :

- un fichier déjà dans le bon dossier reçoit l'action *Déjà à sa place* et ne bouge pas ;
- les noms déjà présents dans les dossiers cibles sont réservés, donc rien n'est jamais
  écrasé (un nouvel arrivant devient `…_001.jpg`) ;
- un fichier n'est jamais comparé à lui-même pour les doublons ;
- le mode logique est *Déplacer* (*Copier* laisserait chaque original à côté de sa copie) ;
- une source *à l'intérieur* de la destination (source `C:\Photos\Nouveau`, destination
  `C:\Photos`) reste refusée. Une destination à l'intérieur d'une source est simplement
  exclue du parcours.

## Supprimer les dossiers vides

Après un déplacement terminé, l'application cherche les dossiers restés vides dans les
sources et propose de les supprimer, avec la liste complète (*Supprimer les dossiers
vides* ou *Plus tard*). Vous pouvez aussi le faire à tout moment avec *Supprimer les
dossiers vides…* dans *3. Exécuter*, ou avec `trieur-cli cleanup`.

- Un dossier est considéré vide quand il ne contient plus aucun sous-dossier et seulement
  des fichiers sans importance : `desktop.ini`, `Thumbs.db`, `*.ini`, `.DS_Store`, `._*`,
  `*.tmp`, `*.lnk`, `.nomedia`… La liste se modifie dans *Avancé → Fichiers ignorés dans
  les dossiers vides*.
- Une photo, une vidéo, un fichier associé (`.xmp`, `.aae`, `.thm`) ou tout autre fichier
  conserve son dossier, même s'il correspond à un motif. Les liens ne sont pas suivis et
  conservent leur dossier.
- Chaque dossier est revérifié juste avant la suppression : si quelque chose est apparu
  entre-temps, il est conservé et la raison est indiquée.
- Les racines des sources, la destination, les dossiers exclus et (sauf tri sur place)
  l'arborescence de destination ne sont jamais touchés.
- Un journal de ce qui a été supprimé et conservé est écrit dans le dossier des rapports
  (`dossiers-vides-<date>.txt`). Annuler le déplacement recrée les dossiers supprimés.

## Comment la date est choisie

Par ordre de priorité, en ne gardant qu'une date valide (non vide, pas une date « zéro »
comme le 1er janvier 1904, 1970 ou 1980, pas avant l'année minimale, pas dans le futur) :

| # | Source | Fiabilité |
|---|---|---|
| 1 | EXIF `DateTimeOriginal` | Élevée |
| 2 | EXIF `CreateDate` | Élevée |
| 3 | XMP / IPTC (y compris un fichier `.xmp` associé) | Bonne |
| 4 | Métadonnées vidéo (QuickTime/MP4, Matroska, AVI, MTS, WMV), converties de l'UTC vers le fuseau choisi | Bonne |
| 5 | Nom du fichier (`IMG_20240824_143256`, `2024-08-24 14.32.56`, `IMG-20240824-WA0001`, `20240824`…) | Moyenne |
| 6 | Date de modification du fichier | Faible |

Chaque fichier affiche sa source de date, le champ de métadonnées exact et sa fiabilité.
Sous la *Fiabilité minimale acceptée* (par défaut *Moyenne*), le fichier va dans
`Unknown Date` plutôt que d'être rangé sur une date peut-être fausse. Des avertissements
comme *dates incohérentes* (plus de 48 heures entre deux candidates valides), *horloge
suspecte*, *converti depuis l'UTC* ou *heure inconnue* apparaissent dans la table et les
rapports. Détails : [docs/dates.md](docs/dates.md).

## Doublons et conflits de noms

Les doublons sont détectés par SHA-256 (taille d'abord, puis empreinte partielle, puis
complète), y compris contre ce qui est déjà dans la destination. Trois politiques :

- **Ignorer les fichiers identiques** (recommandé) : un seul exemplaire est rangé ; les
  autres restent où ils sont, intacts.
- **Tout conserver** : les copies identiques sont rangées aussi, avec un suffixe `_001`.
- **Dossier `_Duplicates`** : les exemplaires en trop vont dans `_Duplicates\Année\Mois`.

Un fichier dont le contenu exact existe déjà dans la destination n'est jamais recopié.
Aucune politique ne supprime une source en double. Des fichiers différents portant le même
nom sont renommés `_001`, `_002`… ; les paires RAW+JPEG, les Live Photos et les fichiers
associés reçoivent le même suffixe que leur fichier principal pour rester ensemble.
Détails : [docs/doublons.md](docs/doublons.md).

## Pause, annulation, interruptions

- **Pause** arrête le travail là où il en est : le hachage en arrière-plan, les lots
  ExifTool en attente et la copie en cours attendent. Une lecture déjà commencée se
  termine d'abord. *Reprendre* continue.
- **Annuler** s'arrête entre deux fichiers. Le fichier en cours est soit terminé, soit
  abandonné proprement (son fichier temporaire `.trieur-part` est supprimé). Une exécution
  annulée se reprend depuis l'onglet Historique.
- **Coupure de courant, plantage, disque débranché :** au démarrage suivant,
  l'application propose de reprendre ou de clôturer l'exécution inachevée. Un disque
  déconnecté ou plein arrête l'exécution proprement au lieu d'accumuler les erreurs.

## Annuler un déplacement

*Historique* → sélectionnez le déplacement → *Annuler ce déplacement…*. Chaque fichier
revient à sa place d'origine, sauf s'il a été modifié depuis ou si sa place d'origine est
occupée : il est alors laissé où il est et signalé. Les dossiers créés par le déplacement
et restés vides sont supprimés ; les dossiers supprimés par le nettoyage des dossiers
vides sont recréés. Une annulation peut elle-même être interrompue puis reprise.

## Langue de l'interface

Choisissez *Français* ou *English* dans le sélecteur 🌐 en haut de la fenêtre. Le choix est
enregistré et l'application propose de redémarrer pour l'appliquer. Au premier lancement,
la langue suit celle de Windows (français pour un Windows français, anglais sinon). Les
rapports et la ligne de commande suivent le même choix ; `trieur-cli --lang en|fr` le
remplace pour une commande, et la variable d'environnement `TRIEUR_LANG` partout.

Les noms de dossiers créés dans la destination (`Unknown Date`, `_Duplicates`, noms de
mois) ne dépendent pas de la langue de l'interface : changer de langue ne coupe donc
jamais une collection en deux.

## Référence des réglages

| Panneau | Réglage | Par défaut |
|---|---|---|
| Dossiers source | Un ou plusieurs dossiers, parcourus récursivement | `C:\Photos` |
| Exclusions | Dossiers exclus (avec tous leurs sous-dossiers) | aucun |
| | Motifs : noms de dossiers ou fichiers, jokers, extensions (`*cache*`, `.thumbnails`, `*.tmp`) | aucun |
| Destination | Dossier de destination, espace libre affiché | `C:\Photos_sorted` |
| Organisation | Année / Mois (`2024\08\`), Année / Mois / Jour (`2024\08\24\`), Année / Mois avec nom (`2024\08 - August\`) | Année / Mois |
| Dates | Fiabilité minimale acceptée (Faible, Moyenne, Bonne, Élevée) | Moyenne |
| | Année minimale valide | 1990 |
| | Fuseau des vidéos (dates UTC) | Fuseau horaire de Windows |
| Doublons | Ignorer les identiques / tout conserver / dossier `_Duplicates` | Ignorer les identiques |
| Avancé | Extensions photo, vidéo et fichiers associés (bouton *Extensions par défaut*) | voir [Formats](#formats-pris-en-charge) |
| | Processus ExifTool (0 = automatique) | automatique |
| | Fichiers par lot ExifTool | 200 |
| | Threads de hachage | 2 |
| | Langue des noms de mois (pour « Année / Mois avec nom ») | anglais |
| | Séparateur CSV (point-virgule pour Excel en français, virgule, tabulation) | point-virgule |
| | Suivre les liens symboliques et jonctions | non |
| | Ignorer les fichiers OneDrive « en ligne uniquement » (évite de les télécharger) | oui |
| | Générer aussi un rapport HTML | oui |
| | Fichiers ignorés dans les dossiers vides | `desktop.ini *.ini thumbs.db ehthumbs.db .ds_store ._* *.tmp *.lnk .nomedia …` |
| Barre du haut | Langue de l'interface | langue de Windows |

Une marge d'espace libre (5 % du volume à écrire, au moins 1 Go) est exigée avant de
lancer une copie ou un déplacement.

## Formats pris en charge

- **Photos :** JPEG (`.jpg .jpeg .jpe`), PNG, HEIC/HEIF, TIFF, WebP, AVIF, GIF, BMP.
- **RAW :** CR2, CR3, CRW, NEF, NRW, ARW, SRF, SR2, RAF, DNG, ORF, RW2, PEF, SRW, X3F,
  3FR, IIQ, RWL.
- **Vidéos :** MP4, M4V, MOV, QT, AVI, MKV, WebM, MTS, M2TS, M2T, WMV, 3GP, 3G2, MPG,
  MPEG.
- **Fichiers associés** (suivent leur fichier principal) : XMP, AAE, THM.

Toutes les listes se modifient dans *Avancé*. Les autres fichiers sont ignorés et restent
où ils sont.

## Rapports

Chaque aperçu, copie, déplacement et annulation écrit un rapport CSV (`rapport.csv`, UTF-8
avec BOM, s'ouvre directement dans Excel) et, sauf désactivation, un rapport HTML
(`rapport.html`, autonome, sans ressource externe). Colonnes : chemin source, chemin de
destination, date retenue, source et champ de la date, fiabilité, type, taille, statut et
groupe de doublon, conflit de nom, variante probable, action, statut, vérification
SHA-256, erreurs et avertissements. Les rapports sont écrits dans la langue de
l'interface. Les déplacements écrivent aussi `manifest.jsonl`, sur lequel s'appuie
l'annulation.

## Où sont mes données ?

Dans `%LOCALAPPDATA%\TrieurPhoto` :

| Élément | Emplacement |
|---|---|
| Réglages | `config.json` |
| Cache des métadonnées, plans, journal, historique | `state.db` (SQLite) |
| Rapports et manifeste de chaque exécution | `reports\<identifiant>\rapport.csv`, `rapport.html`, `manifest.jsonl` |
| Journaux de nettoyage des dossiers vides | `reports\dossiers-vides-<date>.txt` |
| Journal technique | `logs\trieur.log` |
| Module Google Photos : réglages, rapports, profils de navigateur | `gphotos.json`, `reports\gphotos\<compte>\`, `gphotos\` |

Supprimer ce dossier remet l'application à zéro sans toucher à vos photos. En ligne de
commande, `--data-dir` utilise un autre dossier.

## Nettoyage sûr Google Photos (nouveau en 1.2.0)

Libère de l'espace Google Photos en mettant dans la **corbeille** Google Photos
uniquement les photos et vidéos dont une copie identique existe sur vos disques. Passez-y
avec **Espace : Nettoyage Google Photos** en haut de la fenêtre. Cinq onglets :

1. **Sources** : dossiers locaux (bibliothèque permanente ou transit), comptes Google
   (adresse seulement, jamais de mot de passe), politique de sauvegarde (par défaut : deux
   copies vérifiées sur deux disques physiques distincts). Un compte est lu
   **directement dans son navigateur** (nouveau en 1.3.0 : cliquez *Ouvrir le navigateur
   de connexion*, connectez-vous, laissez la fenêtre ouverte), ou depuis ses exports
   Google Takeout si vous en ajoutez (les ZIP sont lus sans extraction).
2. **Tableau de bord** : *Lancer l'analyse* fait l'inventaire Google Photos, indexe, compare et produit une
   simulation par compte. Rien n'est modifié.
3. **Résultats** : chaque élément cloud avec sa couleur (vert = copie exacte, tous les
   contrôles passés ; orange = revue manuelle ; rouge = sauvegarde locale manquante ;
   gris = exclu ; bleu = en attente), filtres, aperçu et motif de chaque refus.
4. **Revue manuelle** : versions exportée et locale côte à côte, zoom synchronisé,
   différences de métadonnées.
5. **Nettoyage** : ouvrez le rapport de chaque simulation, approuvez-la (phrase à
   recopier, compte à confirmer, sauvegarde automatique des téléphones désactivée), ouvrez
   le navigateur de connexion (Edge ou Chrome sur un profil dédié : c'est **vous** qui
   vous connectez), puis démarrez. Plusieurs comptes avancent en même temps. La première
   campagne s'arrête après un lot pilote de 5 éléments, à vérifier.

Seules les copies binaires exactes (niveau 1, SHA-256) sont traitées automatiquement, et
seulement après un nouveau calcul des empreintes des copies locales et de l'original
téléchargé depuis Google Photos. L'application ne vide jamais la corbeille, ne supprime
jamais définitivement et ne touche jamais à vos fichiers locaux. Guide complet :
[docs/gphotos.md](docs/gphotos.md).

## Ligne de commande

`trieur-cli.exe` pilote le même moteur, pour des scripts ou des tâches planifiées :

```
trieur-cli.exe preview --source C:\Photos --dest C:\Photos_sorted   # dry run, affiche un identifiant
trieur-cli.exe execute <run_id> --mode copy --yes
trieur-cli.exe execute <run_id> --mode move --yes
trieur-cli.exe resume <run_id> [--retry-failed]
trieur-cli.exe close <run_id>
trieur-cli.exe undo <run_id> --yes
trieur-cli.exe cleanup --source C:\Photos --dest C:\Photos_sorted [--yes]
trieur-cli.exe report <run_id>
trieur-cli.exe history
trieur-cli.exe scan --source C:\Photos
trieur-cli.exe gphotos analyze      # Google Photos : analyse et simulation seulement
```

| Option | Rôle |
|---|---|
| `--lang en\|fr` | Langue des messages et des rapports |
| `--data-dir <dossier>` | Dossier des données (par défaut `%LOCALAPPDATA%\TrieurPhoto`) |
| `--quiet` | Moins de messages |
| `--self-test` | Lance l'auto-test et quitte |
| `--version` | Affiche la version |
| `--config config.json` | Charge les réglages depuis un fichier (le `config.json` de l'interface convient) |
| `--source <dossier>` | Dossier source, répétable |
| `--dest <dossier>` | Dossier de destination |
| `--exclude <dossier>` | Dossier exclu, répétable |
| `--pattern <motif>` | Motif d'exclusion, répétable |
| `--hierarchy year_month\|year_month_day\|year_month_name` | Organisation des dossiers |
| `--duplicates skip_identical\|keep_all\|separate_folder` | Politique de doublons |
| `--min-reliability 1..4` | 1 = faible, 2 = moyenne, 3 = bonne, 4 = élevée |

Les options de configuration s'appliquent à `scan`, `preview` et `cleanup`. Sans `--yes`,
`execute`, `undo` et `cleanup` ne modifient rien. `trieur-cli.exe <commande> --help`
liste toutes les options.

## Dépannage

- **« ExifTool est introuvable »** : le dossier `_internal\exiftool` a été supprimé ou mis
  en quarantaine par un antivirus. Re-décompressez l'archive.
- **Avertissement SmartScreen ou antivirus** : l'exécutable n'est pas signé. Vous pouvez
  le construire vous-même depuis les sources (voir plus bas).
- **Une exécution a été interrompue** : au démarrage suivant, l'application propose de la
  reprendre ou de la clôturer. Clôturer laisse chaque fichier où il est.
- **Chemins très longs, accents, partages réseau (UNC)** : pris en charge (préfixe `\\?\`,
  Unicode).
- **Fichiers OneDrive « en ligne uniquement »** : ignorés par défaut pour ne pas
  télécharger tout le cloud ; décochez l'option pour les inclure.
- **L'aperçu semble lent** : le premier lit chaque fichier ; les suivants utilisent le
  cache. Plus de processus ExifTool aide sur un SSD, moins sur un disque dur USB.
- **La pause n'est pas instantanée** : un fichier déjà en cours de lecture ou de hachage
  se termine d'abord, puis tout attend.
- **Un problème inexpliqué** : joignez `%LOCALAPPDATA%\TrieurPhoto\logs\trieur.log` à
  votre signalement.

## Construire depuis les sources

Prérequis : Windows 10/11, Python 3.12, [uv](https://docs.astral.sh/uv/).

```powershell
powershell -ExecutionPolicy Bypass -File scripts\setup.ps1   # dépendances + ExifTool
uv run trieur-gui                                            # lancer depuis les sources
uv run pytest                                                # tests
powershell -ExecutionPolicy Bypass -File scripts\build.ps1   # exe + zip dans dist\
```

`build.ps1` installe les dépendances, télécharge ExifTool (somme de contrôle vérifiée),
lance ruff, mypy, import-linter et les tests, construit avec PyInstaller
(`packaging/trieur.spec`), exécute l'auto-test de l'exécutable et produit
`dist\TrieurPhoto-<version>-win64.zip` avec son SHA-256. Sur GitHub, le workflow `CI`
teste sous Linux et Windows et publie le zip en artefact ; pousser une étiquette `v*` crée
une release.

Organisation du code : `src/trieur/core` (moteur, sans Qt ; `fsops.py` est le seul module
qui écrit dans les fichiers de l'utilisateur), `src/trieur/gui` (interface PySide6),
`src/trieur/cli.py`, `src/trieur/i18n.py` + `i18n_en.py` (catalogue anglais, dont la
complétude est vérifiée par les tests). Architecture, tests et recette de construction
sous Wine : [docs/developpement.md](docs/developpement.md).

## Documentation

- [docs/securite.md](docs/securite.md) : modèle de sécurité (dry run, copie vérifiée,
  journal, reprise, annulation)
- [docs/dates.md](docs/dates.md) : détermination des dates et fuseaux horaires
- [docs/doublons.md](docs/doublons.md) : doublons, conflits de noms, fichiers associés
- [docs/exigences.md](docs/exigences.md) : chaque exigence et où elle est couverte
- [docs/decisions.md](docs/decisions.md) : décisions de conception
- [docs/developpement.md](docs/developpement.md) : architecture, tests, construction
- [docs/gphotos.md](docs/gphotos.md) : nettoyage sûr Google Photos
- [docs/release-notes.md](docs/release-notes.md) : nouveautés de chaque version

## Licence

MIT pour Trieur Photo (voir [LICENSE](LICENSE)). ExifTool (Phil Harvey), Qt/PySide6 et
Python sont distribués sous leurs propres licences : voir
[THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md).
