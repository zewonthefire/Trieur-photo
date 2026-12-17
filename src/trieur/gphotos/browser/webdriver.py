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
from functools import partial
from pathlib import Path
from typing import IO, Protocol

from trieur.gphotos.browser.driver import (
    DownloadedFile,
    DownloadInspector,
    DriverStop,
    GridEntry,
    LibraryListing,
    StopKind,
)
from trieur.gphotos.browser.selectors import (
    SETS,
    Sel,
    SelectorSet,
    canonical_item_url,
    item_id_from_url,
)

# (passed, check, detail) for the connection test shown to the user
Diagnosis = list[tuple[bool, str, str]]

# The grid loads lazily: a scroll that brings nothing new is retried a few times.
GRID_IDLE_ROUNDS = 4
ACCOUNT_WAIT_ROUNDS = 30
VIEWER_WAIT_ROUNDS = 20
GRID_MAX_ROUNDS = 200_000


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

    def dialog_buttons(self) -> list[str]:
        """Accessible names of the buttons inside the visible dialogs."""
        ...

    def click_dialog_button(self, name: str) -> None:
        """Click the one button of a visible dialog with exactly this name."""
        ...

    def download(self, trigger: Callable[[], None], target_dir: Path) -> Path: ...

    def wait(self, ms: int) -> None: ...

    def grid_items(self) -> list[tuple[str, str]]:
        """(link, accessible label) of every item tile currently rendered in the grid."""
        ...

    def scroll_grid(self) -> bool:
        """Scroll the grid down by about one screen; False when it can go no further."""
        ...

    def labels_with_email(self) -> list[str]:
        """Accessible labels of the page that contain an e-mail address (account menu)."""
        ...

    def language(self) -> str:
        """Language of the page (``<html lang>``), "" when unknown."""
        ...

    def button_names(self) -> list[str]:
        """Accessible names of the visible buttons (for the connection test report)."""
        ...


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


def _reader(path: Path) -> Callable[[], IO[bytes]]:
    def opener() -> IO[bytes]:
        return open(path, "rb")

    return opener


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

    def _adapt_language(self) -> None:
        """Pick the selector set of the language the page is actually shown in."""
        if self.page.count(self.sel.account_button) == 1:
            return
        for cand in SETS.values():
            if cand is not self.sel and self.page.count(cand.account_button) == 1:
                self.sel = cand
                return
        lang = (self.page.language() or "").split("-")[0].lower()
        if lang in SETS and SETS[lang] is not self.sel:
            self.sel = SETS[lang]

    def current_account(self) -> str:
        # the account menu is drawn after the page loads: wait up to ~15 s for it
        for _ in range(ACCOUNT_WAIT_ROUNDS):
            try:
                return self._read_account()
            except DriverStop as exc:
                if exc.kind != StopKind.UI_CHANGED or "introuvable" not in exc.detail:
                    raise
            self.page.wait(500)
        return self._read_account()

    def _read_account(self) -> str:
        self._guard()
        self._adapt_language()
        names: list[str] = []
        if self.page.count(self.sel.account_button) == 1:
            names.append(self.page.name_of(self.sel.account_button))
        names += self.page.labels_with_email()  # account menu labelled differently
        emails: list[str] = []
        for name in names:
            m = re.search(self.sel.account_email_re, name)
            if m:
                e = m.group("email").strip()
                if e.casefold() not in (x.casefold() for x in emails):
                    emails.append(e)
        if not emails:
            raise DriverStop(StopKind.UI_CHANGED, "bouton du compte introuvable")
        if len(emails) > 1 and self.page.count(self.sel.account_button) != 1:
            raise DriverStop(StopKind.UI_CHANGED,
                             f"plusieurs adresses sur la page : {', '.join(emails[:3])}")
        return emails[0]

    def conformity_check(self) -> list[str]:
        try:
            self._guard()
            self.current_account()
        except DriverStop as exc:
            return [str(exc)]
        return []

    def diagnose(self, open_one: bool = True) -> Diagnosis:
        """Read-only connection test: page, account, grid, one item opened and downloaded.

        Nothing is clicked except the download shortcut; the file is hashed and deleted.
        """
        from trieur.gphotos.gridlabel import parse_label

        out: Diagnosis = []
        try:
            self.page.goto(self.sel.library_url)
            self.page.wait(self.settle_ms * 2)
            self._guard()
            out.append((True, "Page Google Photos ouverte", self.page.url))
        except DriverStop as exc:
            out.append((False, "Page Google Photos ouverte", str(exc)))
            return out
        except Exception as exc:  # noqa: BLE001 - shown to the user
            out.append((False, "Page Google Photos ouverte", str(exc)[:200]))
            return out
        try:
            email = self.current_account()
            out.append((True, "Compte connecté", email))
        except DriverStop as exc:
            out.append((False, "Compte connecté", str(exc)))
        out.append((True, "Langue de l'interface reconnue", self.sel.lang))
        tiles = [(canonical_item_url(h), lbl) for h, lbl in self.page.grid_items()]
        tiles = [(u, lbl) for u, lbl in tiles if u]
        dated = [lbl for _u, lbl in tiles if parse_label(lbl).when is not None]
        detail = f"{len(tiles)} vignette(s), {len(dated)} avec une date lisible"
        if tiles:
            detail += f" ; exemple : « {tiles[0][1][:80]} »"
        out.append((bool(tiles), "Grille de photos lue", detail))
        if tiles and len(dated) < len(tiles):
            out.append((True, "Dates des vignettes",
                        "certaines dates sont illisibles : ces éléments seront téléchargés "
                        "pour vérification (plus lent, mais sans risque)"))
        if not (open_one and tiles):
            return out
        # a photo first: a video just uploaded may still be processing in Google Photos
        order = sorted(tiles, key=lambda t: parse_label(t[1]).video is True)[:3]
        url = ""
        failures: list[str] = []
        for cand, _label in order:
            try:
                self.open_item(cand)
                url = cand
                break
            except AlreadyInTrash:
                continue
            except DriverStop as exc:
                names = ", ".join(f"« {n[:40]} »" for n in self.page.button_names()[:40])
                failures.append(f"{cand} : {exc} Boutons vus sur la page : {names or 'aucun'}")
        if not url:
            out.append((False, "Visionneuse reconnue (boutons Infos et Supprimer)",
                        " | ".join(failures) or "aucun élément à ouvrir"))
            return out
        detail = url if not failures else f"{url} ({len(failures)} autre(s) élément(s) non " \
                                          f"reconnu(s) : {' | '.join(failures)})"
        out.append((True, "Visionneuse reconnue (boutons Infos et Supprimer)", detail))
        try:
            files = self.download_original(url)
            text = ", ".join(f"{f.name} ({f.size} octets, SHA-256 {f.sha256[:12]}…)"
                             for f in files)
            out.append((bool(files), "Téléchargement de l'original (effacé aussitôt)", text))
        except DriverStop as exc:
            out.append((False, "Téléchargement de l'original (effacé aussitôt)", str(exc)))
        return out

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
        # the viewer's buttons are drawn after the navigation: wait up to ~10 s for them
        for _ in range(VIEWER_WAIT_ROUNDS):
            if self.page.count(self.sel.restore_button) > 0:
                raise AlreadyInTrash(item)
            if self.page.count(self.sel.viewer_marker) >= 1 and \
                    self.page.count(self.sel.trash_button) == 1:
                return
            self.page.wait(500)
            self._guard()
        seen = ", ".join(self.page.button_names())[:200] or "aucun"
        if self.page.count(self.sel.viewer_marker) < 1:
            raise DriverStop(StopKind.UI_CHANGED,
                             f"visionneuse non reconnue (boutons vus : {seen})")
        raise DriverStop(StopKind.UI_CHANGED,
                         f"bouton de mise en corbeille non reconnu (boutons vus : {seen})")

    # -------------------------------------------------------------- library grid
    def list_library(self, should_stop: Callable[[], bool] | None = None,
                     on_progress: Callable[[int], None] | None = None,
                     known: frozenset[str] = frozenset(),
                     stop_after_known: int = 0) -> LibraryListing:
        """Read-only crawl of the grid: links and labels, never a click on an item.

        Quick crawl: with *stop_after_known*, the crawl stops once that many tiles in a
        row, in grid order, are already in *known* (the rest of the library is known)."""
        self.page.goto(self.sel.library_url)
        self.page.wait(self.settle_ms)
        self._guard()
        seen: dict[str, GridEntry] = {}
        idle = 0
        known_run = 0
        for _ in range(GRID_MAX_ROUNDS):
            if should_stop is not None and should_stop():
                return LibraryListing(list(seen.values()), complete=False)
            before = len(seen)
            for href, label in self.page.grid_items():
                url = canonical_item_url(href)
                if url and url not in seen:
                    seen[url] = GridEntry(url, label.strip())
                    known_run = known_run + 1 if url in known else 0
            if stop_after_known and known_run >= stop_after_known:
                if on_progress is not None:
                    on_progress(len(seen))
                return LibraryListing(list(seen.values()), complete=False, stopped_early=True)
            if on_progress is not None and len(seen) != before:
                on_progress(len(seen))
            moved = self.page.scroll_grid()
            self.page.wait(max(200, self.settle_ms // 2))
            self._guard()
            if len(seen) == before and not moved:
                idle += 1
                if idle >= GRID_IDLE_ROUNDS:
                    return LibraryListing(list(seen.values()), complete=True)
            else:
                idle = 0
        return LibraryListing(list(seen.values()), complete=False)

    def download_original(self, url: str, inspect: DownloadInspector | None = None,
                          ) -> list[DownloadedFile]:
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
                        name = info.filename.rsplit("/", 1)[-1]
                        h = hashlib.sha256()
                        with z.open(info) as f:
                            while True:
                                b = f.read(1 << 20)
                                if not b:
                                    break
                                h.update(b)
                        out.append(DownloadedFile(name, h.hexdigest(), info.file_size))
                        if inspect is not None:
                            inspect(name, partial(z.open, info))
            else:
                digest, size = _sha(path)
                out.append(DownloadedFile(path.name, digest, size))
                if inspect is not None:
                    inspect(path.name, _reader(path))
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
        # the confirmation is looked for inside the dialog only: the trash button of the
        # viewer behind it may carry the very same name
        names = self.page.dialog_buttons()
        pat = self.sel.trash_confirm.pattern()
        found = [n for n in names if pat.search(n.strip())]
        if len(found) != 1:
            raise DriverStop(StopKind.UI_CHANGED,
                             f"bouton de confirmation non reconnu (boutons de la boîte : "
                             f"{', '.join(names)[:150] or 'aucun'})")
        self.page.click_dialog_button(found[0])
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
