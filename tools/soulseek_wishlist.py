#!/usr/bin/env python3
"""
Synchronise la Wishlist de SoulseekQt avec un fichier texte (une recherche par ligne).

Syntaxe du fichier (UTF-8) :
    Daft Punk Discovery FLAC          -> recherche à garantir dans la Wishlist
    ancien texte => nouveau texte     -> modifie le texte d'une recherche (garde ses options)
    # commentaire                     -> ignoré, comme les lignes vides

Par défaut : APERÇU seulement, rien n'est écrit.
    --appliquer            écrit les changements (SoulseekQt doit être quitté, Cmd+Q)
    --supprimer-absentes   propose aussi de supprimer les recherches absentes du fichier (confirmation par recherche)
    --oui                  répond oui aux confirmations (y compris les suppressions)

Écriture : sauvegarde horodatée de tout ~/.SoulseekQt/1/ dans ~/.SoulseekQt/sauvegardes-wishlist/,
puis AJOUT d'un nouveau soulseek-client.dat.<horodatage> (les fichiers existants ne sont jamais modifiés).
Restauration : supprimer ce nouveau fichier (ou recopier la sauvegarde), SoulseekQt étant quitté.
"""
from __future__ import annotations

import argparse
import hashlib
import logging
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # racine du projet

from app.core.paths import ensure_runtime_dirs  # noqa: E402
from app.services.soulseek_wishlist import (  # noqa: E402
    DAT_PREFIX, DATA_DIR, DatGraph, clean_text, dat_files, latest_dat, norm_key,
)

log = logging.getLogger("soulseek_wishlist")


# ---------------------------------------------------------------- fichier source
@dataclass
class Source:
    wanted: List[str] = field(default_factory=list)              # recherches à garantir (ordre du fichier)
    renames: List[Tuple[str, str]] = field(default_factory=list)  # (ancien, nouveau)
    ignored: List[str] = field(default_factory=list)             # doublons / lignes invalides


def read_source(path: Path) -> Source:
    src, seen = Source(), set()
    for n, raw in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if "=>" in line:
            old, new = (clean_text(x) for x in line.split("=>", 1))
            if not old or not new:
                src.ignored.append(f"ligne {n} : renommage incomplet « {line} »")
                continue
            if norm_key(new) in seen:
                src.ignored.append(f"ligne {n} : doublon « {new} »")
                continue
            seen.add(norm_key(new))
            src.renames.append((old, new))
            continue
        text = clean_text(line)
        if norm_key(text) in seen:
            src.ignored.append(f"ligne {n} : doublon « {text} »")
            continue
        seen.add(norm_key(text))
        src.wanted.append(text)
    return src


# ---------------------------------------------------------------- plan
@dataclass
class Plan:
    add: List[str] = field(default_factory=list)
    rename: List[Tuple[str, str]] = field(default_factory=list)
    remove: List[str] = field(default_factory=list)
    unchanged: List[str] = field(default_factory=list)
    ignored: List[str] = field(default_factory=list)

    def empty(self) -> bool:
        return not (self.add or self.rename or self.remove)


def build_plan(current: List[str], src: Source, prune: bool) -> Plan:
    plan = Plan(ignored=list(src.ignored))
    have: Dict[str, str] = {norm_key(t): t for t in current}
    for old, new in src.renames:
        ko, kn = norm_key(old), norm_key(new)
        if ko in have and kn in have and ko != kn:
            plan.ignored.append(f"« {old} » => « {new} » : la nouvelle recherche existe déjà")
        elif ko in have and have[ko] == new:
            plan.unchanged.append(new)
        elif ko in have:
            plan.rename.append((have[ko], new))
        elif kn in have:
            plan.unchanged.append(have[kn])  # renommage déjà fait : idempotent
        else:
            plan.ignored.append(f"« {old} » introuvable : « {new} » sera ajoutée")
            plan.add.append(new)
    for text in src.wanted:
        if norm_key(text) in have:
            plan.unchanged.append(have[norm_key(text)])
        elif norm_key(text) not in {norm_key(n) for _, n in plan.rename} | {norm_key(a) for a in plan.add}:
            plan.add.append(text)
    if prune:
        keep = {norm_key(t) for t in src.wanted} | {norm_key(n) for _, n in src.renames} | {norm_key(o) for o, _ in src.renames}
        plan.remove = [t for t in current if norm_key(t) not in keep]
    return plan


def show_plan(plan: Plan, current: List[str]) -> None:
    print(f"\nWishlist actuelle : {len(current)} recherche(s)")
    for title, items in (("À AJOUTER", plan.add), ("À SUPPRIMER (confirmation demandée)", plan.remove)):
        print(f"\n{title} : {len(items)}")
        for t in items:
            print(f"   + {t}" if title.startswith("À AJ") else f"   - {t}")
    print(f"\nÀ MODIFIER : {len(plan.rename)}")
    for old, new in plan.rename:
        print(f"   ~ {old}  →  {new}")
    print(f"\nDéjà à jour : {len(plan.unchanged)}")
    if plan.ignored:
        print(f"\nIgnorées / remarques : {len(plan.ignored)}")
        for msg in plan.ignored:
            print(f"   ! {msg}")


# ---------------------------------------------------------------- sécurité
def soulseek_running() -> bool:
    return subprocess.run(["pgrep", "-x", "SoulseekQt"], capture_output=True).returncode == 0


def ask(question: str, assume_yes: bool) -> bool:
    if assume_yes:
        return True
    return input(f"{question} [o/N] ").strip().lower() in ("o", "oui", "y", "yes")


def sha256(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def backup(data_dir: Path) -> Path:
    root, stamp = data_dir.parent / "sauvegardes-wishlist", time.strftime("%Y%m%d-%H%M%S")
    dest, n = root / stamp, 1
    while dest.exists():  # deux sauvegardes dans la même seconde : suffixe -2, -3…
        n += 1
        dest = root / f"{stamp}-{n}"
    shutil.copytree(data_dir, dest / data_dir.name)
    for f in dat_files(data_dir):
        if sha256(f) != sha256(dest / data_dir.name / f.name):
            raise IOError(f"sauvegarde incorrecte pour {f.name}")
    prune_backups(dest.parent)
    return dest


KEEP_BACKUPS = 10


def prune_backups(root: Path, keep: int = KEEP_BACKUPS) -> None:
    """Ne garde que les `keep` sauvegardes les plus récentes (dossiers AAAAMMJJ-HHMMSS uniquement)."""
    olds = sorted(p for p in root.iterdir() if p.is_dir() and re.fullmatch(r"\d{8}-\d{6}(-\d+)?", p.name))
    for p in olds[:-keep] if keep > 0 else olds:
        shutil.rmtree(p, ignore_errors=True)


# ---------------------------------------------------------------- exécution
def apply_plan(graph: DatGraph, plan: Plan) -> None:
    """Applique en mémoire et vérifie chaque opération."""
    for text in plan.add:
        graph.add(text)
        assert norm_key(text) in {norm_key(t) for t in graph.wishlist()}, f"ajout non vérifié : {text}"
        log.info("ajout : %s", text)
    for old, new in plan.rename:
        graph.rename(old, new)
        keys = {norm_key(t) for t in graph.wishlist()}
        assert norm_key(new) in keys and (norm_key(old) == norm_key(new) or norm_key(old) not in keys), f"modification non vérifiée : {old}"
        log.info("modification : %s -> %s", old, new)
    for text in plan.remove:
        graph.remove(text)
        assert norm_key(text) not in {norm_key(t) for t in graph.wishlist()}, f"suppression non vérifiée : {text}"
        log.info("suppression : %s", text)


def write_new_dat(data_dir: Path, payload: bytes, latest: Path) -> Path:
    stamp = max(int(time.time() * 1000), int(latest.name[len(DAT_PREFIX):]) + 1)
    target = data_dir / f"{DAT_PREFIX}{stamp}"
    tmp = data_dir / f".{target.name}.tmp"
    tmp.write_bytes(payload)
    os.replace(tmp, target)  # atomique dans le même dossier
    return target


def commit(graph: DatGraph, plan: Plan, data_dir: Path, latest: Path) -> Tuple[Path, Path]:
    """Applique le plan, vérifie tout, sauvegarde, écrit un NOUVEAU .dat et le relit. -> (nouveau fichier, sauvegarde)."""
    before = graph.signature_hors_wishlist()
    apply_plan(graph, plan)
    payload = graph.to_bytes()

    # Vérification complète avant écriture : relecture, wishlist attendue, reste du fichier intact
    check = DatGraph.from_bytes(payload)
    if check.signature_hors_wishlist() != before:
        raise RuntimeError("le reste des données aurait été modifié : écriture annulée")
    if {norm_key(t) for t in check.wishlist()} != {norm_key(t) for t in graph.wishlist()}:
        raise RuntimeError("wishlist relue différente de l'attendu : écriture annulée")

    saved = backup(data_dir)
    target = write_new_dat(data_dir, payload, latest)
    if DatGraph.from_bytes(target.read_bytes()).wishlist() != check.wishlist():
        raise RuntimeError(f"vérification après écriture échouée : supprimez {target}")
    log.info("écrit %s (sauvegarde %s)", target, saved)
    return target, saved


def add_to_wishlist(texts: List[str], data_dir: Path = DATA_DIR) -> Tuple[Plan, Optional[Path]]:
    """Ajout seul (jamais de suppression), pour l'app. Refuse si SoulseekQt tourne. -> (plan, nouveau fichier ou None)."""
    if soulseek_running():
        raise RuntimeError("SoulseekQt est ouvert : quitte-le (icône de la barre des menus → Quitter) puis réessaie.")
    latest = latest_dat(data_dir)
    graph = DatGraph.from_bytes(latest.read_bytes())
    plan = build_plan(graph.wishlist(), Source(wanted=[clean_text(t) for t in texts if clean_text(t)]), prune=False)
    if plan.empty():
        return plan, None
    return plan, commit(graph, plan, data_dir, latest)[0]


def remove_from_wishlist(texts: List[str], data_dir: Path = DATA_DIR) -> Tuple[Plan, Optional[Path]]:
    """Retrait ciblé (jamais d'autre suppression), pour l'app. Refuse si SoulseekQt tourne. -> (plan, nouveau fichier ou None)."""
    if soulseek_running():
        raise RuntimeError("SoulseekQt est ouvert : quitte-le (icône de la barre des menus → Quitter) puis réessaie.")
    latest = latest_dat(data_dir)
    graph = DatGraph.from_bytes(latest.read_bytes())
    keys = {norm_key(t) for t in texts}
    plan = Plan(remove=[t for t in graph.wishlist() if norm_key(t) in keys])
    if plan.empty():
        return plan, None
    return plan, commit(graph, plan, data_dir, latest)[0]


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("source", type=Path, help="fichier texte des recherches (UTF-8)")
    ap.add_argument("--appliquer", action="store_true")
    ap.add_argument("--supprimer-absentes", action="store_true")
    ap.add_argument("--oui", action="store_true")
    ap.add_argument("--dossier", type=Path, default=DATA_DIR, help=f"dossier des données (défaut : {DATA_DIR})")
    args = ap.parse_args(argv)

    _, logs_dir = ensure_runtime_dirs()
    logging.basicConfig(filename=os.path.join(logs_dir, "soulseek_wishlist.log"), level=logging.INFO,
                        format="%(asctime)s [%(levelname)s] %(message)s")
    try:
        latest = latest_dat(args.dossier)
        graph = DatGraph.from_bytes(latest.read_bytes())
        current = graph.wishlist()
        src = read_source(args.source.expanduser())
        plan = build_plan(current, src, args.supprimer_absentes)
        print(f"Données : {latest}")
        show_plan(plan, current)

        if plan.empty():
            print("\nRien à faire : la Wishlist est déjà à jour.")
            return 0
        if not args.appliquer:
            print("\nAperçu uniquement. Relancez avec --appliquer (SoulseekQt quitté) pour écrire.")
            return 0
        if soulseek_running():
            print("\nSoulseekQt est ouvert : quittez-le (Cmd+Q) puis relancez. Sinon il écraserait les changements.")
            return 2
        if plan.remove and not args.oui:
            plan.remove = [t for t in plan.remove if ask(f"Supprimer « {t} » ?", False)]
        if plan.empty() or not ask(f"\nAppliquer {len(plan.add)} ajout(s), {len(plan.rename)} modification(s), "
                                   f"{len(plan.remove)} suppression(s) ?", args.oui):
            print("Annulé, rien n'a été écrit.")
            return 0

        target, saved = commit(graph, plan, args.dossier, latest)

        print(f"\nBilan : {len(plan.add)} ajoutée(s), {len(plan.rename)} modifiée(s), {len(plan.remove)} supprimée(s), "
              f"{len(plan.unchanged)} déjà à jour, {len(plan.ignored)} ignorée(s).")
        print(f"Nouveau fichier : {target}")
        print(f"Sauvegarde      : {saved}")
        print("Relancez SoulseekQt pour voir la Wishlist mise à jour.")
        return 0
    except Exception as e:  # erreur lisible + journal
        log.exception("échec")
        print(f"\nErreur : {e}\nRien n'a été modifié dans les données existantes.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
