"""Versioned selector sets for the Google Photos web interface, by interface language.

Each entry is an accessibility role and a regular expression on the accessible name.
They describe what a user sees; no private endpoint is ever used. A read-only
conformity check runs before each campaign: a missing landmark stops everything.

Version 1 is written from public knowledge of the interface and must be confirmed on
a test account (lot G12) before any real use.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

SELECTOR_SET_VERSION = 1


@dataclass(frozen=True)
class Sel:
    role: str
    name: str  # regular expression, case-insensitive

    def pattern(self) -> re.Pattern[str]:
        return re.compile(self.name, re.IGNORECASE)


@dataclass(frozen=True)
class SelectorSet:
    lang: str
    account_button: Sel
    account_email_re: str
    signin_marker: Sel
    challenge_texts: tuple[str, ...]
    not_found_texts: tuple[str, ...]
    viewer_marker: Sel  # present when one item is displayed
    download_shortcut: str
    download_button: Sel
    trash_button: Sel
    trash_dialog: Sel  # the only dialog accepted while trashing
    trash_confirm: Sel  # its confirmation button
    restore_button: Sel  # shown for an item that sits in the trash
    trash_url: str
    host: str = "photos.google.com"
    library_url: str = "https://photos.google.com/"  # the photo grid, newest first


_EMAIL = r"\(?(?P<email>[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,})\)?"

SETS: dict[str, SelectorSet] = {
    "fr": SelectorSet(
        lang="fr",
        account_button=Sel("button", r"^Compte Google\s*:"),
        account_email_re=_EMAIL,
        signin_marker=Sel("textbox", r"Adresse e-mail ou (numéro de )?téléphone"),
        challenge_texts=("Validez votre identité", "Confirmez que c'est bien vous",
                         "trafic inhabituel", "Je ne suis pas un robot",
                         "Validation en deux étapes"),
        not_found_texts=("Impossible de trouver", "n'est pas disponible",
                         "Une erreur s'est produite"),
        viewer_marker=Sel("button", r"^(Infos|Informations|Info)\b|infos|^Partager|^Retour"),
        download_shortcut="Shift+D",
        download_button=Sel("menuitem", r"^Télécharger"),
        trash_button=Sel("button", r"^(Supprimer|Placer dans la corbeille|Mettre à la corbeille)$"),
        trash_dialog=Sel("dialog", r"corbeille"),
        trash_confirm=Sel("button", r"^(Placer dans la corbeille|Mettre à la corbeille|"
                                    r"Déplacer vers la corbeille)$"),
        restore_button=Sel("button", r"^Restaurer$"),
        trash_url="https://photos.google.com/trash",
    ),
    "en": SelectorSet(
        lang="en",
        account_button=Sel("button", r"^Google Account\s*:"),
        account_email_re=_EMAIL,
        signin_marker=Sel("textbox", r"Email or phone"),
        challenge_texts=("Verify it's you", "Verify it’s you", "unusual traffic",
                         "I'm not a robot", "2-Step Verification"),
        not_found_texts=("can't find", "isn't available", "Something went wrong"),
        viewer_marker=Sel("button", r"^(Info|Open info)\b|info\b|^Share|^Back"),
        download_shortcut="Shift+D",
        download_button=Sel("menuitem", r"^Download"),
        trash_button=Sel("button", r"^(Delete|Move to trash|Move to bin)$"),
        trash_dialog=Sel("dialog", r"trash"),
        trash_confirm=Sel("button", r"^(Move to trash|Move to bin)$"),
        restore_button=Sel("button", r"^Restore$"),
        trash_url="https://photos.google.com/trash",
    ),
}


def selector_set(lang: str) -> SelectorSet:
    return SETS.get(lang, SETS["fr"])


def item_id_from_url(url: str) -> str:
    """``https://photos.google.com/photo/AF1Qip...`` -> ``AF1Qip...`` ("" when no id)."""
    m = re.search(r"/photo/([A-Za-z0-9_\-]+)", url)
    return m.group(1) if m else ""


def canonical_item_url(url: str) -> str:
    """One spelling per item (no ``/u/N/`` account prefix, no query): ``""`` when no id."""
    iid = item_id_from_url(url)
    return f"https://photos.google.com/photo/{iid}" if iid else ""
