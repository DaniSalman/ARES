"""Blue-agent test configuration: puts ``tests/blue`` (``bluefakes``, ``v2fakes``) and
``tests/blue/arms`` (``armkit``) on ``sys.path``."""

from __future__ import annotations

import sys
from pathlib import Path

for _sub in ("", "arms"):
    _path = str(Path(__file__).parent / _sub) if _sub else str(Path(__file__).parent)
    if _path not in sys.path:
        sys.path.insert(0, _path)
