"""Google Photos logic of the CloudDriver, over a minimal page abstraction.

The page abstraction (:class:`Page`) is implemented by Playwright in production and by
a local simulator in the tests, so every stop condition is exercised without Google.
Only user actions are used: navigation, clicks, keyboard shortcuts and downloads.
"""

from __future__ import annotations

import hashlib
import re
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

from trieur.gphotos.browser.driver import DownloadedFile, DriverStop, StopKind
from trieur.gphotos.browser.selectors import Sel, SelectorSet, item_id_from_url


class AlreadyInTrash(Exception):
    """The item page shows the item as already sitting in the trash."""


class Page(Protocol):
    @property
    def url(self) -> str: ...

    def goto(self, url: str) -> None: ...

    def count(self, sel: Sel) -> int: ...

    def name_of(self, sel: Sel) -> str: ...

    def click(self, sel: Sel) -> None: ...

    def press(self, keys: str) -> None: ...

    def body_text(self) -> str: ...

    def dialogs(self) -> list[str]: ...

    def download(self, trigger: Callable[[], None], target_dir: Path) -> Path: ...

    def wait(self, ms: int) -> None: ...


def _sha(path: Path) -> tuple[str, int]:
    h = hashlib.sha256()
    n = 0
    with open(path, "rb") as f:
        while True:
            b = f.read(1 << 20)
            if not b:
                break
            h.update(b)
            n += len(b)
    return h.hexdigest(), n


class GooglePhotosDriver:
    def __init__(self, page: Page, selectors: SelectorSet,
                 temp_dir: Callable[[], Path], cleanup_dir: Callable[[Path], None],
                 settle_ms: int = 1500):
        self.page = page
        self.sel = selectors
        self._temp_dir = temp_dir
        self._cleanup = cleanup_dir
        self.settle_ms = settle_ms

    # -------------------------------------------------------------- guards
    def _guard(self) -> None:
        url = self.page.url
        text = self.page.body_text()
        low = text.casefold()
        if any(t.casefold() in low for t in self.sel.challenge_texts) or \
                "/challenge" in url or "recaptcha" in url:
            raise DriverStop(StopKind.SECURITY_CHALLENGE)
        if "accounts.google.com" in url or self.page.count(self.sel.signin_marker) > 0:
            raise DriverStop(StopKind.SESSION_EXPIRED)
        if not url.startswith(("https://" + self.sel.host, "http://127.0.0.1",
                               "http://localhost")):
            raise DriverStop(StopKind.UI_CHANGED, f"page inattendue : {url}")
        dialogs = self.page.dialogs()
        if dialogs:
            raise DriverStop(StopKind.UNEXPECTED_DIALOG, " | ".join(dialogs)[:200])

    def current_account(self) -> str:
        self._guard()
        if self.page.count(self.sel.account_button) != 1:
            raise DriverStop(StopKind.UI_CHANGED, "bouton du compte introuvable")
        name = self.page.name_of(self.sel.account_button)
        m = re.search(self.sel.account_email_re, name)
        if not m:
            raise DriverStop(StopKind.UI_CHANGED, "adresse du compte illisible")
        return m.group("email").strip()

    def conformity_check(self) -> list[str]:
        problems = []
        try:
            self._guard()
        except DriverStop as exc:
            return [str(exc)]
        if self.page.count(self.sel.account_button) != 1:
            problems.append("repère manquant : bouton du compte Google")
        return problems

    # -------------------------------------------------------------- item
    def _base(self, url: str) -> str:
        """Address of an item in the page's own origin (the simulator runs locally)."""
        return url

    def open_item(self, url: str) -> None:
        item = item_id_from_url(url)
        if not item:
            raise DriverStop(StopKind.ITEM_UNIDENTIFIED, "lien sans identifiant")
        self.page.goto(self._base(url))
        self.page.wait(self.settle_ms)
        self._guard()
        low = self.page.body_text().casefold()
        if any(t.casefold() in low for t in self.sel.not_found_texts):
            raise DriverStop(StopKind.ITEM_UNIDENTIFIED, "élément introuvable")
        if item not in self.page.url:
            raise DriverStop(StopKind.ITEM_UNIDENTIFIED, "redirection vers un autre élément")
        if self.page.count(self.sel.restore_button) > 0:
            raise AlreadyInTrash(item)
        if self.page.count(self.sel.viewer_marker) < 1:
            raise DriverStop(StopKind.UI_CHANGED, "visionneuse non reconnue")
        if self.page.count(self.sel.trash_button) != 1:
            raise DriverStop(StopKind.UI_CHANGED, "bouton de mise en corbeille non reconnu")

    def download_original(self, url: str) -> list[DownloadedFile]:
        self._guard()
        if item_id_from_url(url) not in self.page.url:
            raise DriverStop(StopKind.ITEM_UNIDENTIFIED, "l'élément n'est plus affiché")
        d = self._temp_dir()
        try:
            try:
                path = self.page.download(lambda: self.page.press(self.sel.download_shortcut), d)
            except DriverStop:
                raise
            except Exception as exc:
                raise DriverStop(StopKind.DOWNLOAD_FAILED, str(exc)[:200]) from exc
            self._guard()
            out: list[DownloadedFile] = []
            if zipfile.is_zipfile(path):
                with zipfile.ZipFile(path) as z:
                    for info in z.infolist():
                        if info.is_dir():
                            continue
                        h = hashlib.sha256()
                        with z.open(info) as f:
                            while True:
                                b = f.read(1 << 20)
                                if not b:
                                    break
                                h.update(b)
                        out.append(DownloadedFile(info.filename.rsplit("/", 1)[-1],
                                                  h.hexdigest(), info.file_size))
            else:
                digest, size = _sha(path)
                out.append(DownloadedFile(path.name, digest, size))
            return out
        finally:
            self._cleanup(d)

    def move_to_trash(self, url: str) -> None:
        self._guard()
        if item_id_from_url(url) not in self.page.url:
            raise DriverStop(StopKind.ITEM_UNIDENTIFIED, "l'élément n'est plus affiché")
        if self.page.count(self.sel.trash_button) != 1:
            raise DriverStop(StopKind.UI_CHANGED, "bouton de mise en corbeille non reconnu")
        self.page.click(self.sel.trash_button)
        self.page.wait(self.settle_ms)
        dialogs = self.page.dialogs()
        pat = self.sel.trash_dialog.pattern()
        if len(dialogs) != 1 or not pat.search(dialogs[0]):
            raise DriverStop(StopKind.UNEXPECTED_DIALOG,
                             " | ".join(dialogs)[:200] or "boîte de confirmation absente")
        if self.page.count(self.sel.trash_confirm) != 1:
            raise DriverStop(StopKind.UI_CHANGED, "bouton de confirmation non reconnu")
        self.page.click(self.sel.trash_confirm)
        self.page.wait(self.settle_ms)
        if self.page.dialogs():
            raise DriverStop(StopKind.UNEXPECTED_DIALOG, " | ".join(self.page.dialogs())[:200])

    def is_in_trash(self, url: str) -> bool | None:
        try:
            self.page.goto(self._base(url))
            self.page.wait(self.settle_ms)
            self._guard()
        except DriverStop:
            raise
        except Exception:  # noqa: BLE001 - unreadable state
            return None
        if item_id_from_url(url) not in self.page.url:
            return None
        if self.page.count(self.sel.restore_button) > 0:
            return True
        if self.page.count(self.sel.trash_button) == 1:
            return False
        return None

    def open_trash(self) -> None:
        self.page.goto(self.sel.trash_url)

    def close(self) -> None:
        return None
