"""State files of the simulation: small, written as a whole, and never in the way of a start."""

from __future__ import annotations

import json
import logging
import os
from collections.abc import Callable
from contextlib import suppress
from pathlib import Path
from typing import Any

from pachart.clock import Clock
from pachart.logs import Failures

_log = logging.getLogger("pachart.sim")


class StateFile:
    """What a part of the simulation has to know after a restart. Without a path nothing is kept."""

    def __init__(self, path: Path | None, clock: Clock) -> None:
        self._path = path
        self._failures = Failures(_log, clock)

    def save(self, data: object) -> None:
        """Replace the file in one step, so that a crash leaves either the old or the new content. When that
        fails it is logged, and the simulation goes on."""
        if self._path is None:
            return
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            draft = self._path.with_suffix(".tmp")
            draft.write_text(json.dumps(data), encoding="utf-8")
            os.replace(draft, self._path)
        except OSError:
            self._failures.log("save", "cannot save the state in %s", self._path)

    def load[T](self, build: Callable[[Any], T]) -> T | None:
        """What `build` makes of the content, None when nothing was saved. A file that is of no use is put
        aside."""
        if self._path is None:
            return None
        try:
            return build(json.loads(self._path.read_text(encoding="utf-8")))
        except FileNotFoundError:
            return None
        except (OSError, ValueError, LookupError, TypeError, AttributeError) as error:
            _log.warning("cannot use %s (%s), so it is put aside and all starts afresh", self._path, error)
            with suppress(OSError):
                os.replace(self._path, self._path.with_suffix(".broken"))
            return None
