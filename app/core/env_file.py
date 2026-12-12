"""Écriture ciblée d'une variable dans <racine>/.env (compatible `source` bash et load_env)."""
from __future__ import annotations

import os
import re
import tempfile
from pathlib import Path
from typing import Optional

from app.core.paths import get_project_root

_KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def save_env_var(key: str, value: str, path: Optional[Path] = None) -> None:
    """Met à jour la seule ligne `KEY=` (ajoutée si absente, supprimée si value vide), écriture atomique, chmod 600,
    et os.environ. ValueError si la clé/valeur est invalide (espace, quote, retour ligne...)."""
    value = (value or "").strip()
    if not _KEY_RE.match(key):
        raise ValueError("Nom de variable invalide")
    if value and not re.fullmatch(r"[^\s'\"\\$`]+", value):
        raise ValueError("Valeur invalide (espaces, guillemets ou caractères spéciaux)")
    path = Path(path) if path else Path(get_project_root()) / ".env"
    lines = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
    pat = re.compile(rf"^\s*(export\s+)?{re.escape(key)}\s*=")
    new = [f"{key}='{value}'"] if value else []
    out, done = [], False
    for ln in lines:
        if pat.match(ln):
            if not done:
                out += new
            done = True
        else:
            out.append(ln)
    if not done:
        out += new
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".env.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write("\n".join(out) + ("\n" if out else ""))
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    if value:
        os.environ[key] = value
    else:
        os.environ.pop(key, None)
