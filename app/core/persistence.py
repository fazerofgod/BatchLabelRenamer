from __future__ import annotations

import json
import logging
import os
import tempfile
import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, Optional

from app.core.paths import get_project_root

log = logging.getLogger(__name__)

# Absolu (en .app, get_project_root() = le dossier vers lequel on fait chdir : même fichier qu'avant).
MEM_PATH = Path(get_project_root()) / "data" / "memory.json"
_SAVE_LOCK = threading.Lock()


def normalize_recents(urls, new: str = "", limit: int | None = None) -> list:
    """Formes décodées (%XX), dédoublonnées (1re occurrence gardée), `new` en tête ; `limit` max (None = pas de troncature :
    « Mes labels » est la liste des labels gérés, dans l'ordre choisi par l'utilisateur)."""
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
    "font_size": 13,  # taille du texte courant en px, entier de FONT_MIN à FONT_MAX (les autres tailles suivent, cf. theming.font_sizes)
}
FONT_MIN, FONT_MAX = 8, 16
_LEGACY_FONT = {"small": 12, "standard": 13, "large": 15, "xlarge": 16}  # anciennes valeurs texte
PREF_CHOICES = {"finder_reveal": ("open", "select"), "theme": ("system", "light", "dark"),
                "density": ("compact", "standard", "comfortable")}


def coerce_font_size(v: Any) -> Optional[int]:
    """Taille du texte valide (entier borné à [FONT_MIN, FONT_MAX]) ; ancienne valeur texte convertie ; sinon None."""
    if isinstance(v, str):
        v = _LEGACY_FONT.get(v)
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v:
        return None
    return max(FONT_MIN, min(FONT_MAX, int(round(v))))


def pref(mem: Any, key: str) -> Any:
    """Préférence utilisateur : mem.prefs[key], sinon la valeur par défaut."""
    return (getattr(mem, "prefs", None) or {}).get(key, DEFAULT_PREFS[key])


def clean_prefs(raw: Any) -> Dict[str, Any]:
    """Ne garde que les clés connues dont le type (et la valeur, pour les choix) est valide."""
    out: Dict[str, Any] = {}
    for k, v in (raw.items() if isinstance(raw, dict) else ()):
        d = DEFAULT_PREFS.get(k)
        if k == "font_size":
            if (v := coerce_font_size(v)) is not None:
                out[k] = v
            continue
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
    """Remet un label masqué en fin de « Mes labels » (sauf s'il y est déjà) et le retire des masqués."""
    forget_label(mem, url)
    mem.recent_labels = normalize_recents([*(getattr(mem, "recent_labels", []) or []), url])


def label_position(mem: Any, url: str) -> tuple[int, int]:
    """(index de `url` dans « Mes labels » ou -1, nombre de labels) ; URL comparée sous forme décodée."""
    from urllib.parse import unquote
    rl = normalize_recents(getattr(mem, "recent_labels", []))
    u = unquote(url or "").strip()
    return (rl.index(u) if u in rl else -1), len(rl)


def move_label(mem: Any, url: str, where: str) -> bool:
    """Déplace `url` dans mem.recent_labels : where = "up" | "top" | "down" | "bottom". True si l'ordre a changé
    (URL absente, position inchangée ou `where` inconnu : False, rien n'est modifié)."""
    i, n = label_position(mem, url)
    j = {"up": max(i - 1, 0), "top": 0, "down": min(i + 1, n - 1), "bottom": n - 1}.get(where, i)
    if i < 0 or j == i:
        return False
    rl = normalize_recents(getattr(mem, "recent_labels", []))
    rl.insert(j, rl.pop(i))
    mem.recent_labels = rl
    return True


def sort_labels(mem: Any, name_of) -> bool:
    """Trie mem.recent_labels par nom affiché (`name_of(url)`), sans tenir compte de la casse ni des accents.
    True si l'ordre a changé."""
    import unicodedata
    def key(u: str) -> str:
        n = unicodedata.normalize("NFKD", name_of(u) or u)
        return "".join(c for c in n if not unicodedata.combining(c)).casefold()
    rl = normalize_recents(getattr(mem, "recent_labels", []))
    out = sorted(rl, key=key)
    mem.recent_labels = out
    return out != rl


def rename_label(mem: Any, url: str, name: str) -> bool:
    """Nom affiché d'un label : mem.label_names[URL normalisée] (même clé que _store_label_name). Nom vide : ignoré (False).
    Une entrée historique stockée sous l'URL brute est mise à jour aussi (elle est lue en premier par l'affichage)."""
    from urllib.parse import unquote
    name, u = (name or "").strip(), unquote(url or "").strip()
    if not name or not u:
        return False
    if not isinstance(getattr(mem, "label_names", None), dict):
        mem.label_names = {}
    mem.label_names[normalize_label_url(u)[0] or u] = name
    if u in mem.label_names:
        mem.label_names[u] = name
    return True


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


def label_key(url: str) -> str:
    """Clé de comparaison d'un label : URL normalisée sans segment de langue (/fr/). "" si invalide."""
    import re
    return re.sub(r"^(https?://[^/]+)/[a-z]{2}(?:-[a-z]{2})?/label/", r"\1/label/", normalize_label_url(url)[0], flags=re.I)


def visible_label_urls(mem: Any) -> set[str]:
    """Clés (label_key) des labels visibles dans l'app : récents moins masqués."""
    hidden = {label_key(h) for h in getattr(mem, "hidden_labels", []) or []}
    return {k for k in (label_key(u) for u in getattr(mem, "recent_labels", []) or []) if k and k not in hidden}


def registered_dirs(mem: Any) -> dict[str, str]:
    """Dossier normalisé -> url, pour les seuls labels visibles (un label masqué libère son dossier)."""
    vis = visible_label_urls(mem)
    return {d: u for d, u in (getattr(mem, "assoc_dir2url", None) or {}).items() if u and label_key(u) in vis}


def register_label(mem: Any, url: str, folder: str = "", name: str = "", thumb: str = "") -> None:
    """Nouveau label : URL ajoutée en fin de « Mes labels » (un label déjà présent garde sa place) ; associe le dossier local (choix explicite : écrase) s'il est donné."""
    mem.recent_labels = normalize_recents([*(getattr(mem, "recent_labels", []) or []), url])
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
        recent_labels=[],  # « Mes labels » : URLs dans l'ordre choisi par l'utilisateur (nom de clé historique)
        label_names={},  # url -> nom Discogs exact
        label_thumbs={},  # url normalisée -> URL de l'image du label
        hidden_labels=[],  # URLs retirées définitivement de la barre latérale (restaurables dans Réglages)
        prefs={},  # réglages (clés de DEFAULT_PREFS) ; absent = valeur par défaut
        last_label_url="",  # dernier label chargé : rouvert au démarrage (l'ordre de « Mes labels » est manuel)
        last_parent_dir="",
        cat_map={},  # catno -> {label_id, label_url, label_name}
        auto_link_enabled=True,
        cover_prefs={"default_source": "embedded", "dont_overwrite": True},
        assoc_dir2url={},  # chemin dossier absolu -> label_url (seule source persistée)
        assoc_url2dir={},  # dérivé de assoc_dir2url au chargement, jamais écrit
    )


def _to_plain_dict(mem: Any) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for k in ("recent_labels", "last_parent_dir", "cat_map", "auto_link_enabled", "cover_prefs", "assoc_dir2url", "label_names", "label_thumbs", "hidden_labels", "prefs", "last_label_url"):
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
        if isinstance(raw.get("last_label_url"), str):
            mem.last_label_url = raw["last_label_url"]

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
