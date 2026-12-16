"""The command line only analyses: no command can touch Google Photos."""

from __future__ import annotations

import ast
from pathlib import Path

from tests.gphotos.test_api_multi import world  # noqa: F401 - fixture
from trieur import cli

CLI = Path(cli.__file__)


def test_cli_has_no_cleanup_command() -> None:
    tree = ast.parse(CLI.read_text(encoding="utf-8"))
    names = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    names |= {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
    for forbidden in ("run_cleanup", "move_to_trash", "approve", "playwright_driver_factory",
                      "open_login_browser", "declare_manual_done", "CleanupRunner"):
        assert forbidden not in names, forbidden


def test_cli_analyze_status_audit(world, tmp_path: Path, capsys) -> None:  # type: ignore[no-untyped-def]  # noqa: F811
    _g, cfg, _acc = world
    conf = tmp_path / "gp.json"
    cfg.save(conf)
    base = ["--data-dir", str(tmp_path / "cli-state"), "--quiet", "--lang", "fr", "gphotos"]
    assert cli.main([*base, "import", "--gp-config", str(conf)]) == 0
    out = capsys.readouterr().out
    assert "anne@example.com" in out and "bob@example.com" in out
    assert cli.main([*base, "import", "--gp-config", str(conf)]) == 0
    assert "déjà importé" in capsys.readouterr().out
    assert cli.main([*base, "analyze", "--basic", "--gp-config", str(conf),
                     "--account", "anne@example.com"]) == 0
    out = capsys.readouterr().out
    assert "anne@example.com : simulation" in out and "bob@" not in out
    assert cli.main([*base, "status", "--gp-config", str(conf)]) == 0
    assert "approved=False" in capsys.readouterr().out
    assert cli.main([*base, "audit", "--gp-config", str(conf), "--out",
                     str(tmp_path / "a.csv")]) == 0
    assert (tmp_path / "a.csv").exists()
