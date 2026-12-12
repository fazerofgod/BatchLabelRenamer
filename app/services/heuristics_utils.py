from __future__ import annotations
import re
from pathlib import Path
from typing import Dict, List, Optional

from app.core.utils import decode_percent_encoded

def parse_release_tokens_from_folder(name: str) -> Dict[str, str]:
    s = decode_percent_encoded(name or "")
    # Ex: [OND001] Artist - Title (2015) -> capture artist/title/year
    m = re.search(r"\[(?P<cat>[^\]]+)\]\s*(?P<artist>[^-]+)\s*-\s*(?P<title>[^\(]+)(?:\((?P<year>\d{4})\))?", s)
    if m:
        return {k: (v.strip() if v else "") for k, v in m.groupdict().items()}
    # fallback grossier "Artist - Title"
    m = re.search(r"(?P<artist>[^-]+)\s*-\s*(?P<title>.+)", s)
    if m:
        return {k: (v.strip() if v else "") for k, v in m.groupdict().items()}
    return {}

def build_heuristic_folder_proposals(current_name: str) -> List[str]:
    info = parse_release_tokens_from_folder(current_name)
    artist = info.get("artist", "")
    title = info.get("title", "")
    year = info.get("year", "")
    cat = info.get("cat", "") or ""
    cat = re.sub(r"\s+", "", cat)
    props: List[str] = []
    if cat and artist and title and year:
        props.append(f"[{cat}] {artist} - {title} ({year})")
    if cat and artist and title:
        props.append(f"[{cat}] {artist} - {title}")
    if artist and title:
        props.append(f"{artist} - {title}")
    if title:
        props.append(title)
    # dédup
    out: List[str] = []
    seen = set()
    for p in props:
        if p and p not in seen:
            seen.add(p)
            out.append(p)
    return out or [decode_percent_encoded(current_name)]

def build_heuristic_track_proposals(artist_h: Optional[str], title_h: Optional[str], file_name: str, idx: int) -> List[str]:
    """
    Forcer systématiquement 'NN - ...'
    """
    artist = (artist_h or "").strip()
    title = (title_h or Path(file_name).stem).strip()
    ext = Path(file_name).suffix
    nn = f"{idx + 1:02d}"
    candidates = [
        f"{nn} - {artist} - {title}{ext}" if artist else f"{nn} - {title}{ext}",
        f"{nn} - {title}{ext}",
        f"{artist} - {title}{ext}" if artist else f"{title}{ext}",
    ]
    # dédup
    out: List[str] = []
    seen = set()
    for c in candidates:
        if c not in seen:
            seen.add(c)
            out.append(c)
    return out
