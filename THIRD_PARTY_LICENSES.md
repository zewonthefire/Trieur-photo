# Composants tiers embarqués

| Composant | Version | Licence | Site |
|---|---|---|---|
| ExifTool (Phil Harvey), distribution Windows avec Perl portable | 13.68 | Artistic License / GPL (identique à Perl) | https://exiftool.org |
| Python | 3.12 | PSF License | https://www.python.org |
| Qt 6 / PySide6 / Shiboken6 | 6.12 | LGPL v3 (liaison dynamique, bibliothèques remplaçables dans le dossier `_internal`) | https://www.qt.io, https://wiki.qt.io/Qt_for_Python |
| tzdata | 2026.6 | Apache 2.0 | https://github.com/python/tzdata |
| Pillow | 13.0 | MIT-CMU (HPND) | https://python-pillow.org |
| pillow-heif (libheif, libde265, x265) | 1.9 | BSD-3 (pillow-heif), LGPL v3 (libheif, libde265), GPL v2 (x265) | https://github.com/bigcat88/pillow_heif |
| NumPy (OpenBLAS) | 2.5 | BSD-3 | https://numpy.org |
| Playwright pour Python (avec Node.js) | 1.66 | Apache 2.0 (Node.js : MIT) | https://playwright.dev |
| greenlet, typing_extensions | 3.5, 4 | MIT, PSF | https://pypi.org |
| PyInstaller (bootloader) | 6.22 | GPL v2 avec exception pour les programmes générés | https://pyinstaller.org |

Les textes complets des licences d'ExifTool et de Perl sont fournis dans
`_internal/exiftool/exiftool_files/` ; ceux de Qt et PySide6 dans les métadonnées
des paquets embarqués. Conformément à la LGPL, l'application est distribuée en mode
dossier : les DLL Qt peuvent être remplacées par l'utilisateur.
