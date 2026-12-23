"""The owner's verdict on each recorded wake and near miss, in labels.json beside the clips."""

from __future__ import annotations

import json
import os
import re
import tempfile
import threading
from pathlib import Path
from typing import Literal, cast

Label = Literal["eu", "nao", "descartar"]
_CLIP_NAME = re.compile(r"\d{8}T\d{6}Z_\d\.\d\d\.wav")


def list_clips(clips: Path) -> list[str]:
    """Wake and near-miss clips, newest first. Commands need no label and are never listed."""
    names = [
        prefix + path.name
        for folder, prefix in ((clips, ""), (clips / "near", "near/"))
        for path in folder.glob("*.wav")
        if _CLIP_NAME.fullmatch(path.name) and path.is_file() and not path.is_symlink()
    ]
    return sorted(names, key=lambda name: name.rsplit("/", 1)[-1], reverse=True)


class LabelStore:
    def __init__(self, path: Path) -> None:
        self._path = path
        self._lock = threading.Lock()

    def all(self) -> dict[str, Label]:
        """Every label; a damaged file raises ValueError so that it is never overwritten."""
        try:
            text = self._path.read_text("utf-8")
        except FileNotFoundError:
            return {}
        labels = json.loads(text)
        if not isinstance(labels, dict):
            raise ValueError(f"{self._path.name} is not a JSON object")
        return cast("dict[str, Label]", labels)

    def set(self, name: str, label: Label | None) -> None:
        with self._lock:
            labels = self.all()
            if label is None:
                labels.pop(name, None)
            else:
                labels[name] = label
            handle, temporary = tempfile.mkstemp(dir=self._path.parent, suffix=".tmp")  # 0600
            try:
                with os.fdopen(handle, "w", encoding="utf-8") as out:
                    json.dump(labels, out, indent=1)
                    out.flush()
                    os.fsync(out.fileno())
                Path(temporary).replace(self._path)
            finally:
                Path(temporary).unlink(missing_ok=True)
