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
