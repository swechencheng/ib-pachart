"""The configuration of every test, made out of the samples.

The files in `config/` itself belong to this computer. git ignores them, and a fresh clone has none.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from pachart.config import ROOT

SAMPLES = sorted((ROOT / "config").glob("*.json.sample"))


def sample_config(folder: Path) -> Path:
    """Fills the folder with the three files as the README makes them out of the samples."""
    folder.mkdir(parents=True, exist_ok=True)
    for sample in SAMPLES:
        shutil.copyfile(sample, folder / sample.stem)
    return folder
