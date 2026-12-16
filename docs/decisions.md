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
