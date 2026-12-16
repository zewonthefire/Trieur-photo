# Décisions prises pendant le développement

Les choix faits pendant le développement, avec leur raison.

## Produit

1. **Déjà présent = jamais recopié.** Un fichier dont le contenu exact existe déjà en
   destination est toujours ignoré (« déjà présent »), quelle que soit l'option de
   doublons. Relancer un tri ne crée donc jamais de `_001` en double.
2. **Renommage automatique toujours actif** pour les conflits de nom (contenus
   différents). L'option « renommer automatiquement » du cahier des charges est donc
   incluse dans toutes les politiques, et « Tout conserver » l'applique aussi aux copies
   identiques.
3. **Dates faibles vers `Unknown Date` par défaut.** Fiabilité minimale « Moyenne » : la
   date de modification n'est utilisée que si l'utilisateur abaisse le seuil.
4. **Erreurs de lecture des métadonnées = avertissements**, pas des erreurs bloquantes : le
   fichier passe aux sources de date suivantes (nom, mtime) et l'avertissement apparaît
   dans l'aperçu et les rapports.
5. **Interface en français uniquement.** Le texte passe par `tr()` pour une traduction
   future, mais aucune traduction anglaise n'est livrée.
6. **Recherche par `LIKE`** dans la table de l'aperçu plutôt qu'un index plein texte
   FTS5 : suffisant sur 500 000 lignes (pagination, index), plus simple et sans
   dépendance à la compilation de SQLite.
7. **Pas de `-fast` ni de `QuickTimeUTC` ExifTool.** `-fast` peut manquer des dates en fin
   de fichier vidéo ; la conversion UTC est faite par le code, testée et traçable.
8. **Groupes ExifTool 12 et 13.** ExifTool 13 range la date Matroska dans le groupe `Info`
   (12 : `Matroska`). Les deux sont acceptés ; le défaut a été trouvé par les tests sous
   Windows avec l'ExifTool fourni.
9. **Lecteur perdu = interruption**, pas une cascade d'échecs : l'exécution s'arrête et se
   reprend une fois le lecteur revenu.

## Technique

10. **Python 3.12 + PySide6**, moteur `trieur.core` sans Qt, SQLite comme source de vérité
    (voir `PLAN.md`).
11. **Écritures applicatives hors des photos.** En dehors de `fsops`, seuls `config.py`
    (réglages), `store.py` (base), `reports.py` (rapports, manifeste), `api.py` (dossiers
    de données) et `gui/app.py` (journal technique) écrivent, uniquement dans
    `%LOCALAPPDATA%\TrieurPhoto`, et `selftest.py` dans un dossier temporaire. Le test
    d'architecture vérifie cette liste.
12. **PyInstaller en mode dossier** (pas un seul `.exe` autoextractible) : démarrage plus
    rapide, moins de faux positifs antivirus, ExifTool accessible à côté.
13. **ExifTool 13.68 (Windows 64 bits)** téléchargé depuis le miroir SourceForge officiel
    du projet (exiftool.org était inaccessible depuis l'environnement de build), SHA-256
    `5a8826d52ecbf52147ad97326b00b35e00168b83fa068931f11be3984295b7bf`, conforme à la
    somme publiée par SourceForge. Le script `scripts/fetch_exiftool.py` vérifie cette
    somme.
14. **Exécutable non signé.** Pas de certificat de signature de code disponible :
    SmartScreen affiche un avertissement au premier lancement (procédure dans le README).
15. **Construction de l'exécutable.** La version 1.0.0 a été construite sous Wine (Python
    3.12.10 Windows officiel) depuis un conteneur Linux, faute de machine Windows ; toute la
    suite de tests a aussi tourné sous ce Python Windows. Depuis la 1.1.0, le workflow
    GitHub Actions construit et teste aussi l'exécutable sur un vrai Windows.
16. **Dépôt public.** Le dépôt est public : aucun chemin ni nom personnel n'y figure, et les
    dossiers proposés par défaut sont `C:\Photos` et `C:\Photos_sorted`, à adapter dans
    l'onglet Configurer.

## Version 1.1.0

17. **Pause effective partout.** La pause bloque aussi les tâches déjà lancées en
    arrière-plan (hachage, lots ExifTool en attente) et une copie en cours, entre deux blocs
    de 1 Mio. Les fichiers déjà en cours de lecture se terminent. L'annulation reste prise
    en compte entre deux fichiers, pour ne jamais laisser de copie à moitié vérifiée.
18. **Tri sur place (source = destination).** Autorisé, avec un avertissement. Un fichier
    déjà dans le bon dossier reçoit l'action « Déjà à sa place » et ne bouge pas ; les noms
    déjà présents dans les dossiers cibles sont réservés, donc rien n'est jamais écrasé ;
    un fichier n'est jamais comparé à lui-même pour les doublons. Le mode Déplacer est
    conseillé. Une source située *dans* la destination reste refusée.
19. **Dossiers vides.** Après un déplacement terminé, l'application cherche les dossiers
    vides des sources et propose de les supprimer (liste détaillée, confirmation). Un bouton
    permet aussi de le faire à tout moment, et la ligne de commande a `cleanup`. Un dossier
    est « vide » s'il ne contient que des fichiers sans importance (`desktop.ini`,
    `Thumbs.db`, `*.ini`, `.DS_Store`… liste réglable) ; une photo, une vidéo, un sidecar
    ou tout autre fichier le garde. Chaque dossier est revérifié juste avant suppression,
    les racines des sources, la destination et les dossiers exclus ne sont jamais touchés,
    et un journal texte est écrit dans le dossier des rapports. Une annulation de
    déplacement recrée les dossiers supprimés.
20. **Langue de l'interface.** Français ou anglais, au choix en haut de la fenêtre (par
    défaut la langue de Windows), appliqué au redémarrage proposé aussitôt. Le code reste
    écrit en français et le catalogue anglais (`src/trieur/i18n_en.py`) traduit aussi les
    messages du moteur (modèles avec `{}`) et les rapports. Un test vérifie que chaque texte
    affiché a sa traduction. Les noms de dossiers créés (`Unknown Date`, `_Duplicates`,
    noms de mois) ne dépendent pas de la langue de l'interface, pour qu'un changement de
    langue ne coupe pas une collection en deux.

## Version 1.2.0 : nettoyage sûr Google Photos

21. **Inventaire par Takeout, pas par API.** L'API Google Photos ne permet plus de lire ni
    de supprimer la bibliothèque d'un utilisateur ; l'inventaire vient donc des exports
    Takeout (ZIP lus sans extraction, JSON associés avec les règles de troncature à
    46 caractères, compteurs et versions modifiées). Le lien `url` du JSON identifie
    l'élément cloud.
22. **Suppression par le navigateur installé.** Playwright s'attache (CDP, `127.0.0.1`)
    à Edge ou Chrome lancé normalement sur un profil dédié par compte : l'utilisateur se
    connecte lui-même, l'application ne voit jamais de mot de passe et ne contourne aucune
    vérification. Aucun navigateur n'est téléchargé ni embarqué.
23. **Seul le niveau 1 est automatisable.** `assert_automatable` refuse tout autre niveau
    dans l'automate ; une approbation en revue d'un niveau 2 à 4 ne fait qu'ajouter
    l'élément à la liste de suppression manuelle.
24. **Preuve côté cloud.** Avant chaque mise à la corbeille, l'original est téléchargé
    depuis Google Photos et son SHA-256 doit être celui de l'export ; les copies locales
    sont rehachées sans cache. Une mise à la corbeille n'est jamais rejouée : après un
    arrêt, l'état réel est d'abord constaté (corbeille ou non).
25. **Approbation liée au contenu.** L'approbation d'une simulation porte l'empreinte de
    la configuration et des imports, et une empreinte par élément (lien, fichiers,
    hachages, copies locales). Tout changement exige une nouvelle simulation. Les éléments
    déjà traités sortent du calcul, pour qu'une approbation survive à plusieurs campagnes.
26. **Schéma à part.** Les tables `gp_` ont leur propre versionnement (`gp_schema`) et ne
    modifient pas `PRAGMA user_version` du tri : une base 1.1.0 s'ouvre sans migration du
    cœur. `gp_action` et `gp_attestation` sont en ajout seul (déclencheurs SQLite).
27. **Disques physiques.** L'indépendance des copies se juge par disque physique (numéro de
    série et bus via `IOCTL_STORAGE_QUERY_PROPERTY`), pas par lettre de lecteur. Un disque
    virtuel ou sans numéro est « non vérifiable » ; un partage réseau ne compte comme
    indépendant que sur attestation de l'utilisateur, tracée.
28. **Empreintes perceptuelles maison.** pHash (DCT 32×32), dHash et aHash sont calculés
    avec Pillow et numpy, sans dépendance supplémentaire, rotation EXIF appliquée.
29. **Pas de lecteur vidéo intégré.** PySide6-Essentials n'inclut pas QtMultimedia ; la
    revue affiche une image extraite par ffmpeg (facultatif) et ouvre les vidéos dans le
    lecteur par défaut.
30. **Plusieurs comptes en parallèle.** Un fil par compte, chacun avec son pilote, son
    port (`9301`, `9302`…), son profil et ses rapports. Un arrêt sur un compte n'arrête pas
    les autres ; pause et annulation s'appliquent à tous.
31. **Ligne de commande en lecture seule.** `trieur gphotos` importe, analyse et simule ;
    aucune commande ne met à la corbeille (un test le vérifie).
32. **Pas d'essai sur un vrai compte (lot G12 non fait).** Tout le pilotage est testé sur
    une fausse page Google Photos simulée (scénarios : session expirée, mauvais compte,
    CAPTCHA, interface changée, plantage en cours de route). Les hypothèses à valider sur
    un compte de test : présence du champ `url` dans les JSON Takeout, identité des
    octets entre téléchargement web et Takeout, repères de l'interface.
33. **Mode direct (1.3.0).** Un compte sans export Takeout est inventorié dans son propre
    navigateur : défilement de la grille (liens et étiquettes accessibles, sans clic),
    pré-sélection par date de prise de vue, puis téléchargement de l'original de chaque
    candidat dans le dossier de transit gardé, hachage et effacement immédiat. Les
    résultats sont écrits comme un import (archive virtuelle de type `direct`), donc la
    comparaison, les 9 contrôles, la simulation et le nettoyage sont inchangés. Le contrôle
    8 s'appuie sur une copie JSON de ce que Google Photos a montré (lien, date, fichiers).
34. **La date ne décide jamais.** L'étiquette de la grille (FR/EN) est lue avec tolérance ;
    une date illisible fait télécharger l'élément. Seule l'égalité SHA-256 rend un élément
    éligible. Les éléments absents d'un parcours complet sortent des listes ; un parcours
    incomplet ne déclare rien disparu. Limite assumée : archives et dossier verrouillé
    invisibles dans la grille, version retouchée téléchargée au lieu de l'original
    (documenté dans le guide).
35. **Parcours rapide (1.3.8).** La grille est parcourue en entier au plus tous les 7
    jours ; entre-temps, le défilement s'arrête après 300 éléments déjà connus à la suite
    et le reste est repris de la base (`gp_cloud_item.grid_label`, migration gp 2). Un
    parcours rapide n'est pas complet : il ne déclare rien disparu. Le nettoyage reste
    protégé par le contrôle 6 (original retéléchargé juste avant la corbeille).
36. **Photos quasi identiques (1.3.9), à la demande de A.** Option désactivée par défaut :
    un élément de niveau 2, ou de niveau 3 à 99 % et plus avec même seconde de prise de vue
    et même nom, devient automatisable si la copie locale a au moins autant de pixels (et
    d'octets à taille égale). La version Google meilleure est gardée. Les copies locales
    concernées sont hachées à l'analyse ; le contrôle 3 les compare à leur propre SHA-256,
    le contrôle 6 compare l'original retéléchargé à l'inventaire. Vidéos exclues.
