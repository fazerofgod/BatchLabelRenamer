from __future__ import annotations
from urllib.parse import unquote

def pct_decode(text: str) -> str:
    """Décodage robuste d'un texte percent-encodé pour l'UI (supporte + comme espace)."""
    if not isinstance(text, str) or not text:
        return text
    s = text.replace("+", " ")
    while True:
        dec = unquote(s)
        if dec == s:
            return dec
        s = dec
