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
import zipfile
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from trieur.gphotos.browser.selectors import Sel, SelectorSet, item_id_from_url, selector_set
from trieur.gphotos.browser.webdriver import GooglePhotosDriver

HOST = "https://photos.google.com"


FR_MONTHS = ("janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.",
             "oct.", "nov.", "déc.")
EN_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov",
             "Dec")


@dataclass
class FakeItem:
    data: bytes
    name: str = "IMG.jpg"
    trashed: bool = False
    taken: datetime | None = None
    video: bool = False
    companions: dict[str, bytes] = field(default_factory=dict)  # downloaded as one ZIP
    label: str | None = None  # overrides the generated grid label

    def grid_label(self, lang: str) -> str:
        if self.label is not None:
            return self.label
        t = self.taken
        if lang == "fr":
            kind = "Vidéo" if self.video else "Photo"
            when = (f"{t.day} {FR_MONTHS[t.month - 1]} {t.year} {t:%H:%M:%S}" if t else "")
            return f"{kind} - Paysage - {when}".strip(" -")
        kind = "Video" if self.video else "Photo"
        if t is None:
            return kind
        hour = t.hour % 12 or 12
        ampm = "PM" if t.hour >= 12 else "AM"
        return (f"{kind} - Landscape - {EN_MONTHS[t.month - 1]} {t.day}, {t.year}, "
                f"{hour}:{t:%M:%S} {ampm}")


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
    trash_label: str = ""  # name of the viewer's trash button ("" = Supprimer / Delete)
    trash_calls: list[str] = field(default_factory=list)
    navigations: int = 0
    crash_after_trash_click: bool = False
    plain_account_label: bool = False  # account menu without the "Compte Google :" prefix
    grid_page: int = 3  # tiles rendered per screen of the library grid
    grid_scrolls: int = 0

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
        self._scroll = 0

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
        els = [("link", f"Test User\n{email}") if f.plain_account_label
               else ("button", f"{label} : Test User ({email})")]
        item = self._item()
        if item is not None:
            if f.ui_changed:
                return els
            info = "Infos" if f.lang == "fr" else "Info"
            els.append(("button", info))
            if item.trashed:
                els.append(("button", "Restaurer" if f.lang == "fr" else "Restore"))
            else:
                els.append(("button", f.trash_label or
                            ("Supprimer" if f.lang == "fr" else "Delete")))
        if self._dialog:
            els.append(("dialog", self._dialog))
            els += [("button", n) for n in self.dialog_buttons()]
        return els

    def dialog_buttons(self) -> list[str]:
        if not self._dialog:
            return []
        fr = self.f.lang == "fr"
        if "corbeille" in self._dialog or "trash" in self._dialog:
            return ["Annuler" if fr else "Cancel",
                    "Placer dans la corbeille" if fr else "Move to trash"]
        return ["Annuler" if fr else "Cancel", "Supprimer" if fr else "Delete"]

    def click_dialog_button(self, name: str) -> None:
        if name not in self.dialog_buttons():
            raise RuntimeError(f"no dialog button {name}")
        if self.f.sel.trash_confirm.pattern().search(name):
            self._confirm_trash()
        else:
            self._dialog = None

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
        self._scroll = 0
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
        if sel == s.trash_button:
            self._dialog = ("Supprimer définitivement ?" if self.f.forbidden_dialog_on_trash
                            else ("Placer dans la corbeille ?" if self.f.lang == "fr"
                                  else "Move to trash?"))
        elif sel == s.trash_confirm:
            self._confirm_trash()

    def _confirm_trash(self) -> None:
        item = self._item()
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
        data = self.f.download_override if self.f.download_override is not None else item.data
        if item.companions:
            p = target_dir / (item.name.rsplit(".", 1)[0] + ".zip")
            with zipfile.ZipFile(p, "w") as z:
                z.writestr(item.name, data)
                for name, extra in item.companions.items():
                    z.writestr(name, extra)
            return p
        p = target_dir / item.name
        p.write_bytes(data)
        return p

    def labels_with_email(self) -> list[str]:
        return [n for _r, n in self._elements() if "@" in n]

    def button_names(self) -> list[str]:
        return [n for r, n in self._elements() if r == "button"]

    def language(self) -> str:
        return "" if self._state() != "ok" else self.f.lang

    # library grid
    def _grid(self) -> list[tuple[str, FakeItem]]:
        if self._state() != "ok" or self._url.rstrip("/") != HOST:
            return []
        return [(k, it) for k, it in self.f.items.items() if not it.trashed]

    def grid_items(self) -> list[tuple[str, str]]:
        grid = self._grid()
        window = grid[self._scroll : self._scroll + 2 * self.f.grid_page]
        return [(f"./photo/{k}", it.grid_label(self.f.lang)) for k, it in window]

    def scroll_grid(self) -> bool:
        self.f.grid_scrolls += 1
        if self._scroll + self.f.grid_page < len(self._grid()):
            self._scroll += self.f.grid_page
            return True
        return False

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
