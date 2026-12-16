"""Write metadata into synthetic test files with ExifTool.

This module lives under ``tests/`` on purpose: the application itself can only
*read* metadata (see ``trieur.core.exiftool``), and nothing in ``src`` imports it.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path


def exiftool_path() -> str | None:
    from trieur.core.exiftool import ExifToolNotFound, locate_exiftool

    try:
        return locate_exiftool()
    except ExifToolNotFound:
        return shutil.which("exiftool")


def write_tags(path: Path, tags: dict[str, str]) -> None:
    exe = exiftool_path()
    if exe is None:
        raise RuntimeError("ExifTool is required to build tagged fixtures")
    lines = ["-q", "-q", "-overwrite_original", "-m", "-charset", "filename=utf8"]
    lines += [f"-{k}={v}" for k, v in tags.items()]
    lines.append(str(path))
    # Arguments through stdin in UTF-8 so that Unicode file names work on Windows too.
    subprocess.run([exe, "-@", "-"], input="\n".join(lines).encode("utf-8"), check=True,
                   capture_output=True, timeout=60)
