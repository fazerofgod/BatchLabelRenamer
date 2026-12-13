from __future__ import annotations
import logging
import re
import time
import unicodedata
from pathlib import Path
from typing import Iterable, List, Tuple, Optional
from urllib.parse import unquote

from rapidfuzz import fuzz, process
from natsort import natsorted

logger = logging.getLogger(__name__)


def natural_sort(items: Iterable[str]) -> List[str]:
    return list(natsorted(items, alg=0))


def list_subdirs(parent: str) -> List[str]:
    """Noms des sous-dossiers de `parent` (hors cachés « . ») : ceux qui commencent par un caractère spécial
    d'abord, puis ordre lexicographique sans casse ni accents. OSError si illisible."""
    import os
    def key(n: str):
        flat = "".join(c for c in unicodedata.normalize("NFKD", n) if not unicodedata.combining(c)).casefold()
        return (n[:1].isalnum(), flat, n)
    with os.scandir(parent) as it:
        return sorted((e.name for e in it if not e.name.startswith(".") and e.is_dir()), key=key)


def normalize_text(s: str) -> str:
    """
    Normalise les textes pour matching: lower, strip accents, reduce spaces.
    """
    if s is None:
        return ""
    s = s.strip().lower()
    s = unicodedata.normalize("NFD", s)
    s = "".join(ch for ch in s if unicodedata.category(ch) != "Mn")
    s = re.sub(r"[\[\]\(\)\{\}_\-\.]+", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def extract_label_id_from_url(url: str) -> Optional[int]:
    """
    Extrait l'ID numérique du label depuis une URL Discogs.
    """
    if not url:
        return None
    m = re.search(r"/label/(\d+)(?:-[^/?#]+)?", url)
    if m:
        try:
            return int(m.group(1))
        except Exception:
            return None
    return None


def best_release_match(folder_name: str, candidates: List[Tuple[str, object]]) -> Tuple[Optional[object], int]:
    """
    Retourne (payload, score) du meilleur match fuzzy pour folder_name parmi candidates.
    candidates: liste de (normalized_key, payload)
    """
    query = normalize_text(folder_name)
    if not query or not candidates:
        return None, 0
    keys = [c[0] for c in candidates]
    best = process.extractOne(query, keys, scorer=fuzz.token_set_ratio)
    if not best:
        return None, 0
    idx = best[2]  # index dans keys
    score = int(best[1])
    return candidates[idx][1], score


def ensure_directory(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)


def backoff_sleep(attempt: int) -> None:
    # backoff exponentiel léger pour respecter l'API Discogs
    time.sleep(min(1.0 * (attempt + 1), 5.0))


def decode_percent_encoded(s: str) -> str:
    """
    Décodage sûr des séquences percent-encodées (ex: Ondul%C3%A9 -> Ondulé).
    Ne modifie pas les chaînes qui n'en contiennent pas.
    """
    if not isinstance(s, str):
        return s
    try:
        return unquote(s)
    except Exception:
        return s
