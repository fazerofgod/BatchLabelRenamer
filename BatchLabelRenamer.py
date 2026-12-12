"""Point d'entrée racine (PyInstaller / .app) : équivaut à `python -m app.main`.

Dans l'app figée, setup_frozen_environment() doit passer AVANT l'import de app.main (chemins `data/...`
relatifs au cwd, jeton Discogs lu à l'import). Hors .app, elle ne fait rien."""
import logging
import sys

from app.core.paths import setup_frozen_environment

setup_frozen_environment()

from app.main import LOG_FILE, main  # noqa: E402

if __name__ == "__main__":
    try:
        main()
    except Exception:
        logging.exception("[ERREUR] L'application n'a pas pu démarrer.")
        print("\nConsulte les logs:", LOG_FILE)
        sys.exit(1)
