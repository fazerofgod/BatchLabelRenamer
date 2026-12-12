"""
Positions de pistes (vinyle, CD, numérique) -> ordre de lecture et numéro de piste global.

Exemples de positions : "A1", "A2", "B1", "A1a", "Side A - 1", "AA1", "C3", "1", "CD1-3", "".
Ordre : vinyle (face A, B, C..., puis n°, puis sous-piste), puis numérique/CD (disque, n°),
puis positions inconnues dans leur ordre d'origine. Le numéro global est continu : B1 suit A2.
"""
from __future__ import annotations

import re
from typing import List, NamedTuple, Optional, Sequence, Tuple

__all__ = [
    "Position", "parse_position", "position_sort_key", "order_tracks",
    "global_track_numbers", "position_from_filename", "strip_position_prefix",
    "normalize_position", "natural_key",
]


class Position(NamedTuple):
    kind: str          # "vinyl" | "number" | "unknown"
    side: str = ""     # "A", "B", "AA"...
    disc: int = 0
    num: int = 0
    sub: str = ""      # "a" dans "A1a"
    raw: str = ""


_VINYL_RE = re.compile(
    r"^(?:(?:side|face)\s*)?([A-Z]{1,2})\s*(?:[-–.:]\s*)?(\d{1,3})?\s*((?-i:[a-z]))?$", re.I
)
_NUMBER_RE = re.compile(r"^(?:(?:cd|disc|disk|dvd)\s*)?(?:(\d{1,2})\s*[-.]\s*)?(\d{1,3})$", re.I)


def parse_position(pos: Optional[str]) -> Position:
    s = (pos or "").strip()
    if not s:
        return Position("unknown", raw=s)
    m = _NUMBER_RE.match(s)
    if m:
        return Position("number", disc=int(m.group(1) or 1), num=int(m.group(2)), raw=s)
    m = _VINYL_RE.match(s)
    if m:
        return Position(
            "vinyl", side=m.group(1).upper(), num=int(m.group(2) or 0),
            sub=(m.group(3) or "").lower(), raw=s,
        )
    return Position("unknown", raw=s)


_KIND_RANK = {"vinyl": 0, "number": 1, "unknown": 2}


def position_sort_key(pos: Optional[str], original_index: int = 0) -> Tuple:
    p = parse_position(pos)
    # "A" < "AA" < "B" : l'ordre de chaîne suit l'ordre des faces (A, AA, B, C, D...)
    return (_KIND_RANK[p.kind], p.side, p.disc, p.num, p.sub, original_index)


def order_tracks(positions: Sequence[Optional[str]]) -> List[int]:
    """Indices d'origine triés dans l'ordre de lecture."""
    return sorted(range(len(positions)), key=lambda i: position_sort_key(positions[i], i))


def global_track_numbers(positions: Sequence[Optional[str]]) -> List[int]:
    """Numéro global (1..N) de chaque piste, aligné sur l'ordre d'entrée."""
    out = [0] * len(positions)
    for n, i in enumerate(order_tracks(positions), start=1):
        out[i] = n
    return out


def normalize_position(pos: Optional[str]) -> str:
    """Forme canonique pour comparer deux positions ("Side A - 1" == "A1", "01" == "1")."""
    p = parse_position(pos)
    if p.kind == "vinyl":
        return f"{p.side}{p.num or ''}{p.sub}"
    if p.kind == "number":
        return f"{p.disc}-{p.num}"
    return p.raw.strip().upper()


# Position en tête de nom de fichier : "A1. Titre", "B2 - Titre", "A1a_Titre", "01 - Titre", "02.Titre"
_FILE_VINYL_RE = re.compile(r"^\s*(?:side\s*)?([A-Z]{1,2})(\d{1,2})((?-i:[a-z]))?(?=$|[\s._\-)\]])", re.I)
_FILE_NUM_RE = re.compile(r"^\s*(\d{1,3})(?=$|[\s._\-)\]])")


def position_from_filename(stem: str) -> Optional[str]:
    s = stem or ""
    m = _FILE_VINYL_RE.match(s)
    if m:
        return f"{m.group(1).upper()}{int(m.group(2))}{(m.group(3) or '').lower()}"
    m = _FILE_NUM_RE.match(s)
    if m:
        return str(int(m.group(1)))
    return None


def strip_position_prefix(stem: str) -> str:
    """'A1. The Night - Energy' -> 'The Night - Energy' (inchangé si aucune position)."""
    s = stem or ""
    m = _FILE_VINYL_RE.match(s) or _FILE_NUM_RE.match(s)
    if not m:
        return s.strip()
    rest = re.sub(r"^[\s._\-)\]]+", "", s[m.end():])
    return rest.strip() or s.strip()


def natural_key(text: str) -> List:
    """Tri naturel : 'A2' < 'A10', 'track 2' < 'track 10'."""
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", text or "")]
