"""Entry point frozen into `quadrafiles-tui.exe` (the console build).

Run it from Windows Terminal, PowerShell or cmd: it always starts the
terminal UI, whatever else is on the command line.
"""

import sys

from quadrafiles.cli import main

args = sys.argv[1:]
if not any(a in args for a in ("--tui", "--help", "-h", "--version", "--dump", "--headless")):
    args.append("--tui")

raise SystemExit(main(args))
