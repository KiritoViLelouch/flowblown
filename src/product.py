"""Presentation only. Never derive data paths, credential targets or wire IDs from branding."""

import json
from pathlib import Path


_metadata = json.loads(Path(__file__).with_suffix(".json").read_text(encoding="utf-8"))
NAME = _metadata["name"]
VERSION = _metadata["version"]
DISPLAY = f"{NAME} {VERSION}"
COMPATIBILITY = _metadata["compatibility"]
