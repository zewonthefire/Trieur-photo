"""Shared helpers of the Google Photos screens."""

from __future__ import annotations

from typing import Any

from PySide6.QtGui import QColor

from trieur.gui.common import human_size, tr

COLOR_HEX = {"green": "#2e7d32", "orange": "#ef6c00", "red": "#c62828", "grey": "#757575",
             "blue": "#1565c0"}
COLOR_ICON = {"green": "✔", "orange": "◐", "red": "✖", "grey": "–", "blue": "…"}


def color_label(color: str) -> str:
    return {"green": tr("Copie exacte, tous les contrôles passés"),
            "orange": tr("Revue manuelle requise"),
            "red": tr("Sauvegarde locale manquante ou non vérifiée"),
            "grey": tr("Exclu ou non pris en charge"),
            "blue": tr("En attente de traitement")}.get(color, color)


# Plain categories: (key, colour, title, explanation), same order on every screen.
CATEGORIES = (
    ("cat_ready", "#2e7d32", "Sauvegardés à l'identique",
     "Une copie exacte, octet pour octet, est sur vos disques et toutes les règles de "
     "sécurité sont remplies. Ils peuvent aller à la corbeille Google Photos."),
    ("cat_blocked", "#9e9d24", "Copie identique, mais gardés",
     "Une copie exacte existe sur vos disques, mais une règle bloque (par exemple pas de "
     "deuxième copie sur un autre disque, ou fichier ambigu). Ils restent dans Google Photos."),
    ("cat_review", "#ef6c00", "Ressemblants, à vérifier par vous",
     "Une photo semblable existe sur vos disques (même image réencodée, même date…) sans être "
     "identique. Rien n'est supprimé sans votre décision dans « Revue manuelle »."),
    ("cat_missing", "#c62828", "Absents de vos disques",
     "Aucune copie trouvée sur vos disques : ils restent dans Google Photos. Vous pouvez les "
     "importer dans votre bibliothèque depuis l'onglet Résultats."),
    ("cat_unchecked", "#1565c0", "Pas comparés",
     "Mode direct : aucune photo de vos disques n'a la même date, ils n'ont donc pas été "
     "téléchargés pour comparaison. Ils restent dans Google Photos."),
    ("cat_kept", "#757575", "Exclus ou protégés",
     "Hors des dates choisies, protégés ou exclus par vous : ils restent dans Google Photos."),
)
CATEGORY_TITLE = {k: t for k, _c, t, _e in CATEGORIES}
CATEGORY_COLOR = {k: c for k, c, _t, _e in CATEGORIES}


def qcolor(color: str) -> QColor:
    return QColor(COLOR_HEX.get(color, "#000000"))


def level_label(level: int) -> str:
    return {1: tr("Copie binaire exacte"), 2: tr("Contenu visuel identique"),
            3: tr("Correspondance probable"), 4: tr("Candidat (métadonnées)"),
            5: tr("Aucune correspondance")}.get(int(level), str(level))


def check_label(check: int) -> str:
    return {1: tr("Copie binaire exacte en bibliothèque permanente"),
            2: tr("Fichier local accessible"),
            3: tr("SHA-256 recalculé juste avant la suppression"),
            4: tr("Pas dans un dossier temporaire"),
            5: tr("Élément cloud identifié de façon unique"),
            6: tr("Élément cloud vérifié indépendamment"),
            7: tr("Aucune ambiguïté"), 8: tr("Métadonnées préservées"),
            9: tr("Politique de sauvegarde satisfaite")}.get(int(check), str(check))


def result_label(result: str) -> str:
    return {"pass": tr("réussi"), "fail": tr("échec"),
            "pending": tr("à faire au moment du nettoyage"),
            "unverified": tr("non vérifiable")}.get(result, result)


def backup_status(results: list[Any]) -> str:
    bad = {int(c) for c, r, _ in results if r in ("fail", "unverified") and int(c) in (1, 2, 4, 9)}
    if not bad:
        return tr("vérifiée")
    if 9 in bad and any(r == "unverified" for c, r, _ in results if int(c) == 9):
        return tr("non vérifiable")
    return tr("insuffisante")


def size_text(n: Any) -> str:
    try:
        return human_size(int(n)) if n else ""
    except (TypeError, ValueError):
        return ""


STAT_LABELS = (
    ("exported_photos", "Photos exportées"), ("exported_videos", "Vidéos exportées"),
    ("local_media", "Médias locaux indexés"), ("exact", "Copies binaires exactes"),
    ("visual", "Contenu visuel identique"), ("probable", "Correspondances probables"),
    ("candidates", "Candidats (métadonnées)"), ("missing", "Absents en local"),
    ("protected", "Protégés (gardés dans le cloud)"), ("ambiguous", "Ambigus"),
    ("backup_failed", "Échecs de vérification de sauvegarde"),
    ("cloud_identified", "Éléments cloud identifiés"),
    ("eligible", "Éligibles à la suppression"), ("manual_review", "Revue manuelle"),
    ("eligible_similar", "Dont photos quasi identiques (meilleure qualité en local)"),
    ("google_better", "Meilleure version sur Google (gardée)"),
)
