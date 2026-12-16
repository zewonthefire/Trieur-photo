"""Architecture rules of the Google Photos module."""

from __future__ import annotations

import ast
import re
from pathlib import Path

SRC = Path(__file__).resolve().parents[2] / "src" / "trieur"
GP = SRC / "gphotos"


def _imports(path: Path) -> list[str]:
    out = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            out += [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            out.append(node.module or "")
    return out


def test_no_qt_no_gui_no_fsops() -> None:
    for p in GP.rglob("*.py"):
        for mod in _imports(p):
            assert not mod.startswith(("PySide6", "trieur.gui", "trieur.cli")), (p, mod)
            assert not mod.endswith("fsops"), (p, mod)


def test_only_playwright_driver_imports_playwright() -> None:
    for p in GP.rglob("*.py"):
        uses = any(m.startswith("playwright") for m in _imports(p))
        assert not uses or p.name == "playwright_driver.py", p


def test_network_only_in_playwright_driver_and_localhost() -> None:
    for p in GP.rglob("*.py"):
        mods = _imports(p)
        net = [m for m in mods if m.startswith(("urllib", "http", "socket", "requests"))]
        if p.name == "playwright_driver.py":
            text = p.read_text(encoding="utf-8")
            assert "http://127.0.0.1:" in text
            assert not re.search(r"urlopen\(f?\"https?://(?!127\.0\.0\.1)", text)
        else:
            assert not net, (p, net)


def test_only_runner_calls_move_to_trash() -> None:
    for p in SRC.rglob("*.py"):
        text = p.read_text(encoding="utf-8")
        calls = re.findall(r"\.move_to_trash\(", text)
        rel = p.relative_to(SRC).as_posix()
        if rel in ("gphotos/cleanup/runner.py",):
            assert len(calls) == 1
        elif rel == "gphotos/browser/playwright_driver.py":
            assert "self.move_to_trash = d.move_to_trash" in text
        else:
            assert not calls, rel


def test_no_permanent_deletion_vocabulary_in_driver() -> None:
    banned = re.compile(r"vider|empty|définitiv|definitiv|permanent|emptyTrash|purge",
                        re.IGNORECASE)
    for p in (GP / "browser").glob("*.py"):
        text = p.read_text(encoding="utf-8")
        assert not banned.search(text), (p, banned.search(text))


def test_cloud_driver_interface_is_minimal() -> None:
    from trieur.gphotos.browser.driver import CloudDriver

    public = {n for n in dir(CloudDriver) if not n.startswith("_")}
    assert public == {"current_account", "conformity_check", "open_item", "download_original",
                      "move_to_trash", "is_in_trash", "open_trash", "close", "list_library",
                      "diagnose"}


def test_gui_uses_only_the_gphotos_api() -> None:
    gui = SRC / "gui"
    for p in gui.rglob("*.py"):
        for mod in _imports(p):
            if mod.startswith("trieur.gphotos"):
                assert mod in ("trieur.gphotos.api", "trieur.gphotos.models",
                               "trieur.gphotos.config"), (p, mod)


def test_cli_has_no_destructive_gphotos_command() -> None:
    text = (SRC / "cli.py").read_text(encoding="utf-8")
    assert "run_cleanup" not in text and "move_to_trash" not in text
