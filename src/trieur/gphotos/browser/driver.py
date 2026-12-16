"""The CloudDriver interface and the immediate-stop conditions.

The interface exposes a handful of operations. It has no operation that removes media
for good: the trash is the only destination, and the user keeps control of it.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import IO, Protocol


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


@dataclass(frozen=True, slots=True)
class GridEntry:
    """One tile of the library grid: the item's link and its accessible label."""

    url: str
    label: str


@dataclass
class LibraryListing:
    entries: list[GridEntry]
    complete: bool  # True when the end of the grid was reached
    stopped_early: bool = False  # quick crawl: stopped on a long run of known items


# inspect(name, opener): opener() gives a fresh binary stream on the downloaded file.
DownloadInspector = Callable[[str, Callable[[], IO[bytes]]], None]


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

    def download_original(self, url: str, inspect: DownloadInspector | None = None,
                          ) -> list[DownloadedFile]:
        """Download the stored original(s) of the open item and hash them.

        *inspect(name, opener)* may read each downloaded file before it is deleted.
        """
        ...

    def list_library(self, should_stop: Callable[[], bool] | None = None,
                     on_progress: Callable[[int], None] | None = None,
                     known: frozenset[str] = frozenset(),
                     stop_after_known: int = 0) -> LibraryListing:
        """Scroll the library grid from top to bottom and collect every tile (read-only).

        With *stop_after_known*, stop once that many tiles in a row are in *known*."""
        ...

    def move_to_trash(self, url: str) -> None:
        """Ask for the trash through the user interface, with the one expected dialog."""
        ...

    def is_in_trash(self, url: str) -> bool | None:
        """True if the item is now in the trash, False if not, None if unreadable."""
        ...

    def open_trash(self) -> None: ...

    def diagnose(self, open_one: bool = True) -> list[tuple[bool, str, str]]:
        """Read-only connection test, one line per check (passed, check, detail)."""
        ...

    def close(self) -> None: ...
