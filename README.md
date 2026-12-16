# Trieur Photo

**English** · [Français](README.fr.md)

Trieur Photo is a Windows 10/11 desktop application that sorts large photo and video
collections into chronological folders, using the real capture date read from each file's
metadata with [ExifTool](https://exiftool.org/).

```
C:\Photos_sorted\
├── 2023\
│   └── 12\           IMG_1234.jpg, IMG_1234.CR2, IMG_1234.xmp, VID_20231224_183005.mp4
├── 2024\
│   └── 08\           IMG_20240824_143256.jpg, IMG_20240824_143256_001.jpg
├── Unknown Date\     files without a reliable date
└── _Duplicates\      only if you choose that duplicate policy
```

It is built for collections of hundreds of thousands of files that must not be damaged:

- **Dry run by default.** Nothing is written until you choose Copy or Move and confirm.
- **Verified copies.** Every copy is read back from disk and compared with SHA-256 before
  it counts as done.
- **Careful moves.** A source file is deleted only after its copy has been verified and
  recorded in the journal. A move can be undone from the History tab.
- **Never overwrites.** An existing file is never replaced. A name conflict gives
  `IMG_1234_001.jpg`, `IMG_1234_002.jpg`, and so on.
- **Survives interruptions.** After a power cut or a crash, the run resumes where it
  stopped, with no loss and no duplicate.
- **Fully local.** No network connection at all. ExifTool is bundled and used read-only:
  your files' metadata is never modified.
- **French or English interface**, chosen from the top of the window.

## Contents

- [Installation](#installation)
- [First use on your collection](#first-use-on-your-collection)
- [The window, tab by tab](#the-window-tab-by-tab)
- [Sorting in place](#sorting-in-place-source--destination)
- [Removing empty folders](#removing-empty-folders)
- [How the date is chosen](#how-the-date-is-chosen)
- [Duplicates and name conflicts](#duplicates-and-name-conflicts)
- [Pause, cancel, interruptions](#pause-cancel-interruptions)
- [Undoing a move](#undoing-a-move)
- [Interface language](#interface-language)
- [Settings reference](#settings-reference)
- [Supported formats](#supported-formats)
- [Reports](#reports)
- [Where is my data?](#where-is-my-data)
- [Google Photos safe cleanup](#google-photos-safe-cleanup-new-in-120)
- [Command line](#command-line)
- [Troubleshooting](#troubleshooting)
- [Building from source](#building-from-source)
- [Documentation](#documentation)
- [License](#license)

## Installation

1. Download `TrieurPhoto-<version>-win64.zip` from the [Releases](../../releases) page, or
   from the latest successful [Actions](../../actions) run (artifact `TrieurPhoto-win64`).
2. Unzip it into a folder of your choice, for example `C:\Tools\TrieurPhoto`.
3. Run `TrieurPhoto.exe`.
4. On first launch Windows may show "Windows protected your PC" (SmartScreen), because the
   executable is not code-signed. Click **More info**, then **Run anyway**.

Nothing else needs installing: Python, Qt and ExifTool are inside the folder. The
`.sha256` file next to the zip lets you check the download
(`certutil -hashfile TrieurPhoto-<version>-win64.zip SHA256`).

To check that everything works, open a command prompt in that folder and type:

```
trieur-cli.exe --self-test
```

The self-test works in a temporary folder with 5 sample files (preview, copy, second run
that changes nothing, move, undo) and ends with `Auto-test réussi.` and exit code 0.

## First use on your collection

Follow these steps in order:

1. **Settings.** In *1. Settings*, choose your source folder(s) (suggested by default:
   `C:\Photos`) and the destination (default `C:\Photos_sorted`). Add folders to exclude if
   needed. The panel at the bottom shows in red whatever prevents going further (missing
   folder, source inside the destination, etc.).
2. **Preview (dry run).** Click *Start preview*. The application reads every file's date
   and computes where each file would go. **No file is modified.** The first preview of a
   large collection takes a while; later previews reuse the metadata cache and are much
   faster.
3. **Read the dashboard.** In *2. Preview*: file counts, dates found per source, files
   without a reliable date, duplicates, conflicts, errors, space needed. Filter the table,
   browse the proposed tree, correct a date by hand or exclude a file if needed.
4. **Copy first.** Select *Copy* at the top of the window, then go to *3. Run*. The
   originals are not touched. Check the result in the destination.
5. **Move only afterwards, if you wish.** *Move* needs an explicit confirmation. It frees
   the space in the source and can be undone from the *History* tab. At the end, the
   application offers to remove the folders left empty.

Keep a backup of your photos, whatever the tool.

## The window, tab by tab

**Top bar.** Mode: *Dry Run* (always selected at start-up), *Copy* or *Move*. Language
selector (🌐). During a preview or a run, the bar also shows the current phase, a
progress bar and *Pause* / *Cancel* buttons.

**1. Settings.** Sources, exclusions, destination (with free space), folder layout, date
options, duplicate policy and an *Advanced* panel. A live example shows where a file would
go. Any change makes the current preview out of date: Copy and Move stay disabled until a
new preview has been computed.

**2. Preview.**
- Dashboard: files found, photos, videos, total volume, dates from EXIF, from other
  metadata, from the file name, from the file system, no reliable date, duplicates, name
  conflicts, errors, space needed.
- Table: name, original path, type, size, detected date, date source, reliability,
  proposed destination, duplicate status, proposed action, status. Click a header to sort.
  Search by name or path; filter by type, date source, reliability, duplicate status,
  action, errors, warnings or renamed files.
- Proposed tree: click a folder to show only the files that would go there.
- Detail panel: why this date was chosen, the rejected candidates, the duplicate group.
- Buttons: *Exclude* / *Include again*, *Correct the date…* (the file itself is not
  modified, only its destination changes), *Open the folder*, *Export reports*.

**3. Run.** Summary of the plan, then *Start*. A confirmation window recaps the mode,
number of files, volume, destination, free space, duplicates and renamed conflicts (Move
also requires ticking a box). During the run: progress in files and bytes, speed, time
left, current file, *Pause* / *Resume* / *Cancel*. At the end: the summary, the errors and
skipped files, *Open the report*, *Open the destination* and *Remove empty folders…*.

**History.** Every preview, copy, move and undo, with their reports (HTML, CSV, folder).
*Show this preview*, *Undo this move…*, and for an interrupted run *Resume* or
*Close run*.

## Sorting in place (source = destination)

You can use the same folder as source and destination, for example to reorganise
`C:\Photos` into `C:\Photos\2024\08\…`. The settings panel shows a warning, then:

- a file already in its right folder gets the action *Already in place* and does not move;
- names already present in the target folders are reserved, so nothing is ever
  overwritten (a newcomer becomes `…_001.jpg`);
- a file is never compared with itself when looking for duplicates;
- *Move* is the sensible mode here (*Copy* would leave every original next to its copy);
- a source *inside* the destination (source `C:\Photos\New`, destination `C:\Photos`) is
  still refused. A destination inside a source is simply excluded from the scan.

## Removing empty folders

After a completed move, the application looks for the folders left empty in the sources
and offers to remove them, with the full list (*Remove empty folders* or *Later*). You can
also do it at any time with *Remove empty folders…* in *3. Run*, or with
`trieur-cli cleanup`.

- A folder counts as empty when no sub-folder is left in it and it holds only unimportant
  files: `desktop.ini`, `Thumbs.db`, `*.ini`, `.DS_Store`, `._*`, `*.tmp`, `*.lnk`,
  `.nomedia`… The list can be edited in *Advanced → Files ignored in empty folders*.
- A photo, a video, a sidecar (`.xmp`, `.aae`, `.thm`) or any other file keeps its folder,
  even if it matches a pattern. Links are not followed and keep their folder.
- Every folder is checked again just before removal: if anything appeared in the
  meantime, the folder is kept and the reason is given.
- The source roots, the destination, excluded folders and (unless you sort in place) the
  destination tree are never touched.
- A log of what was removed and kept is written to the reports folder
  (`dossiers-vides-<date>.txt`). Undoing the move recreates the removed folders.

## How the date is chosen

In order of priority, keeping only a valid date (not empty, not a "zero" date such as
1 January 1904, 1970 or 1980, not before the minimum year, not in the future):

| # | Source | Reliability |
|---|---|---|
| 1 | EXIF `DateTimeOriginal` | High |
| 2 | EXIF `CreateDate` | High |
| 3 | XMP / IPTC (including an associated `.xmp` file) | Good |
| 4 | Video metadata (QuickTime/MP4, Matroska, AVI, MTS, WMV), converted from UTC to the chosen time zone | Good |
| 5 | File name (`IMG_20240824_143256`, `2024-08-24 14.32.56`, `IMG-20240824-WA0001`, `20240824`…) | Medium |
| 6 | File modification date | Low |

Each file shows its date source, the exact metadata field and its reliability. Below the
*Minimum accepted reliability* (default *Medium*), the file goes to `Unknown Date` instead
of being sorted on a possibly wrong date. Warnings such as *inconsistent dates* (more than
48 hours between two valid candidates), *suspicious clock*, *converted from UTC* or
*unknown time* appear in the table and the reports. Details (French):
[docs/dates.md](docs/dates.md).

## Duplicates and name conflicts

Duplicates are detected with SHA-256 (size first, then a partial hash, then the full
hash), including against what is already in the destination. Three policies:

- **Skip identical files** (recommended): only one copy is sorted; the others stay where
  they are, untouched.
- **Keep everything**: identical copies are sorted too, with a `_001` suffix.
- **Duplicates folder**: the extra copies go to `_Duplicates\Year\Month`.

A file whose exact content already exists in the destination is never copied again. No
policy ever deletes a duplicate source. Different files with the same name are renamed
`_001`, `_002`…; RAW+JPEG pairs, Live Photos and sidecars get the same suffix as their main
file so they stay together. Details (French): [docs/doublons.md](docs/doublons.md).

## Pause, cancel, interruptions

- **Pause** stops the work where it is: background hashing, pending ExifTool batches and
  the copy in progress all wait. A read already under way finishes first. *Resume*
  continues.
- **Cancel** stops between two files. The current file is either finished or cleanly
  abandoned (its temporary `.trieur-part` file is removed). A cancelled run can be resumed
  from the History tab.
- **Power cut, crash, drive unplugged:** at the next start, the application offers to
  resume or close the unfinished run. A disconnected drive or a full disk stops the run
  cleanly instead of piling up errors.

## Undoing a move

*History* → select the move → *Undo this move…*. Each file goes back to its original
place, unless it was modified since or its original place is now taken: it is then left
where it is and reported. Folders created by the move and left empty are removed; folders
removed by the empty-folder clean-up are recreated. An undo can itself be interrupted and
resumed.

## Interface language

Pick *Français* or *English* in the 🌐 selector at the top of the window. The choice is
saved and the application offers to restart to apply it. On first launch, the language
follows Windows (French for a French Windows, English otherwise). Reports and the command
line follow the same choice; `trieur-cli --lang en|fr` overrides it for one command, and
the `TRIEUR_LANG` environment variable overrides it everywhere.

Folder names created in the destination (`Unknown Date`, `_Duplicates`, month names) do not
depend on the interface language, so switching language never splits a collection.

## Settings reference

| Panel | Setting | Default |
|---|---|---|
| Sources | One or more folders, scanned recursively | `C:\Photos` |
| Exclusions | Excluded folders (with all their sub-folders) | none |
| | Patterns: folder or file names, wildcards, extensions (`*cache*`, `.thumbnails`, `*.tmp`) | none |
| Destination | Destination folder, free space shown | `C:\Photos_sorted` |
| Organisation | Year / Month (`2024\08\`), Year / Month / Day (`2024\08\24\`), Year / Month with name (`2024\08 - August\`) | Year / Month |
| Dates | Minimum accepted reliability (Low, Medium, Good, High) | Medium |
| | Minimum valid year | 1990 |
| | Time zone for UTC video dates | Windows time zone |
| Duplicates | Skip identical / keep everything / `_Duplicates` folder | Skip identical |
| Advanced | Photo, video and sidecar extensions (*Default extensions* button) | see [Supported formats](#supported-formats) |
| | ExifTool processes (0 = automatic) | automatic |
| | Files per ExifTool batch | 200 |
| | Hashing threads | 2 |
| | Month name language for "Year / Month with name" | English |
| | CSV separator (semicolon for French Excel, comma, tab) | semicolon |
| | Follow symbolic links and junctions | off |
| | Skip OneDrive "online-only" files (avoids downloading them) | on |
| | Also write an HTML report | on |
| | Files ignored in empty folders | `desktop.ini *.ini thumbs.db ehthumbs.db .ds_store ._* *.tmp *.lnk .nomedia …` |
| Top bar | Interface language | Windows language |

A free-space margin (5 % of the volume to write, at least 1 GB) is required before a copy
or move starts.

## Supported formats

- **Photos:** JPEG (`.jpg .jpeg .jpe`), PNG, HEIC/HEIF, TIFF, WebP, AVIF, GIF, BMP.
- **RAW:** CR2, CR3, CRW, NEF, NRW, ARW, SRF, SR2, RAF, DNG, ORF, RW2, PEF, SRW, X3F, 3FR,
  IIQ, RWL.
- **Videos:** MP4, M4V, MOV, QT, AVI, MKV, WebM, MTS, M2TS, M2T, WMV, 3GP, 3G2, MPG, MPEG.
- **Sidecars** (follow their main file): XMP, AAE, THM.

All lists can be edited in *Advanced*. Other files are ignored and stay where they are.

## Reports

Each preview, copy, move and undo writes a CSV report (`rapport.csv`, UTF-8 with BOM, opens
directly in Excel) and, unless disabled, an HTML report (`rapport.html`, self-contained,
no external resource). Columns: source path, destination path, chosen date, date source
and metadata field, reliability, type, size, duplicate status and group, name conflict,
probable variant, action, status, SHA-256 verification, errors and warnings. Reports are
written in the interface language. Moves also write `manifest.jsonl`, which undo relies
on.

## Where is my data?

In `%LOCALAPPDATA%\TrieurPhoto`:

| Item | Location |
|---|---|
| Settings | `config.json` |
| Metadata cache, plans, journal, history | `state.db` (SQLite) |
| Reports and manifest of each run | `reports\<run id>\rapport.csv`, `rapport.html`, `manifest.jsonl` |
| Empty-folder clean-up logs | `reports\dossiers-vides-<date>.txt` |
| Technical log | `logs\trieur.log` |
| Google Photos module: settings, reports, browser profiles | `gphotos.json`, `reports\gphotos\<account>\`, `gphotos\` |

Deleting this folder resets the application without touching your photos.
`--data-dir` (command line) uses another folder.

## Google Photos safe cleanup (new in 1.2.0)

Frees Google Photos space by moving to the Google Photos **trash** only the photos and
videos that have an identical copy on your own drives. Switch to it with
**Workspace: Google Photos cleanup** at the top of the window. Five tabs:

1. **Sources**: local folders (permanent library or transit), Google accounts (address
   only, never a password), backup policy (default: two verified copies on two separate
   physical drives). An account is read **directly in its browser** (new in 1.3.0: click
   *Open the sign-in browser*, sign in, leave the window open), or from its Google
   Takeout exports if you add some (ZIP files are read without extraction).
2. **Dashboard**: *Run the analysis* takes the Google Photos inventory, indexes, compares and makes one dry run per
   account. It changes nothing.
3. **Results**: every cloud item with its colour (green = exact copy, all checks passed;
   orange = manual review; red = local backup missing; grey = excluded; blue = pending),
   filters, preview and the reason for each refusal.
4. **Manual review**: exported and local versions side by side, synchronised zoom,
   metadata differences.
5. **Cleanup**: open each dry-run report, approve it (typed phrase, account check, phone
   auto-backup turned off), open the sign-in browser (Edge or Chrome on a dedicated
   profile: **you** sign in), then start. Several accounts run at the same time. The
   first campaign stops after a pilot batch of 5 items for you to check.

Only exact binary copies (level 1, SHA-256) are ever moved automatically, and only after
re-hashing the local copies and the original downloaded from Google Photos. The
application never empties the trash, never deletes permanently and never touches your
local files. Full guide (French): [docs/gphotos.md](docs/gphotos.md).

## Command line

`trieur-cli.exe` drives the same engine, for scripts or scheduled tasks:

```
trieur-cli.exe preview --source C:\Photos --dest C:\Photos_sorted   # dry run, prints a run id
trieur-cli.exe execute <run_id> --mode copy --yes
trieur-cli.exe execute <run_id> --mode move --yes
trieur-cli.exe resume <run_id> [--retry-failed]
trieur-cli.exe close <run_id>
trieur-cli.exe undo <run_id> --yes
trieur-cli.exe cleanup --source C:\Photos --dest C:\Photos_sorted [--yes]
trieur-cli.exe report <run_id>
trieur-cli.exe history
trieur-cli.exe scan --source C:\Photos
trieur-cli.exe gphotos analyze      # Google Photos: analysis and dry run only
```

| Option | Meaning |
|---|---|
| `--lang en\|fr` | Language of the output and reports |
| `--data-dir <folder>` | Data folder (default `%LOCALAPPDATA%\TrieurPhoto`) |
| `--quiet` | Less output |
| `--self-test` | Run the self-test and exit |
| `--version` | Show the version |
| `--config config.json` | Load settings from a file (the GUI's `config.json` works) |
| `--source <folder>` | Source folder, repeatable |
| `--dest <folder>` | Destination folder |
| `--exclude <folder>` | Excluded folder, repeatable |
| `--pattern <pattern>` | Exclusion pattern, repeatable |
| `--hierarchy year_month\|year_month_day\|year_month_name` | Folder layout |
| `--duplicates skip_identical\|keep_all\|separate_folder` | Duplicate policy |
| `--min-reliability 1..4` | 1 = low, 2 = medium, 3 = good, 4 = high |

The configuration options apply to `scan`, `preview` and `cleanup`. Without `--yes`,
`execute`, `undo` and `cleanup` change nothing. `trieur-cli.exe <command> --help` lists every option.

## Troubleshooting

- **"ExifTool cannot be found"**: the `_internal\exiftool` folder was deleted or quarantined
  by an antivirus. Unzip the archive again.
- **SmartScreen or antivirus warning**: the executable is not signed. You can build it
  yourself from the sources (see below).
- **A run was interrupted**: at the next start the application offers to resume or close
  it. Closing leaves every file where it is.
- **Very long paths, accents, network shares (UNC)**: supported (`\\?\` prefix, Unicode).
- **OneDrive "online-only" files** are skipped by default so as not to download the whole
  cloud; untick the option to include them.
- **The preview feels slow**: the first one reads every file; later ones use the cache.
  More ExifTool processes help on an SSD, fewer on a USB hard disk.
- **Pause does not stop instantly**: a file already being read or hashed finishes first,
  then everything waits.
- **An unexplained problem**: attach `%LOCALAPPDATA%\TrieurPhoto\logs\trieur.log` to your
  report.

## Building from source

Requirements: Windows 10/11, Python 3.12, [uv](https://docs.astral.sh/uv/).

```powershell
powershell -ExecutionPolicy Bypass -File scripts\setup.ps1   # dependencies + ExifTool
uv run trieur-gui                                            # run from source
uv run pytest                                                # tests
powershell -ExecutionPolicy Bypass -File scripts\build.ps1   # exe + zip in dist\
```

`build.ps1` installs the dependencies, downloads ExifTool (checksum verified), runs ruff,
mypy, import-linter and the tests, builds with PyInstaller (`packaging/trieur.spec`), runs
the executable's self-test and produces `dist\TrieurPhoto-<version>-win64.zip` with its
SHA-256. On GitHub, the `CI` workflow tests on Linux and Windows and publishes the zip as
an artifact; pushing a `v*` tag creates a release.

Code layout: `src/trieur/core` (engine, no Qt; `fsops.py` is the only module that writes
user files), `src/trieur/gui` (PySide6 interface), `src/trieur/cli.py`,
`src/trieur/i18n.py` + `i18n_en.py` (English catalogue, checked for completeness by the
tests). Architecture, tests and the Wine build recipe (French):
[docs/developpement.md](docs/developpement.md).

## Documentation

Technical documents (French):

- [docs/securite.md](docs/securite.md): safety model (dry run, verified copy, journal,
  resume, undo)
- [docs/dates.md](docs/dates.md): date detection and time zones
- [docs/doublons.md](docs/doublons.md): duplicates, name conflicts, sidecars
- [docs/exigences.md](docs/exigences.md): requirements and where each one is covered
- [docs/decisions.md](docs/decisions.md): design decisions
- [docs/developpement.md](docs/developpement.md): architecture, tests, build
- [docs/gphotos.md](docs/gphotos.md): Google Photos safe cleanup
- [docs/release-notes.md](docs/release-notes.md): what changed in each version

## License

MIT for Trieur Photo (see [LICENSE](LICENSE)). ExifTool (Phil Harvey), Qt/PySide6 and
Python are distributed under their own licenses: see
[THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md).
