"""Select 120 Study 2 seed conversations. Does not edit Study 1 label files."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from lal.study2_seeds import run

if __name__ == "__main__":
    raise SystemExit(run())
