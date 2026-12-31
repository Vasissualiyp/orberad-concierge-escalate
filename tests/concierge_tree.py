"""Where the concierge's checkout is, for the tests that run the two plugins together:
``ORBERAD_CONCIERGE_TREE``, else a directory ``orberad-concierge`` beside this one."""

from __future__ import annotations

import os
import tomllib
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
TREE = Path(os.environ.get("ORBERAD_CONCIERGE_TREE") or REPO.parent / "orberad-concierge").resolve()
WHY = (
    "needs a checkout of the plugin concierge (0.3 or later) with its tests: set "
    "ORBERAD_CONCIERGE_TREE or clone orberad-concierge beside this directory"
)


def _usable() -> bool:
    try:
        found = tomllib.loads((TREE / "plugin.toml").read_text(encoding="utf-8"))
        major, minor = (int(x) for x in found["version"].split(".")[:2])
    except (OSError, ValueError, KeyError):
        return False
    return (major, minor) >= (0, 3) and (TREE / "tests" / "fakeengine.py").is_file()


needs_concierge = pytest.mark.skipif(not _usable(), reason=WHY)
