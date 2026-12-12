from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Dict, List, Optional

log = logging.getLogger(__name__)

AUDIO_EXTS = {".mp3", ".flac", ".wav", ".aiff", ".aif", ".m4a", ".ogg", ".alac", ".wv"}


def sanitize_filename(name: str) -> str:
    name = re.sub(r'[<>:"/\\|?*]+', "-", name or "")
    name = re.sub(r"\s{2,}", " ", name).strip()
    name = re.sub(r"[\. \t]+$", "", name)
    return name or "_"


def unique_path(dst: Path) -> Path:
    if not dst.exists():
        return dst
    parent = dst.parent
    stem = dst.stem
    suffix = dst.suffix
    i = 1
    while True:
        cand = parent / f"{stem} ({i}){suffix}"
        if not cand.exists():
            return cand
        i += 1


def folder_proposals(artist: str, title: str, year: Optional[int], catno: str) -> List[str]:
    """
    Propositions pour dossier (meilleure d'abord):
    - [CATNO] Artist - Title (Year)
    - Artist - Title (Year)
    - Title (Year)
    """
    year_s = f" ({year})" if year else ""
    base = f"{artist} - {title}{year_s}".strip(" -")
    out: List[str] = []
    if catno and artist and title:
        out.append(f"[{catno}] {base}")
    if artist and title:
        out.append(base)
    elif title:
        out.append(f"{title}{year_s}")
    # dédup en conservant l'ordre
    seen = set()
    final: List[str] = []
    for v in out:
        v = v.strip()
        if v and v not in seen:
            seen.add(v)
            final.append(v)
    return final


def track_proposals(artist: str, track_title: str, idx0: int, ext: str) -> List[str]:
    nn = f"{idx0 + 1:02d}"
    ext = ext if ext.startswith(".") else (("." + ext) if ext else "")
    cands = [
        f"{nn} - {artist} - {track_title}{ext}" if artist else f"{nn} - {track_title}{ext}",
        f"{nn} - {track_title}{ext}",
        f"{artist} - {track_title}{ext}" if artist else f"{track_title}{ext}",
    ]
    seen = set()
    out: List[str] = []
    for c in cands:
        if c not in seen:
            seen.add(c)
            out.append(c)
    return out


def _repoint_children_after_folder_rename(app, folder_iid: str, old_dir: Path, new_dir: Path) -> None:
    """
    Après renommage d'un dossier, recale:
    - app.item_paths des pistes enfants
    - folder_items[folder_iid]["track_files"]
    - folder_items[folder_iid]["track_props"] (clés basées sur str(path))
    - texte d'affichage (nom de fichier) si nécessaire
    """
    try:
        info = app.folder_items.get(folder_iid) or {}
        # 1) Repoint item_paths des enfants
        for child in app.tree.get_children(folder_iid):
            if app.item_is_folder.get(child, False) or child in getattr(app, "missing_tracks", ()):
                continue
            p_old: Optional[Path] = app.item_paths.get(child)
            if not p_old:
                # tente de reconstruire à partir du texte
                name = app.tree.item(child, "text") or ""
                if name:
                    p_old = old_dir / name
            if not p_old:
                continue
            # calcule le nouveau path (même nom, nouveau parent)
            try:
                rel = p_old.relative_to(old_dir)
            except Exception:
                rel = Path(p_old.name)
            p_new = new_dir / rel
            app.item_paths[child] = p_new
            # met à jour le texte si besoin
            try:
                new_text = getattr(app, "_track_row_text", lambda _i, n: n)(child, p_new.name)
                if (app.tree.item(child, "text") or "") != new_text:
                    app.tree.item(child, text=new_text)
            except Exception:
                pass

        # 2) Repoint track_files
        old_files = info.get("track_files") or []
        new_files: List[Path] = []
        for f in old_files:
            try:
                rel = Path(f).relative_to(old_dir)
            except Exception:
                rel = Path(f).name
            new_files.append(new_dir / rel)
        info["track_files"] = new_files

        # 3) Remap des clés de track_props (basées sur str(path))
        old_props: Dict[str, List[str]] = info.get("track_props") or {}
        new_props: Dict[str, List[str]] = {}
        for f in new_files:
            # retrouver l'ancienne clé la plus probable (même nom)
            # cas général: même nom de fichier, nouveau parent
            prev = old_dir / f.name
            props = old_props.get(str(prev)) or old_props.get(str(f)) or []
            if props:
                new_props[str(f)] = props
        # garde les restes non retrouvés (au cas où)
        for k, v in old_props.items():
            if k not in new_props:
                try:
                    tail = Path(k).name
                    candidate = new_dir / tail
                    if str(candidate) not in new_props:
                        new_props[str(candidate)] = v
                except Exception:
                    pass
        info["track_props"] = new_props
        app.folder_items[folder_iid] = info
    except Exception as e:
        log.debug("[Rename][folder] Repoint children KO: %s", e)


def apply_rename(*args, **kwargs) -> Dict[str, str]:
    """
    Renomme un dossier ou un fichier selon la valeur sélectionnée dans la colonne 'Proposition'.
    Garantit la remise à jour des chemins enfants en cas de renommage de dossier.
    """
    app = kwargs.get("app")
    iid = kwargs.get("iid")
    if not app or not iid:
        for a in args:
            if hasattr(a, "tree") and hasattr(a, "folder_items"):
                app = a
            elif isinstance(a, str):
                iid = a
    if not app or not iid:
        raise TypeError("apply_rename(app, iid): paramètres manquants")

    # Récupère la proposition sélectionnée
    try:
        # si overlays, lire la valeur depuis le tree (déjà synchronisée)
        new_value = app.tree.set(iid, "proposal") or ""
    except Exception:
        new_value = ""
    new_value = (new_value or "").strip()
    if not new_value:
        raise ValueError("Aucune proposition de renommage sélectionnée.")

    is_folder = app.item_is_folder.get(iid, False)

    if is_folder:
        info = app.folder_items.get(iid) or {}
        src: Optional[Path] = info.get("path")
        if not src or not src.exists():
            raise FileNotFoundError("Dossier introuvable.")

        dst = src.parent / sanitize_filename(new_value)
        if dst == src:
            log.info("[Rename][folder] %s -> %s (identique)", src.name, dst.name)
            return {"kind": "folder", "old": str(src), "new": str(dst)}

        dst = unique_path(dst)
        log.info("[Rename][folder] %s -> %s", src.name, dst.name)
        # Renomme le dossier
        src.rename(dst)
        # Met à jour la référence dossier
        info["path"] = dst
        app.folder_items[iid] = info
        # Met à jour l'affichage de la ligne dossier
        try:
            app.tree.item(iid, text=dst.name)
        except Exception:
            pass
        # Recalage des chemins enfants et des props
        try:
            _repoint_children_after_folder_rename(app, iid, src, dst)
        except Exception as e:
            log.debug("Repoint children après renommage KO: %s", e)

        return {"kind": "folder", "old": str(src), "new": str(dst)}

    else:
        p: Optional[Path] = app.item_paths.get(iid)
        if not p or not p.exists():
            raise FileNotFoundError("Fichier introuvable.")

        prop = new_value
        if not prop.lower().endswith(p.suffix.lower()):
            prop = f"{prop}{p.suffix}"

        dst = p.parent / sanitize_filename(prop)
        if dst == p:
            log.info("[Rename][file] %s -> %s (identique)", p.name, dst.name)
            return {"kind": "file", "old": str(p), "new": str(dst)}

        dst = unique_path(dst)
        log.info("[Rename][file] %s -> %s", p.name, dst.name)
        p.rename(dst)

        # Met à jour la référence du fichier dans item_paths
        app.item_paths[iid] = dst
        # Met à jour le texte de la ligne
        try:
            app.tree.item(iid, text=getattr(app, "_track_row_text", lambda _i, n: n)(iid, dst.name))
        except Exception:
            pass

        # Remet à jour la map track_props du parent si existante
        try:
            parent = app.tree.parent(iid)
            if parent and parent in app.folder_items:
                finfo = app.folder_items[parent]
                props = finfo.get("track_props") or {}
                prev_key = str(p)
                if prev_key in props:
                    props[str(dst)] = props.pop(prev_key)
                # track_files
                tfs = finfo.get("track_files") or []
                for i, tf in enumerate(tfs):
                    try:
                        if Path(tf) == p:
                            tfs[i] = dst
                    except Exception:
                        continue
                finfo["track_files"] = tfs
                app.folder_items[parent] = finfo
        except Exception as e:
            log.debug("MAJ maps après rename fichier KO: %s", e)

        return {"kind": "file", "old": str(p), "new": str(dst)}
