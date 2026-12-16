"""The CloudDriver interface and the immediate-stop conditions.

The interface exposes exactly six operations. It has no operation that removes media
for good: the trash is the only destination, and the user keeps control of it.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol


class StopKind(StrEnum):
    UI_CHANGED = "ui_changed"
    SESSION_EXPIRED = "session_expired"
    ACCOUNT_CHANGED = "account_changed"
    UNEXPECTED_DIALOG = "unexpected_dialog"
    ITEM_UNIDENTIFIED = "item_unidentified"
    SECURITY_CHALLENGE = "security_challenge"
    DOWNLOAD_FAILED = "download_failed"
    LOCAL_CHANGED = "local_changed"
    VERIFICATION_FAILED = "verification_failed"
    UNCONFIRMED = "unconfirmed"
    UNAVAILABLE = "unavailable"


STOP_MESSAGES = {
    StopKind.UI_CHANGED: "L'interface de Google Photos a changé : arrêt immédiat.",
    StopKind.SESSION_EXPIRED: "La session Google a expiré : reconnectez-vous à la main.",
    StopKind.ACCOUNT_CHANGED: "Le compte Google actif n'est pas celui de la campagne.",
    StopKind.UNEXPECTED_DIALOG: "Une boîte de dialogue imprévue est apparue : arrêt immédiat.",
    StopKind.ITEM_UNIDENTIFIED: "L'élément cloud n'a pas pu être identifié de façon fiable.",
    StopKind.SECURITY_CHALLENGE: "Google demande une vérification de sécurité : la main "
                                 "revient à l'utilisateur.",
    StopKind.DOWNLOAD_FAILED: "Le téléchargement de l'original a échoué.",
    StopKind.LOCAL_CHANGED: "Une copie locale est manquante ou a changé.",
    StopKind.VERIFICATION_FAILED: "La vérification indépendante de l'élément cloud a échoué.",
    StopKind.UNCONFIRMED: "La mise en corbeille n'a pas pu être confirmée.",
    StopKind.UNAVAILABLE: "Le pilotage du navigateur est indisponible.",
}


class DriverStop(Exception):
    """An immediate-stop condition. The campaign stops; nothing is retried blindly."""

    def __init__(self, kind: StopKind, detail: str = ""):
        self.kind = kind
        self.detail = detail
        super().__init__(f"{STOP_MESSAGES[kind]} {detail}".strip())


@dataclass(frozen=True, slots=True)
class DownloadedFile:
    name: str
    sha256: str
    size: int


class CloudDriver(Protocol):
    def current_account(self) -> str:
        """E-mail address shown by the page; raises DriverStop when it cannot be read."""
        ...

    def conformity_check(self) -> list[str]:
        """Read-only check of the selector set on the current page; [] when compliant."""
        ...

    def open_item(self, url: str) -> None:
        """Show the item; raises DriverStop unless exactly that item is displayed."""
        ...

    def download_original(self, url: str) -> list[DownloadedFile]:
        """Download the stored original(s) of the open item and hash them."""
        ...

    def move_to_trash(self, url: str) -> None:
        """Ask for the trash through the user interface, with the one expected dialog."""
        ...

    def is_in_trash(self, url: str) -> bool | None:
        """True if the item is now in the trash, False if not, None if unreadable."""
        ...

    def open_trash(self) -> None: ...

    def close(self) -> None: ...
