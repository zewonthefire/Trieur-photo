"""Playwright adapter: the only module that imports Playwright, on demand.

The browser is the Edge or Chrome already installed, started normally on a profile
dedicated to the application (one per Google account). The user signs in by hand in
that window; the application never asks for, stores or logs a password, and never
hides or works around anything. Only then does the driver attach to the browser
through its local debugging port (127.0.0.1 only) and open its own tab.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

from trieur.core.config import data_dir
from trieur.gphotos import staging
from trieur.gphotos.browser.driver import DriverStop, StopKind
from trieur.gphotos.browser.selectors import Sel, selector_set
from trieur.gphotos.browser.webdriver import GooglePhotosDriver


def playwright_available() -> bool:
    try:
        import playwright.sync_api  # noqa: F401
    except ImportError:
        return False
    return True


def browser_executable(channel: str) -> str | None:
    """Path of the installed Edge or Chrome."""
    candidates: list[str] = []
    pf = [os.environ.get(v, "") for v in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA")]
    if channel == "msedge":
        candidates += [os.path.join(p, "Microsoft", "Edge", "Application", "msedge.exe")
                       for p in pf if p]
        candidates += [shutil.which("msedge") or "", shutil.which("microsoft-edge") or ""]
    else:
        candidates += [os.path.join(p, "Google", "Chrome", "Application", "chrome.exe")
                       for p in pf if p]
        candidates += [shutil.which("google-chrome") or "", shutil.which("chrome") or ""]
    return next((c for c in candidates if c and os.path.isfile(c)), None)


def profile_dir(account_key: str) -> Path:
    return data_dir() / "gphotos" / "profiles" / account_key


def launch_for_login(channel: str, account_key: str, port: int) -> subprocess.Popen[bytes]:
    """Start the installed browser normally, on the dedicated profile, for a manual login."""
    exe = browser_executable(channel)
    if exe is None:
        raise DriverStop(StopKind.UNAVAILABLE, "Edge ou Chrome introuvable sur ce poste")
    prof = profile_dir(account_key)
    prof.mkdir(parents=True, exist_ok=True)
    return subprocess.Popen(
        [exe, f"--user-data-dir={prof}", f"--remote-debugging-port={port}",
         "--remote-debugging-address=127.0.0.1", "--no-first-run",
         "https://photos.google.com/"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def debugging_ready(port: int, timeout_s: float = 2.0) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version",
                                    timeout=timeout_s) as r:
            return bool(json.loads(r.read().decode("utf-8")).get("Browser"))
    except (OSError, ValueError):
        return False


# Scrolls the tallest scrollable element (the photo grid) by most of its height.
_SCROLL_JS = """() => {
  const all = Array.from(document.querySelectorAll('div, main, c-wiz'));
  const boxes = all.filter(e => e.scrollHeight > e.clientHeight + 50 &&
      ['auto', 'scroll'].includes(getComputedStyle(e).overflowY));
  boxes.sort((a, b) => b.clientHeight - a.clientHeight);
  const box = boxes[0] || document.scrollingElement;
  const before = box.scrollTop;
  box.scrollTop = before + Math.max(200, box.clientHeight * 0.8);
  return box.scrollTop > before;
}"""


class PlaywrightPage:
    def __init__(self, page: Any):
        self._p = page

    @property
    def url(self) -> str:
        return str(self._p.url)

    def _loc(self, sel: Sel) -> Any:
        return self._p.get_by_role(sel.role, name=re.compile(sel.name, re.IGNORECASE))

    def goto(self, url: str) -> None:
        self._p.goto(url, wait_until="domcontentloaded", timeout=60000)

    def count(self, sel: Sel) -> int:
        return int(self._loc(sel).count())

    def name_of(self, sel: Sel) -> str:
        loc = self._loc(sel).first
        return str(loc.get_attribute("aria-label") or loc.inner_text() or "")

    def click(self, sel: Sel) -> None:
        self._loc(sel).first.click(timeout=15000)

    def press(self, keys: str) -> None:
        self._p.keyboard.press(keys)

    def body_text(self) -> str:
        try:
            return str(self._p.inner_text("body", timeout=15000))
        except Exception:  # noqa: BLE001 - page still loading: no text yet
            return ""

    def dialogs(self) -> list[str]:
        out = []
        loc = self._p.get_by_role("dialog")
        for i in range(loc.count()):
            d = loc.nth(i)
            if not d.is_visible():
                continue
            out.append(str(d.get_attribute("aria-label") or d.inner_text()[:200] or "?"))
        return out

    def download(self, trigger: Callable[[], None], target_dir: Path) -> Path:
        with self._p.expect_download(timeout=120000) as info:
            trigger()
        dl = info.value
        target = target_dir / (dl.suggested_filename or "original")
        dl.save_as(str(target))
        return target

    def wait(self, ms: int) -> None:
        self._p.wait_for_timeout(ms)

    def grid_items(self) -> list[tuple[str, str]]:
        try:
            raw = self._p.eval_on_selector_all(
                'a[href*="/photo/"]',
                "els => els.map(e => [e.href, e.getAttribute('aria-label') || ''])")
        except Exception:  # noqa: BLE001 - grid re-rendering: read again next round
            return []
        return [(str(h), str(lbl)) for h, lbl in raw]

    def labels_with_email(self) -> list[str]:
        try:
            raw = self._p.eval_on_selector_all(
                '[aria-label*="@"]', "els => els.map(e => e.getAttribute('aria-label'))")
        except Exception:  # noqa: BLE001 - page re-rendering
            return []
        return [str(x) for x in raw if x][:20]

    def button_names(self) -> list[str]:
        try:
            raw = self._p.eval_on_selector_all(
                'button, [role="button"]',
                "els => els.filter(e => e.offsetParent !== null).map(e => "
                "(e.getAttribute('aria-label') || e.innerText || '').trim()).filter(t => t)")
        except Exception:  # noqa: BLE001 - page re-rendering
            return []
        return list(dict.fromkeys(str(x) for x in raw))

    def language(self) -> str:
        try:
            return str(self._p.evaluate("() => document.documentElement.lang || ''"))
        except Exception:  # noqa: BLE001 - page re-rendering
            return ""

    def scroll_grid(self) -> bool:
        try:
            return bool(self._p.evaluate(_SCROLL_JS))
        except Exception:  # noqa: BLE001 - fall back on the keyboard
            self._p.keyboard.press("PageDown")
            return True


class PlaywrightSession:
    """Attaches to the browser started by :func:`launch_for_login`; opens its own tab."""

    def __init__(self, port: int, lang: str = "fr"):
        if not playwright_available():
            raise DriverStop(StopKind.UNAVAILABLE, "Playwright n'est pas installé")
        if not debugging_ready(port):
            raise DriverStop(StopKind.UNAVAILABLE,
                             "navigateur non démarré : ouvrez-le et connectez-vous d'abord")
        from playwright.sync_api import sync_playwright

        self._pw = sync_playwright().start()
        try:
            self._browser = self._pw.chromium.connect_over_cdp(f"http://127.0.0.1:{port}")
            contexts = self._browser.contexts
            if not contexts:
                raise DriverStop(StopKind.UNAVAILABLE, "aucune fenêtre de navigateur")
            self._page = contexts[0].new_page()
        except Exception:
            self._pw.stop()
            raise
        self._page.goto("https://photos.google.com/", wait_until="domcontentloaded")
        time.sleep(2)
        self.driver = GooglePhotosDriver(PlaywrightPage(self._page), selector_set(lang),
                                         staging.new_dir, staging.remove_tree)

    def close(self) -> None:
        try:
            self._page.close()
        finally:
            self._pw.stop()  # detaches; the user's browser window stays open


class SessionDriver:
    """CloudDriver bound to one attached browser session."""

    def __init__(self, port: int, lang: str = "fr"):
        self._session = PlaywrightSession(port, lang)
        d = self._session.driver
        self.current_account = d.current_account
        self.conformity_check = d.conformity_check
        self.open_item = d.open_item
        self.download_original = d.download_original
        self.list_library = d.list_library
        self.diagnose = d.diagnose
        self.move_to_trash = d.move_to_trash
        self.is_in_trash = d.is_in_trash
        self.open_trash = d.open_trash

    def close(self) -> None:
        self._session.close()
