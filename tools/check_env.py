#!/usr/bin/env python3
from __future__ import annotations
import sys
import os
import importlib
import traceback

def main() -> int:
    print("[Diag] Python:", sys.version.replace("\n", " "))
    print("[Diag] Executable:", sys.executable)
    print("[Diag] CWD:", os.getcwd())
    print("[Diag] PYTHONPATH:", os.environ.get("PYTHONPATH", ""))

    # 1) Tkinter
    try:
        import tkinter as tk  # noqa
        print("[Diag] tkinter import: OK")
        try:
            root = tk.Tk(); root.withdraw(); root.update(); root.destroy()
            print("[Diag] tkinter Tk() create/destroy: OK")
        except Exception as e:
            print("[Diag][ERREUR] tkinter Tk() a échoué:", e)
            print(traceback.format_exc())
            return 2
    except Exception as e:
        print("[Diag][ERREUR] tkinter introuvable:", e)
        print(traceback.format_exc())
        return 2

    # 2) ttkbootstrap
    try:
        import ttkbootstrap  # noqa
        print("[Diag] ttkbootstrap import: OK")
    except Exception as e:
        print("[Diag][ERREUR] ttkbootstrap introuvable:", e)
        print(traceback.format_exc())
        return 3

    # 3) Imports app pour valider le package
    ok_any = False
    try:
        import app.ui.main_window  # noqa
        print("[Diag] import app.ui.main_window: OK")
        ok_any = True
    except Exception as e:
        print("[Diag][WARN] import app.ui.main_window a échoué:", e)

    # Essayer aussi app.main si votre point d'entrée est app/main.py
    try:
        import app.main  # noqa
        print("[Diag] import app.main: OK")
        ok_any = True
    except Exception as e:
        print("[Diag][WARN] import app.main a échoué:", e)

    if not ok_any:
        print("[Diag][ERREUR] Impossible d'importer les modules de l'app. Vérifiez PYTHONPATH et la structure.")
        return 4

    print("[Diag] Environnement prêt. Lancement possible.")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
