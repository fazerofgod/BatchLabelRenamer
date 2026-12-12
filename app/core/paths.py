# -*- coding: utf-8 -*-

"""
Gestion des chemins (project root, data, logs).
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Optional, Tuple

APP_SUPPORT_NAME = "BatchLabelRenamer"


def is_frozen() -> bool:
    """True dans l'app .app construite par PyInstaller (le code est alors en lecture seule)."""
    return bool(getattr(sys, "frozen", False))


def get_app_support_dir() -> Path:
    """Dossier des données de l'app figée : ~/Library/Application Support/BatchLabelRenamer."""
    return Path.home() / "Library" / "Application Support" / APP_SUPPORT_NAME


def get_project_root() -> str:
    """Retourne le dossier racine du projet (en .app : le dossier Application Support, seul inscriptible)."""
    if is_frozen():
        return str(get_app_support_dir())
    return os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


def setup_frozen_environment() -> Optional[Path]:
    """Dans l'app .app seulement : crée le dossier Application Support, s'y place (les chemins `data/...`
    relatifs au cwd y atterrissent) et y charge `.env` (DISCOGS_TOKEN, ACOUSTID_API_KEY…) sans écraser
    l'environnement. À appeler avant d'importer app.main / app.services.discogs_utils (jeton lu à l'import).
    Hors .app : ne fait rien (retourne None)."""
    if not is_frozen():
        return None
    support = get_app_support_dir()
    support.mkdir(parents=True, exist_ok=True)
    os.chdir(support)
    from tools.releases_manquantes import load_env
    load_env(support / ".env")
    return support


def get_data_dir() -> str:
    return os.path.join(get_project_root(), "data")


def get_logs_dir() -> str:
    return os.path.join(get_data_dir(), "logs")


def get_data_logs_path() -> str:
    return os.path.join(get_logs_dir(), "app.log")


def ensure_runtime_dirs() -> Tuple[str, str]:
    """Crée data/ et data/logs si nécessaire."""
    data_dir = get_data_dir()
    logs_dir = get_logs_dir()
    os.makedirs(logs_dir, exist_ok=True)
    return data_dir, logs_dir
