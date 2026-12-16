"""Google Takeout supplemental JSON: parsing and media association.

Rules (docs/gphotos.md, "Association des JSON"):

* the search stays inside the same folder of the merged tree;
* candidate names for ``IMG.jpg``: ``IMG.jpg.supplemental-metadata.json``, every
  truncation of that name to 46 characters before ``.json``, the older
  ``IMG.jpg.json`` and ``IMG.json``;
* duplicate counters: ``IMG(1).jpg`` goes with ``IMG.jpg(1).json`` and
  ``IMG.jpg.supplemental-metadata(1).json``;
* the JSON ``title`` must confirm the media name (truncation included): a similar
  name alone is never enough;
* edited versions (``IMG-edited.jpg`` and localised suffixes) use the JSON of
  ``IMG.jpg`` with the role "edited";
* the video of a Live Photo or motion photo shares the photo's JSON, role "companion";
* several possible JSON files, or one JSON claimed by several originals: ambiguous.
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any

from trieur.core import paths
from trieur.gphotos.models import AssocState, FileRole, is_video_ext

SUPPLEMENTAL = ".supplemental-metadata"
MAX_JSON_STEM = 46  # characters kept before ".json"
_COUNTER = re.compile(r"^(?P<stem>.*?)(?P<counter>\(\d+\))$")


def _n(text: str) -> str:
    return unicodedata.normalize("NFC", text).casefold()


@dataclass(slots=True)
class SidecarData:
    parse_state: str  # ok | invalid | incomplete
    title: str = ""
    taken_ts: int | None = None
    created_ts: int | None = None
    description: str = ""
    lat: float | None = None
    lon: float | None = None
    url: str = ""
    origin: str = ""
    is_album_meta: bool = False
    raw: str = ""


def _ts(block: Any) -> int | None:
    if isinstance(block, dict):
        v = block.get("timestamp")
        try:
            return int(str(v)) if v is not None else None
        except ValueError:
            return None
    return None


def _geo(d: dict[str, Any]) -> tuple[float | None, float | None]:
    for key in ("geoDataExif", "geoData"):
        g = d.get(key)
        if isinstance(g, dict):
            try:
                lat, lon = float(g.get("latitude", 0)), float(g.get("longitude", 0))
            except (TypeError, ValueError):
                continue
            if lat or lon:
                return lat, lon
    return None, None


def parse(raw: bytes | str) -> SidecarData:
    """Parse one JSON file; never raises."""
    text = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else raw
    try:
        d = json.loads(text)
    except ValueError:
        return SidecarData("invalid", raw=text)
    if not isinstance(d, dict):
        return SidecarData("invalid", raw=text)
    title = str(d.get("title") or "")
    taken = _ts(d.get("photoTakenTime"))
    created = _ts(d.get("creationTime"))
    url = str(d.get("url") or "")
    lat, lon = _geo(d)
    origin = d.get("googlePhotosOrigin")
    origin_s = json.dumps(origin, ensure_ascii=False, sort_keys=True) if origin else ""
    is_album = taken is None and not url and ("date" in d or "access" in d
                                               or "enrichments" in d or "albumData" in d)
    state = "ok" if title and (taken is not None or is_album) else "incomplete"
    return SidecarData(state, title=title, taken_ts=taken, created_ts=created,
                       description=str(d.get("description") or ""), lat=lat, lon=lon,
                       url=url if url.startswith("https://photos.google.com/") else "",
                       origin=origin_s, is_album_meta=is_album, raw=text)


def split_counter(name: str) -> tuple[str, str]:
    """``IMG(1).jpg`` -> (``IMG.jpg``, ``(1)``); ``IMG.jpg`` -> (``IMG.jpg``, "")."""
    stem, ext = paths.split_name(name)
    m = _COUNTER.match(stem)
    if m and m.group("stem"):
        return m.group("stem") + ext, m.group("counter")
    return name, ""


def strip_edited(name: str, suffixes: Sequence[str]) -> str | None:
    """``IMG-edited.jpg`` -> ``IMG.jpg`` for any configured suffix, else None."""
    stem, ext = paths.split_name(name)
    low = _n(stem)
    for suf in sorted(suffixes, key=len, reverse=True):
        s = _n(suf)
        if s and low.endswith(s) and len(low) > len(s):
            return stem[: len(stem) - len(suf)] + ext
    return None


def candidate_json_names(media_name: str) -> list[str]:
    """Every JSON name that may belong to *media_name*, normalised for comparison."""
    base, counter = split_counter(media_name)
    stem = paths.split_name(base)[0]
    full = base + SUPPLEMENTAL
    out: list[str] = []

    def add(s: str) -> None:
        k = _n(s)
        if k not in out:
            out.append(k)

    for c_inside in (True, False):
        if counter and c_inside:
            add(f"{full[:MAX_JSON_STEM]}{counter}.json")
            add(f"{full[:MAX_JSON_STEM - len(counter)]}{counter}.json")
        if counter and not c_inside:
            add(f"{base[:MAX_JSON_STEM]}{counter}.json")
            add(f"{stem}{counter}.json")
        if not counter:
            add(f"{full[:MAX_JSON_STEM]}.json")
            for cut in range(len(base) + 1, len(full)):  # truncated suffix, e.g. .suppl.json
                add(f"{full[:cut]}.json")
            add(f"{base[:MAX_JSON_STEM]}.json")
            add(f"{base}.json")
            add(f"{stem}.json")
    return out


def title_confirms(title: str, media_name: str) -> bool:
    """The JSON title confirms the (possibly truncated, possibly numbered) media name."""
    if not title:
        return False
    t = _n(title)
    base, _counter = split_counter(media_name)
    for candidate in (_n(media_name), _n(base)):
        if candidate == t:
            return True
        # Takeout truncates long media names; the stem kept must start the title,
        # with the same extension
        c_stem, c_ext = paths.split_name(candidate)
        t_stem, t_ext = paths.split_name(t)
        if len(c_stem) >= 30 and c_ext == t_ext and t_stem.startswith(c_stem):
            return True
    return False


@dataclass(slots=True)
class MediaRef:
    key: int  # caller's identifier
    name: str


@dataclass(slots=True)
class JsonRef:
    key: int
    name: str
    title: str
    valid: bool
    is_album_meta: bool = False


@dataclass(slots=True)
class Association:
    media_key: int
    json_key: int | None
    state: AssocState
    role: FileRole = FileRole.ORIGINAL
    detail: str = ""
    candidates: list[int] = field(default_factory=list)


def associate(media: Iterable[MediaRef], jsons: Iterable[JsonRef],
              edited_suffixes: Sequence[str]) -> list[Association]:
    """Associate the media of ONE folder with the JSON files of the same folder."""
    media = list(media)
    jsons = [j for j in jsons if not j.is_album_meta]
    by_name: dict[str, JsonRef] = {_n(j.name): j for j in jsons}
    names = {_n(m.name): m for m in media}
    result: dict[int, Association] = {}

    def direct(m: MediaRef) -> Association:
        cands = [by_name[c] for c in candidate_json_names(m.name) if c in by_name]
        uniq: dict[int, JsonRef] = {j.key: j for j in cands}
        if not uniq:
            return Association(m.key, None, AssocState.NO_JSON)
        invalid = [j for j in uniq.values() if not j.valid]
        confirmed = [j for j in uniq.values() if j.valid and title_confirms(j.title, m.name)]
        if len(confirmed) == 1:
            return Association(m.key, confirmed[0].key, AssocState.OK,
                               candidates=list(uniq))
        if len(confirmed) > 1:
            return Association(m.key, None, AssocState.AMBIGUOUS,
                               detail="plusieurs JSON possibles", candidates=list(uniq))
        if invalid:
            return Association(m.key, invalid[0].key, AssocState.INVALID_JSON,
                               detail="JSON illisible ou incomplet", candidates=list(uniq))
        return Association(m.key, None, AssocState.UNCONFIRMED,
                           detail="titre du JSON différent du nom", candidates=list(uniq))

    # 1. originals (direct candidates)
    for m in media:
        result[m.key] = direct(m)
    # 2. edited versions without a JSON of their own -> JSON of the original
    for m in media:
        a = result[m.key]
        if a.state not in (AssocState.NO_JSON, AssocState.UNCONFIRMED):
            continue
        orig_name = strip_edited(m.name, edited_suffixes)
        if orig_name is None:
            continue
        orig = names.get(_n(orig_name))
        if orig is not None:
            oa = result[orig.key]
            result[m.key] = Association(m.key, oa.json_key, oa.state, FileRole.EDITED,
                                        detail=oa.detail or f"version modifiée de {orig.name}")
            continue
        # original absent from the folder: try its JSON directly
        tmp = direct(MediaRef(m.key, orig_name))
        if tmp.state == AssocState.OK:
            result[m.key] = Association(m.key, tmp.json_key, AssocState.OK, FileRole.EDITED,
                                        detail="original absent de l'export")
    # 3. companion videos without a JSON -> JSON of the photo with the same stem
    photos_by_stem: dict[str, list[MediaRef]] = {}
    for m in media:
        if not is_video_ext(paths.split_name(m.name)[1]):
            photos_by_stem.setdefault(_n(paths.split_name(m.name)[0]), []).append(m)
            photos_by_stem.setdefault(_n(m.name), []).append(m)  # X.MP for X.MP.jpg? no-op
    for m in media:
        a = result[m.key]
        ext = paths.split_name(m.name)[1]
        if not is_video_ext(ext) and _n(ext) != ".mp":
            continue
        if a.state not in (AssocState.NO_JSON, AssocState.UNCONFIRMED):
            continue
        stem = _n(paths.split_name(m.name)[0])
        partners = [p for p in photos_by_stem.get(stem, []) if p.key != m.key]
        # motion photo: X.MP (video) next to X.MP.jpg (photo)
        partners += [p for p in media if p.key != m.key and not is_video_ext(
            paths.split_name(p.name)[1]) and _n(paths.split_name(p.name)[0]) == _n(m.name)]
        uniq = {p.key: p for p in partners}
        if len(uniq) == 1:
            p = next(iter(uniq.values()))
            pa = result[p.key]
            if pa.state == AssocState.OK:
                result[m.key] = Association(m.key, pa.json_key, AssocState.OK,
                                            FileRole.COMPANION, detail=f"vidéo de {p.name}")
            else:
                result[m.key] = Association(m.key, pa.json_key, pa.state, FileRole.COMPANION,
                                            detail=f"vidéo de {p.name}")
        elif len(uniq) > 1:
            result[m.key] = Association(m.key, None, AssocState.AMBIGUOUS, FileRole.COMPANION,
                                        detail="plusieurs photos possibles pour la vidéo")
    # 4. one JSON claimed by several originals -> all ambiguous
    claims: dict[int, list[int]] = {}
    for a in result.values():
        if a.state == AssocState.OK and a.role == FileRole.ORIGINAL and a.json_key is not None:
            claims.setdefault(a.json_key, []).append(a.media_key)
    for jkey, owners in claims.items():
        if len(owners) > 1:
            for mk in owners:
                result[mk] = Association(mk, None, AssocState.AMBIGUOUS,
                                         detail="un JSON pour plusieurs médias",
                                         candidates=[jkey])
            for a in list(result.values()):  # dependants inherit the ambiguity
                if a.json_key == jkey and a.role != FileRole.ORIGINAL:
                    result[a.media_key] = Association(a.media_key, None, AssocState.AMBIGUOUS,
                                                      a.role, detail="JSON ambigu")
    return [result[m.key] for m in media]
