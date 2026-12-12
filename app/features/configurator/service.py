# -*- coding: utf-8 -*-

"""
Service de sauvegarde de la configuration et des réponses.
"""

from __future__ import annotations

import json
import os
from datetime import datetime
from typing import Dict, Any

from app.core.paths import get_data_dir
from app.utils.io_utils import append_text_line


class ConfiguratorService:
    """Persistences des réponses utilisateur."""

    def __init__(self) -> None:
        self.data_dir = get_data_dir()
        self.config_path = os.path.join(self.data_dir, "config.json")
        self.answers_path = os.path.join(self.data_dir, "answers.txt")

    def save_answers(self, answers: Dict[str, Any]) -> None:
        """Sauvegarde en JSON + append en texte lisible."""
        # JSON (écrasement)
        payload = {
            "timestamp": datetime.utcnow().isoformat() + "Z",
            "answers": answers,
        }
        os.makedirs(self.data_dir, exist_ok=True)
        with open(self.config_path, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)

        # Texte (append)
        lines = [
            f"[{datetime.utcnow().isoformat()}Z] Sauvegarde de configuration:",
            *[f" - {k}: {v}" for k, v in answers.items()],
            "",
        ]
        append_text_line(self.answers_path, "\n".join(lines))
