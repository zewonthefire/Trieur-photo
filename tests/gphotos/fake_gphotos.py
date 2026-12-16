"""Local Google Photos simulator: the minimal contract of the selector set.

``FakeGooglePhotos`` holds the cloud state; ``SimPage`` implements the driver's page
abstraction on top of it, so the real :class:`GooglePhotosDriver` runs unchanged.
Scenarios: expired session, changed interface, unexpected dialog, CAPTCHA, other
account, silent trash failure, different download, item not found.
"""

from __future__ import annotations

import re
import shutil
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from trieur.gphotos.browser.selectors import Sel, SelectorSet, item_id_from_url, selector_set
from trieur.gphotos.browser.webdriver import GooglePhotosDriver

HOST = "https://photos.google.com"


@dataclass
class FakeItem:
    data: bytes
    name: str = "IMG.jpg"
    trashed: bool = False


@dataclass
class FakeGooglePhotos:
    account: str = "test@example.com"
    lang: str = "fr"
    items: dict[str, FakeItem] = field(default_factory=dict)
    # scenarios
    session_expires_after: int | None = None  # number of navigations before expiry
    ui_changed: bool = False
    unexpected_dialog: bool = False
    captcha_after: int | None = None
    other_account: str | None = None
    silent_trash_failure: bool = False
    download_override: bytes | None = None
    forbidden_dialog_on_trash: bool = False
    trash_calls: list[str] = field(default_factory=list)
    navigations: int = 0
    crash_after_trash_click: bool = False

    @property
    def sel(self) -> SelectorSet:
        return selector_set(self.lang)


class SimCrash(Exception):
    """Simulates the application dying in the middle of a sequence."""


class SimPage:
    def __init__(self, fake: FakeGooglePhotos):
        self.f = fake
        self._url = HOST + "/"
        self._dialog: str | None = None

    @property
    def url(self) -> str:
        return self._url

    # rendering: what the page shows, as (role, accessible name) pairs + text
    def _elements(self) -> list[tuple[str, str]]:
        f = self.f
        if self._state() == "signin":
            return [("textbox", "Adresse e-mail ou téléphone" if f.lang == "fr"
                     else "Email or phone")]
        if self._state() == "challenge":
            return []
        email = f.other_account or f.account
        label = "Compte Google" if f.lang == "fr" else "Google Account"
        els = [("button", f"{label} : Test User ({email})")]
        item = self._item()
        if item is not None:
            if f.ui_changed:
                return els
            info = "Infos" if f.lang == "fr" else "Info"
            els.append(("button", info))
            if item.trashed:
                els.append(("button", "Restaurer" if f.lang == "fr" else "Restore"))
            else:
                els.append(("button", "Supprimer" if f.lang == "fr" else "Delete"))
        if self._dialog:
            els.append(("dialog", self._dialog))
            if "corbeille" in self._dialog or "trash" in self._dialog:
                els.append(("button", "Placer dans la corbeille" if f.lang == "fr"
                            else "Move to trash"))
        return els

    def _state(self) -> str:
        f = self.f
        if f.captcha_after is not None and f.navigations > f.captcha_after:
            return "challenge"
        if f.session_expires_after is not None and f.navigations > f.session_expires_after:
            return "signin"
        return "ok"

    def _item(self) -> FakeItem | None:
        iid = item_id_from_url(self._url)
        return self.f.items.get(iid) if iid else None

    def goto(self, url: str) -> None:
        self.f.navigations += 1
        self._dialog = None
        if self._state() == "signin":
            self._url = "https://accounts.google.com/signin"
            return
        if self._state() == "challenge":
            self._url = "https://accounts.google.com/challenge/recaptcha"
            return
        self._url = url
        if self.f.unexpected_dialog:
            self._dialog = "Nouveautés de Google Photos"

    def count(self, sel: Sel) -> int:
        pat = sel.pattern()
        return sum(1 for role, name in self._elements() if role == sel.role and pat.search(name))

    def name_of(self, sel: Sel) -> str:
        pat = sel.pattern()
        return next((n for r, n in self._elements() if r == sel.role and pat.search(n)), "")

    def click(self, sel: Sel) -> None:
        if self.count(sel) == 0:
            raise RuntimeError(f"no element {sel}")
        s = self.f.sel
        item = self._item()
        if sel == s.trash_button:
            self._dialog = ("Supprimer définitivement ?" if self.f.forbidden_dialog_on_trash
                            else ("Placer dans la corbeille ?" if self.f.lang == "fr"
                                  else "Move to trash?"))
        elif sel == s.trash_confirm:
            self._dialog = None
            iid = item_id_from_url(self._url)
            self.f.trash_calls.append(iid)
            if self.f.crash_after_trash_click:
                if item is not None:
                    item.trashed = True
                raise SimCrash
            if item is not None and not self.f.silent_trash_failure:
                item.trashed = True

    def press(self, keys: str) -> None:
        self._last_key = keys

    def body_text(self) -> str:
        if self._state() == "challenge":
            return "Validez votre identité" if self.f.lang == "fr" else "Verify it's you"
        iid = item_id_from_url(self._url)
        if iid and iid not in self.f.items:
            return "Impossible de trouver cette photo" if self.f.lang == "fr" else \
                "We can't find this photo"
        return "Google Photos"

    def dialogs(self) -> list[str]:
        return [self._dialog] if self._dialog else []

    def download(self, trigger: Callable[[], None], target_dir: Path) -> Path:
        trigger()
        item = self._item()
        if item is None:
            raise RuntimeError("nothing to download")
        p = target_dir / item.name
        p.write_bytes(self.f.download_override if self.f.download_override is not None
                      else item.data)
        return p

    def wait(self, ms: int) -> None:
        return None


def make_driver(fake: FakeGooglePhotos) -> GooglePhotosDriver:
    def temp() -> Path:
        return Path(tempfile.mkdtemp(prefix="fakegp-"))

    return GooglePhotosDriver(SimPage(fake), fake.sel, temp,
                              lambda d: shutil.rmtree(d, ignore_errors=True), settle_ms=0)


def item_key(url: str) -> str:
    m = re.search(r"/photo/([A-Za-z0-9_\-]+)", url)
    return m.group(1) if m else ""
