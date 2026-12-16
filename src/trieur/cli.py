"""Command-line interface: same engine as the GUI, for diagnostics and scripting.

    trieur preview --source D:\\photos --dest D:\\tri
    trieur execute RUN_ID --mode copy --yes
    trieur resume RUN_ID | trieur undo RUN_ID | trieur history | trieur report RUN_ID
    trieur gphotos import|analyze|dry-run|status|audit   (Google Photos: read-only)
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from trieur import __version__, i18n
from trieur.core.api import Engine, ExecutionRefused
from trieur.core.config import Config
from trieur.core.events import Event, LogEvent, PhaseEvent, ProgressEvent
from trieur.core.models import DuplicatePolicy, Hierarchy, Mode, Reliability, Stats
from trieur.core.preview import ConfigError
from trieur.i18n import tr


def _human(n: float) -> str:
    units = ("B", "KB", "MB", "GB", "TB") if i18n.language() == "en" else (
        "o", "Ko", "Mo", "Go", "To")
    for unit in units:
        if n < 1024 or unit == units[-1]:
            return f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} {units[-1]}"


class _Printer:
    def __init__(self, quiet: bool):
        self.quiet = quiet
        self._last = ""

    def __call__(self, e: Event) -> None:
        if self.quiet:
            return
        if isinstance(e, PhaseEvent):
            print(f"\n== {tr(e.message)}", file=sys.stderr)
        elif isinstance(e, ProgressEvent):
            total = f"/{e.total}" if e.total else ""
            eta = f" {tr('reste')} {int(e.eta_s)} s" if e.eta_s is not None else ""
            line = (f"\r  {e.phase.value}: {e.done}{total} ({e.files_per_s:.0f} "
                    f"{tr('fichiers/s')}){eta}")
            print(line.ljust(70), end="", file=sys.stderr, flush=True)
        elif isinstance(e, LogEvent) and e.level in ("warning", "error"):
            print(f"\n  [{e.level}] {tr(e.message)} {e.path}", file=sys.stderr)


def print_stats(s: Stats) -> None:
    rows = [
        ("Fichiers trouvés", s.total_files), ("Photos", s.photos), ("Vidéos", s.videos),
        ("Fichiers associés", s.sidecars), ("Volume total", _human(s.total_bytes)),
        ("Datés par EXIF", s.exif_dated), ("Datés par autres métadonnées",
                                           s.other_metadata_dated),
        ("Datés par le nom", s.filename_dated), ("Datés par le système", s.filesystem_dated),
        ("Sans date fiable", s.undated), ("Doublons", s.duplicates),
        ("Conflits de nom", s.name_conflicts), ("Erreurs", s.errors),
        ("À transférer", s.to_transfer), ("Espace requis", _human(s.required_bytes)),
    ]
    for label, value in rows:
        print(f"  {tr(label):<32} {value}")


def _config(args: argparse.Namespace) -> Config:
    cfg = Config.load(Path(args.config)) if args.config else Config()
    if args.source:
        cfg.sources = list(args.source)
    if args.dest:
        cfg.destination = args.dest
    if args.exclude:
        cfg.excluded_dirs = list(args.exclude)
    if args.pattern:
        cfg.exclude_patterns = list(args.pattern)
    if args.hierarchy:
        cfg.hierarchy = Hierarchy(args.hierarchy)
    if args.duplicates:
        cfg.duplicate_policy = DuplicatePolicy(args.duplicates)
    if args.min_reliability is not None:
        cfg.min_reliability = Reliability(args.min_reliability)
    return cfg


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="trieur", description="Trieur Photo, ligne de commande")
    p.add_argument("--version", action="version", version=__version__)
    p.add_argument("--data-dir", help="dossier des données de l'application")
    p.add_argument("--quiet", action="store_true")
    p.add_argument("--self-test", action="store_true", help="lancer l'auto-test et quitter")
    p.add_argument("--lang", choices=sorted(i18n.LANGUAGES),
                   help="langue des messages / message language (fr, en)")
    sub = p.add_subparsers(dest="cmd")

    def cfg_args(sp: argparse.ArgumentParser) -> None:
        sp.add_argument("--config", help="fichier config.json")
        sp.add_argument("--source", action="append", help="dossier source (répétable)")
        sp.add_argument("--dest", help="dossier de destination")
        sp.add_argument("--exclude", action="append", help="dossier exclu (répétable)")
        sp.add_argument("--pattern", action="append", help="motif d'exclusion (répétable)")
        sp.add_argument("--hierarchy", choices=[h.value for h in Hierarchy])
        sp.add_argument("--duplicates", choices=[d.value for d in DuplicatePolicy])
        sp.add_argument("--min-reliability", type=int, choices=[1, 2, 3, 4])

    sp = sub.add_parser("scan", help="lister les fichiers retenus, sans rien lire d'autre")
    cfg_args(sp)
    sp = sub.add_parser("preview", help="aperçu (dry run)")
    cfg_args(sp)
    sp = sub.add_parser("execute", help="copier ou déplacer selon un aperçu")
    sp.add_argument("run_id")
    sp.add_argument("--mode", choices=["copy", "move"], required=True)
    sp.add_argument("--yes", action="store_true", help="confirmer l'opération")
    cfg_args(sp)
    sp = sub.add_parser("resume", help="reprendre une exécution interrompue")
    sp.add_argument("run_id")
    sp.add_argument("--retry-failed", action="store_true")
    sp = sub.add_parser("close", help="clôturer une exécution interrompue sans la reprendre")
    sp.add_argument("run_id")
    sp = sub.add_parser("undo", help="annuler un déplacement")
    sp.add_argument("run_id")
    sp.add_argument("--yes", action="store_true")
    sp = sub.add_parser("report", help="régénérer les rapports d'une exécution")
    sp.add_argument("run_id")
    sub.add_parser("history", help="historique des exécutions")
    sp = sub.add_parser("cleanup", help="supprimer les dossiers vides des sources "
                        "(desktop.ini, Thumbs.db… ignorés)")
    cfg_args(sp)
    sp.add_argument("--yes", action="store_true", help="supprimer (sinon : liste seulement)")
    sp = sub.add_parser("gphotos", help="nettoyage Google Photos : analyse et simulation "
                        "seulement (la mise à la corbeille se fait dans l'interface)")
    sp.add_argument("action", choices=["import", "analyze", "dry-run", "status", "audit"])
    sp.add_argument("--gp-config", help="fichier gphotos.json (sinon celui de l'interface)")
    sp.add_argument("--account", action="append", help="limiter à ce compte (répétable)")
    sp.add_argument("--basic", action="store_true",
                    help="analyse rapide : niveau 1 (SHA-256) seulement")
    sp.add_argument("--out", help="fichier CSV pour « audit »")
    return p


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    i18n.set_language(args.lang or i18n.default_language())
    if args.self_test:
        from trieur.selftest import run_self_test

        return run_self_test()
    if not args.cmd:
        build_parser().print_help()
        return 2
    engine = Engine(Path(args.data_dir) if args.data_dir else None)
    sink = _Printer(args.quiet)
    try:
        return _dispatch(engine, args, sink)
    except ConfigError as exc:
        print(tr("Configuration invalide :") + "\n  " + "\n  ".join(tr(e) for e in exc.errors),
              file=sys.stderr)
        return 2
    except ExecutionRefused as exc:
        print(tr("Refusé : {}").format(tr(str(exc))), file=sys.stderr)
        return 3
    except KeyboardInterrupt:
        print("\n" + tr("Interrompu."), file=sys.stderr)
        return 130
    finally:
        engine.close()


def _dispatch(engine: Engine, args: argparse.Namespace, sink: _Printer) -> int:
    if args.cmd == "scan":
        from trieur.core.scanner import Scanner

        sc = Scanner(_config(args))
        n = 0
        for batch in sc.scan():
            for f in batch:
                print(f"{f.kind.value}\t{f.size}\t{f.path}")
                n += 1
        print(f"{n} fichiers", file=sys.stderr)
        return 0
    if args.cmd == "preview":
        cfg = _config(args)
        run_id, stats = engine.preview(cfg, sink=sink)
        print(f"\n{tr('Aperçu')} {run_id}")
        print_stats(stats)
        print(f"{tr('Rapports :')} {engine.report_dir(run_id)}")
        return 0
    if args.cmd == "execute":
        if not args.yes:
            print(tr("Ajoutez --yes pour confirmer la copie ou le déplacement."), file=sys.stderr)
            return 3
        run = engine.run(args.run_id)
        if run is None:
            raise ExecutionRefused("Aperçu inconnu")
        cfg = _config(args) if (args.source or args.dest or args.config) else Config.from_json(
            run.config_json)
        rid = engine.execute(args.run_id, cfg, Mode(args.mode), sink=sink)
        return _summary(engine, rid)
    if args.cmd == "resume":
        rid = engine.resume(args.run_id, sink=sink, retry_failed=args.retry_failed)
        return _summary(engine, rid)
    if args.cmd == "close":
        n = engine.close_run(args.run_id)
        print(f"Exécution clôturée ({n} fichier(s) temporaire(s) supprimé(s)).")
        return 0
    if args.cmd == "undo":
        if not args.yes:
            print(tr("Ajoutez --yes pour confirmer l'annulation."), file=sys.stderr)
            return 3
        rid = engine.undo(args.run_id, sink=sink)
        return _summary(engine, rid)
    if args.cmd == "report":
        for k, v in engine.write_reports(args.run_id).items():
            print(f"{k}: {v}")
        return 0
    if args.cmd == "cleanup":
        cfg = _config(args)
        dirs = engine.find_empty_dirs(cfg, sink=sink)
        for d in dirs:
            print(d.path + (f"\t[{', '.join(d.junk)}]" if d.junk else ""))
        print(tr("{} dossier(s) vide(s) dans les sources.").format(len(dirs)), file=sys.stderr)
        if not args.yes:
            if dirs:
                print(tr("Ajoutez --yes pour les supprimer."), file=sys.stderr)
            return 0
        res = engine.remove_empty_dirs(cfg, dirs, sink=sink)
        print(tr("{} dossier(s) vide(s) supprimé(s).").format(len(res.removed)), file=sys.stderr)
        for path, why in res.kept:
            print(f"  {path} : {tr(why)}", file=sys.stderr)
        return 0 if not res.kept else 1
    if args.cmd == "gphotos":
        return _gphotos(engine, args, sink)
    if args.cmd == "history":
        for r in engine.history():
            print(f"{r.run_id}\t{r.mode.value}\t{r.state.value}\t{r.started}\t{r.totals_json}")
        return 0
    return 2


def _gphotos(engine: Engine, args: argparse.Namespace, sink: _Printer) -> int:
    """Read-only commands of the Google Photos module. There is deliberately no command
    that touches Google Photos: moving to trash needs the interface and its approval."""
    from trieur.gphotos.api import GPhotosEngine

    gpe = GPhotosEngine(engine, config_path=Path(args.gp_config) if args.gp_config else None)
    cfg = gpe.load_config()
    emails = args.account or None
    if args.action in ("import", "analyze", "dry-run"):
        errors, warnings = gpe.validate(cfg)
        for w in warnings:
            print(f"  [warning] {tr(w)}", file=sys.stderr)
        if errors:
            print(tr("Configuration invalide :") + "\n  " + "\n  ".join(tr(e) for e in errors),
                  file=sys.stderr)
            return 2
    if args.action == "import":
        res = gpe.import_exports(cfg, sink=sink, emails=emails)
        for email, r in res.imports.items():
            print(f"{email}\t" + ("déjà importé" if r.skipped else
                                   " ".join(f"{k}={v}" for k, v in r.counters.items())))
        for email, err in res.import_errors.items():
            print(f"{email}\t{tr(err)}", file=sys.stderr)
        return 1 if res.import_errors else 0
    if args.action in ("analyze", "dry-run"):
        dry = (gpe.analyze(cfg, sink=sink, advanced=not args.basic, emails=emails).dry_runs
               if args.action == "analyze" else gpe.dry_run(cfg, sink=sink, emails=emails))
        for dr in dry:
            print(f"\n{dr.email} : simulation {dr.dryrun_id}")
            for k, v in dr.stats.items():
                print(f"  {k:<20} {v}")
            print(f"  {tr('Rapports :')} {dr.report_dir}")
        return 0
    if args.action == "status":
        dash = gpe.dashboard()
        for a in dash["accounts"]:
            print(f"{a['email']}\tsimulation {a['dryrun_id']}\t{a['created']}\t"
                  f"approved={a['approved']}\teligible={a['stats'].get('eligible', 0)}\t"
                  f"trashed={a['trashed']}")
        print(f"coverage={dash['coverage']}%\tprogress={dash['progress']}%")
        return 0
    out = Path(args.out or "gphotos-audit.csv")
    n = gpe.export_audit(out)
    print(f"{n}\t{out}")
    return 0


def _summary(engine: Engine, run_id: str) -> int:
    run = engine.run(run_id)
    assert run is not None
    print(f"\n{run.mode.value} {run_id} : {run.state.value} {run.totals_json}")
    print(f"{tr('Rapports :')} {run.report_dir}")
    return 0 if run.state.value == "completed" else 1


if __name__ == "__main__":
    sys.exit(main())
