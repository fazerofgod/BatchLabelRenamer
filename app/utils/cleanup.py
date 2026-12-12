from __future__ import annotations

import shutil
from pathlib import Path

def clean_python_caches(root: Path) -> None:
    root = root.resolve()
    for p in root.rglob("__pycache__"):
        shutil.rmtree(p, ignore_errors=True)
    for ext in (".pyc", ".pyo"):
        for f in root.rglob(f"*{ext}"):
            try:
                f.unlink(missing_ok=True)
            except Exception:
                pass
