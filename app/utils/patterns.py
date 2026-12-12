from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Optional

DEFAULTS = {
    "folder": "[{catno}] {artist} - {title} ({year})",
    "track": "{nn} - {artist} - {title}{ext}",
}

SETTINGS_DIR = Path("data/settings")
SETTINGS_DIR.mkdir(parents=True, exist_ok=True)
PATTERN_FILE = SETTINGS_DIR / "rename_patterns.json"


def load_patterns() -> Dict[str, str]:
    if PATTERN_FILE.exists():
        try:
            data = json.loads(PATTERN_FILE.read_text(encoding="utf-8"))
            out = dict(DEFAULTS)
            out.update({k: str(v) for k, v in (data or {}).items() if isinstance(v, (str, int))})
            return out
        except Exception:
            return dict(DEFAULTS)
    return dict(DEFAULTS)


def save_patterns(pats: Dict[str, str]) -> None:
    settings = dict(DEFAULTS)
    try:
        settings.update({k: str(v) for k, v in (pats or {}).items() if k in ("folder", "track")})
    except Exception:
        pass
    PATTERN_FILE.write_text(json.dumps(settings, ensure_ascii=False, indent=2), encoding="utf-8")


def render_folder_pattern(pattern: str, artist: str, title: str, year: Optional[int], catno: str) -> str:
    y = str(year) if year else ""
    c = (catno or "").replace(" ", "")
    return (pattern or DEFAULTS["folder"]).format(artist=artist or "", title=title or "", year=y, catno=c).strip()


def render_track_pattern(pattern: str, artist: str, title: str, nn: int, ext: str) -> str:
    num = f"{max(1, nn):02d}"
    e = ext if ext.startswith(".") else (("." + ext) if ext else "")
    return (pattern or DEFAULTS["track"]).format(artist=artist or "", title=title or "", nn=num, ext=e).strip()
