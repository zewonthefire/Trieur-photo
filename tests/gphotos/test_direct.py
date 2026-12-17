"""Direct mode: library read in the browser (simulated Google Photos), no Takeout."""

from __future__ import annotations

import hashlib
from datetime import datetime
from pathlib import Path

import pytest

from tests.gphotos import synth
from tests.gphotos.conftest import evaluator
from tests.gphotos.fake_gphotos import FakeGooglePhotos, FakeItem, SimPage, make_driver
from trieur.core.api import Engine
from trieur.gphotos import staging
from trieur.gphotos.api import GPhotosEngine
from trieur.gphotos.browser.driver import DriverStop, StopKind
from trieur.gphotos.browser.webdriver import GooglePhotosDriver
from trieur.gphotos.cleanup.runner import CampaignResult
from trieur.gphotos.config import AccountConfig, GPhotosConfig, LocalRoot
from trieur.gphotos.dryrun import expected_phrase
from trieur.gphotos.gridlabel import parse_exif_date, parse_label
from trieur.gphotos.importer import metadata_copy_path
from trieur.gphotos.meta import MetaReader
from trieur.gphotos.models import RunState

EMAIL = "direct@example.com"


# ---------------------------------------------------------------------- grid labels
@pytest.mark.parametrize(("label", "expected", "secs", "video"), [
    ("Photo - Paysage - 12 mars 2023 14:05:12", datetime(2023, 3, 12, 14, 5, 12), True, False),
    ("Vidéo - Portrait - 3 févr. 2021 à 09 h 07", datetime(2021, 2, 3, 9, 7), False, True),
    ("Video - Landscape - Mar 12, 2023, 2:05:12 PM", datetime(2023, 3, 12, 14, 5, 12), True,
     True),
    ("Photo taken on Dec 1, 2019, 12:30 AM", datetime(2019, 12, 1, 0, 30), False, False),
    ("Photo - 1 août 2020", datetime(2020, 8, 1), False, False),
    ("Photo - 12 juil. 2024 08:00:01", datetime(2024, 7, 12, 8, 0, 1), True, False),
])
def test_grid_labels_are_read_in_french_and_english(label: str, expected: datetime, secs: bool,
                                                    video: bool) -> None:
    info = parse_label(label)
    assert info.when == expected
    assert info.has_seconds is secs
    assert info.video is video


@pytest.mark.parametrize("label", ["", "Photo", "Photo - 31 févr. 2024 10:00",
                                   "Album de vacances", "IMG_2041.JPG"])
def test_unreadable_labels_give_no_date(label: str) -> None:
    assert parse_label(label).when is None


def test_exif_dates() -> None:
    assert parse_exif_date("2021:01:10 10:00:00") == datetime(2021, 1, 10, 10)
    assert parse_exif_date("2021-01-10 10:00") == datetime(2021, 1, 10, 10)
    assert parse_exif_date("") is None and parse_exif_date("n/a") is None


# ---------------------------------------------------------------------- grid crawl
def test_grid_crawl_collects_every_tile_without_opening_any() -> None:
    fake = FakeGooglePhotos(account=EMAIL, grid_page=2)
    for i in range(9):
        fake.items[f"AF1QipGRID{i:04d}"] = FakeItem(b"x", taken=datetime(2022, 1, 1, 10, i))
    fake.items["AF1QipGRID0003"].trashed = True
    seen: list[int] = []
    listing = make_driver(fake).list_library(on_progress=seen.append)
    assert listing.complete
    urls = [e.url for e in listing.entries]
    assert len(urls) == 8 and len(set(urls)) == 8
    assert all(u.startswith("https://photos.google.com/photo/AF1QipGRID") for u in urls)
    assert "https://photos.google.com/photo/AF1QipGRID0003" not in urls  # trashed
    assert seen and seen[-1] == 8
    assert fake.trash_calls == [] and fake.grid_scrolls >= 4


def test_grid_crawl_can_be_stopped_and_is_then_incomplete() -> None:
    fake = FakeGooglePhotos(account=EMAIL, grid_page=1)
    for i in range(6):
        fake.items[f"AF1QipSTOP{i:04d}"] = FakeItem(b"x")
    calls = iter(range(100))
    listing = make_driver(fake).list_library(should_stop=lambda: next(calls) >= 2)
    assert not listing.complete and 0 < len(listing.entries) < 6


def test_grid_crawl_stops_on_expired_session() -> None:
    fake = FakeGooglePhotos(account=EMAIL, grid_page=1, session_expires_after=0)
    fake.items["AF1QipEXP0001"] = FakeItem(b"x")
    with pytest.raises(DriverStop) as exc:
        make_driver(fake).list_library()
    assert exc.value.kind == StopKind.SESSION_EXPIRED


# ---------------------------------------------------------------------- full pipeline
def tree_digest(root: Path) -> dict[str, str]:
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
            + f":{p.stat().st_mtime_ns}" for p in sorted(root.rglob("*")) if p.is_file()}


@pytest.fixture
def direct_world(tmp_path: Path, resolver):  # type: ignore[no-untyped-def]
    eng = Engine(tmp_path / "state")
    g = GPhotosEngine(eng, resolver=resolver,
                      reader_factory=lambda: MetaReader(use_exiftool=False),
                      config_path=tmp_path / "gphotos.json")
    g.evaluator = lambda cfg: evaluator(g.gp, cfg, tmp_path)  # type: ignore[method-assign]
    for lib in ("lib1", "lib2"):
        (tmp_path / lib).mkdir()
    fake = FakeGooglePhotos(account=EMAIL, grid_page=2)

    def put(name: str, data: bytes, when: datetime | None, local: bytes | None = None,
            **kw: object) -> str:
        key = f"AF1QipDIRECT{len(fake.items):04d}"
        fake.items[key] = FakeItem(data, name, taken=when, **kw)  # type: ignore[arg-type]
        if local is not None:
            for lib in ("lib1", "lib2"):
                (tmp_path / lib / name).write_bytes(local)
        return key

    keys = {}
    for i in range(3):  # exact copies on two disks
        d = synth.jpeg_bytes(500 + i, date=f"2021:01:1{i} 10:00:0{i}")
        keys[f"same{i}"] = put(f"IMG_{i}.jpg", d, datetime(2021, 1, 10 + i, 10, 0, i), d)
    # same date locally, different bytes (re-encoded): downloaded, never eligible
    cloud = synth.jpeg_bytes(600, date="2021:02:01 08:00:00")
    local = synth.jpeg_bytes(600, quality=60, date="2021:02:01 08:00:00")
    keys["reencoded"] = put("IMG_RE.jpg", cloud, datetime(2021, 2, 1, 8), local)
    # only in the cloud, no local file at that date: not even downloaded
    keys["cloud_only"] = put("IMG_CLOUD.jpg", synth.jpeg_bytes(700, date="2019:05:05 05:05:05"),
                             datetime(2019, 5, 5, 5, 5, 5))
    # motion photo: still + video downloaded as one ZIP, both present locally
    still = synth.jpeg_bytes(800, date="2021:03:03 12:00:00")
    video = b"\x00\x00\x00\x18ftypmp42" + bytes(range(256)) * 8
    keys["live"] = put("PXL_LIVE.jpg", still, datetime(2021, 3, 3, 12), still,
                       companions={"PXL_LIVE.mp4": video})
    for lib in ("lib1", "lib2"):
        (tmp_path / lib / "PXL_LIVE.mp4").write_bytes(video)
    cfg = GPhotosConfig(
        local_roots=[LocalRoot(str(tmp_path / "lib1")), LocalRoot(str(tmp_path / "lib2"))],
        accounts=[AccountConfig(EMAIL)], interval_s=0, direct_interval_s=0)
    yield g, cfg, fake, keys
    eng.close()


def test_direct_analysis_proves_exact_copies_and_changes_nothing(direct_world,
                                                                 tmp_path: Path) -> None:
    g, cfg, fake, keys = direct_world
    assert cfg.accounts[0].direct
    before = {lib: tree_digest(tmp_path / lib) for lib in ("lib1", "lib2")}
    made: list[Path] = []

    def staged() -> Path:
        made.append(staging.new_dir())
        return made[-1]

    def real_staging(_email: str) -> GooglePhotosDriver:
        return GooglePhotosDriver(SimPage(fake), fake.sel, staged, staging.remove_tree,
                                  settle_ms=0)

    res = g.analyze(cfg, driver_factory=real_staging)
    assert not res.import_errors, res.import_errors
    d = res.direct[EMAIL]
    assert d.complete
    c = d.counters
    assert c["grid_items"] == 6 and c["candidates"] == 5 and c["downloaded"] == 5
    assert c["downloaded_files"] == 6  # the motion photo gives two files
    dr = res.dry_runs[0]
    assert dr.stats["eligible"] == 4, dr.stats  # 3 photos + the motion photo
    assert dr.stats["cat_ready"] == 4 and dr.stats["cat_unchecked"] == 1  # cloud-only item
    assert dr.stats["cat_review"] == 1  # the re-encoded photo
    assert {lib: tree_digest(tmp_path / lib) for lib in ("lib1", "lib2")} == before
    assert fake.trash_calls == []
    # every original went through the guarded staging folder and was deleted at once
    assert len(made) == 5 and not any(p.exists() for p in made)
    # preserved metadata (check 8) for each downloaded item
    acc = g.gp.ensure_account(EMAIL)
    url = f"https://photos.google.com/photo/{keys['same0']}"
    assert metadata_copy_path(acc, url).is_file()
    item = g.gp.one("SELECT * FROM gp_cloud_item WHERE url=?", (url,))
    assert item["title"] == "IMG_0.jpg" and item["taken_ts"]
    cloud_only = g.gp.one("SELECT item_id FROM gp_cloud_item WHERE url LIKE ?",
                          (f"%{keys['cloud_only']}",))
    assert g.gp.scalar("SELECT COUNT(*) FROM gp_export_file WHERE item_id=?",
                       (cloud_only[0],)) == 0
    # no preview of a cloud-only file, but its address opens it in the browser
    eid = int(g.gp.scalar("SELECT export_id FROM gp_export_file WHERE item_id=?",
                          (item["item_id"],)))
    assert g.is_direct_export(eid)
    assert g.export_thumbnail(eid) is None and g.read_export_bytes(eid) == b""
    assert g.export_viewing_copy(eid) == url


def test_second_analysis_downloads_nothing_again(direct_world) -> None:
    g, cfg, fake, _keys = direct_world
    g.analyze(cfg, driver_factory=lambda _e: make_driver(fake))
    first = fake.navigations
    res = g.analyze(cfg, driver_factory=lambda _e: make_driver(fake))
    c = res.direct[EMAIL].counters
    assert c.get("downloaded", 0) == 0 and c["carried_files"] == 6
    assert fake.navigations == first + 1  # only the grid itself
    assert res.dry_runs[0].stats["eligible"] == 4


def test_direct_cleanup_trashes_only_proven_items(direct_world) -> None:
    g, cfg, fake, keys = direct_world
    res = g.analyze(cfg, driver_factory=lambda _e: make_driver(fake))
    dr = res.dry_runs[0]
    g.approve(dr.dryrun_id, typed=expected_phrase(4), account_confirmed=EMAIL,
              sync_disabled_ack=True, trash_semantics_ack=True, report_opened=True)
    g.confirm_pilot(dr.account_id)
    out = g.run_cleanup(cfg, [dr.dryrun_id], lambda _e: make_driver(fake))
    r = out[dr.dryrun_id]
    assert isinstance(r, CampaignResult) and r.state == RunState.DONE, r
    assert r.trashed == 4
    trashed = {k for k, it in fake.items.items() if it.trashed}
    assert trashed == {keys["same0"], keys["same1"], keys["same2"], keys["live"]}
    # a later inventory no longer sees them in the grid and leaves them alone
    res2 = g.analyze(cfg, driver_factory=lambda _e: make_driver(fake))
    assert res2.direct[EMAIL].counters["grid_items"] == 2
    assert res2.dry_runs[0].stats["eligible"] == 0


def test_cloud_changed_after_inventory_stops_the_cleanup(direct_world) -> None:
    g, cfg, fake, _keys = direct_world
    res = g.analyze(cfg, driver_factory=lambda _e: make_driver(fake))
    dr = res.dry_runs[0]
    g.approve(dr.dryrun_id, typed=expected_phrase(4), account_confirmed=EMAIL,
              sync_disabled_ack=True, trash_semantics_ack=True, report_opened=True)
    g.confirm_pilot(dr.account_id)
    fake.download_override = b"something else"
    out = g.run_cleanup(cfg, [dr.dryrun_id], lambda _e: make_driver(fake))
    r = out[dr.dryrun_id]
    assert isinstance(r, CampaignResult) and r.trashed == 0
    assert fake.trash_calls == []


def test_wrong_account_or_expired_session_stops_the_inventory(direct_world) -> None:
    g, cfg, fake, _keys = direct_world
    fake.other_account = "someone@example.com"
    res = g.analyze(cfg, driver_factory=lambda _e: make_driver(fake))
    assert EMAIL in res.import_errors and EMAIL not in res.direct
    assert g.gp.scalar("SELECT COUNT(*) FROM gp_cloud_item") == 0
    fake.other_account = None
    fake.session_expires_after = 4  # expires in the middle of the downloads
    res = g.analyze(cfg, driver_factory=lambda _e: make_driver(fake))
    assert EMAIL in res.import_errors
    assert g.gp.scalar("SELECT state FROM gp_takeout_import ORDER BY import_id DESC") \
        == "interrupted"
    # the partial inventory never declares anything gone, nothing is eligible by accident
    assert g.gp.scalar("SELECT COUNT(*) FROM gp_cloud_item WHERE state='gone'") == 0


def test_unavailable_browser_is_reported_per_account(direct_world) -> None:
    g, cfg, _fake, _keys = direct_world

    def no_browser(_email: str):  # type: ignore[no-untyped-def]
        raise DriverStop(StopKind.UNAVAILABLE, "navigateur non démarré")

    res = g.analyze(cfg, driver_factory=no_browser)
    assert "navigateur" in res.import_errors[EMAIL]
    assert res.dry_runs and res.dry_runs[0].stats["eligible"] == 0


def test_download_cap_defers_the_rest(direct_world) -> None:
    g, cfg, fake, _keys = direct_world
    res = g.analyze(cfg.copy(direct_max_downloads=2), driver_factory=lambda _e: make_driver(fake))
    c = res.direct[EMAIL].counters
    assert c["downloaded"] == 2 and c["deferred"] == 3
    res = g.analyze(cfg.copy(direct_max_downloads=2), driver_factory=lambda _e: make_driver(fake))
    assert res.direct[EMAIL].counters["downloaded"] == 2  # the next ones, not the same


# ---------------------------------------------------------------------- connection test
def test_interface_language_is_detected_from_the_page() -> None:
    from trieur.gphotos.browser.selectors import selector_set

    fake = FakeGooglePhotos(account=EMAIL, lang="en")
    drv = GooglePhotosDriver(SimPage(fake), selector_set("fr"), lambda: Path("."),
                             lambda _d: None, settle_ms=0)
    assert drv.current_account() == EMAIL
    assert drv.sel.lang == "en"


def test_account_found_without_the_usual_button_label() -> None:
    fake = FakeGooglePhotos(account=EMAIL, plain_account_label=True)
    assert make_driver(fake).current_account() == EMAIL
    assert make_driver(fake).conformity_check() == []


def test_connection_test_reports_each_step_and_changes_nothing() -> None:
    fake = FakeGooglePhotos(account=EMAIL)
    fake.items["AF1QipTEST0001"] = FakeItem(b"original", "IMG_1.jpg",
                                            taken=datetime(2022, 4, 5, 6, 7, 8))
    lines = make_driver(fake).diagnose()
    assert all(ok for ok, _c, _d in lines), lines
    checks = [c for _ok, c, _d in lines]
    assert "Compte connecté" in checks and "Grille de photos lue" in checks
    assert any(c.startswith("Téléchargement") for c in checks)
    assert dict((c, d) for _o, c, d in lines)["Compte connecté"] == EMAIL
    assert fake.trash_calls == [] and not any(i.trashed for i in fake.items.values())


def test_connection_test_explains_a_failure() -> None:
    fake = FakeGooglePhotos(account=EMAIL, session_expires_after=0)
    lines = make_driver(fake).diagnose()
    assert lines[0][0] is False and "session" in lines[0][2].lower()
    fake = FakeGooglePhotos(account=EMAIL, ui_changed=True)
    fake.items["AF1QipTEST0002"] = FakeItem(b"x")
    lines = make_driver(fake).diagnose()
    assert not lines[-1][0] and "Visionneuse" in lines[-1][1]


def test_connection_test_prefers_a_photo_and_lists_buttons_on_failure() -> None:
    fake = FakeGooglePhotos(account=EMAIL)
    fake.items["AF1QipVID0001"] = FakeItem(b"v", "v.mp4", video=True,
                                           taken=datetime(2026, 12, 15, 19, 34, 47))
    fake.items["AF1QipPIC0001"] = FakeItem(b"p", "p.jpg", taken=datetime(2026, 12, 14, 9))
    lines = make_driver(fake).diagnose()
    viewer = next(d for _o, c, d in lines if c.startswith("Visionneuse"))
    assert viewer.endswith("AF1QipPIC0001")
    fake.ui_changed = True
    lines = make_driver(fake).diagnose()
    assert not lines[-1][0] and "Boutons vus sur la page" in lines[-1][2]


def test_items_of_another_account_are_left_out_not_refused(direct_world) -> None:
    g, cfg, fake, keys = direct_world
    other = g.gp.ensure_account("partner@example.com")
    url = f"https://photos.google.com/photo/{keys['same0']}"
    with g.gp.tx() as c:
        c.execute("INSERT INTO gp_takeout_import(account_id,started) VALUES(?,?)", (other, "x"))
        c.execute("INSERT INTO gp_cloud_item(account_id,ckey,url,first_import,last_import,state)"
                  " VALUES(?,?,?,1,1,'present')", (other, url, url))
    res = g.analyze(cfg, driver_factory=lambda _e: make_driver(fake))
    assert EMAIL not in res.import_errors
    d = res.direct[EMAIL]
    assert d.counters["foreign_skipped"] == 1 and d.counters["grid_items"] == 6
    assert any("autre compte" in m for m in d.messages)
    assert res.dry_runs[-1].stats["eligible"] == 3 or any(
        r.stats["eligible"] == 3 for r in res.dry_runs)
    acc = g.gp.ensure_account(EMAIL)
    assert g.gp.scalar("SELECT COUNT(*) FROM gp_cloud_item WHERE account_id=? AND url=?",
                       (acc, url)) == 0


def test_partner_sharing_gives_photos_back_to_their_owner(tmp_path: Path, resolver) -> None:  # type: ignore[no-untyped-def]
    """A partner account (viewer) sees the owner's photos; the viewer crawled first."""
    eng = Engine(tmp_path / "state")
    g = GPhotosEngine(eng, resolver=resolver, reader_factory=lambda: MetaReader(
        use_exiftool=False), config_path=tmp_path / "gphotos.json")
    g.evaluator = lambda cfg: evaluator(g.gp, cfg, tmp_path)  # type: ignore[method-assign]
    for lib in ("lib1", "lib2"):
        (tmp_path / lib).mkdir()
    owner, viewer = "owner@example.com", "viewer@example.com"
    shared: dict[str, FakeItem] = {}
    for i in range(3):
        d = synth.jpeg_bytes(900 + i, date=f"2022:02:0{i + 1} 09:00:00")
        shared[f"AF1QipOWN{i:04d}"] = FakeItem(d, f"O_{i}.jpg",
                                               taken=datetime(2022, 2, i + 1, 9))
        for lib in ("lib1", "lib2"):
            (tmp_path / lib / f"O_{i}.jpg").write_bytes(d)
    fakes = {owner: FakeGooglePhotos(account=owner, items=dict(shared)),
             viewer: FakeGooglePhotos(account=viewer, items=dict(shared))}  # same items
    roots = [LocalRoot(str(tmp_path / "lib1")), LocalRoot(str(tmp_path / "lib2"))]
    cfg = GPhotosConfig(local_roots=roots, interval_s=0, direct_interval_s=0,
                        accounts=[AccountConfig(viewer, sees_photos_of=[owner])])
    g.analyze(cfg, driver_factory=lambda e: make_driver(fakes[e]))  # the viewer alone first
    cfg = cfg.copy(accounts=[AccountConfig(viewer, sees_photos_of=[owner]),
                             AccountConfig(owner)])
    assert g.validate(cfg)[0] == []
    res = g.analyze(cfg, driver_factory=lambda e: make_driver(fakes[e]))
    assert not res.import_errors, res.import_errors
    assert res.direct[owner].counters.get("foreign_skipped", 0) == 0
    by = {d.email: d.stats for d in res.dry_runs}
    assert by[owner]["eligible"] == 3 and by[viewer]["eligible"] == 0, by
    flags = g.gp.all("SELECT flags FROM gp_cloud_item WHERE account_id=?",
                     (g.gp.ensure_account(viewer),))
    assert all("partner" in r[0] for r in flags)
    res = g.analyze(cfg, driver_factory=lambda e: make_driver(fakes[e]))  # steady state
    assert res.direct[viewer].counters["partner_skipped"] == 3
    assert not res.direct[viewer].messages
    assert {d.email: d.stats["eligible"] for d in res.dry_runs} == {owner: 3, viewer: 0}
    eng.close()


def test_mutual_sharing_keeps_shared_photos_in_both(tmp_path: Path) -> None:
    from trieur.core.store import Store
    from trieur.gphotos.db import GPStore
    from trieur.gphotos.direct import reconcile_partners

    store = Store(tmp_path / "s.db")
    gp = GPStore(store)
    a, b = gp.ensure_account("a@example.com"), gp.ensure_account("b@example.com")
    with gp.tx() as c:
        for acc, urls in ((a, ("u1", "u2")), (b, ("u2", "u3"))):
            for u in urls:
                c.execute("INSERT INTO gp_cloud_item(account_id,ckey,url,first_import,"
                          "last_import,state) VALUES(?,?,?,1,1,'present')", (acc, u, u))
    cfg = GPhotosConfig(accounts=[AccountConfig("a@example.com", sees_photos_of=["b@example.com"]),
                                  AccountConfig("b@example.com", sees_photos_of=["a@example.com"])])
    assert reconcile_partners(gp, cfg) == 2
    present = {(r[0], r[1]) for r in gp.all("SELECT account_id, url FROM gp_cloud_item WHERE "
                                            "state='present'")}
    assert present == {(a, "u1"), (b, "u3")}
    store.close()


def test_several_tabs_download_in_parallel(direct_world) -> None:
    g, cfg, fake, _keys = direct_world
    opened: list[int] = []

    def factory(_e: str):  # type: ignore[no-untyped-def]
        opened.append(1)
        return make_driver(fake)

    res = g.analyze(cfg.copy(direct_workers=3), driver_factory=factory)
    assert len(opened) == 3  # one tab for the grid + two more for the downloads
    assert res.direct[EMAIL].counters["downloaded"] == 5
    assert res.dry_runs[0].stats["eligible"] == 4
    res = g.analyze(cfg.copy(direct_workers=1), driver_factory=factory)
    assert len(opened) == 4


def test_quick_crawl_stops_on_known_items_and_keeps_the_rest(direct_world,
                                                            tmp_path: Path) -> None:
    g, cfg, fake, keys = direct_world
    cfg.direct_quick_known = 50
    for i in range(80):  # an older part of the library, without local copies
        fake.items[f"AF1QipOLD{i:04d}"] = FakeItem(b"old", taken=datetime(2015, 1, 1, 1, i % 60))
    first = g.analyze(cfg, driver_factory=lambda _e: make_driver(fake))
    assert first.direct[EMAIL].counters["full_crawl"] == 1
    assert first.dry_runs[0].stats["eligible"] == 4
    # a new photo appears at the top of the grid, with copies on both disks
    data = synth.jpeg_bytes(900, date="2024:06:06 06:06:06")
    for lib in ("lib1", "lib2"):
        (tmp_path / lib / "IMG_NEW.jpg").write_bytes(data)
    fake.items = {"AF1QipNEW0001": FakeItem(data, "IMG_NEW.jpg",
                                            taken=datetime(2024, 6, 6, 6, 6, 6)),
                  **fake.items}
    scrolls = fake.grid_scrolls
    res = g.analyze(cfg, driver_factory=lambda _e: make_driver(fake))
    c = res.direct[EMAIL].counters
    assert c["quick_crawl"] == 1 and c["grid_items"] < 86 and c["quick_known"] > 0
    assert c["grid_items"] + c["quick_known"] == 87
    assert c["downloaded"] == 1 and c.get("items_gone", 0) == 0
    assert fake.grid_scrolls - scrolls < scrolls  # far less scrolling than the first time
    assert res.dry_runs[0].stats["eligible"] == 5
    # an item removed from Google is only seen as gone by the next full crawl
    del fake.items[keys["cloud_only"]]
    res = g.analyze(cfg, driver_factory=lambda _e: make_driver(fake))
    assert res.direct[EMAIL].counters["quick_crawl"] == 1
    assert g.gp.scalar("SELECT COUNT(*) FROM gp_cloud_item WHERE state='gone'") == 0
    with g.gp.tx() as con:
        con.execute("UPDATE gp_takeout_import SET finished='2000-01-01T00:00:00+00:00'")
    res = g.analyze(cfg, driver_factory=lambda _e: make_driver(fake))
    assert res.direct[EMAIL].counters["full_crawl"] == 1
    assert g.gp.scalar("SELECT COUNT(*) FROM gp_cloud_item WHERE state='gone'") == 1


def test_quick_crawl_can_be_turned_off(direct_world) -> None:
    g, cfg, fake, _keys = direct_world
    cfg.direct_quick_crawl = False
    for i in range(80):
        fake.items[f"AF1QipOFF{i:04d}"] = FakeItem(b"old", taken=datetime(2015, 1, 1, 1, i % 60))
    g.analyze(cfg, driver_factory=lambda _e: make_driver(fake))
    res = g.analyze(cfg, driver_factory=lambda _e: make_driver(fake))
    assert res.direct[EMAIL].counters["full_crawl"] == 1
    assert res.direct[EMAIL].counters["grid_items"] == 86


def test_near_identical_photo_follows_the_better_quality(direct_world, tmp_path: Path) -> None:
    g, cfg, fake, keys = direct_world
    # a photo Google keeps in lower quality than the local copy (same picture, same name)
    local = synth.jpeg_bytes(610, quality=95, date="2021:04:04 09:00:00")
    cloud = synth.jpeg_bytes(610, quality=70, date="2021:04:04 09:00:00")
    key = "AF1QipDIRECTLOWQ"
    fake.items[key] = FakeItem(cloud, "IMG_LOWQ.jpg", taken=datetime(2021, 4, 4, 9))
    for lib in ("lib1", "lib2"):
        (tmp_path / lib / "IMG_LOWQ.jpg").write_bytes(local)
    # off by default: only exact copies are eligible
    res = g.analyze(cfg, driver_factory=lambda _e: make_driver(fake))
    st = res.dry_runs[0].stats
    assert st["eligible"] == 4 and st["eligible_similar"] == 0
    # the re-encoded photo resembles its local copy at 98.4 %: below 99 %, only reviewed
    assert st["google_better"] == 0
    # turned on: the lower-quality Google copy (99 %) joins
    cfg.similar_cleanup = True
    res = g.analyze(cfg, driver_factory=lambda _e: make_driver(fake))
    dr = res.dry_runs[0]
    assert dr.stats["eligible"] == 5 and dr.stats["eligible_similar"] == 1, dr.stats
    # at 98 %, the re-encoded photo counts as the same picture, but Google's copy is the
    # better one (less compressed): it is kept
    cfg.similar_min_score = 0.98
    res = g.analyze(cfg, driver_factory=lambda _e: make_driver(fake))
    dr = res.dry_runs[0]
    assert dr.stats["eligible"] == 5 and dr.stats["google_better"] == 1, dr.stats
    g.approve(dr.dryrun_id, typed=expected_phrase(5), account_confirmed=EMAIL,
              sync_disabled_ack=True, trash_semantics_ack=True, report_opened=True)
    g.confirm_pilot(dr.account_id)
    out = g.run_cleanup(cfg, [dr.dryrun_id], lambda _e: make_driver(fake))
    r = out[dr.dryrun_id]
    assert isinstance(r, CampaignResult) and r.trashed == 5, r
    assert fake.items[key].trashed and not fake.items[keys["reencoded"]].trashed
    # the local copies are untouched
    assert all((tmp_path / lib / "IMG_LOWQ.jpg").read_bytes() == local
               for lib in ("lib1", "lib2"))


def test_unrecognised_viewer_names_the_buttons_seen() -> None:
    fake = FakeGooglePhotos(account=EMAIL, ui_changed=True)
    fake.items["AF1QipVIEW0001"] = FakeItem(b"x")
    drv = make_driver(fake)
    with pytest.raises(DriverStop) as exc:
        drv.open_item("https://photos.google.com/photo/AF1QipVIEW0001")
    assert exc.value.kind == StopKind.UI_CHANGED
    assert "visionneuse non reconnue (boutons vus : Compte Google" in str(exc.value)
