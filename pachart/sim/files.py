"""State files of the simulation: small, written as a whole, and never in the way of a start."""

from __future__ import annotations

import json
import logging
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

_log = logging.getLogger("pachart.sim")


def save(path: Path, data: object) -> None:
    """Replace the file in one step, so that a crash leaves either the old or the new content."""
    path.parent.mkdir(parents=True, exist_ok=True)
    draft = path.with_suffix(".tmp")
    draft.write_text(json.dumps(data), encoding="utf-8")
    os.replace(draft, path)


def load[T](path: Path, build: Callable[[Any], T]) -> T | None:
    """What `build` makes of the content, None without a file. A file that makes no sense is put aside."""
    try:
        return build(json.loads(path.read_text(encoding="utf-8")))
    except FileNotFoundError:
        return None
    except (ValueError, LookupError, TypeError) as error:
        aside = path.with_suffix(".broken")
        os.replace(path, aside)
        _log.warning("cannot use %s (%s): it is %s now, and the simulation starts afresh", path, error, aside)
        return None
