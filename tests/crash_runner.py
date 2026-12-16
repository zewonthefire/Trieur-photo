"""Subprocess helper for crash tests: run an execution that may be killed mid-way.

Usage: python -m tests.crash_runner DATA_DIR PREVIEW_RUN CONFIG_JSON MODE
The environment variable TRIEUR_CRASH_AT=<point>:<n> makes fsops call os._exit.
"""

from __future__ import annotations

import sys
from pathlib import Path

from trieur.core.api import Engine
from trieur.core.config import Config
from trieur.core.models import Mode


def main() -> int:
    data, run, cfg_json, mode = sys.argv[1:5]
    engine = Engine(Path(data))
    cfg = Config.from_json(Path(cfg_json).read_text(encoding="utf-8"))
    engine.execute(run, cfg, Mode(mode))
    engine.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
