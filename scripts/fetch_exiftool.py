"""Download the pinned Windows ExifTool, verify its SHA-256, install it in resources/.

    python scripts/fetch_exiftool.py [--zip path/to/exiftool-13.68_64.zip]

Result: resources/exiftool/exiftool.exe (+ exiftool_files/), used by the app and
bundled by PyInstaller. The checksum is the one published for this file.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import shutil
import sys
import urllib.request
import zipfile
from pathlib import Path

VERSION = "13.68"
ZIP_NAME = f"exiftool-{VERSION}_64.zip"
SHA256 = "5a8826d52ecbf52147ad97326b00b35e00168b83fa068931f11be3984295b7bf"
URLS = (
    f"https://exiftool.org/{ZIP_NAME}",
    f"https://downloads.sourceforge.net/project/exiftool/{ZIP_NAME}",
)
DEST = Path(__file__).resolve().parents[1] / "resources" / "exiftool"


def download() -> bytes:
    last: Exception | None = None
    for url in URLS:
        try:
            with urllib.request.urlopen(url, timeout=120) as r:  # noqa: S310 - fixed URLs
                data: bytes = r.read()
            if hashlib.sha256(data).hexdigest() == SHA256:
                return data
            last = RuntimeError(f"bad checksum from {url}")
        except OSError as exc:
            last = exc
    raise SystemExit(f"Téléchargement d'ExifTool impossible : {last}")


def install(data: bytes, dest: Path = DEST) -> Path:
    digest = hashlib.sha256(data).hexdigest()
    if digest != SHA256:
        raise SystemExit(f"SHA-256 inattendu : {digest}")
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    root = f"exiftool-{VERSION}_64/"
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for info in z.infolist():
            if not info.filename.startswith(root) or info.is_dir():
                continue
            rel = info.filename[len(root):]
            if rel == "exiftool(-k).exe":
                rel = "exiftool.exe"
            target = dest / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(z.read(info))
    (dest / "VERSION").write_text(f"{VERSION}\n{SHA256}\n", encoding="utf-8")
    if not (dest / "exiftool.exe").exists():
        raise SystemExit("exiftool.exe absent de l'archive")
    return dest


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--zip", help="archive already downloaded")
    args = ap.parse_args()
    data = Path(args.zip).read_bytes() if args.zip else download()
    out = install(data)
    print(f"ExifTool {VERSION} installé dans {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
