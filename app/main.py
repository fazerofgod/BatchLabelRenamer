from __future__ import annotations

import logging
import sys
from pathlib import Path
import tkinter as tk
from tkinter import ttk

LOG_DIR = Path("data/logs")
LOG_DIR.mkdir(parents=True, exist_ok=True)
LOG_FILE = LOG_DIR / "app.log"


def _configure_logging() -> None:
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    fh = logging.FileHandler(LOG_FILE, encoding="utf-8")
    fh.setFormatter(fmt)
    ch = logging.StreamHandler(sys.stdout)
    ch.setFormatter(fmt)
    for h in list(root.handlers):
        root.removeHandler(h)
    root.addHandler(fh)
    root.addHandler(ch)
    logging.getLogger(__name__).info("Logs prêts: %s", LOG_FILE)


def main() -> None:
    _configure_logging()
    # .env chargé quel que soit le lanceur (sinon Paramètres voit un jeton vide et l'efface à l'enregistrement)
    from app.core.paths import get_project_root
    from tools.releases_manquantes import load_env
    load_env(Path(get_project_root()) / ".env")
    from app.ui.main_window import MainApp
    app = MainApp()
    try:
        app.mainloop()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    try:
        main()
    except Exception:
        logging.exception("[ERREUR] L'application n'a pas pu démarrer.")
        print("\nConsulte les logs:", LOG_FILE)
        sys.exit(1)
