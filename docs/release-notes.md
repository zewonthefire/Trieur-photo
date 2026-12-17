# Trieur Photo 1.3.11

**Français**

- **Confirmation de la corbeille reconnue** : le bouton de confirmation est cherché dans la
  boîte de dialogue seulement. Le bouton de la visionneuse, derrière, peut porter
  exactement le même nom (« Placer dans la corbeille »), ce qui arrêtait le nettoyage
  avec « bouton de confirmation non reconnu ». Libellés « Mettre à la corbeille » et
  « Déplacer vers la corbeille » acceptés aussi.
- Quand la visionneuse ou un bouton n'est pas reconnu, le message liste les boutons vus,
  pour corriger vite.

**English**

- **Trash confirmation recognised**: the confirmation button is looked for inside the
  dialog only. The viewer's button behind it may carry the very same name ("Move to
  trash"), which stopped the cleanup with "confirmation button not recognised".
- When the viewer or a button is not recognised, the message lists the buttons seen.

# Trieur Photo 1.3.10

**Français**

- **Exports Takeout aux noms de dossiers avec espaces spéciaux** : les exports en français
  nomment leurs dossiers avec des espaces insécables (« Photos de 2016 »). Si une copie
  ou un outil d'extraction les a changés en espaces ordinaires (ou l'inverse), les
  fichiers sont maintenant retrouvés au lieu d'être signalés illisibles.
- **Source Takeout disparue abandonnée tout de suite** : si les 50 premiers fichiers d'une
  source sont tous illisibles (export déplacé ou supprimé), le reste de cette source est
  ignoré avec un seul message, au lieu d'essayer chaque fichier.

**English**

- **Takeout exports with special spaces in folder names**: French exports name folders
  with non-breaking spaces ("Photos de 2016"). If a copy or an extraction tool changed
  them into plain spaces (or the reverse), the files are now found instead of being
  reported unreadable.
- **A vanished Takeout source is given up at once**: if the first 50 files of a source
  are all unreadable (export moved or deleted), the rest of that source is skipped with
  one message instead of trying every file.

# Trieur Photo 1.3.9

**Français**

- **Photos quasi identiques** (option de *Sources*, désactivée par défaut) : une photo de
  Google qui ressemble à 99 % ou plus à sa copie locale (même seconde de prise de vue,
  même nom) ou qui a les mêmes pixels peut aller à la corbeille si la copie locale est de
  qualité égale ou supérieure. Si la version Google est meilleure, elle est gardée. Tous
  les autres garde-fous restent.
- Nouvelles lignes du tableau de bord : « Dont photos quasi identiques » et « Meilleure
  version sur Google (gardée) ».
- Rythme du nettoyage réglable dans *Sources* > *Vitesse* : maximum par jour et pause
  entre deux mises à la corbeille.

**English**

- **Near-identical photos** (option in *Sources*, off by default): a Google photo that
  looks 99 % or more like its local copy (same capture second, same name), or has the
  same pixels, may go to the trash if the local copy has equal or better quality. If
  Google's version is better, it is kept. Every other safeguard remains.
- New dashboard lines: "Of which near-identical photos" and "Better version in Google
  (kept)".
- Cleanup pace in *Sources* > *Speed*: daily maximum and pause between two moves to trash.

# Trieur Photo 1.3.8

**Français**

- **Parcours rapide de Google Photos** : à la relance, le défilement de la grille s'arrête
  dès qu'une longue série de photos déjà connues est atteinte, et le reste est repris de
  la base. Un parcours complet est refait au moins une fois par semaine (lui seul voit les
  photos retirées de Google). Case à cocher dans *Sources* > *Vitesse*, cochée par défaut.
- Le guide liste ce que la base retient d'une analyse à l'autre.

**English**

- **Quick crawl of Google Photos**: on a new analysis, scrolling the grid stops once a
  long run of already known photos is reached, and the rest is taken from the database. A
  full crawl is still done at least once a week (only it sees photos removed from Google).
  Checkbox in *Sources* > *Speed*, on by default.
- The guide lists what the database keeps from one analysis to the next.

# Trieur Photo 1.3.7

**Français**

- **Téléchargements en parallèle réparés** : avec plusieurs onglets, le navigateur rangeait
  les originaux dans le dossier d'un autre onglet (« ENOENT … copyfile »). Tous les
  onglets écrivent désormais dans un dossier commun du dossier de transit.
- **La fenêtre Edge d'un compte ne se ferme plus** à la fin d'une analyse : le dernier
  onglet est laissé ouvert. Si la fenêtre a été fermée, elle est rouverte toute seule sur
  le profil du compte (la connexion Google y est conservée).

**English**

- **Parallel downloads fixed**: with several tabs, the browser saved originals in another
  tab's folder ("ENOENT … copyfile"). All tabs now write into one shared folder inside the
  staging folder.
- **An account's Edge window no longer closes** at the end of an analysis: the last tab is
  left open. If the window was closed, it is reopened on the account's profile (the
  Google sign-in is kept there).

# Trieur Photo 1.3.6

**Français**

- **Téléchargements en parallèle** en mode direct : plusieurs onglets du même navigateur
  vérifient des originaux en même temps (3 par défaut, de 1 à 6), pour chaque compte.
- Nouveau groupe **Vitesse** dans *Sources* : nombre d'onglets en parallèle, pause entre
  deux téléchargements, fils de lecture par disque SSD et par disque dur.

**English**

- **Parallel downloads** in direct mode: several tabs of the same browser verify
  originals at the same time (3 by default, 1 to 6), for each account.
- New **Speed** group in *Sources*: parallel tabs, pause between two downloads, reading
  threads per SSD and per hard disk.

# Trieur Photo 1.3.5

**Français**

- **Comptes liés (partage avec un partenaire)** : nouveau réglage dans *Sources*, « Ce
  compte voit aussi les photos de ». Les photos partagées sont rendues à leur
  propriétaire, ne sont nettoyées que depuis son compte, et n'arrêtent plus l'inventaire
  de l'autre. Partage dans les deux sens : les photos communes sont gardées des deux
  côtés.

**English**

- **Linked accounts (partner sharing)**: new setting in *Sources*, "This account also
  sees the photos of". Shared photos are given back to their owner, are only cleaned from
  the owner's account, and no longer stop the other account's inventory. Two-way sharing:
  common photos are kept on both sides.

# Trieur Photo 1.3.4

**Français**

- Mode direct : les éléments déjà rattachés à un autre compte configuré (photos partagées
  par un partenaire, ou export Takeout d'un compte ajouté à l'autre) sont laissés de côté
  pour ce compte, avec un message, au lieu d'arrêter tout l'inventaire. Seuls les
  éléments encore présents dans l'autre compte comptent.

**English**

- Direct mode: items already listed under another configured account (photos shared by
  a partner, or one account's Takeout export added to the other) are left out for this
  account, with a message, instead of stopping the whole inventory. Only items still
  present in the other account count.

# Trieur Photo 1.3.3

**Français**

- Visionneuse Google Photos mieux reconnue : l'application attend jusqu'à 10 s que ses
  boutons s'affichent et accepte plus de libellés. Le test de connexion essaie d'abord
  une photo (une vidéo tout juste envoyée peut être encore en traitement chez Google),
  jusqu'à trois éléments, et liste les boutons vus sur la page en cas d'échec.

**English**

- Better recognition of the Google Photos viewer: the application waits up to 10 s for
  its buttons and accepts more labels. The connection test tries a photo first (a video
  just uploaded may still be processing at Google), up to three items, and lists the
  buttons seen on the page when it fails.

# Trieur Photo 1.3.2

**Français**

- Bouton **Tester la connexion** dans *Sources* : sans rien supprimer ni modifier, il
  vérifie le navigateur du compte, la page Google Photos, le compte connecté, la langue de
  l'interface, la lecture de la grille, la visionneuse et le téléchargement d'un original
  (effacé aussitôt). Chaque point s'affiche ✔ ou ✘ avec le détail.
- Correction de « bouton du compte introuvable » : la langue de Google Photos est
  détectée sur la page (français ou anglais, quel que soit le réglage), le compte est
  aussi reconnu sous d'autres libellés, et l'application attend que le menu du compte
  soit affiché (jusqu'à 15 s).
- **Tableau de bord en clair** : chaque élément de Google Photos est rangé dans une seule
  situation, expliquée en une phrase : *Sauvegardés à l'identique* (peuvent aller à la
  corbeille), *Copie identique, mais gardés*, *Ressemblants, à vérifier par vous*,
  *Absents de vos disques*, *Pas comparés* (mode direct), *Exclus ou protégés*. Un bouton
  *Voir la liste* ouvre les éléments concernés ; les chiffres techniques restent
  accessibles. L'onglet Résultats a une colonne et un filtre *Situation*.

**English**

- **Test the connection** button in *Sources*: without deleting or changing anything, it
  checks the account's browser, the Google Photos page, the signed-in account, the
  interface language, the grid, the viewer and the download of one original (deleted at
  once). Each point shows ✔ or ✘ with details.
- Fix for "account button not found": the Google Photos language is detected on the page
  (French or English, whatever the setting), the account is also recognised under other
  labels, and the application waits for the account menu to appear (up to 15 s).
- **Plain dashboard**: each Google Photos item is in exactly one situation, explained in
  one sentence: *Backed up identically* (can go to the trash), *Identical copy, but kept*,
  *Similar, for you to check*, *Not on your drives*, *Not compared* (direct mode),
  *Excluded or protected*. *See the list* opens those items; the technical figures are
  still available. The Results tab has a *Situation* column and filter.

# Trieur Photo 1.3.1

**Français**

- **Barre d'état détaillée** dans l'espace Google Photos : étape en cours, nombre traité
  sur le total, vitesse, temps restant, et le fichier, dossier ou élément en cours
  (chemin complet au survol). Un repère « 🌐 Google Photos (navigateur) en cours »
  s'affiche quand l'application travaille sur le web (parcours de la grille,
  téléchargement d'un original, mise à la corbeille), avec le compte concerné.
- Exports Takeout illisibles (déplacés, supprimés, ou sur un lecteur en ligne comme
  Google Drive) : nouvel essai sans préfixe de chemin long, et un seul message clair au
  lieu de milliers de lignes dans le journal.

**English**

- **Detailed status line** in the Google Photos workspace: current step, count done out
  of total, speed, time left, and the file, folder or item being processed (full path on
  hover). A "🌐 Google Photos (browser) at work" marker shows when the application works
  on the web (grid scrolling, original download, trash), with the account concerned.
- Unreadable Takeout exports (moved, deleted, or on an online drive such as Google
  Drive): retried without the long-path prefix, and one clear message instead of
  thousands of log lines.

# Trieur Photo 1.3.0

**Français**

- **Nettoyage Google Photos sans Takeout (mode direct)** : un compte sans export Takeout
  est lu directement dans son navigateur. L'application parcourt la bibliothèque Google
  Photos, repère les éléments dont la date correspond à un fichier local, télécharge leur
  original pour comparer le SHA-256, puis l'efface aussitôt. Mêmes garanties qu'avant :
  copie exacte seulement, simulation et approbation obligatoires, lot pilote, jamais de
  vidage de corbeille.
- Bouton **Ouvrir le navigateur de connexion** dans *Sources*, pour se connecter avant la
  première analyse ; le mode de chaque compte (direct ou Takeout) y est affiché.
- Plusieurs comptes en mode direct sont inventoriés en même temps ; un arrêt sur un compte
  (navigateur fermé, mauvais compte, session expirée) n'arrête pas les autres.

**English**

- **Google Photos cleanup without Takeout (direct mode)**: an account without a Takeout
  export is read directly in its browser. The application goes through the Google Photos
  library, spots items whose date matches a local file, downloads their original to
  compare the SHA-256, then deletes it at once. Same guarantees as before: exact copies
  only, mandatory dry run and approval, pilot batch, never empties the trash.
- **Open the sign-in browser** button in *Sources*, to sign in before the first analysis;
  each account's mode (direct or Takeout) is shown there.
- Several direct-mode accounts are inventoried at the same time; a stop on one account
  (browser closed, wrong account, expired session) does not stop the others.

# Trieur Photo 1.2.0

**Français**

- **Nouvel espace « Nettoyage Google Photos »** (sélecteur en haut de la fenêtre) : met
  dans la corbeille Google Photos les photos et vidéos déjà sauvegardées à l'identique sur
  vos disques, pour libérer de l'espace. Guide : `docs/gphotos.md`.
  - Inventaire par exports Google Takeout (ZIP lus sans extraction), indexation des
    disques locaux, comparaison sur 5 niveaux (SHA-256, pixels, empreintes perceptuelles,
    métadonnées), 9 contrôles d'éligibilité, simulation obligatoire avec rapports CSV,
    JSON et HTML.
  - **Plusieurs comptes Google** analysés et nettoyés en même temps, chacun avec son
    navigateur (profil dédié) et ses rapports.
  - Seules les copies binaires exactes sont traitées automatiquement, après une nouvelle
    vérification des copies locales et de l'original téléchargé ; lot pilote, lots de 25,
    500 par jour au plus ; arrêt au moindre écart (mauvais compte, session expirée,
    vérification de sécurité, interface changée).
  - Politique de sauvegarde par défaut : deux copies sur deux disques physiques distincts.
  - Revue manuelle côte à côte, liste de suppression manuelle avec liens, import dans la
    bibliothèque des photos absentes en local, journal d'audit.
  - Jamais de vidage de corbeille, jamais de suppression définitive, aucun fichier local
    modifié, aucun mot de passe demandé.
- Commande `gphotos` (lecture seule) : `import`, `analyze`, `dry-run`, `status`, `audit`.

**English**

- **New "Google Photos cleanup" workspace** (selector at the top of the window): moves
  to the Google Photos trash the photos and videos already backed up identically on your
  drives, to free space. Guide (French): `docs/gphotos.md`.
  - Inventory from Google Takeout exports (ZIP files read without extraction), local
    drive indexing, 5-level comparison (SHA-256, pixels, perceptual hashes, metadata),
    9 eligibility checks, mandatory dry run with CSV, JSON and HTML reports.
  - **Several Google accounts** analysed and cleaned at the same time, each with its own
    browser (dedicated profile) and reports.
  - Only exact binary copies are processed automatically, after checking the local copies
    and the downloaded original again; pilot batch, batches of 25, at most 500 a day;
    stops at the first anomaly (wrong account, expired session, security check, changed
    interface).
  - Default backup policy: two copies on two separate physical drives.
  - Side-by-side manual review, manual deletion list with links, import into the library
    of photos missing locally, audit log.
  - Never empties the trash, never deletes permanently, never changes a local file, never
    asks for a password.
- `gphotos` command (read-only): `import`, `analyze`, `dry-run`, `status`, `audit`.

# Trieur Photo 1.1.0

**Français**

- **Pause réelle** : la pause arrête aussi le hachage des doublons en arrière-plan, les
  lots ExifTool en attente et la copie d'un gros fichier en cours de route.
- **Tri sur place** : la source et la destination peuvent être le même dossier. Les
  fichiers déjà bien rangés restent en place (« Déjà à sa place »), rien n'est écrasé.
- **Suppression des dossiers vides** : proposée à la fin d'un déplacement, ou à la
  demande (bouton dans *3. Exécuter*, commande `cleanup`). Les fichiers sans importance
  (`desktop.ini`, `*.ini`, `Thumbs.db`, `.DS_Store`…) ne retiennent pas un dossier ; la
  liste est réglable. Chaque dossier est revérifié avant suppression et un journal est
  écrit. L'annulation d'un déplacement recrée ces dossiers.
- **Interface en français ou en anglais**, rapports et ligne de commande compris
  (sélecteur 🌐, option `--lang`).
- Chemins proposés par défaut : `C:\Photos` → `C:\Photos_sorted`.
- README complet en anglais et en français.

**English**

- **Pause really pauses**: it now also stops background duplicate hashing, pending
  ExifTool batches and a large file copy midway.
- **In-place sorting**: source and destination can be the same folder. Files already in
  the right place stay there ("Already in place"); nothing is overwritten.
- **Empty folder removal**: offered after a move, or on demand (button in *3. Run*,
  `cleanup` command). Unimportant files (`desktop.ini`, `*.ini`, `Thumbs.db`,
  `.DS_Store`…) do not keep a folder; the list is configurable. Each folder is checked
  again before removal and a log is written. Undoing a move recreates those folders.
- **French or English interface**, including reports and the command line (🌐 selector,
  `--lang` option).
- Default suggested paths: `C:\Photos` → `C:\Photos_sorted`.
- Complete README in English and French.

Unzip the archive and run `TrieurPhoto.exe`. See README.md (English) or README.fr.md (French).

---

# Trieur Photo 1.0.0

Première version de Trieur Photo.

- Tri par date de prise de vue (EXIF, XMP/IPTC, vidéo, nom de fichier) en Année/Mois,
  Année/Mois/Jour ou Année/Mois avec nom.
- Dry run par défaut, copie vérifiée par SHA-256, déplacement sûr et annulable, reprise
  après interruption.
- Doublons par SHA-256, conflits renommés `_001`, sidecars conservés.
- Tableau de bord, table d'aperçu filtrable, arborescence, rapports CSV/HTML, historique.

Décompressez l'archive et lancez `TrieurPhoto.exe`. Voir le README.
