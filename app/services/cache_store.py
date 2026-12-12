from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Optional

log = logging.getLogger(__name__)

BASE_DIR = Path("data/cache")
META_DIR = BASE_DIR / "meta"


def ensure_dirs() -> None:
    try:
        META_DIR.mkdir(parents=True, exist_ok=True)
    except Exception:
        pass


def label_meta_path(label_id: int | str) -> Path:
    ensure_dirs()
    return META_DIR / f"label_{label_id}.json"


def release_meta_path(release_id: int | str) -> Path:
    ensure_dirs()
    return META_DIR / f"release_{release_id}.json"


def get_json(path: Path) -> Optional[Any]:
    try:
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8", errors="ignore"))
    except Exception as e:
        log.debug("Cache get_json KO: %s", e)
    return None


def set_json(path: Path, data: Any) -> None:
    try:
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception as e:
        log.debug("Cache set_json KO: %s", e)
