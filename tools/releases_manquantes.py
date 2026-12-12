#!/usr/bin/env python3
"""
Liste les sorties d'un label Discogs absentes du dossier local du label,
et les ajoute (sur confirmation) à data/recherches.txt pour la Wishlist SoulseekQt.

    .venv/bin/python tools/releases_manquantes.py "<dossier du label>" --label <URL ou id Discogs>
    ... --ecrire        ajoute les recherches manquantes au fichier (après confirmation, sauf --oui)

Une sortie est « présente » si sa référence (catno) apparaît entre crochets dans un nom de dossier
([RF001] …), ou à défaut si son titre apparaît dans un nom de dossier (« présente par le titre »).
Nécessite DISCOGS_TOKEN dans .env (Discogs refuse les requêtes anonymes).
Rien n'est jamais renommé ni supprimé : seul data/recherches.txt reçoit des lignes en fin de fichier.
"""
from __future__ import annotations

import argparse
import os
import re
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.paths import get_project_root  # noqa: E402
from app.core.vinyl import natural_key  # noqa: E402
from app.services.soulseek_wishlist import clean_text, norm_key  # noqa: E402
from tools.soulseek_wishlist import ask, read_source  # noqa: E402

ROOT = Path(get_project_root()).resolve()  # en .app : Application Support (le code y est en lecture seule)
DEFAULT_TARGET = ROOT / "data" / "recherches.txt"


def load_env(path: Path) -> None:
    """Charge KEY=VALUE de .env sans écraser l'environnement (comme run.sh)."""
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip().removeprefix("export "), v.strip().strip("'\""))


def norm_catno(s: str) -> str:
    return re.sub(r"[^0-9A-Z]", "", (s or "").upper())


def folder_catnos(name: str) -> set:
    return {norm_catno(m) for m in re.findall(r"\[([^\]]+)\]", name)} - {""}


def clean_query(text: str) -> str:
    """Nettoie un texte de recherche Soulseek : sans (2) ni * de Discogs, sans tirets isolés ni espaces multiples."""
    text = re.sub(r"\s*\(\d+\)", "", text or "").replace("*", "")
    words = [w for w in text.split() if re.search(r"\w", w)]
    return clean_text(" ".join(w.lstrip("-") for w in words))


def search_text(rel: Dict, dash: bool = False) -> str:
    """Texte de recherche Soulseek : « Artiste Titre » (ou « Artiste - Titre » si dash) ; artiste omis pour les compilations."""
    artist = clean_query(rel.get("artist") or "")
    if artist.casefold() in ("various", "various artists", "unknown artist"):
        artist = ""
    title = clean_query(rel.get("title") or "")
    if dash and artist and title:
        return f"{artist} - {title}"
    return clean_query(f"{artist} {title}")


def _name(f) -> str:
    return f.name if isinstance(f, Path) else str(f)


def _classify(releases: List[Dict], folders: list) -> List[Tuple[List[Dict], str, object]]:
    """-> [(groupe de releases = même sortie en plusieurs formats, "cat"|"title"|"missing", dossier ou None)]."""
    infos = [(f, _name(f), folder_catnos(_name(f)), norm_key(_name(f))) for f in folders]
    out, seen = [], {}
    for rel in releases:
        cats = {norm_catno(c) for c in (rel.get("catno") or "").split(",")} - {"", "NONE"}
        title = norm_key(rel.get("title") or "")
        ident = frozenset(cats) or title
        if not ident:
            continue
        if ident in seen:  # même sortie listée en plusieurs formats
            seen[ident][0].append(rel)
            continue
        hit = next((f for f, _n, fc, _k in infos if cats & fc), None)
        kind = "cat" if hit is not None else "title"
        if hit is None and len(title) >= 4:
            hit = next((f for f, _n, _fc, k in infos if title in k), None)
        if hit is None:
            kind = "missing"
        seen[ident] = (group := [rel], kind, hit)
        out.append(seen[ident])
    return out


def match_releases(releases: List[Dict], folders: list) -> Tuple[Dict, List[Dict]]:
    """-> (possédées {release_id: dossier}, manquantes). Catno d'abord, puis titre ; tous les formats d'une sortie
    possédée pointent vers le même dossier ; `folders` : Path ou noms."""
    owned, missing = {}, []
    for group, kind, hit in _classify(releases, folders):
        if kind == "missing":
            missing.append(group[0])
        else:
            owned.update({r.get("id"): hit for r in group})
    return owned, missing


def compare(releases: List[Dict], folders: List[str]) -> Tuple[List[Dict], List[Tuple[Dict, str]], int]:
    """-> (manquantes, présentes par le titre seul [(release, dossier)], nb présentes par catno)."""
    cl = _classify(releases, folders)
    return ([g[0] for g, k, _ in cl if k == "missing"],
            [(g[0], h) for g, k, h in cl if k == "title"],
            sum(1 for _, k, _ in cl if k == "cat"))


def catno_sort_key(catno: str, title: str = "") -> tuple:
    """Tri naturel par catno ; sans catno : fin de liste, par titre. Un catno multiple (« A, B ») compte par le premier."""
    first = next((norm_catno(c) for c in (catno or "").split(",") if norm_catno(c) not in ("", "NONE")), "")
    if not first:
        return (1, [], (title or "").casefold())
    return (0, natural_key(first.casefold()), (title or "").casefold())


def existing_keys(target: Path) -> set:
    if not target.is_file():
        return set()
    src = read_source(target)
    return {norm_key(t) for t in src.wanted} | {norm_key(new) for _, new in src.renames}


def new_searches(missing: List[Dict], target: Path) -> Tuple[List[Tuple[Dict, str]], int]:
    """-> ([(release, texte)] pas encore dans le fichier, nb déjà présentes)."""
    have = existing_keys(target)
    todo, already = [], 0
    for rel in missing:
        text = search_text(rel)
        if not text:
            continue
        if norm_key(text) in have:
            already += 1
            continue
        have.add(norm_key(text))
        todo.append((rel, text))
    return todo, already


def append_searches(target: Path, texts: List[str], header: str) -> List[str]:
    """Ajoute en fin de fichier, sous un commentaire daté, les recherches pas encore présentes. -> lignes ajoutées."""
    have = existing_keys(target)
    texts = [t for t in dict.fromkeys(clean_text(t) for t in texts) if t and norm_key(t) not in have]
    if not texts:
        return []
    target.parent.mkdir(parents=True, exist_ok=True)
    prev = target.read_text(encoding="utf-8") if target.is_file() else ""
    block = [f"# {header} ({time.strftime('%d/%m/%Y')})", *texts]
    with target.open("a", encoding="utf-8") as fh:
        fh.write(("\n" if prev and not prev.endswith("\n") else "") + "\n" + "\n".join(block) + "\n")
    return texts


def remove_searches(target: Path, texts: List[str]) -> List[str]:
    """Retire du fichier les lignes dont la clé correspond (pour « ancien => nouveau » : celle du nouveau) ;
    commentaires et autres lignes intactes ; écriture atomique. -> lignes retirées."""
    if not target.is_file():
        return []
    keys = {norm_key(t) for t in texts if clean_text(t)}
    kept, gone = [], []
    for raw in target.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        probe = line.split("=>", 1)[1] if "=>" in line else line
        if line and not line.startswith("#") and norm_key(probe) in keys:
            gone.append(line)
        else:
            kept.append(raw)
    if gone:
        tmp = target.with_name(f".{target.name}.tmp")
        tmp.write_text("\n".join(kept) + "\n", encoding="utf-8")
        os.replace(tmp, target)
    return gone


def list_folders(parent: Path) -> List[str]:
    return sorted(p.name for p in parent.iterdir() if p.is_dir() and not p.name.startswith("."))


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("dossier", type=Path, help="dossier local du label (un sous-dossier par sortie)")
    ap.add_argument("--label", required=True, help="URL https://www.discogs.com/label/<id>-… ou id")
    ap.add_argument("--cible", type=Path, default=DEFAULT_TARGET, help="fichier de recherches (défaut data/recherches.txt)")
    ap.add_argument("--ecrire", action="store_true", help="ajoute les manquantes au fichier de recherches")
    ap.add_argument("--oui", action="store_true", help="pas de confirmation")
    a = ap.parse_args(argv)

    if not a.dossier.is_dir():
        print(f"Dossier introuvable : {a.dossier}")
        return 1
    load_env(ROOT / ".env")
    if not os.getenv("DISCOGS_TOKEN"):
        print("DISCOGS_TOKEN absent : ajoute la ligne DISCOGS_TOKEN=<ton jeton> dans .env "
              "(https://www.discogs.com/settings/developers).")
        return 1
    from app.services.discogs_utils import fetch_label_releases, get_label_id  # lit le jeton à l'import

    releases = fetch_label_releases(get_label_id(a.label))
    folders = list_folders(a.dossier)
    missing, by_title, by_cat = compare(releases, folders)

    print(f"\nLabel Discogs : {len(releases)} entrées — dossier local : {len(folders)} sorties")
    print(f"Présentes (référence) : {by_cat}")
    if by_title:
        print(f"Présentes par le titre seulement (à vérifier) : {len(by_title)}")
        for rel, f in by_title:
            print(f"  ~ {rel.get('catno')}  {rel.get('title')}  ->  {f}")

    todo, already = new_searches(missing, a.cible)

    print(f"Manquantes : {len(missing)} (dont {already} déjà dans {a.cible.name})")
    for rel, text in todo:
        print(f"  + {text}    [{rel.get('catno')}, {rel.get('year') or '?'}]")
    if not todo:
        print("Rien à ajouter.")
        return 0
    if not a.ecrire:
        print("\nAperçu seulement. Relance avec --ecrire pour les ajouter au fichier de recherches.")
        return 0
    if not ask(f"Ajouter {len(todo)} recherche(s) à {a.cible} ?", a.oui):
        print("Annulé, rien n'a été écrit.")
        return 0

    append_searches(a.cible, [t for _, t in todo],
                    f"Absentes de « {a.dossier.name} » — label Discogs {get_label_id(a.label)}")
    print(f"{len(todo)} recherche(s) ajoutée(s). Pour les envoyer dans SoulseekQt : quitter SoulseekQt "
          "puis double-cliquer soulseek_wishlist.command.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
