"""Pytest configuration for the ML pipeline tests.

Adds the `ml/` directory to `sys.path` so `training.*` and `evaluation.*` are
importable when the suite is run from inside the container or from the host.
"""

from __future__ import annotations

import sys
from pathlib import Path

ML_ROOT = Path(__file__).resolve().parent
if str(ML_ROOT) not in sys.path:
    sys.path.insert(0, str(ML_ROOT))
