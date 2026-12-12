# -*- coding: utf-8 -*-

"""
Utilitaires IO (fichiers).
"""

from __future__ import annotations

from typing import Iterable


def append_text_line(path: str, content: str) -> None:
    """Append une ligne (ou plusieurs) dans le fichier texte ciblé."""
    with open(path, "a", encoding="utf-8") as f:
        f.write(content)
        if not content.endswith("\n"):
            f.write("\n")
