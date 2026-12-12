# -*- coding: utf-8 -*-

"""
Configuration du logging (console + fichier).
"""

from __future__ import annotations

import logging
import os
from logging.handlers import RotatingFileHandler
from typing import Optional

from app.core.paths import get_data_logs_path


def get_logger(name: Optional[str] = None, debug: bool = False) -> logging.Logger:
    """
    Retourne un logger configuré.
    - Console: niveau INFO ou DEBUG
    - Fichier: niveau DEBUG, rotation 1MB x 3
    """
    logger_name = name or "youpi"
    logger = logging.getLogger(logger_name)
    if logger.handlers:
        # Déjà configuré
        return logger

    logger.setLevel(logging.DEBUG)

    # Console handler
    ch = logging.StreamHandler()
    ch.setLevel(logging.DEBUG if debug else logging.INFO)
    ch_formatter = logging.Formatter(
        fmt="%(asctime)s | %(levelname)s | %(message)s", datefmt="%H:%M:%S"
    )
    ch.setFormatter(ch_formatter)

    # File handler
    log_file = get_data_logs_path()
    os.makedirs(os.path.dirname(log_file), exist_ok=True)
    fh = RotatingFileHandler(log_file, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    fh.setLevel(logging.DEBUG)
    fh_formatter = logging.Formatter(
        fmt="%(asctime)s | %(levelname)s | %(name)s | %(filename)s:%(lineno)d | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    fh.setFormatter(fh_formatter)

    logger.addHandler(ch)
    logger.addHandler(fh)

    logger.debug("Logger initialisé (debug=%s). Fichier log: %s", debug, log_file)
    return logger
