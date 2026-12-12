# -*- coding: utf-8 -*-

"""
Questions interactives posées à l'utilisateur.
"""

from __future__ import annotations

from typing import Literal

from colorama import Fore, Style, init as colorama_init
from app.utils.validation import non_empty_str, choice_in


colorama_init(autoreset=True)


def _ask(prompt: str, default: str | None = None) -> str:
    suffix = f" [{default}]" if default else ""
    return input(f"{Fore.CYAN}?{Style.RESET_ALL} {prompt}{suffix}: ").strip() or (default or "")


def ask_app_name() -> str:
    while True:
        value = _ask("Nom de l’application", default="projet-youpi")
        if non_empty_str(value):
            return value
        print(f"{Fore.YELLOW}Veuillez fournir un nom non vide.{Style.RESET_ALL}")


def ask_architecture() -> Literal["simple", "modulaire", "microservices"]:
    options = ["simple", "modulaire", "microservices"]
    while True:
        value = _ask("Architecture (simple / modulaire / microservices)", default="modulaire").lower()
        if choice_in(value, options):
            return value  # type: ignore[return-value]
        print(f"{Fore.YELLOW}Choix invalide. Options: {', '.join(options)}{Style.RESET_ALL}")


def ask_stack() -> Literal["Python", "Python+React", "Node", "autre"]:
    options = ["Python", "Python+React", "Node", "autre"]
    while True:
        value = _ask("Stack (Python / Python+React / Node / autre)", default="Python")
        if choice_in(value, options):
            return value  # type: ignore[return-value]
        print(f"{Fore.YELLOW}Choix invalide. Options: {', '.join(options)}{Style.RESET_ALL}")


def ask_target_os() -> Literal["macOS", "Linux", "Windows", "navigateur mobile"]:
    options = ["macOS", "Linux", "Windows", "navigateur mobile"]
    while True:
        value = _ask("Cible d’exécution (macOS / Linux / Windows / navigateur mobile)", default="macOS")
        if choice_in(value, options):
            return value  # type: ignore[return-value]
        print(f"{Fore.YELLOW}Choix invalide. Options: {', '.join(options)}{Style.RESET_ALL}")


def ask_mode() -> Literal["upload-only", "upload-install", "debug"]:
    options = ["upload-only", "upload-install", "debug"]
    while True:
        value = _ask("Mode (upload-only / upload-install / debug)", default="debug")
        if choice_in(value, options):
            return value  # type: ignore[return-value]
        print(f"{Fore.YELLOW}Choix invalide. Options: {', '.join(options)}{Style.RESET_ALL}")
