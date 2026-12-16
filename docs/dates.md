# Détermination de la date de prise de vue

Code : `src/trieur/core/dates.py` (règles et validation), `src/trieur/core/filename_dates.py`
(motifs de noms), `src/trieur/core/exiftool.py` (lecture). Tests : `tests/test_dates.py`,
`tests/test_filename_dates.py`, `tests/test_preview.py::test_standard_truth`.

## Lecture des métadonnées

ExifTool est lancé en processus persistants (`-stay_open`), un par worker, et reçoit les
fichiers par lots. Les options sont fixes et en lecture seule :
`-json -G1 -a -s -charset filename=utf8 -api largefilesupport=1 -api WindowsLongPath=1`.
Une liste blanche refuse toute option d'écriture (`-overwrite_original`, `-tagsfromfile`,
`-o`, `-w`…), et un test le vérifie. Si un lot échoue (fichier corrompu qui fait planter
ExifTool), il est coupé en deux et relancé jusqu'à isoler le fichier fautif, qui reçoit
un avertissement « métadonnées illisibles » sans bloquer les autres.

Les résultats sont mis en cache dans `state.db` par (chemin, taille, mtime) : un second
aperçu ne relit que les fichiers nouveaux ou modifiés.

## Ordre de priorité

Le premier candidat **valide** dans cet ordre est retenu :

| Niveau | Source | Balises (groupe ExifTool `-G1`) | Fiabilité |
|---|---|---|---|
| 1 | EXIF DateTimeOriginal | `ExifIFD`/`IFD0`/`SubIFD:DateTimeOriginal` (+ `SubSecTimeOriginal`, `OffsetTimeOriginal`) | Élevée |
| 2 | EXIF CreateDate | `ExifIFD:CreateDate` | Élevée |
| 3 | XMP / IPTC | `XMP-exif:DateTimeOriginal`, `XMP-photoshop:DateCreated`, `XMP-xmp:CreateDate`, `XMP-iptcCore:DateCreated`, `IPTC:DateCreated` + `TimeCreated`, `PNG:CreationTime`, puis les mêmes balises dans le sidecar `.xmp` | Bonne |
| 4 | Vidéo | `Keys:CreationDate`, `UserData`/`ItemList:DateTimeOriginal`, `QuickTime:CreateDate`, `MediaCreateDate`, `TrackCreateDate`, `Matroska`/`Info:DateTimeOriginal`, `H264`/`M2TS:DateTimeOriginal`, `RIFF:DateTimeOriginal`, `ASF:CreationDate` | Bonne |
| 5 | Nom de fichier | motifs ci-dessous | Moyenne |
| 6 | Date de modification | mtime du fichier | Faible |
| — | Aucune | | Aucune |

La date de *création* du système de fichiers n'est jamais utilisée : elle change à chaque
copie.

Chaque fichier conserve : la date retenue, sa source (balise exacte), sa fiabilité, et la
liste des candidats écartés avec le motif (`invalide`, `sentinelle`, `avant l'année
minimale`, `dans le futur`, `priorité inférieure`). Tout cela est visible dans le panneau
de détail de l'aperçu et dans les rapports.

## Validation

Un candidat est rejeté s'il est :

- vide, nul (`0000:00:00 00:00:00`) ou illisible ;
- impossible (30 février, mois 13, heure 25) ;
- une valeur sentinelle : 1904-01-01 (zéro QuickTime), 1970-01-01 (zéro Unix),
  1980-01-01 (zéro FAT) ;
- antérieur à l'année minimale (1990 par défaut, réglable) ;
- postérieur à maintenant + 24 h.

Avertissements (n'empêchent pas le classement) :

- **Incohérent** : plus de 48 h d'écart entre la date retenue et une autre date valide de
  niveau inférieur (par exemple EXIF contre nom de fichier).
- **Horloge suspecte** : 1er janvier à 00:00:00, typique d'un appareil réinitialisé.
- **Converti depuis UTC** : date vidéo convertie (voir ci-dessous).
- **Heure inconnue** : date sans heure (nom `20240824.jpg`), fixée à 12:00.

## Fuseaux horaires

Le classement se fait sur l'heure **locale** de prise de vue.

- Les dates EXIF sont déjà locales : utilisées telles quelles. Le décalage
  `OffsetTimeOriginal` est reporté dans le rapport sans conversion.
- `Keys:CreationDate` (iPhone, Android récents) contient le décalage : son heure locale est
  utilisée.
- Les dates QuickTime/MP4 (`CreateDate`, `MediaCreateDate`, `TrackCreateDate`), Matroska
  (suffixe `Z`) et ASF sont en UTC par norme : elles sont converties vers le fuseau choisi
  dans les réglages (par défaut celui de Windows, heure d'été comprise à la date concernée).
  L'application n'utilise pas l'option `QuickTimeUTC` d'ExifTool : la conversion est faite
  dans le code pour être testée et traçable.

Une vidéo tournée en voyage près de minuit peut donc tomber sur le jour voisin. C'est
signalé et corrigeable à la main dans l'aperçu.

## Motifs de noms de fichiers

Appliqués dans l'ordre sur le nom sans extension. Une suite de chiffres n'est acceptée que
si elle n'est pas collée à d'autres chiffres (pour ne pas lire une date dans un numéro de
série).

| Motif | Exemples | Heure |
|---|---|---|
| `AAAAMMJJ_HHMMSS` avec préfixe | `IMG_20240824_143256.jpg`, `VID_20240824_143256.mp4`, `PXL_20240824_143256123.jpg` | oui |
| `IMG-AAAAMMJJ-WAnnnn` | `IMG-20240824-WA0001.jpg`, `VID-20240824-WA0003.mp4` | non |
| `AAAA-MM-JJ` + heure facultative | `2024-08-24.jpg`, `2024-08-24 14.32.56.jpg`, `Screenshot_2024-08-24-14-32-56.png` | si présente |
| `AAAAMMJJ` seul | `20240824.jpg` | non |

La date extraite passe la même validation que les métadonnées.

## Dossier « Unknown Date »

Le réglage *Fiabilité minimale acceptée* (défaut : Moyenne) décide du sort des dates
faibles. Par défaut, les fichiers datés seulement par la date de modification, ou sans
date, vont dans `Unknown Date\` à la racine de la destination, plutôt que d'être classés
sur une date potentiellement fausse. Le réglage « Faible » les classe aussi par mtime.

## Correction manuelle

Une date saisie dans l'aperçu est enregistrée dans le plan avec la source « Manuel » et la
fiabilité « Élevée ». Le fichier n'est jamais modifié. La destination et les conflits sont
recalculés aussitôt.
