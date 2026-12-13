from __future__ import annotations

"""
MixinDataAndLoading (part3)
- Gestion du chargement des données et du scan des dossiers
- Chargement du label Discogs (avec historique des URLs)
- Association bidirectionnelle "dossier parent ↔ URL du label"
- Scan du dossier parent (affichage des releases dans la table)
- Enrichissement Discogs (détails release + propositions)
- Fallback ALT si Discogs indisponible
- Auto‑link label via cat_map (catno -> URL)
- Population des pistes (récursif), avec propositions de renommage
- Mise à jour du statut: affiche le nombre de releases chargées
"""

import logging
import re
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import tkinter as tk
from tkinter import messagebox, ttk

from rapidfuzz import fuzz, process
from PIL import Image, ImageTk  # fallback pour l'icône/cover de chargement

# Services/heuristiques métiers
from app.core.renamer import (
    folder_proposals as folder_proposals_remote,
    track_proposals as track_proposals_remote,
)
from app.core.vinyl import (
    global_track_numbers,
    natural_key,
    normalize_position,
    parse_position,
    position_from_filename,
    position_sort_key,
    strip_position_prefix,
)
from app.services.discogs_utils import (
    get_label_id,
    fetch_label_releases,
    fetch_label_info,
    fetch_release_details,
    make_loading_chip,
)
from app.services.heuristics_utils import (
    build_heuristic_folder_proposals,
    build_heuristic_track_proposals,
    parse_release_tokens_from_folder,
)
from app.services.alt_metadata import (
    find_release_metadata_fallback,
    build_rename_proposals_from_meta,
)

log = logging.getLogger(__name__)


class MixinDataAndLoading:
    _scanning: bool = False
    _label_loading: bool = False
    _autoloading_label: bool = False
    _last_autoload_url: str = ""
    _post_label_rescan_scheduled: bool = False  # garde contre rescan multiple

    # ---------- Utils ----------
    @staticmethod
    def _dash(s: str) -> str:
        if not s:
            return s
        s = s.replace(" — ", " - ").replace(" – ", " - ")
        s = re.sub(r"\s*:\s*", " - ", s)
        s = re.sub(r"\s{2,}", " ", s).strip()
        return s

    @staticmethod
    def _score(a: str, b: str) -> int:
        a = (a or "").lower()
        b = (b or "").lower()
        return int(max(fuzz.ratio(a, b), fuzz.partial_ratio(a, b), fuzz.token_sort_ratio(a, b)))

    @staticmethod
    def _dedup(vals: List[str]) -> List[str]:
        seen = set()
        out: List[str] = []
        for v in vals:
            v2 = (v or "").strip()
            if v2 and v2 not in seen:
                seen.add(v2)
                out.append(v2)
        return out

    def _best_first(self, candidates: List[str], target: str) -> List[str]:
        if not candidates:
            return []
        scored = [(self._score(c, target), c) for c in candidates]
        scored.sort(key=lambda t: (-t[0], candidates.index(t[1])))
        return [c for _, c in scored]

    @staticmethod
    def _norm_dir(p: Path | str) -> str:
        try:
            return str(Path(p).resolve())
        except Exception:
            return str(p)

    # ---------- UI loader ----------
    def _make_loader(self, title: str, message: str = "", indeterminate: bool = False):
        """Loader non fenêtré : barre fine + « titre — message » dans le footer (ne vole jamais le focus).
        indeterminate=True : barre en va-et-vient (durée inconnue, ex. appel Discogs)."""
        st = {"title": title, "text": f"{title} — {message}" if message else title, "ind": indeterminate, "v": 0}
        if not hasattr(self, "_loader_stack"):
            self._loader_stack = []
        self._loader_stack.append(st)
        if not getattr(self, "_loaders", 0):
            try:
                self._loader_prev = self._status_full
            except Exception:
                self._loader_prev = ""
        self._loaders = getattr(self, "_loaders", 0) + 1  # reflet de la ligne signature
        self._loader_render()
        self._progress_sync()
        self._update_empty_state()
        closed = []

        class Loader:
            def update_progress(_s, v: int, txt: str = "") -> None:
                # Appelable depuis un thread secondaire : on repasse par la boucle Tk
                def _apply() -> None:
                    try:
                        st["v"] = max(0, min(100, int(v)))
                        if txt:
                            st["text"] = f"{title} — {txt}"
                        if not closed and self._loader_stack and self._loader_stack[-1] is st:
                            self._loader_render()
                    except Exception:
                        pass
                try:
                    self.after(0, _apply)
                except Exception:
                    pass

            def destroy(_s) -> None:
                if closed:  # destroy() peut être appelé plusieurs fois
                    return
                closed.append(1)
                try:
                    self._loader_stack.remove(st)
                except ValueError:
                    pass
                self._loaders = max(0, self._loaders - 1)
                self._loader_render()
                self._progress_sync()
                self._update_empty_state()

        return Loader()

    def _loader_render(self) -> None:
        """Affiche le loader le plus récent dans la barre d'état (+ barre fine en haut de la liste) ;
        restaure le statut précédent s'il n'y en a plus."""
        try:
            stack = self._loader_stack
            self._progress_sync()
            if not stack:
                if self._status_full == getattr(self, "_loader_text", None):  # sinon un autre statut a pris le relais
                    self._status_show(getattr(self, "_loader_prev", ""))
                return
            self._loader_text = stack[-1]["text"]
            self._status_show(self._loader_text)
        except Exception:
            pass

    # ---------- Hints ----------
    def _extract_catno_from_name(self, name: str) -> str:
        s = (name or "").strip()
        m = re.match(r"^\s*\[([^\]]+)\]\s*", s)
        if m:
            return (m.group(1) or "").strip()
        m2 = re.search(r"\[([A-Za-z0-9\-\.]{3,})\]", s)
        return (m2.group(1) or "").strip() if m2 else ""

    def _normalize_catno(self, s: str) -> str:
        return re.sub(r"[^A-Za-z0-9]", "", (s or "")).upper()

    def _folder_hints(self, folder_name: str) -> Dict[str, str]:
        toks = parse_release_tokens_from_folder(folder_name) or {}
        return {
            "artist": (toks.get("artist") or "").strip(),
            "title": (toks.get("title") or "").strip(),
            "year": str(toks.get("year") or "").strip(),
            "catno": self._normalize_catno(toks.get("cat") or toks.get("catno") or self._extract_catno_from_name(folder_name)),
        }

    def _filter_relevant_folder_proposals(self, folder_name: str, proposals: List[str], min_sim: int = 60) -> List[str]:
        hints = self._folder_hints(folder_name)
        cat_hint = hints["catno"]
        kept: List[str] = []
        for p in proposals:
            if not p:
                continue
            sc = self._score(self._dash(p), self._dash(folder_name))
            if sc < min_sim:
                continue
            if cat_hint:
                cats = re.findall(r"\[([^\]]+)\]", p)
                if cats:
                    c = self._normalize_catno(cats[0])
                    if c and c != cat_hint:
                        continue
            kept.append(p)
        return kept

    # ---------- MP3 -> proposition dossier ----------
    def _proposal_from_mp3_tags(self, folder: Path) -> Optional[str]:
        try:
            from mutagen import File as MutaFile
            from mutagen.id3 import ID3
        except Exception:
            log.debug("Mutagen indisponible pour lecture MP3.")
            return None

        artists: Dict[str, int] = {}
        albums: Dict[str, int] = {}
        years: Dict[str, int] = {}
        catnos: set[str] = set()

        try:
            files = [p for p in folder.iterdir() if p.is_file() and p.suffix.lower() == ".mp3"]
        except Exception:
            files = []
        if not files:
            return None

        for p in files:
            try:
                au = MutaFile(p, easy=True)
                if not au:
                    continue
                a = (au.tags.get("artist", [None])[0] if (au and au.tags) else None) or ""
                al = (au.tags.get("album", [None])[0] if (au and au.tags) else None) or ""
                yr = ((au.tags.get("date", [None])[0] if (au and au.tags) else None)
                      or (au.tags.get("year", [None])[0] if (au and au.tags) else None) or "")

                a = a.strip() if isinstance(a, str) else ""
                al = al.strip() if isinstance(al, str) else ""
                yr = yr.strip() if isinstance(yr, str) else ""

                if a:
                    for part in re.split(r"[;,/&]+", a):
                        pa = part.strip()
                        if pa:
                            artists[pa] = artists.get(pa, 0) + 1
                if al:
                    albums[al] = albums.get(al, 0) + 1
                if yr and re.match(r"^(19|20)\d{2}$", yr):
                    years[yr] = years.get(yr, 0) + 1

                try:
                    id3 = ID3(p)
                    for frame in id3.getall("TXXX"):
                        desc = (frame.desc or "").lower()
                        if "catalog" in desc or "catno" in desc or "catalogue" in desc or desc == "cat":
                            val = (frame.text[0] if frame.text else "").strip()
                            if val:
                                catnos.add(val)
                except Exception:
                    pass
            except Exception:
                continue

        if len(artists) == 0:
            artist_final = ""
        elif len(artists) == 1:
            artist_final = next(iter(artists.keys()))
        else:
            artist_final = "Various Artists"

        album_final = (sorted(albums.items(), key=lambda kv: (-kv[1], kv[0]))[0][0] if albums else "").strip()
        year_final: Optional[int] = None
        if years:
            y = sorted(years.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]
            try:
                year_final = int(y)
            except Exception:
                year_final = None

        catno_final = ""
        if catnos:
            catno_final = sorted(catnos, key=len)[0]
        if not catno_final:
            catno_final = self._extract_catno_from_name(folder.name)

        if artist_final and album_final:
            base = f"{artist_final} - {album_final}"
        elif album_final:
            base = album_final
        else:
            return None

        if year_final:
            base = f"{base} ({year_final})"
        if catno_final:
            prop = f"[{catno_final}] {base}"
        else:
            prop = base

        return self._dash(prop).strip()

    # ---------- Actions Header ----------
    def on_choose_dir(self) -> None:
        from tkinter import filedialog

        initial = str(Path.home())
        try:
            if self.mem.last_parent_dir and Path(self.mem.last_parent_dir).exists():
                initial = self.mem.last_parent_dir
        except Exception:
            pass

        path = filedialog.askdirectory(title="Choisir le dossier parent", initialdir=initial)
        if not path:
            return
        self._apply_parent_dir(path)

    def _apply_parent_dir(self, path: str) -> None:
        """Adopte `path` comme dossier de la bibliothèque (choix explicite : header ⌘O ou Réglages) : état, association
        avec le label saisi, persistance, puis chargement du label associé ou scan."""
        # Mise à jour de l'état
        self.var_parent_dir.set(path)
        self.mem.last_parent_dir = path

        # Association automatique: si une URL est déjà saisie, associe (dossier -> URL) et (URL -> dossier)
        try:
            url = (self.var_label_url.get() or "").strip()
            if url:
                from app.core.persistence import set_assoc
                set_assoc(self.mem, self._norm_dir(path), url)  # choix explicite de l'utilisateur : écrase
        except Exception:
            pass

        # Persistance
        try:
            from app.core.persistence import save_memory
            save_memory(self.mem)
        except Exception:
            pass

        # Si ce dossier a déjà une URL associée → charge automatiquement le label
        try:
            dkey = self._norm_dir(path)
            url_assoc = (getattr(self.mem, "assoc_dir2url", {}) or {}).get(dkey, "")
            if url_assoc:
                try:
                    self.var_label_url.set(url_assoc)
                except Exception:
                    pass
                self.after(0, lambda: self.on_load_label())
            else:
                # sinon scan normal
                self.after(0, lambda p=Path(path): self.scan_parent(p))
        except Exception:
            self.after(0, lambda p=Path(path): self.scan_parent(p))

    def on_refresh(self) -> None:
        if getattr(self, "_label_loading", False) or getattr(self, "_scanning", False):
            log.info("[Refresh] Ignoré (opération en cours).")
            return
        url = (self.var_label_url.get() or "").strip()
        if url:
            self.after(0, lambda: self.on_load_label())
        else:
            parent = getattr(self.mem, "last_parent_dir", "")
            if parent and Path(parent).exists():
                self.after(0, lambda p=Path(parent): self.scan_parent(p))
            else:
                messagebox.showinfo("Actualiser", "Aucun dossier parent défini.")

    def on_load_label(self, scan: bool = True) -> None:
        if getattr(self, "_label_loading", False):
            log.info("[Discogs] on_load_label ignoré: chargement en cours.")
            self._reload_pending = True
            self._boot_load = False
            return

        from urllib.parse import unquote
        url = unquote((self.var_label_url.get() or "").strip())
        if not url:
            self._boot_load = False
            messagebox.showwarning("Label", "Merci de saisir l'URL du label.")
            return

        # Si cette URL a un dossier associé, sélectionne-le et scan en plus de charger les releases
        try:
            assoc = getattr(self.mem, "assoc_url2dir", {}) or {}
            d_for_url = assoc.get(url, "")
            if d_for_url and Path(d_for_url).exists():
                self.mem.last_parent_dir = d_for_url
                # Lance le scan du dossier parent associé
                if scan:
                    self.after(0, lambda p=Path(d_for_url): self.scan_parent(p))
        except Exception:
            pass

        from app.core.persistence import normalize_label_url
        name = self._label_display_name(url)
        self.label_name = name
        key = normalize_label_url(url)[0] or url
        missing = key not in (getattr(self.mem, "label_names", None) or {})
        missing_img = key not in (getattr(self.mem, "label_thumbs", None) or {})

        self._label_loading = True
        loader = None
        try:
            self._label_ready = False
            self._update_empty_state()
            loader = self._make_loader("Chargement du label", "Récupération des releases sur Discogs…", indeterminate=True)
            self._set_status("Chargement du label…")
            log.info("[Discogs] Chargement depuis URL: %s", url)
        except BaseException:
            self._label_loading = self._reload_pending = self._boot_load = False  # sinon _ensure_initial_load reboucle
            if loader:
                loader.destroy()
            raise

        def work():
            try:
                lid = get_label_id(url)
                self._current_label_id = lid
                self._current_label_url = url

                rels = fetch_label_releases(lid)
                self.label_releases = rels
                self.after(0, lambda: self._remember_recent(url))  # URL valide seulement
                self.after(0, self._on_label_ready)  # fusion avec le scan (si déjà terminé)

                n = ""
                if missing or missing_img:
                    try:
                        info = fetch_label_info(lid)
                    except Exception:
                        info = {}
                    n, img = info.get("name", ""), info.get("image", "")
                    n = n if missing else ""
                    img = img if missing_img else ""
                    if info and missing_img and not img:
                        img = None  # fetch réussi sans image : mémorisé "" (pas de nouveau GET)
                    if n or img or img is None:
                        self.after(0, lambda: self._store_label_name(key, n, img))
                shown = n or name

                # Statut -> nb releases
                self.after(0, lambda: self._set_status(f"{len(rels)} releases chargées — {shown}"))

                # Associe l'URL au dossier courant (bidirectionnel)
                try:
                    parent = getattr(self.mem, "last_parent_dir", "")
                    dkey = self._norm_dir(parent) if parent else ""
                    # n'écrase jamais l'association d'un dossier (le choix explicite passe par on_choose_dir)
                    if dkey and dkey not in (getattr(self.mem, "assoc_dir2url", None) or {}):
                        from app.core.persistence import save_memory, set_assoc
                        set_assoc(self.mem, dkey, url)
                        save_memory(self.mem)
                        log.info("[Assoc] %s ↔ %s", dkey, url)
                except Exception as e:
                    log.debug("[Assoc] save KO: %s", e)

                # Rescan dossier parent si connu (évite doublons)
                parent = getattr(self.mem, "last_parent_dir", "")
                if scan and parent and Path(parent).exists():
                    if not getattr(self, "_scanning", False) and not getattr(self, "_post_label_rescan_scheduled", False):
                        self._post_label_rescan_scheduled = True
                        log.info("[Discogs] Rescan dossier parent: %s", parent)
                        self.after(0, lambda p=Path(parent): self._post_label_rescan(p))
            except Exception as e:
                log.exception("Échec chargement label: %s", e)
                msg = self._friendly_error(e)
                self.after(0, lambda: (self._set_status(f"Échec du chargement : {msg}", "error"),
                                       self._alert("error", "Chargement du label", msg)))
            finally:
                self._label_loading = False
                self._boot_load = False
                self.after(0, loader.destroy)
                self.after(0, self._update_empty_state)
                self.after(0, self._reload_if_pending)  # lu côté Tk : pas de course avec on_load_label

        try:
            threading.Thread(target=work, daemon=True).start()
        except BaseException:
            self._label_loading = self._reload_pending = self._boot_load = False
            loader.destroy()
            raise

    def _store_label_name(self, key: str, name: str, image: str = "") -> None:
        """Thread Tk : mémorise le nom Discogs exact et/ou l'image du label (récupérés en arrière-plan)."""
        from app.core.persistence import normalize_label_url, save_memory
        for attr, val in (("label_names", name), ("label_thumbs", image)):
            if val or (attr == "label_thumbs" and val is None):
                if not isinstance(getattr(self.mem, attr, None), dict):
                    setattr(self.mem, attr, {})
                getattr(self.mem, attr)[key] = val or ""
        save_memory(self.mem)
        active = self._active_label_url()
        if name and key == (normalize_label_url(active)[0] or active):  # l'utilisateur a pu changer de label entre-temps
            self.label_name = name
        self._sync_header_label()
        self._refresh_recent_labels_combobox()

    def _reload_if_pending(self) -> None:
        """Thread Tk : recharge le label actif s'il a changé pendant le chargement précédent."""
        if getattr(self, "_reload_pending", False) and not getattr(self, "_label_loading", False):
            self._reload_pending = False
            self.on_load_label()

    def _remember_recent(self, url: str) -> None:
        """Thread Tk : ajoute l'URL (décodée, dédoublonnée) en fin de « Mes labels » si absente — l'ordre manuel est conservé."""
        try:
            from app.core.persistence import forget_label, normalize_recents, save_memory
            self.mem.recent_labels = normalize_recents([*(getattr(self.mem, "recent_labels", []) or []), url])
            self.mem.last_label_url = (normalize_recents([url]) or [""])[0]  # même forme que recent_labels
            forget_label(self.mem, url)  # label rechargé : n'est plus masqué
            save_memory(self.mem)
            self._refresh_recent_labels_combobox()
        except Exception as e:  # noqa: BLE001
            log.debug("Récents KO: %s", e)

    def _post_label_rescan(self, parent: Path) -> None:
        try:
            self.scan_parent(parent)
        finally:
            self._post_label_rescan_scheduled = False  # dès lors, _scanning protège contre les doublons

    # ---------- Scan dossier parent ----------
    def scan_parent(self, parent: Path) -> None:
        if getattr(self, "_scanning", False):
            log.info("[Scan] Scan en cours: %s mémorisé, rescan à la fin.", parent)
            self._scan_pending = parent
            return
        if not parent.exists():
            self._alert("error", "Dossier", "Le dossier parent n'existe pas.")
            return

        self._scanning = True
        loader = None
        try:
            log.info("[Scan] Dossier parent: %s", parent)
            try:
                self._set_status(f"Scan… {parent}")
            except Exception:
                pass

            loader = self._make_loader("Scan des dossiers", "Lecture de " + parent.name)

            for name in ("actions", "id3", "slsk", "finder"):  # sinon les pastilles (Canvas) des anciennes lignes fuient
                try:
                    getattr(self, name).clear()
                except Exception:
                    pass
            try:
                if hasattr(self, "tree"):
                    self._filter_release()  # les racines masquées doivent aussi être supprimées
                    self.tree.delete(*self.tree.get_children(""))
            except Exception:
                pass
            self.folder_items: Dict[str, Dict[str, Any]] = {}
            self.item_paths: Dict[str, Path] = {}
            self.item_is_folder: Dict[str, bool] = {}
            self.missing_items, self.missing_tracks, self._slsk_texts = {}, {}, {}
            self._scan_ready = self._merged = False
            self._update_empty_state()
        except BaseException:
            self._scanning = False  # sinon _ensure_initial_load reboucle
            if loader:
                loader.destroy()
            raise

        def work():
            try:
                subdirs = [p for p in parent.iterdir() if p.is_dir()]
                subdirs.sort(key=lambda p: p.name.lower())
                total = len(subdirs)
                log.info("[Scan] %d sous-dossiers trouvés.", total)

                if total == 0:
                    self.after(0, lambda: self._set_status("Aucun sous-dossier. Choisissez un autre dossier parent (⌘O).", "error"))
                    self.after(0, self._on_scan_ready)
                    return

                for idx, d in enumerate(subdirs):
                    try:  # tags MP3 lus ici (I/O disque) : le thread Tk ne fait que l'insertion
                        m = self._proposal_from_mp3_tags(d)
                    except Exception:
                        m = None
                    self.after(0, lambda d=d, i=idx, m=m: self._insert_folder_row(d, i, m))
                    loader.update_progress(int((idx + 1) * 100 / max(1, total)), f"{idx+1}/{total} dossiers scannés…")

                # Statut
                def _set_status():
                    try:
                        n_rel = len(getattr(self, 'label_releases', []) or [])
                        self._set_status(f"{n_rel} releases chargées" + (f" — {getattr(self, 'label_name', '')}" if getattr(self, 'label_name', '') else "") if n_rel else f"{total} dossiers scannés — {parent.name}")
                    except Exception:
                        pass

                self.after(0, _set_status)
                self.after(0, self._on_scan_ready)  # après toutes les insertions de lignes (file after FIFO)
                self.after(0, self._apply_filters)  # le filtre persiste à travers le rescan
                self.after(0, getattr(self, "_auto_fit_columns", lambda: None))
                self.after(0, lambda: getattr(self, "_resize_to_content", lambda _r=None: None)(total))
            finally:
                self._scanning = False
                self.after(0, loader.destroy)
                self.after(0, self._update_empty_state)
                self.after(0, self._run_pending_scan)

        try:
            threading.Thread(target=work, daemon=True).start()
        except BaseException:
            self._scanning = False
            loader.destroy()
            raise

    def _run_pending_scan(self) -> None:
        pending, self._scan_pending = getattr(self, "_scan_pending", None), None
        if pending is not None:
            self.scan_parent(pending)

    # ---------- Auto-link par cat_map ----------
    def _maybe_autoload_label_for_known_folder(self, subdirs: List[Path]) -> None:
        try:
            if not getattr(self.mem, "auto_link_enabled", True):
                log.info("[AutoLink] Désactivé par préférences.")
                return
            if getattr(self, "_label_loading", False):
                log.info("[AutoLink] Ignoré (label en cours de chargement).")
                return

            cat_map: Dict[str, Dict[str, str]] = getattr(self.mem, "cat_map", {}) or {}
            if not cat_map:
                return

            for d in subdirs:
                toks = parse_release_tokens_from_folder(d.name) or {}
                cat = self._normalize_catno(toks.get("cat") or toks.get("catno") or self._extract_catno_from_name(d.name))
                if not cat:
                    continue
                entry = cat_map.get(cat)
                if not entry:
                    continue
                target_label_url = (entry.get("label_url") or "").strip()
                if not target_label_url:
                    continue

                current_url = (getattr(self, "_current_label_url", "") or "").strip()
                if current_url == target_label_url or self._last_autoload_url == target_label_url:
                    log.info("[AutoLink] Label déjà chargé: %s", target_label_url)
                    return

                log.info("[AutoLink] Mapping cat=%s → %s (auto-load)", cat, target_label_url)
                self._last_autoload_url = target_label_url
                self.var_label_url.set(target_label_url)
                self.on_load_label()
                break
        except Exception as e:
            log.debug("[AutoLink] Exception: %s", e)

    # ---------- Mémorisation catno -> label ----------
    def _remember_cat_label_mapping(self, det: Dict[str, Any]) -> None:
        try:
            catno = (det.get("catno") or "").strip()
            if not catno:
                return
            cat = self._normalize_catno(catno)
            if not cat:
                return
            lid = getattr(self, "_current_label_id", None)
            url = getattr(self, "_current_label_url", "")
            name = getattr(self, "label_name", "")
            if not hasattr(self.mem, "cat_map"):
                self.mem.cat_map = {}
            self.mem.cat_map[cat] = {"label_id": lid, "label_url": url, "label_name": name}
            try:
                from app.core.persistence import save_memory
                save_memory(self.mem)
            except Exception:
                pass
            log.info("[Map] cat %s → %s (%s) enregistré.", cat, url, name)
        except Exception as e:
            log.debug("_remember_cat_label_mapping KO: %s", e)

    # ---------- Insertion ligne dossier ----------
    def _insert_folder_row(self, folder: Path, idx: int, mp3_prop: Optional[str] = None) -> None:
        try:
            tag = "even" if (idx % 2 == 0) else "odd"
            iid = self.tree.insert("", "end", text=folder.name, values=("…", "Renommer", "Tags"), tags=(tag,))
            self._update_empty_state()
        except Exception as e:
            log.warning("Insert row KO: %s", e)
            return

        try:
            chip = make_loading_chip("...", int(getattr(self, "ROWH", 72)), int(getattr(self, "COVER_SIZE", 32)), self.palette, self)
        except Exception:
            try:
                chip = ImageTk.PhotoImage(Image.new("RGBA", (int(getattr(self, "COVER_SIZE", 72)), int(getattr(self, "COVER_SIZE", 72))), (230, 230, 230, 255)))
            except Exception:
                chip = ""
        try:
            self.tree.item(iid, image=chip)
        except Exception:
            pass

        self.folder_items[iid] = {
            "path": folder,
            "cover": chip,
            "cover_pages": [],
            "cover_idx": 0,
            "cover_tiles": [],
            "cover_photos": {},
            "hover_on": False,
            "thumb_rel_rect": None,
            "cover_is_loader": True,
            "folder_props": [],
            "track_files": [],
            "track_props": {},
            "release_id": None,
        }
        self.item_is_folder[iid] = True

        try:
            self.tree.insert(iid, "end", text="__placeholder__", values=("", "", ""))
        except Exception:
            pass

        try:
            heur_folder = build_heuristic_folder_proposals(folder.name) or [folder.name]
            heur_folder = [self._dash(v) for v in heur_folder]
            heur_folder = self._dedup(heur_folder)
        except Exception:
            heur_folder = [folder.name]

        base_values = self._dedup(heur_folder + ([mp3_prop] if mp3_prop else []))
        chosen = heur_folder[0] if heur_folder else (mp3_prop or folder.name)
        self.folder_items[iid]["folder_props"] = base_values

        try:
            if hasattr(self, "proposals"):
                self.proposals.ensure_dropdown(iid, base_values, chosen, "Local")
            if hasattr(self, "actions"):
                self.actions.ensure_button(iid, "Renommer")
            if hasattr(self, "id3"):
                self.id3.ensure_button(iid, "Tags")
            if hasattr(self, "slsk"):
                self.slsk.ensure_button(iid, "+ SLSK")
            if hasattr(self, "finder"):
                self.finder.ensure_button(iid)
        except Exception as e:
            log.debug("Overlay ensure KO: %s", e)

        try:
            self.after(100, lambda i=iid: getattr(self, "apply_default_cover", lambda _x: None)(i))
        except Exception:
            pass

        if getattr(self, "label_releases", None):
            try:
                titles = [r["title"] for r in self.label_releases]
                best = process.extractOne(folder.name, titles)
                if best and best[1] >= 60:
                    self._enrich_folder(iid)  # pose aussi la vignette
                else:
                    self._fallback_enrich(iid)
            except Exception:
                self._fallback_enrich(iid)

    # ---------- Population enfants ----------
    def _trigger_children_population(self, folder_iid: str) -> None:
        if folder_iid in self.missing_items:
            self._populate_missing(folder_iid)
            return
        try:  # la ligne d'attente reste jusqu'aux pistes (apply_ui la supprime) : la release s'ouvre et garde son chevron
            for c in self.tree.get_children(folder_iid):
                if (self.tree.item(c, "text") or "") == "__placeholder__":
                    self.tree.item(c, text="Chargement des pistes…")
        except Exception:
            pass

        det = None
        rid = self.folder_items.get(folder_iid, {}).get("release_id")
        if rid:
            det = self.release_details_cache.get(rid)
            if not det:  # release appariée par catno/titre sans détails encore : tracklist Discogs à la demande
                def fetch() -> None:
                    try:  # clic de l'utilisateur : hors de la file _discogs_sem (le limiteur de discogs_utils suffit)
                        d = self.release_details_cache.get(rid) or fetch_release_details(rid)
                        self.release_details_cache[rid] = d
                    except Exception as e:  # noqa: BLE001
                        log.debug("Tracklist Discogs KO: %s", e)
                        d = None
                    self._compute_and_apply_tracks(folder_iid, det=d)

                threading.Thread(target=fetch, daemon=True).start()
                return

        try:
            self._compute_and_apply_tracks(folder_iid, det=det)
        except Exception as e:
            log.debug("Populate children KO: %s", e)

    # ---------- Enrichissement ----------
    def _enrich_folder(self, iid: str, rid: Optional[int] = None) -> None:
        """`rid` imposé (apparié par match_releases) ; sinon repli rapidfuzz sur le titre."""
        if iid not in self.folder_items:
            return
        info = self.folder_items[iid]
        folder: Path = info["path"]

        if rid is None:
            best = process.extractOne(folder.name, [r["title"] for r in getattr(self, "label_releases", [])]) if getattr(self, "label_releases", None) else None
            if not best or best[1] < 60:
                self._fallback_enrich(iid)
                return
            rid = next(r for r in self.label_releases if r["title"] == best[0])["id"]
        info["release_id"] = rid
        thumb = next((r.get("thumb_url") for r in getattr(self, "label_releases", []) if r.get("id") == rid), "")
        if thumb and hasattr(self, "_set_cover_from_thumb"):
            try:
                self._set_cover_from_thumb(iid, thumb)
            except Exception:
                pass

        def work():
            try:
                with getattr(self, "_discogs_sem", threading.Semaphore(1)):
                    det = self.release_details_cache.get(rid) or fetch_release_details(rid)
                    self.release_details_cache[rid] = det
                    time.sleep(0.1)

                if (self.folder_items.get(iid) or {}).get("release_id") != rid:
                    return  # id corrigé entre-temps (reconcile) : résultat périmé
                artist = det.get("artist") or ""
                title = det.get("title") or ""
                year = det.get("year")
                catno_remote = (det.get("catno") or "").strip()

                remote = folder_proposals_remote(artist, title, year, catno_remote)
                filtered_remote = self._filter_relevant_folder_proposals(folder.name, remote, min_sim=60)

                heur = build_heuristic_folder_proposals(folder.name) or []
                heur = [self._dash(v) for v in heur]
                combined = self._dedup(heur + filtered_remote + [folder.name])
                ideal = heur[0] if heur else (filtered_remote[0] if filtered_remote else folder.name)
                ordered = self._best_first(combined, ideal)

                def apply_folder():
                    if iid not in self.folder_items:
                        return
                    self.folder_items[iid]["folder_props"] = ordered
                    chosen = heur[0] if heur else ordered[0]
                    try:
                        if hasattr(self, "proposals"):
                            self.proposals.set_values(iid, ordered, chosen, "Discogs")
                    except Exception:
                        pass

                self.after(0, apply_folder)

                self._remember_cat_label_mapping(det)
                self._compute_and_apply_tracks(iid, det=det)
            except Exception as e:
                log.warning("Enrich KO: %s", e)
                self._fallback_enrich(iid)

        threading.Thread(target=work, daemon=True).start()

    # ---------- Fallback alternatif ----------
    def _fallback_enrich(self, iid: str) -> None:
        if iid not in self.folder_items:
            return
        info = self.folder_items[iid]
        folder: Path = info["path"]

        toks = parse_release_tokens_from_folder(folder.name) or {}
        artist = toks.get("artist", "")
        title = toks.get("title", "")
        catno = toks.get("cat", "") or toks.get("catno", "") or ""
        try:
            year_hint = int(toks.get("year", "")) if toks.get("year", "") else None
        except Exception:
            year_hint = None

        def work():
            meta = None
            try:
                meta = find_release_metadata_fallback(artist=artist, title=title, catno=catno, year_hint=year_hint)
            except Exception as e:
                log.debug("ALT fallback KO: %s", e)
                meta = None

            if not meta:
                self._compute_and_apply_tracks(iid, det=None)
                return

            props = build_rename_proposals_from_meta(meta)
            folder_name = props.get("folder_name") or folder.name

            filtered = self._filter_relevant_folder_proposals(folder.name, [folder_name], min_sim=60)
            heur = build_heuristic_folder_proposals(folder.name) or []
            heur = [self._dash(v) for v in heur]
            ordered = self._dedup(heur + filtered + [folder.name])
            ordered = self._best_first(ordered, heur[0] if heur else folder.name)

            def apply_ui():
                if iid not in self.folder_items:
                    return
                self.folder_items[iid]["folder_props"] = ordered
                chosen = heur[0] if heur else ordered[0]
                try:
                    if hasattr(self, "proposals"):
                        self.proposals.set_values(iid, ordered, chosen, "ALT")
                except Exception:
                    pass

            self.after(0, apply_ui)

            det_like = {
                "artist": meta.get("artist") or artist or "",
                "tracklist": [t.get("title") or "" for t in (meta.get("tracklist") or [])],
                "positions": [str(t.get("position") or "") for t in (meta.get("tracklist") or [])],
                "year": meta.get("year"),
                "catno": meta.get("catalog_number") or "",
            }
            self._compute_and_apply_tracks(iid, det=det_like)

        threading.Thread(target=work, daemon=True).start()

    # ---------- Changement de proposition dossier ----------
    def _on_folder_proposal_change(self, iid: str, value: str) -> None:
        try:
            if iid not in self.folder_items or not self.item_is_folder.get(iid, False):
                return
            toks = parse_release_tokens_from_folder(value) or {}
            artist = (toks.get("artist") or "").strip()
            title = (toks.get("title") or "").strip()
            year = toks.get("year")
            catno = (toks.get("cat") or toks.get("catno") or "").strip()
            det_like = {"artist": artist, "tracklist": [], "year": year, "catno": catno}
            self._compute_and_apply_tracks(iid, det=det_like)
        except Exception as e:
            log.debug("on_folder_proposal_change: %s", e)

    # ---------- Pistes ----------
    def _compute_and_apply_tracks(self, iid: str, det: Optional[Dict[str, Any]]) -> None:
        if iid not in self.folder_items:
            return
        base_folder: Path = self.folder_items[iid]["path"]

        def ensure_nn_prefix(name: str, idx0: int, ext_hint: str) -> str:
            base = (name or "").strip()
            if re.match(r"^\s*\d{2}\s*-\s*", base):
                if ext_hint and not base.lower().endswith(ext_hint.lower()):
                    return f"{base}{ext_hint}"
                return base
            nn = f"{idx0 + 1:02d}"
            if ext_hint and not base.lower().endswith(ext_hint.lower()):
                return f"{nn} - {base}{ext_hint}"
            return f"{nn} - {base}"

        def compute() -> Tuple:
            try:
                files = []
                for ext in (".mp3", ".flac", ".wav", ".aiff", ".aif", ".m4a", ".ogg", ".alac", ".wv"):
                    files += list(base_folder.rglob(f"*{ext}"))
            except Exception:
                files = []
            files = [p for p in files if p.is_file()]
            # Ordre de lecture : position vinyle/numéro en tête de fichier (A1 < A2 < A10 < B1), sinon tri naturel
            file_pos = {f: position_from_filename(f.stem) for f in files}
            files.sort(key=lambda p: (position_sort_key(file_pos[p]) if file_pos[p] else (3,), natural_key(str(p.relative_to(base_folder)))))

            track_props: Dict[str, List[str]] = {}
            track_meta: Dict[str, Tuple[str, int]] = {}  # str(f) -> (position affichée, n° global)
            if det:
                artist_det = det.get("artist") or ""
                titles: List[str] = det.get("tracklist") or []
                positions: List[str] = list(det.get("positions") or [])
            else:
                toks = parse_release_tokens_from_folder(base_folder.name)
                artist_det = toks.get("artist") or ""
                titles = []
                positions = []
            if len(positions) != len(titles):
                positions = [""] * len(titles)
            # Numéro global continu (B1 suit A2) pour chaque piste distante
            remote_numbers = global_track_numbers(positions) if any(positions) else list(range(1, len(titles) + 1))
            by_position = {normalize_position(p): i for i, p in enumerate(positions) if p}
            by_number = {n: i for i, n in enumerate(remote_numbers)}
            # Sans tracklist distante : numérotation globale à partir des positions locales (A1, B1...)
            local_numbers = global_track_numbers([file_pos[f] or "" for f in files]) if any(file_pos.values()) else []

            def best_match(stem: str) -> Optional[int]:
                if not titles:
                    return None
                base = stem.lower()
                best_i, best_s = None, -1
                for i, t in enumerate(titles):
                    cand = (t or "").lower()
                    s = max(fuzz.ratio(base, cand), fuzz.partial_ratio(base, cand), fuzz.token_sort_ratio(base, cand))
                    if s > best_s:
                        best_s, best_i = s, i
                return best_i if best_s >= 55 else None

            def remote_index(f: Path) -> Optional[int]:
                pos = file_pos[f]
                if pos and titles:
                    if normalize_position(pos) in by_position:
                        return by_position[normalize_position(pos)]
                    if parse_position(pos).kind == "number" and int(pos) in by_number:
                        return by_number[int(pos)]
                return best_match(strip_position_prefix(f.stem))

            matched: Dict[str, int] = {}  # str(f) -> index tracklist Discogs apparié
            for idx, f in enumerate(files):
                ri = remote_index(f)
                if ri is not None:
                    matched[str(f)] = ri
                    title, nn0 = titles[ri], remote_numbers[ri] - 1
                else:
                    title = strip_position_prefix(f.stem)
                    nn0 = (local_numbers[idx] - 1) if local_numbers else idx

                heur = build_heuristic_track_proposals(artist_det or "", title, f.name, nn0) or []
                heur = [self._dash(v) for v in heur]
                remote = track_proposals_remote(artist_det or "", title, nn0, f.suffix)
                combined = self._dedup(remote + heur + [f.name])
                combined = [ensure_nn_prefix(c, nn0, f.suffix) for c in combined]
                ideal = combined[0]
                ordered = self._best_first(combined, ideal)
                track_props[str(f)] = ordered
                shown_pos = positions[ri] if (ri is not None and positions[ri]) else (file_pos[f] if file_pos[f] and parse_position(file_pos[f]).kind == "vinyl" else "")
                track_meta[str(f)] = (shown_pos, nn0 + 1)

            used = set(matched.values())  # pistes Discogs sans fichier local
            absent = [(i, positions[i], titles[i], remote_numbers[i]) for i in range(len(titles)) if i not in used]
            return files, track_props, track_meta, matched, absent, artist_det

        def apply_ui(files: List[Path], track_props: Dict[str, List[str]], track_meta: Dict[str, Tuple[str, int]],
                     matched: Dict[str, int], absent: list, artist_det: str) -> None:
            try:
                if iid not in self.folder_items or not self.tree.exists(iid):
                    return
                # Idempotent : supprime placeholders ET pistes déjà insérées (et leurs overlays) avant réinsertion
                for c in list(self.tree.get_children(iid)):
                    for ov in ("proposals", "actions", "id3", "slsk", "finder"):
                        if hasattr(self, ov):
                            getattr(self, ov).remove(c)
                    self.item_paths.pop(c, None)
                    self.item_is_folder.pop(c, None)
                    self.missing_tracks.pop(c, None)
                    getattr(self, "track_meta", {}).pop(c, None)
                    self.tree.delete(c)
                pending = sorted(absent)  # pistes Discogs absentes, insérées à leur place dans l'ordre de la tracklist

                def flush(upto: float) -> None:
                    while pending and pending[0][0] < upto:
                        _i, pos, title, num = pending.pop(0)
                        child = self.tree.insert(iid, "end", text=f"{pos or '':<3} {num:02d} \u2502 {title}", values=("", "", ""),
                                                 tags=self._child_tags(iid, missing=True))
                        self.item_is_folder[child] = False
                        self.missing_tracks[child] = {"title": title, "artist": artist_det}
                        if hasattr(self, "slsk"):
                            self.slsk.ensure_button(child, "+ SLSK")  # piste absente : ajout Soulseek à l'unité

                for idx, f in enumerate(files):
                    flush(matched.get(str(f), -1))
                    rel = str(f.relative_to(base_folder))
                    first = (track_props.get(str(f)) or [f.name])[0]
                    child = self.tree.insert(iid, "end", text=rel, values=(first, "Renommer", "Tags"), tags=self._child_tags(iid))
                    self.item_paths[child] = f
                    self.item_is_folder[child] = False
                    if not hasattr(self, "track_meta"):
                        self.track_meta = {}
                    self.track_meta[child] = track_meta.get(str(f), ("", idx + 1))
                    # Texte « B1  03 │ nom » (position + n° global alignés, monospace via le tag « track »)
                    self.tree.item(child, text=self._track_row_text(child, rel))
                    if hasattr(self, "proposals"):
                        self.proposals.ensure_dropdown(child, track_props.get(str(f)) or [first], first, self._source_for_iid(child))
                    if hasattr(self, "actions"):
                        self.actions.ensure_button(child, "Renommer")
                    if hasattr(self, "id3"):
                        self.id3.ensure_button(child, "Tags")
                    if hasattr(self, "slsk"):
                        self.slsk.ensure_button(child, "+ SLSK")
                flush(float("inf"))
                if hasattr(self, "_refresh_slsk_status"):
                    self._refresh_slsk_status(self.tree.get_children(iid))  # « ✓ Soulseek » des pistes déjà en Wishlist
                if iid in getattr(self, "_pending_open", ()):
                    self._pending_open.discard(iid)
                    self.tree.item(iid, open=True)
                if hasattr(self, "_auto_fit_columns"):
                    self._auto_fit_columns()
            except Exception as e:
                log.debug("apply_ui tracks: %s", e)

        threading.Thread(target=lambda: (lambda res=compute(): self.after(0, lambda: apply_ui(*res)))(), daemon=True).start()

    # ---------- Helpers UI ----------
    def _source_for_iid(self, iid: str) -> str:
        try:
            if self.item_is_folder.get(iid, False):
                info = self.folder_items.get(iid) or {}
            else:
                parent = self.tree.parent(iid)
                info = self.folder_items.get(parent) or {}
            return "Discogs" if info.get("release_id") else "Local"
        except Exception:
            return "Local"
