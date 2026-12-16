# Traçabilité des exigences

Chaque exigence du cahier des charges, où elle est réalisée et comment elle est vérifiée.
Les tests cités sont dans `tests/`.

## 1. Environnement

| Exigence | Réalisation | Vérification |
|---|---|---|
| Windows 10 / 11 | exécutable PyInstaller 64 bits, Python 3.12 | suite complète sous Python Windows, `--self-test` de l'exe |
| Source initiale `C:\Photos` | `Config` par défaut | `test_config.py` |
| Centaines de milliers de fichiers | scan en flux, SQLite, table paginée, ExifTool par lots, cache | `test_store.py`, `test_scale.py` (marqué `slow`) |
| Interface native | PySide6 (Qt 6) | `test_gui.py` |
| ExifTool | `core/exiftool.py`, ExifTool 13.68 fourni | `test_exiftool.py` |
| Exécutable autonome | `TrieurPhoto.exe` + `trieur-cli.exe`, Python et ExifTool inclus | auto-test de l'exe |
| Tout en local | aucun module réseau importé | `test_architecture.py::test_core_has_no_qt_and_no_network`, `test_gui_has_no_network` |

## 2. Interface

| Exigence | Réalisation | Vérification |
|---|---|---|
| Sources : dialogue, saisie, liste, retrait, récursif | `gui/config_page.py` (`PathList`) | `test_gui.py` |
| Exclusions : dossiers + descendants, édition, motifs (noms, jokers, extensions) | `PathList`, `ExclusionRules` | `test_scanner.py` |
| Destination, `C:\Photos_sorted`, espace libre | panneau Destination | `test_gui.py` |
| Pas de traitement récursif de la destination | exclusion automatique, refus source-dans-destination | `test_config.py`, `test_preview.py` |
| Hiérarchies Année/Mois (défaut), /Jour, avec nom du mois | `Hierarchy`, `planner.folder_for` | `test_preview.py` |
| Noms d'origine conservés sauf conflit | `planner._assign_names` | `test_preview.py` |

## 3. Dates

| Exigence | Réalisation | Vérification |
|---|---|---|
| Priorité EXIF DTO > CreateDate > XMP/IPTC > vidéo > nom > mtime | `dates._RULES`, `decide` | `test_dates.py`, `test_preview.py::test_standard_truth` |
| Motifs de noms (5 exemples du cahier) | `filename_dates.PATTERNS` | `test_filename_dates.py` |
| Rejet des dates invalides | validation (sentinelles, bornes, futur) | `test_dates.py` (dont Hypothesis) |
| Source de date conservée pour chaque fichier | colonnes `date_source`, `date_tag`, candidats rejetés | `test_preview.py`, rapports |
| Métadonnées manquantes / corrompues / incohérentes / fuseaux | avertissements, bisection ExifTool, conversion UTC | `test_dates.py`, `test_exiftool.py` |
| Dossier `Unknown Date` | seuil de fiabilité | `test_preview.py` |

Détails : [dates.md](dates.md).

## 4. Formats

| Exigence | Réalisation | Vérification |
|---|---|---|
| JPEG, PNG, HEIC/HEIF, TIFF, WebP, AVIF, GIF, RAW (CR2, CR3, NEF, ARW, RAF, DNG, ORF, RW2), MP4, MOV, AVI, MKV, MTS/M2TS, WMV | listes d'extensions par défaut | jeu de données standard (60 fichiers synthétiques) |
| Extensions configurables | panneau Avancé, bouton « Extensions par défaut » | `test_config.py` |
| Sidecars conservés à côté de leur photo | `scanner.attach_sidecars`, planner | `test_scanner.py`, `test_preview.py` |

## 5. Modes

| Exigence | Réalisation | Vérification |
|---|---|---|
| Dry Run par défaut, aucune écriture, aucun dossier créé | fenêtre toujours en Dry Run, aperçu sans `fsops` | instantané avant/après dans `test_preview.py`, `test_gui.py` |
| Copie : originaux intacts, métadonnées et dates conservées, vérification | copie binaire + `fsync` + relecture SHA-256 + `utime` | `test_executor.py` |
| Déplacement : confirmation explicite, vérification avant suppression | case à cocher, `delete_verified_source` avec preuve | `test_executor.py`, `test_gui.py` |
| Aucune opération sans action explicite | confirmation obligatoire, `--yes` en ligne de commande | `test_gui.py`, `test_cli.py` |

## 6. Doublons

| Exigence | Réalisation | Vérification |
|---|---|---|
| SHA-256, taille d'abord | taille → empreinte partielle → complète | `test_preview.py` (compteur de hachages) |
| Identiques / même nom / mêmes métadonnées contenu différent | statuts unique, original, identique, déjà en destination, conflit, variante | `test_preview.py` |
| Ignorer / tout conserver / dossier séparé / renommer | `DuplicatePolicy`, renommage toujours actif | `test_preview.py` |
| `_001`, `_002` | `paths.numbered_name` | `test_paths.py` |
| Jamais d'écrasement silencieux, jamais de suppression de doublon | renommage sans écrasement, aucun chemin de code ne supprime un doublon | `test_executor.py`, `test_architecture.py` |

Détails : [doublons.md](doublons.md).

## 7. Tableau de bord et aperçu

| Exigence | Réalisation | Vérification |
|---|---|---|
| 13 indicateurs | `planner.compute_stats`, `TILES` | `test_preview.py`, `test_gui.py` |
| Table à 11 colonnes, tri, recherche, filtres | `PlanTableModel` paginé, `ItemQuery` | `test_store.py`, `test_gui.py` |
| Exclure un fichier, corriger une date | `set_excluded`, `set_manual_date` | `test_preview.py`, `test_gui.py` |
| Arborescence de destination navigable | `planner.destination_tree`, onglet Arborescence | `test_gui.py` |

## 8. Rapports et audit

| Exigence | Réalisation | Vérification |
|---|---|---|
| CSV + HTML optionnel par exécution, toutes les colonnes demandées | `core/reports.py` | `test_reports.py` |
| Historique persistant | table `runs`, onglet Historique, `trieur-cli history` | `test_cli.py`, `test_gui.py` |
| Manifeste de déplacement, annulation sans écrasement | `manifest.jsonl`, `core/undo.py` | `test_executor.py` |

## 9. Performance et fiabilité

| Exigence | Réalisation | Vérification |
|---|---|---|
| ExifTool par lots, parallélisme réglable | pool `-stay_open`, réglages « Processus ExifTool », « Fichiers par lot », « Threads de hachage » | `test_exiftool.py` |
| Interface réactive, progression, vitesse, temps restant | `QThread`, `Progress`, `RateMeter` | `test_events.py`, `test_gui.py` |
| Pause, reprise, annulation sûre | `ControlToken` | `test_events.py`, `test_executor.py` |
| Cache persistant, scan incrémental | table `file_cache` | `test_preview.py` (second aperçu sans relecture) |
| Chemins longs, Unicode, lecteurs réseau | préfixe `\\?\`, NFC, chemins UNC | `test_paths.py`, `test_exiftool.py` |
| Pas de fichier entier en mémoire | lecture par blocs de 1 Mio | revue de code |
| Liens symboliques et jonctions non suivis | contrôle avant `is_dir` | `test_scanner.py` |
| Reprise sans perte après interruption | journal + `recover_item` | tests de crash (processus tué à chaque étape) |

## 10. Sécurité

Voir [securite.md](securite.md). Chaque règle de la section 10 du cahier y figure avec son
mécanisme. `C:\Photos` n'a jamais été touché pendant le développement.

## 11. Livrables

| Livrable | Emplacement |
|---|---|
| Code source | `src/trieur` |
| Exécutable Windows | `TrieurPhoto-<version>-win64.zip` |
| Dépendances et installation | `pyproject.toml`, `uv.lock`, `scripts/setup.ps1` |
| Tests unitaires et d'intégration | `tests/` |
| Jeux de données synthétiques | `tests/datasets/` (générés à la volée) |
| README | `README.md` |
| Script de build | `scripts/build.ps1`, `packaging/trieur.spec`, `.github/workflows/` |
| Logique des métadonnées et des doublons | `docs/dates.md`, `docs/doublons.md` |
