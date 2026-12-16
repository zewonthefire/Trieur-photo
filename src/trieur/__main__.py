"""Entry point: ``python -m trieur`` starts the GUI, or the CLI for a CLI command."""

from __future__ import annotations

import sys

CLI_WORDS = frozenset({"scan", "preview", "execute", "resume", "close", "undo", "report",
                       "history", "cleanup", "--self-test", "--data-dir", "--quiet", "--lang",
                       "--version", "-h",
                       "--help"})


def main() -> int:
    args = sys.argv[1:]
    if args and args[0] in CLI_WORDS:
        from trieur.cli import main as cli_main

        code: int = cli_main(args)
        return code
    from trieur.gui.app import main as gui_main

    return gui_main([sys.argv[0], *(a for a in args if a != "--gui")])


if __name__ == "__main__":
    sys.exit(main())
