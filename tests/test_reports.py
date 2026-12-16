"""CSV / HTML reports, history persistence."""

from __future__ import annotations

import csv
from pathlib import Path

from tests.test_executor import no_exiftool, small_tree
from trieur.core.api import Engine
from trieur.core.models import Mode, RunState
from trieur.core.reports import CSV_COLUMNS


def read_csv(p: Path) -> list[list[str]]:
    with open(p, encoding="utf-8-sig", newline="") as f:
        return list(csv.reader(f, delimiter=";"))


def test_preview_and_execution_reports(tmp_path: Path) -> None:
    cfg = small_tree(tmp_path)
    weird = tmp_path / "src" / "d" / "IMG_20200101_100000 'q'; R&D, été.jpg"
    weird.parent.mkdir(parents=True)
    weird.write_bytes(b"alpha" * 50)  # duplicate: listed in the HTML duplicates table
    eng = Engine(tmp_path / "state", pool_factory=no_exiftool)  # type: ignore[arg-type]
    run, stats = eng.preview(cfg)
    rdir = eng.report_dir(run)
    rows = read_csv(rdir / "rapport.csv")
    assert tuple(rows[0]) == CSV_COLUMNS
    assert len(rows) - 1 == stats.total_files
    assert any(r[0] == str(weird) for r in rows[1:])
    html = (rdir / "rapport.html").read_text(encoding="utf-8")
    assert "R&D" not in html and "R&amp;D" in html
    assert "http://" not in html and "https://" not in html and "<script" not in html
    x = eng.execute(run, cfg, Mode.COPY)
    info = eng.run(x)
    assert info is not None
    rows = read_csv(Path(info.report_dir) / "rapport.csv")
    assert len(rows) - 1 == stats.total_files
    verified = [r for r in rows[1:] if r[CSV_COLUMNS.index("Vérification")] == "Vérifié (SHA-256)"]
    assert len(verified) == stats.to_transfer
    eng.close()


def test_history_persists(tmp_path: Path) -> None:
    cfg = small_tree(tmp_path)
    eng = Engine(tmp_path / "state", pool_factory=no_exiftool)  # type: ignore[arg-type]
    run, _ = eng.preview(cfg)
    x = eng.execute(run, cfg, Mode.MOVE)
    u = eng.undo(x)
    eng.close()
    eng2 = Engine(tmp_path / "state")
    hist = {r.run_id: r for r in eng2.history()}
    assert {run, x, u} <= set(hist)
    assert hist[x].mode == Mode.MOVE and hist[x].state == RunState.COMPLETED
    assert hist[u].parent_run == x
    eng2.close()


def test_csv_separator_option(tmp_path: Path) -> None:
    cfg = small_tree(tmp_path).copy(csv_separator=",", html_report=False)
    eng = Engine(tmp_path / "state", pool_factory=no_exiftool)  # type: ignore[arg-type]
    run, _ = eng.preview(cfg)
    rdir = eng.report_dir(run)
    with open(rdir / "rapport.csv", encoding="utf-8-sig", newline="") as f:
        header = next(csv.reader(f, delimiter=","))
    assert tuple(header) == CSV_COLUMNS
    assert not (rdir / "rapport.html").exists()
    eng.close()
