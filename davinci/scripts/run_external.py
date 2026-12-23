"""Start ShuffleCut outside Resolve (needs Resolve Studio external scripting)."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from shufflecut.main import run

if __name__ == "__main__":
    raise SystemExit(run())
