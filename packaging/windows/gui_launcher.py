"""Entry point frozen into `quadrafiles.exe` (the windowed, no-console build).

A Start-menu or desktop launch has no terminal and no flags, so this always
asks `cli.main` for the native window (a folder argument still works:
`quadrafiles.exe C:\\src`). A windowed exe has no stdout/stderr, so anything
the app prints would raise instead; both are pointed at a log file under
`%LOCALAPPDATA%\\Quadrafiles` so a startup failure leaves something to read.
"""

import os
import sys


def _attach_log() -> None:
    if sys.stdout is not None and sys.stderr is not None:
        return
    base = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "Quadrafiles")
    try:
        os.makedirs(base, exist_ok=True)
        log = open(os.path.join(base, "quadrafiles.log"), "w", encoding="utf-8", buffering=1)
    except OSError:
        log = open(os.devnull, "w")
    sys.stdout = sys.stdout or log
    sys.stderr = sys.stderr or log


_attach_log()

from quadrafiles.cli import main  # noqa: E402

args = sys.argv[1:]
if "--native" not in args:
    args.append("--native")

raise SystemExit(main(args))
