from __future__ import annotations

import json
import logging
import os
import tempfile
import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict

from app.core.paths import get_project_root

log = logging.getLogger(__name__)

# Absolu (en .app, get_project_root() = le dossier vers lequel on fait chdir : même fichier qu'avant).
MEM_PATH = Path(get_project_root()) / "data" / "memory.json"
_SAVE_LOCK = threading.Lock()


def normalize_recents(urls, new: str = "", limit: int = 20) -> list:
    """Formes décodées (%XX), dédoublonnées, `new` en tête, `limit` max."""
    from urllib.parse import unquote
    out: list = []
    for u in ([new] if new else []) + [str(x) for x in urls or []]:
        u = unquote(u or "").strip()
        if u and u not in out:
            out.append(u)
    return out[:limit]


HIDDEN_MAX = 50
DEFAULT_PREFS: Dict[str, Any] = {
    "startup_restore": True, "startup_scan": True,
    "finder_reveal": "open",  # "open" ouvre le dossier ; "select" le sélectionne dans son parent (open -R)
    "autosearch": True, "label_images": True,
    "slsk_dir": "",  # vide = ~/.SoulseekQt/1
    "slsk_target": "",  # vide = data/recherches.txt
    "slsk_dash": False, "slsk_confirm_remove": True,
    "theme": "system",  # system | light | dark
    "density": "standard",  # compact | standard | comfortable
}
PREF_CHOICES = {"finder_reveal": ("open", "select"), "theme": ("system", "light", "dark"),
                "density": ("compact", "standard", "comfortable")}


def pref(mem: Any, key: str) -> Any:
    """Préférence utilisateur : mem.prefs[key], sinon la valeur par défaut."""
    return (getattr(mem, "prefs", None) or {}).get(key, DEFAULT_PREFS[key])


def clean_prefs(raw: Any) -> Dict[str, Any]:
    """Ne garde que les clés connues dont le type (et la valeur, pour les choix) est valide."""
    out: Dict[str, Any] = {}
    for k, v in (raw.items() if isinstance(raw, dict) else ()):
        d = DEFAULT_PREFS.get(k)
        if d is None or type(v) is not type(d):
            continue
        if k in PREF_CHOICES and v not in PREF_CHOICES[k]:
            continue
        out[k] = v
    return out


def hide_label(mem: Any, url: str) -> None:
    """Suppression définitive d'un récent : l'URL passe en tête de mem.hidden_labels (dédoublonnée, max 50)."""
    mem.hidden_labels = normalize_recents(getattr(mem, "hidden_labels", []), new=url, limit=HIDDEN_MAX)


def forget_label(mem: Any, url: str) -> None:
    """Retire `url` des labels masqués (ré-ajout du label, ou « Oublier »)."""
    from urllib.parse import unquote
    u = unquote(url or "").strip()
    mem.hidden_labels = [h for h in normalize_recents(getattr(mem, "hidden_labels", []), limit=HIDDEN_MAX) if h != u]


def restore_label(mem: Any, url: str) -> None:
    """Remet un label masqué en tête des récents et le retire des masqués."""
    forget_label(mem, url)
    mem.recent_labels = normalize_recents(getattr(mem, "recent_labels", []), new=url)


def set_assoc(mem: Any, dkey: str, url: str) -> None:
    """Associe dossier <-> URL en gardant assoc_dir2url et assoc_url2dir cohérents."""
    for k in ("assoc_dir2url", "assoc_url2dir"):
        if not isinstance(getattr(mem, k, None), dict):
            setattr(mem, k, {})
    d2u, u2d = mem.assoc_dir2url, mem.assoc_url2dir
    old = d2u.get(dkey)
    if old and old != url and u2d.get(old) == dkey:
        del u2d[old]
    d2u[dkey] = url
    u2d[url] = dkey


def normalize_label_url(raw: str) -> tuple[str, str]:
    """(url, "") si `raw` est une URL de label Discogs (…discogs.com/[xx/]label/<id>[-slug]) ; sinon ("", message).
    Ajoute https:// si absent, décode les %XX, retire query/fragment et « / » final."""
    import re
    from urllib.parse import unquote
    u = unquote((raw or "").strip()).split("#")[0].split("?")[0].rstrip("/")
    if not u:
        return "", "Saisissez l'URL Discogs du label."
    if not re.match(r"^https?://", u, re.I):
        u = "https://" + u
    if not re.match(r"^https?://(www\.)?discogs\.com/(?:[a-z]{2}(?:-[a-z]{2})?/)?label/\d+(?:-[^/]*)?$", u, re.I):
        return "", "URL invalide : attendu https://www.discogs.com/label/<id>-<nom>."
    return u, ""


def register_label(mem: Any, url: str, folder: str = "", name: str = "", thumb: str = "") -> None:
    """Nouveau label : URL en tête des récents ; associe le dossier local (choix explicite : écrase) s'il est donné."""
    mem.recent_labels = normalize_recents(getattr(mem, "recent_labels", []), new=url)
    forget_label(mem, url)  # un label ré-ajouté n'est plus masqué
    if name:
        if not isinstance(getattr(mem, "label_names", None), dict):
            mem.label_names = {}
        mem.label_names[url] = name
    if thumb:
        if not isinstance(getattr(mem, "label_thumbs", None), dict):
            mem.label_thumbs = {}
        mem.label_thumbs[url] = thumb
    if folder:
        set_assoc(mem, str(Path(folder).resolve()), url)


def _default_mem() -> SimpleNamespace:
    """
    Modèle mémoire rétro-compatible et extensible.
    """
    return SimpleNamespace(
        recent_labels=[],
        label_names={},  # url -> nom Discogs exact
        label_thumbs={},  # url normalisée -> URL de l'image du label
        hidden_labels=[],  # URLs retirées définitivement de la barre latérale (restaurables dans Réglages)
        prefs={},  # réglages (clés de DEFAULT_PREFS) ; absent = valeur par défaut
        last_parent_dir="",
        cat_map={},  # catno -> {label_id, label_url, label_name}
        auto_link_enabled=True,
        cover_prefs={"default_source": "embedded", "dont_overwrite": True},
        assoc_dir2url={},  # chemin dossier absolu -> label_url (seule source persistée)
        assoc_url2dir={},  # dérivé de assoc_dir2url au chargement, jamais écrit
    )


def _to_plain_dict(mem: Any) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for k in ("recent_labels", "last_parent_dir", "cat_map", "auto_link_enabled", "cover_prefs", "assoc_dir2url", "label_names", "label_thumbs", "hidden_labels", "prefs"):
        out[k] = getattr(mem, k, _default_mem().__dict__.get(k))
    return out


def load_memory() -> SimpleNamespace:
    """
    Charge la mémoire utilisateur (data/memory.json).
    Restaure les champs manquants.
    """
    try:
        MEM_PATH.parent.mkdir(parents=True, exist_ok=True)
        if not MEM_PATH.exists():
            mem = _default_mem()
            save_memory(mem)
            return mem

        raw = json.loads(MEM_PATH.read_text(encoding="utf-8", errors="ignore") or "{}")
        mem = _default_mem()

        # Champs simples
        if isinstance(raw.get("recent_labels"), list):
            mem.recent_labels = [str(x) for x in raw.get("recent_labels", [])]
        if isinstance(raw.get("last_parent_dir"), str):
            mem.last_parent_dir = raw.get("last_parent_dir", "")
        if isinstance(raw.get("cat_map"), dict):
            mem.cat_map = raw.get("cat_map", {})
        if isinstance(raw.get("auto_link_enabled"), bool):
            mem.auto_link_enabled = raw.get("auto_link_enabled", True)

        if isinstance(raw.get("label_names"), dict):
            mem.label_names = {k: v for k, v in raw["label_names"].items() if isinstance(k, str) and isinstance(v, str)}
        if isinstance(raw.get("label_thumbs"), dict):
            mem.label_thumbs = {k: v for k, v in raw["label_thumbs"].items() if isinstance(k, str) and isinstance(v, str)}

        if isinstance(raw.get("hidden_labels"), list):
            mem.hidden_labels = normalize_recents([x for x in raw["hidden_labels"] if isinstance(x, str)], limit=HIDDEN_MAX)
        mem.prefs = clean_prefs(raw.get("prefs"))

        # cover_prefs
        prefs = raw.get("cover_prefs")
        if isinstance(prefs, dict):
            ds = str(prefs.get("default_source", "embedded")).lower().strip()
            if ds not in {"embedded", "local", "discogs"}:
                ds = "embedded"
            mem.cover_prefs = {
                "default_source": ds,
                "dont_overwrite": bool(prefs.get("dont_overwrite", True)),
            }

        # Associations dossier -> URL
        assoc = raw.get("assoc_dir2url")
        if isinstance(assoc, dict):
            # normalise en str absolu
            mem.assoc_dir2url = {}
            for k, v in assoc.items():
                try:
                    kp = str(Path(k).resolve())
                    mem.assoc_dir2url[kp] = str(v or "")
                except Exception:
                    continue
        mem.assoc_url2dir = {u: d for d, u in mem.assoc_dir2url.items() if u}  # inverse (le dernier gagne)
        mem.recent_labels = normalize_recents(mem.recent_labels)

        return mem
    except Exception as e:
        log.error("Erreur load_memory: %s", e, exc_info=True)
        return _default_mem()


def save_memory(mem: Any) -> None:
    """
    Sauvegarde la mémoire utilisateur (champs connus uniquement).
    """
    try:
        with _SAVE_LOCK:  # threads (_remember_cat_label_mapping…) : un seul écrivain, remplacement atomique
            MEM_PATH.parent.mkdir(parents=True, exist_ok=True)
            payload = json.dumps(_to_plain_dict(mem), ensure_ascii=False, indent=2)
            fd, tmp = tempfile.mkstemp(dir=MEM_PATH.parent, prefix=".memory.", suffix=".tmp")
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    fh.write(payload)
                os.replace(tmp, MEM_PATH)
            except BaseException:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
                raise
    except Exception as e:
        log.warning("Erreur save_memory: %s", e)
