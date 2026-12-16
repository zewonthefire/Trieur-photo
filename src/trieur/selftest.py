"""Built-in self-test (``TrieurPhoto.exe --self-test``).

Builds a tiny synthetic collection in a temporary folder, then runs a preview, a
copy, a move and an undo, and checks that no byte was lost. Returns 0 on success.
It never touches the user's folders. A second part checks the Google Photos module offline.
"""

from __future__ import annotations

import base64
import hashlib
import os
import sys
import tempfile
import time
from collections.abc import Callable
from pathlib import Path

TINY_JPEG = base64.b64decode(
    "/9j/4QDORXhpZgAATU0AKgAAAAgABgEPAAIAAAAJAAAAVgEaAAUAAAABAAAAYAEbAAUAAAABAAAAaAEoAAMAAAABAAIAAAITAAMAAAABAAEAAIdpAAQAAAABAAAAcAAAAABTZWxmdGVzdAAAAAAASAAAAAEAAABIAAAAAQAFkAAABwAAAAQwMjMykAMAAgAAABQAAACykQEABwAAAAQBAgMAoAAABwAAAAQwMTAwoAEAAwAAAAH//wAAAAAAADIwMjE6MDY6MTUgMTA6MjA6MzAA/9sAQwAQCwwODAoQDg0OEhEQExgoGhgWFhgxIyUdKDozPTw5Mzg3QEhcTkBEV0U3OFBtUVdfYmdoZz5NcXlwZHhcZWdj/9sAQwEREhIYFRgvGhovY0I4QmNjY2NjY2NjY2NjY2NjY2NjY2NjY2NjY2NjY2NjY2NjY2NjY2NjY2NjY2NjY2NjY2Nj/8AAEQgACAAIAwEiAAIRAQMRAf/EAB8AAAEFAQEBAQEBAAAAAAAAAAABAgMEBQYHCAkKC//EALUQAAIBAwMCBAMFBQQEAAABfQECAwAEEQUSITFBBhNRYQcicRQygZGhCCNCscEVUtHwJDNicoIJChYXGBkaJSYnKCkqNDU2Nzg5OkNERUZHSElKU1RVVldYWVpjZGVmZ2hpanN0dXZ3eHl6g4SFhoeIiYqSk5SVlpeYmZqio6Slpqeoqaqys7S1tre4ubrCw8TFxsfIycrS09TV1tfY2drh4uPk5ebn6Onq8fLz9PX29/j5+v/EAB8BAAMBAQEBAQEBAQEAAAAAAAABAgMEBQYHCAkKC//EALURAAIBAgQEAwQHBQQEAAECdwABAgMRBAUhMQYSQVEHYXETIjKBCBRCkaGxwQkjM1LwFWJy0QoWJDThJfEXGBkaJicoKSo1Njc4OTpDREVGR0hJSlNUVVZXWFlaY2RlZmdoaWpzdHV2d3h5eoKDhIWGh4iJipKTlJWWl5iZmqKjpKWmp6ipqrKztLW2t7i5usLDxMXGx8jJytLT1NXW19jZ2uLj5OXm5+jp6vLz9PX29/j5+v/aAAwDAQACEQMRAD8A4iiiirIP/9k="
)


def _snapshot(root: Path) -> dict[str, str]:
    out = {}
    for p in sorted(root.rglob("*")):
        if p.is_file():
            out[str(p.relative_to(root))] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


def _build(src: Path) -> None:
    (src / "camera").mkdir(parents=True)
    (src / "phone").mkdir(parents=True)
    (src / "camera" / "DSC_0001.jpg").write_bytes(TINY_JPEG)
    (src / "phone" / "DSC_0001.jpg").write_bytes(TINY_JPEG)  # exact duplicate
    (src / "phone" / "IMG_20230704_101500.jpg").write_bytes(TINY_JPEG + b"\x00")
    (src / "phone" / "VID_20220101_120000.mp4").write_bytes(b"not really a video")
    (src / "phone" / "Ünïcødé 写真.jpg").write_bytes(TINY_JPEG + b"\x01")
    old = time.mktime((2019, 5, 1, 12, 0, 0, 0, 0, -1))
    os.utime(src / "phone" / "Ünïcødé 写真.jpg", (old, old))


def run_self_test(verbose: bool = True) -> int:
    from trieur.core.api import Engine
    from trieur.core.config import Config
    from trieur.core.models import Mode

    def say(msg: str) -> None:
        if verbose:
            print(msg, flush=True)

    with tempfile.TemporaryDirectory(prefix="trieur-selftest-") as tmp:
        root = Path(tmp)
        src, dst = root / "source", root / "destination"
        _build(src)
        before = _snapshot(src)
        engine = Engine(root / "state")
        try:
            cfg = Config(sources=[str(src)], destination=str(dst), free_space_margin_bytes=0)
            run, stats = engine.preview(cfg)
            say(f"Aperçu : {stats.total_files} fichiers, {stats.duplicates} doublon(s)")
            if dst.exists() or _snapshot(src) != before:
                say("ÉCHEC : l'aperçu a modifié le disque")
                return 1
            if stats.total_files != 5 or stats.duplicates != 1 or stats.exif_dated < 1:
                say(f"ÉCHEC : indicateurs inattendus {stats}")
                return 1
            copy_run = engine.execute(run, cfg, Mode.COPY)
            info = engine.run(copy_run)
            say(f"Copie : {info.state.value if info else '?'}")
            copied = _snapshot(dst)
            if len(copied) != 4 or _snapshot(src) != before:
                say(f"ÉCHEC : copie inattendue {sorted(copied)}")
                return 1
            if not any(k.replace(os.sep, "/").startswith("2021/06/") for k in copied):
                say("ÉCHEC : date EXIF non utilisée")
                return 1
            _run2, stats2 = engine.preview(cfg)
            if stats2.to_transfer != 0:
                say("ÉCHEC : la seconde passe n'est pas idempotente")
                return 1
            import shutil

            shutil.rmtree(dst)
            run3, _ = engine.preview(cfg)
            move_run = engine.execute(run3, cfg, Mode.MOVE)
            say(f"Déplacement : {engine.run(move_run).state.value}")  # type: ignore[union-attr]
            undo_run = engine.undo(move_run)
            say(f"Annulation : {engine.run(undo_run).state.value}")  # type: ignore[union-attr]
            if _snapshot(src) != before:
                say("ÉCHEC : l'annulation n'a pas restauré la source")
                return 1
        except Exception as exc:  # noqa: BLE001 - report any failure as exit code
            say(f"ÉCHEC : {type(exc).__name__}: {exc}")
            return 1
        finally:
            engine.close()
    if _gphotos_self_test(say) != 0:
        return 1
    say("Auto-test réussi.")
    return 0


def _gphotos_self_test(say: Callable[[str], None]) -> int:
    """Google Photos module: decoders, perceptual hashes, Takeout import, matching and a
    dry run, all offline on generated files. Nothing reaches Google."""
    import io
    import json
    import zipfile

    with tempfile.TemporaryDirectory(prefix="trieur-selftest-gp-") as tmp:
        root = Path(tmp)
        old = os.environ.get("TRIEUR_DATA_DIR")
        os.environ["TRIEUR_DATA_DIR"] = str(root / "appdata")
        engine = None
        try:
            import pillow_heif  # noqa: F401 - bundled HEIF decoder
            from PIL import Image

            from trieur.core.api import Engine
            from trieur.gphotos.api import GPhotosEngine
            from trieur.gphotos.browser.playwright_driver import playwright_available
            from trieur.gphotos.config import AccountConfig, GPhotosConfig, LocalRoot
            from trieur.gphotos.devices import FakeResolver
            from trieur.gphotos.eligibility import Evaluator
            from trieur.gphotos.imaging import hash_image
            from trieur.gphotos.meta import MetaReader
            from trieur.gphotos.models import DeviceInfo, DeviceKind

            datas = []
            for i in range(2):
                img = Image.new("RGB", (64, 48), (40 * i, 120, 200 - 60 * i))
                img.putpixel((i, i), (255, 255, 255))
                buf = io.BytesIO()
                img.save(buf, "JPEG", quality=90)
                datas.append(buf.getvalue())
            if hash_image(io.BytesIO(datas[0])).phash is None:
                say("ÉCHEC : empreinte perceptuelle")
                return 1
            z = root / "takeout" / "takeout-001.zip"
            z.parent.mkdir()
            with zipfile.ZipFile(z, "w") as zf:
                for i, d in enumerate(datas):
                    base = f"Takeout/Google Photos/Photos from 2021/IMG_{i}.jpg"
                    zf.writestr(base, d)
                    zf.writestr(base + ".supplemental-metadata.json", json.dumps({
                        "title": f"IMG_{i}.jpg", "photoTakenTime": {"timestamp": "1620123072"},
                        "url": f"https://photos.google.com/photo/AF1QipSELFTEST{i}"}))
            disks = {}
            for n, lib in enumerate(("lib1", "lib2")):
                (root / lib).mkdir()
                for i, d in enumerate(datas):
                    (root / lib / f"IMG_{i}.jpg").write_bytes(d)
                disks[str(root / lib)] = DeviceInfo(f"disk:SELF{n}", DeviceKind.DISK,
                                                    verified=True, volume_serial=f"SELF{n}")
            engine = Engine(root / "state")
            gpe = GPhotosEngine(engine, resolver=FakeResolver(disks),
                                reader_factory=lambda: MetaReader(use_exiftool=False),
                                config_path=root / "gphotos.json")
            gpe.evaluator = lambda cfg: Evaluator(  # type: ignore[method-assign]
                gpe.gp, cfg, temp_dirs=[str(root / "takeout"), str(root / "appdata")])
            cfg = GPhotosConfig(local_roots=[LocalRoot(str(root / "lib1")),
                                             LocalRoot(str(root / "lib2"))],
                                accounts=[AccountConfig("selftest@example.com",
                                                        takeout_sources=[str(z)])])
            res = gpe.analyze(cfg)
            stats = res.dry_runs[0].stats if res.dry_runs else {}
            say(f"Google Photos : {stats.get('items', 0)} élément(s), "
                f"{stats.get('eligible', 0)} éligible(s) en simulation ; pilote navigateur "
                f"{'présent' if playwright_available() else 'ABSENT'}")
            if stats.get("eligible") != 2 or not playwright_available():
                say("ÉCHEC : module Google Photos")
                return 1
        except Exception as exc:  # noqa: BLE001 - report any failure as exit code
            say(f"ÉCHEC : Google Photos : {type(exc).__name__}: {exc}")
            return 1
        finally:
            if engine is not None:
                engine.close()
            if old is None:
                os.environ.pop("TRIEUR_DATA_DIR", None)
            else:
                os.environ["TRIEUR_DATA_DIR"] = old
    return 0


if __name__ == "__main__":
    sys.exit(run_self_test())
