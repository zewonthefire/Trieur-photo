# Composants tiers embarqués

| Composant | Version | Licence | Site |
|---|---|---|---|
| ExifTool (Phil Harvey), distribution Windows avec Perl portable | 13.68 | Artistic License / GPL (identique à Perl) | https://exiftool.org |
| Python | 3.12 | PSF License | https://www.python.org |
| Qt 6 / PySide6 / Shiboken6 | 6.12 | LGPL v3 (liaison dynamique, bibliothèques remplaçables dans le dossier `_internal`) | https://www.qt.io, https://wiki.qt.io/Qt_for_Python |
| tzdata | 2026.6 | Apache 2.0 | https://github.com/python/tzdata |
| PyInstaller (bootloader) | 6.22 | GPL v2 avec exception pour les programmes générés | https://pyinstaller.org |

Les textes complets des licences d'ExifTool et de Perl sont fournis dans
`_internal/exiftool/exiftool_files/` ; ceux de Qt et PySide6 dans les métadonnées
des paquets embarqués. Conformément à la LGPL, l'application est distribuée en mode
dossier : les DLL Qt peuvent être remplacées par l'utilisateur.
