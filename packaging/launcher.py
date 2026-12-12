"""Entry point of the packaged exe: no arguments opens the window; ``selftest --out f.json`` etc. work too."""

from __future__ import annotations

import os
import sys

# A windowed exe has no console: give print() somewhere harmless to go.
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115

from cherrytale_auto.cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:] or ["gui"]))
