"""Entry point frozen into the single-file `quadrafiles-tui` Linux binary.

It always starts the terminal UI, whatever else is on the command line, so it
never needs a GTK runtime.
"""

import sys

from quadrafiles.cli import main

args = sys.argv[1:]
if not any(a in args for a in ("--tui", "--help", "-h", "--version", "--dump", "--headless")):
    args.append("--tui")

raise SystemExit(main(args))
