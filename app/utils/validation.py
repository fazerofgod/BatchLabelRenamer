# -*- coding: utf-8 -*-

"""
Validations simples des entrées utilisateur.
"""

from __future__ import annotations


def non_empty_str(value: str) -> bool:
    return isinstance(value, str) and len(value.strip()) > 0


def choice_in(value: str, options: list[str]) -> bool:
    # Sensible à la casse pour les options mixtes (ex: Python+React)
    return value in options
