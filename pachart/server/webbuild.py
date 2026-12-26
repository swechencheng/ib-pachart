"""The built page on disk: `web/dist`, as `npm run build` leaves it."""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Final

_FILE_NAME: Final = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9._-]*")
_BESIDE_THE_PAGE: Final = frozenset({".svg", ".png", ".ico", ".webmanifest"})

_log = logging.getLogger("pachart.server.webbuild")


class WebBuild:
    def __init__(self, folder: Path) -> None:
        self._folder = folder
        self._stamp: int | None = None
        self._id = ""

    @property
    def id(self) -> str:
        """Changes with every build, also while the server runs; empty as long as there has been none. The
        build tool empties the folder first: until it is done the last build counts."""
        path = self._folder / "build.json"
        try:
            stamp = path.stat().st_mtime_ns
        except OSError:
            return self._id
        if stamp != self._stamp:
            self._stamp, self._id = stamp, _read_id(path) or self._id
        return self._id

    def page(self) -> Path | None:
        return _existing(self._folder / "index.html")

    def asset(self, name: str) -> Path | None:
        """A file whose name changes with its content."""
        return _existing(self._folder / "assets" / name) if _FILE_NAME.fullmatch(name) else None

    def extra(self, name: str) -> Path | None:
        """The icon and the manifest, which lie beside the page under fixed names."""
        if not _FILE_NAME.fullmatch(name) or Path(name).suffix not in _BESIDE_THE_PAGE:
            return None
        return _existing(self._folder / name)


def _existing(path: Path) -> Path | None:
    return path if path.is_file() else None


def _read_id(path: Path) -> str:
    try:
        found = json.loads(path.read_bytes())["id"]
    except (OSError, ValueError, TypeError, KeyError) as error:
        _log.warning("cannot read %s: %r", path.name, error)
        return ""
    if isinstance(found, str):
        return found
    _log.warning("%s does not name a build", path.name)
    return ""
