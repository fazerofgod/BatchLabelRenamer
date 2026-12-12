"""Notion unique de « possédé » : match_releases (catno puis titre) fait foi, rapidfuzz ne sert qu'en repli."""
from __future__ import annotations

from typing import Dict, Iterable, Tuple


def reconcile(match_owned: Dict[str, int], fuzzy_pairs: Iterable[Tuple[str, int]]) -> Dict[str, int]:
    """-> {iid: release_id}. `match_owned` (match_releases) prime toujours ; `fuzzy_pairs` [(iid, release_id)], par
    priorité décroissante, ne complète que les dossiers non appariés et les releases encore libres."""
    out = dict(match_owned)
    taken = set(out.values())
    for iid, rid in fuzzy_pairs:
        if iid not in out and rid not in taken:
            out[iid] = rid
            taken.add(rid)
    return out
