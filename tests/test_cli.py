"""Command line: the full scenario preview → copy → preview → move → undo."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.conftest import make_config, needs_exiftool
from tests.datasets.builder import snapshot_tree
from trieur.cli import main


def _args(root: Path) -> list[str]:
    return ["--source", str(root / "src"), "--dest", str(root / "dst"),
            "--exclude", str(root / "src" / "excluded"), "--pattern", "*cache*"]


def _last_run(data: Path, mode: str) -> str:
    from trieur.core.api import Engine

    e = Engine(data)
    try:
        return next(r.run_id for r in e.history() if r.mode.value == mode)
    finally:
        e.close()


@needs_exiftool
def test_cli_scenario(standard: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    data = tmp_path / "cli-data"
    base = ["--data-dir", str(data), "--quiet"]
    src_before = snapshot_tree(standard / "src")
    assert main([*base, "scan", *_args(standard)]) == 0
    assert main([*base, "preview", *_args(standard)]) == 0
    out = capsys.readouterr().out
    assert "Fichiers trouvés" in out
    preview = _last_run(data, "dry_run")
    assert main([*base, "execute", preview, "--mode", "copy"]) == 3  # needs --yes
    assert main([*base, "execute", preview, "--mode", "copy", "--yes"]) == 0
    assert snapshot_tree(standard / "src") == src_before
    assert main([*base, "preview", *_args(standard)]) == 0
    assert "À transférer                     0" in capsys.readouterr().out
    # move into a fresh destination, then undo
    fresh = ["--source", str(standard / "src"), "--dest", str(tmp_path / "moved"),
             "--exclude", str(standard / "src" / "excluded"), "--pattern", "*cache*"]
    assert main([*base, "preview", *fresh]) == 0
    preview2 = _last_run(data, "dry_run")
    assert main([*base, "execute", preview2, "--mode", "move", "--yes"]) == 0
    move = _last_run(data, "move")
    assert main([*base, "undo", move, "--yes"]) == 0
    after = snapshot_tree(standard / "src")
    assert {k: v[2] for k, v in after.items()} == {k: v[2] for k, v in src_before.items()}
    assert main([*base, "history"]) == 0
    assert main([*base, "report", move]) == 0
    _ = make_config


def test_cli_invalid_config(tmp_path: Path) -> None:
    code = main(["--data-dir", str(tmp_path / "d"), "--quiet", "preview", "--source",
                 str(tmp_path / "missing"), "--dest", str(tmp_path / "out")])
    assert code == 2


def test_cli_help_without_command(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([]) == 2


def test_cli_cleanup_lists_then_removes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from trieur.cli import main

    (tmp_path / "src" / "old" / "empty").mkdir(parents=True)
    (tmp_path / "src" / "old" / "Thumbs.db").write_bytes(b"x")
    args = ["--data-dir", str(tmp_path / "data"), "--lang", "en", "cleanup",
            "--source", str(tmp_path / "src"), "--dest", str(tmp_path / "dst")]
    assert main(args) == 0
    out = capsys.readouterr()
    assert "2 empty folder(s)" in out.err and (tmp_path / "src" / "old").exists()
    assert main([*args, "--yes"]) == 0
    assert not (tmp_path / "src" / "old").exists() and (tmp_path / "src").exists()
