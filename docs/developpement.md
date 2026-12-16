# Développement

## Architecture

```
src/trieur/
  core/        moteur sans Qt (utilisable en ligne de commande et testable sans écran)
    config.py      réglages, validation, empreinte du plan
    paths.py       chemins Windows longs, Unicode, comparaison insensible à la casse
    scanner.py     parcours des sources, exclusions, liens, sidecars
    exiftool.py    pool ExifTool -stay_open en lecture seule
    dates.py       priorité, validation, fuseaux ; filename_dates.py : motifs de noms
    hashing.py     SHA-256 en flux ; duplicates.py : détection en trois passes
    planner.py     rôles, actions, destinations, renommages, statistiques, arborescence
    preview.py     pipeline d'aperçu (dry run)
    fsops.py       SEUL module qui écrit dans les dossiers de l'utilisateur
    executor.py    copie / déplacement vérifiés, journal, reprise
    undo.py        annulation d'un déplacement via le manifeste
    reports.py     CSV, HTML, manifeste
    store.py       SQLite (cache, plans, journal, historique)
    api.py         façade Engine utilisée par l'interface et la ligne de commande
  gui/         interface PySide6 (n'appelle que core.api)
  cli.py       ligne de commande
  selftest.py  auto-test embarqué (--self-test)
```

Les règles d'architecture sont vérifiées à chaque exécution des tests :
`lint-imports` (contrats dans `pyproject.toml`) et `tests/test_architecture.py`.

## Environnement

```
uv sync --extra dev --extra build     # ou scripts\setup.ps1 sous Windows
uv run python scripts/fetch_exiftool.py   # ExifTool Windows dans resources/exiftool
uv run pytest                         # tests (ExifTool et ffmpeg requis pour le jeu standard)
uv run ruff check src tests && uv run mypy && uv run lint-imports
uv run trieur-gui                     # lancer l'interface
```

Variables utiles : `TRIEUR_DATA_DIR` (dossier de données), `TRIEUR_EXIFTOOL` (chemin
d'ExifTool), `TRIEUR_TEST_MODE=1` (fsops refuse d'écrire hors du dossier temporaire),
`TRIEUR_SCALE=200000` (active le test de volume).

## Tests

- **Unitaires** : chemins, configuration, dates (avec Hypothesis), motifs de noms,
  événements, base.
- **Intégration** : `tests/datasets/builder.py` génère un jeu standard de 60 fichiers
  synthétiques (images Pillow, HEIC, RAW factices, vidéos ffmpeg, métadonnées écrites par
  ExifTool, doublons, conflits, sidecars, fichiers corrompus, noms Unicode, dossiers
  exclus) avec, pour chaque fichier, la date, la source et la destination attendues.
  `test_preview.py::test_standard_truth` compare l'aperçu à cette vérité.
- **Sécurité** : instantanés avant/après, copie corrompue, disque plein, lecteur perdu,
  fichier modifié depuis l'aperçu, et tests de crash qui tuent le processus à chaque étape
  de la copie et du déplacement puis vérifient la reprise.
- **Interface** : `pytest-qt` en mode `offscreen`.
- **Volume** : `TRIEUR_SCALE=200000 uv run pytest tests/test_scale.py -s`.

## Construire l'exécutable

Sous Windows : `scripts\build.ps1`. Le script installe les dépendances, récupère
ExifTool (somme SHA-256 vérifiée), lance les contrôles et les tests, construit avec
PyInstaller (`packaging/trieur.spec`, mode dossier), lance l'auto-test de l'exécutable et
produit `dist\TrieurPhoto-<version>-win64.zip` et sa somme SHA-256.

Sur GitHub, le workflow `CI` teste sous Linux et Windows puis publie l'archive en
artefact ; un tag `v*` lance `Release`, qui crée une release GitHub avec l'archive.

### Construction depuis Linux (Wine)

Les versions 1.0.0, 1.1.0 et 1.2.0 ont été construites ainsi, faute de machine Windows :

- Wine 9 ; Python 3.12.10 Windows officiel (paquet NuGet `python`) ; roues Windows
  installées hors ligne (`pip download --platform win_amd64`).
- `XDG_RUNTIME_DIR` doit exister (sinon Wine plante au démarrage) et
  `LANG=C.UTF-8` pour les noms de fichiers Unicode.
- Qt 6.12 importe `icuuc.dll` du système, présent dans Windows 10 1703+ mais pas dans
  Wine : pour la construction seulement, une DLL de transfert vers l'ICU 72 de Microsoft
  (NuGet `Microsoft.ICU.ICU4C.Runtime`) est placée dans `system32` du préfixe Wine. Elle
  n'est pas livrée, PyInstaller ignorant les DLL système.
- Wine n'a pas `CopyFile2` : pour les tests uniquement, `_winapi.CopyFile2` est retiré
  avant de lancer pytest (seuls les générateurs de jeux de test utilisent `shutil.copy2`).
- Lancer Wine avec la sortie dans un tube (`2>&1 | cat`), pas vers un fichier.
- 1.2.0 : NumPy appelle `crealf`, absente de l'`ucrtbase` de Wine 9. Pour la construction
  et les tests seulement, l'`ucrtbase.dll` de Microsoft (paquet NuGet
  `Microsoft.NETCore.App.Runtime.win-x64` 3.1) est placée dans `system32` du préfixe avec
  `DllOverrides ucrtbase=native,builtin`. Elle n'est pas livrée (DLL système).
- Le pilote Node de Playwright ne démarre pas sous Wine (`EBADF`) : le pilotage du
  navigateur est testé sur la fausse page Google Photos, et sur un vrai Windows par la CI.

## Module Google Photos (1.2.0)

- `src/trieur/gphotos/` : moteur sans Qt (Takeout, index local, correspondances,
  éligibilité, simulation, rapports, automate de mise à la corbeille, pilote navigateur).
  Point d'entrée unique pour l'interface et la ligne de commande : `gphotos/api.py`
  (`GPhotosEngine`). Détails et décisions : `docs/gphotos.md`, `docs/decisions.md`
  (21 à 32).
- `src/trieur/gui/gphotos/` : les cinq onglets et l'espace qui les réunit. Deux contrats
  import-linter le gardent séparé (le moteur n'importe ni Qt ni `fsops` ; les écrans ne
  passent que par l'API publique).
- Tests : `tests/gphotos/`, dont une fausse page Google Photos (`fake_gphotos.py`) qui
  rejoue les cas difficiles (session expirée, mauvais compte, CAPTCHA, interface changée,
  plantage au milieu d'un élément). Aucun test ne se connecte à Google ; un garde-fou
  coupe le réseau pendant ces tests. Volume : `TRIEUR_GP_SCALE=<éléments>`.
- Traductions anglaises du module : `src/trieur/i18n_en_gphotos.py`, fusionné dans `EN`.

