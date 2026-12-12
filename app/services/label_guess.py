from __future__ import annotations
import os
import re
from collections import Counter
from pathlib import Path
from typing import List, Tuple, Optional

def extract_label_candidates_from_name(name: str) -> List[str]:
    """
    Heuristiques simples:
    - [TAG] Label Name - ...
    - [TAG] ... (utilise TAG comme indice)
    - sinon, premiers mots avant ' - ' si ça ressemble à un label
    """
    s = name.strip()
    cands: List[str] = []
    m = re.match(r"\[(?P<tag>[^\]]{2,8})\]\s*(?P<label>[^\-]+?)(?:\s*-\s*|$)", s)
    if m:
        lab = (m.group("label") or "").strip()
        if lab:
            cands.append(lab)
    # forme "[TAG] Label" sans tiret
    m2 = re.match(r"\[(?P<tag>[^\]]{2,8})\]\s*(?P<label>.+)", s)
    if m2:
        lab = (m2.group("label") or "").strip()
        if lab:
            cands.append(lab)
    # fallback: si le nom commence par "Label - Artist"
    m3 = re.match(r"(?P<label>[^-]{3,})\s*-\s*", s)
    if m3:
        lab = (m3.group("label") or "").strip()
        if lab and len(lab.split()) <= 4:
            cands.append(lab)
    # nettoyages
    cleaned = []
    seen = set()
    for c in cands:
        c = re.sub(r"[_\.]+", " ", c).strip()
        c = re.sub(r"\s{2,}", " ", c)
        if c and c.lower() not in seen:
            seen.add(c.lower())
            cleaned.append(c)
    return cleaned

def deduce_label_name(folder_name: str) -> str:
    """Nom de label déduit d'un nom de dossier : premier candidat heuristique, sinon le nom tel quel."""
    name = (folder_name or "").strip()
    return (extract_label_candidates_from_name(name) or [name])[0]


def may_autofill(current: str, last_deduced: str) -> bool:
    """Le champ Nom peut être rempli automatiquement s'il est vide ou contient encore la dernière valeur déduite."""
    cur = (current or "").strip()
    return not cur or cur == (last_deduced or "").strip()


def suggest_labels_for_parent_dir(parent: Path, max_names: int = 6) -> List[Tuple[str,int]]:
    """
    Parcourt les sous-dossiers et agrège les candidats 'noms de label'.
    Retourne [("Ondulé Recordings", 3), ...] triés par fréquence.
    """
    names: List[str] = []
    try:
        for d in parent.iterdir():
            if d.is_dir():
                c = extract_label_candidates_from_name(d.name)
                names.extend(c)
    except Exception:
        pass
    counter = Counter(names)
    return counter.most_common(max_names)
