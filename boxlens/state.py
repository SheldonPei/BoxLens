"""Local project paths and reviewed-negative persistence."""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile

from .data import dataset_config_path


@dataclass(frozen=True)
class Project:
    source: Path
    image_root: Path | None = None
    label_root: Path | None = None
    classes_file: Path | None = None

    def state_dir(self, root: Path) -> Path:
        source = self.source.resolve()
        automatic = self.image_root is None and self.label_root is None and self.classes_file is None
        source = dataset_config_path(source, discover=automatic) or source
        parts = [
            os.path.normcase(str(path.resolve())) if path is not None else ""
            for path in (source, self.image_root, self.label_root, self.classes_file)
        ]
        identifier = hashlib.sha256("\0".join(parts).encode("utf-8")).hexdigest()[:24]
        return root / identifier

    def scan_options(self):
        return {
            "image_root": self.image_root,
            "label_root": self.label_root,
            "classes_file": self.classes_file,
        }


def load_negatives(state_dir: Path) -> dict[str, str]:
    path = state_dir / "negatives.json"
    try:
        content = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    if not isinstance(content, dict) or any(not isinstance(value, str) for value in content.values()):
        raise ValueError(f"负样本复核记录格式无效：{path}")
    return content


def save_negatives(state_dir: Path, negatives: dict[str, str]):
    state_dir.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=state_dir, mode="w", encoding="utf-8", delete=False) as handle:
        path = Path(handle.name)
        try:
            json.dump(negatives, handle, ensure_ascii=False, indent=2)
            handle.flush()
        except Exception:
            handle.close()
            path.unlink(missing_ok=True)
            raise
    try:
        path.replace(state_dir / "negatives.json")
    finally:
        path.unlink(missing_ok=True)
