"""Architecture rules: only fsops writes user files; core is Qt-free; no network."""

from __future__ import annotations

import ast
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src" / "trieur"

# Calls that create, rename or delete files.
FORBIDDEN_CALLS = {
    ("os", "remove"), ("os", "unlink"), ("os", "rename"), ("os", "replace"), ("os", "rmdir"),
    ("os", "mkdir"), ("os", "makedirs"), ("os", "link"), ("os", "symlink"), ("os", "removedirs"),
    ("os", "renames"), ("os", "truncate"), ("os", "utime"),
    ("shutil", "move"), ("shutil", "copy"), ("shutil", "copy2"), ("shutil", "copyfile"),
    ("shutil", "copytree"), ("shutil", "rmtree"), ("shutil", "copystat"),
}
FORBIDDEN_METHODS = {"unlink", "rmdir", "rename", "symlink_to", "hardlink_to", "touch"}
# Modules allowed to write in the application data folder (database, settings, reports).
APP_DATA_WRITERS = {"core/config.py", "core/store.py", "core/reports.py", "core/api.py",
                    "gui/app.py"}
# Google Photos module: settings, metadata archive, reports and browser profiles, all in
# the application data folder; staging.py alone creates and removes files, inside
# <data>/gphotos/staging only (guarded).
APP_DATA_WRITERS |= {"gphotos/config.py", "gphotos/importer.py", "gphotos/reports.py",
                     "gphotos/staging.py", "gphotos/browser/playwright_driver.py",
                     "gphotos/direct.py",
                     "gphotos/thumbs.py"}
ATOMIC_SAVES = {"core/config.py", "gphotos/config.py"}



def modules() -> list[Path]:
    return sorted(SRC.rglob("*.py"))


def rel(p: Path) -> str:
    return p.relative_to(SRC).as_posix()


def test_only_fsops_modifies_files() -> None:
    offenders = []
    for path in modules():
        r = rel(path)
        if r in ("core/fsops.py", "selftest.py", "gphotos/staging.py"):
            # selftest: its own TemporaryDirectory only; staging: guarded staging folder
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                f = node.func
                if r in ATOMIC_SAVES and (getattr(f.value, "id", ""), f.attr) == ("os", "replace"):
                    continue  # atomic save of config.json in the app data folder
                if isinstance(f.value, ast.Name) and (f.value.id, f.attr) in FORBIDDEN_CALLS:
                    offenders.append(f"{r}:{node.lineno} {f.value.id}.{f.attr}")
                elif f.attr in FORBIDDEN_METHODS or (
                        f.attr in ("mkdir", "write_text", "write_bytes")
                        and r not in APP_DATA_WRITERS):
                    offenders.append(f"{r}:{node.lineno} .{f.attr}()")
    assert not offenders, offenders


def test_no_replace_or_move_anywhere() -> None:
    for path in modules():
        text = path.read_text(encoding="utf-8")
        assert "shutil.move" not in text, rel(path)
        if rel(path) not in ("core/fsops.py",):
            assert "os.replace(" not in text or rel(path) in ATOMIC_SAVES, rel(path)


def test_writing_open_only_in_allowed_modules() -> None:
    allowed = APP_DATA_WRITERS | {"core/fsops.py", "core/reports.py", "selftest.py"}
    for path in modules():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) \
                    and node.func.id == "open" and len(node.args) > 1:
                mode = node.args[1]
                if isinstance(mode, ast.Constant) and isinstance(mode.value, str) \
                        and any(c in mode.value for c in "wax+"):
                    assert rel(path) in allowed, f"{rel(path)}:{node.lineno}"


def test_fsops_imported_only_by_executor_undo_and_cleanup() -> None:
    for path in modules():
        text = path.read_text(encoding="utf-8")
        if "fsops" in text and rel(path) not in ("core/fsops.py", "core/executor.py",
                                                  "core/undo.py", "core/cleanup.py"):
            tree = ast.parse(text)
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom | ast.Import):
                    names = [a.name for a in node.names]
                    assert "fsops" not in names and not (
                        isinstance(node, ast.ImportFrom) and (node.module or "").endswith("fsops")
                    ), rel(path)


def test_core_has_no_qt_and_no_network() -> None:
    banned = ("PySide6", "socket", "urllib", "http.client", "requests", "ftplib", "smtplib")
    for path in (SRC / "core").rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for a in node.names:
                    assert not a.name.startswith(banned), (rel(path), a.name)
            if isinstance(node, ast.ImportFrom):
                assert not (node.module or "").startswith(banned), (rel(path), node.module)


def test_gui_has_no_network() -> None:
    for path in (SRC / "gui").rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        for banned in ("QtNetwork", "QNetworkAccessManager", "urllib", "socket"):
            assert banned not in text, (rel(path), banned)
