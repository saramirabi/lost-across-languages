"""Run the pinned Study 1 statistics. Does not edit labels or earlier outputs."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from lal.study1_stats import main

if __name__ == "__main__":
    raise SystemExit(main())
