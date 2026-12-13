from __future__ import annotations

"""
MixinActionsAndLifecycle (part5)
- Gère les interactions du Treeview:
  * Expand/Collapse (peinture des tags et population des enfants si placeholder)
  * Clic sur les colonnes "Action" (Rename) et "ID3" (Edit)
  * Clic sur la cover dans la colonne #0 (aperçu en grand ; sans cover : dossier/fichier dans le Finder)
  * Survol de la cover (#0) pour afficher l'état "hover"
  * Resize/Select → déclenchent le reflow des overlays

Ce mixin n'impose pas d'autres mixins: tous les appels sont protégés.
"""

import logging
import platform
import subprocess
from pathlib import Path
from typing import Tuple

import tkinter as tk

from .widgets import show_image

log = logging.getLogger(__name__)


class MixinActionsAndLifecycle:
    # ---------- Expand / Collapse ----------
    def _event_iid(self, e=None) -> str:
        """Item visé par <<TreeviewOpen/Close>> (Tk: -data item → e.user_data), repli sur l'item focalisé."""
        iid = getattr(e, "user_data", "") if e is not None else ""
        try:
            if iid and iid != "??" and self.tree.exists(iid):
                return iid
        except Exception:
            pass
        return self.tree.focus() or ""

    def _tree_element(self, event: tk.Event) -> str:
        """Nom court de l'élément sous le pointeur dans la cellule #0 ('indicator', 'image', 'text'...), '' si inconnu."""
        try:
            return (self.tree.identify_element(event.x, event.y) or "").rsplit(".", 1)[-1].lower()
        except Exception:
            return ""

    def _set_cursor(self, cursor: str) -> None:
        """Change le curseur seulement s'il diffère de la valeur courante (évite un configure par mouvement)."""
        if getattr(self, "_cursor_now", "") != cursor:
            self._cursor_now = cursor
            try:
                self.configure(cursor=cursor)
            except Exception:
                pass

    def _on_expand(self, _e=None) -> None:
        """
        Lorsqu'un noeud s'ouvre:
        - peint les tags 'openblue' sur le dossier et ses enfants actuels
        - si un placeholder '__placeholder__' est présent, déclenche la population des enfants
        """
        try:
            iid = self._event_iid(_e)
            if not iid:
                return

            # Peinture openblue
            try:
                self._set_row_state(iid, "openblue")
                for c in self.tree.get_children(iid):
                    self._set_row_state(c, "openblue")
            except Exception:
                pass

            # Population enfants si placeholder
            try:
                children = self.tree.get_children(iid)
                has_placeholder = any((self.tree.item(c, "text") or "") == "__placeholder__" for c in children)
                if has_placeholder and hasattr(self, "_trigger_children_population"):
                    # Le placeholder est supprimé avant que Tk ne pose -open : apply_ui rouvrira le dossier une fois les pistes là
                    self.__dict__.setdefault("_pending_open", set()).add(iid)
                    self._trigger_children_population(iid)
            except Exception:
                pass
        except Exception as e:
            log.debug("Expand handler KO: %s", e)
        finally:
            self._schedule_reflow_overlays_safe()

    def _on_close(self, _e=None) -> None:
        """
        Lorsqu'un noeud se ferme: restaure le pattern even/odd pour les racines et leurs enfants.
        """
        try:
            idx = 0
            for root_iid in self.tree.get_children(""):
                tag = "even" if (idx % 2 == 0) else "odd"
                try:
                    self._set_row_state(root_iid, tag)
                    for c in self.tree.get_children(root_iid):
                        self._set_row_state(c, tag)
                except Exception:
                    pass
                idx += 1
        except Exception:
            pass
        finally:
            self._schedule_reflow_overlays_safe()

    # ---------- Clics ----------
    def _on_tree_click(self, event: tk.Event) -> None:
        """
        Gère les clics sur:
        - Colonne 'action' (#2): Rename
        - Colonne 'id3' (#3): Edit (popup tags)
        - Colonne '#0': vignette → aperçu en grand (sans cover : Finder) ; ailleurs sur un dossier → ouvrir/fermer
        """
        try:
            iid = self.tree.identify_row(event.y)
            col = self.tree.identify_column(event.x)
            if not iid:
                return

            if col in ("#2", "#3") and self._is_missing_row(iid):
                return  # ligne Discogs sans dossier local : ni renommage ni tags

            if col == "#2":
                # Action → Rename
                if hasattr(self, "_on_action_click"):
                    self._on_action_click(iid)
                return

            if col == "#3":
                # ID3 → Edit
                if hasattr(self, "_open_id3_editor"):
                    self._open_id3_editor(iid)
                return

            if col == "#0":
                el = self._tree_element(event)
                if el == "indicator":
                    return  # basculement natif (ttk::treeview::Press)
                if el == "image":
                    info = self.folder_items.get(iid, {}) if self.item_is_folder.get(iid, False) else {}
                    if info.get("cover_bytes"):  # cover de release → aperçu en grand (cover Discogs : puis son original)
                        rid = info.get("release_id") if info.get("cover_remote") else None
                        show_image(self, info["cover_bytes"], self.tree.item(iid, "text"),
                                   (lambda: self._release_full_image(rid)) if rid else None)
                        return
                    # Sinon (piste, cover pas encore chargée) → ouvrir dans le gestionnaire de fichiers
                    target = None
                    try:
                        if self.item_is_folder.get(iid, False):
                            target = self.folder_items.get(iid, {}).get("path")
                        else:
                            target = self.item_paths.get(iid)
                    except Exception:
                        target = None
                    if target:
                        self._open_in_file_manager(Path(target))
                    return
                if self.tree.get_children(iid):
                    # Reste de la zone de titre d'un dossier → ouvrir/fermer (émet <<TreeviewOpen/Close>>)
                    self.tk.call("ttk::treeview::ToggleOpenState", str(self.tree), iid)
        except Exception as e:
            log.debug("Tree click handler KO: %s", e)

    # ---------- Survol cover (#0) ----------
    def _on_motion(self, event: tk.Event) -> None:
        """
        Survol de la colonne #0:
        - vignette: curseur main + version "hover" de l'image
        - indicateur/titre d'un dossier: curseur pointinghand (clic = ouvrir/fermer)
        - ailleurs: curseur par défaut, vignettes restaurées
        """
        try:
            iid = self.tree.identify_row(event.y)
            col = self.tree.identify_column(event.x)
            if not iid or col != "#0":
                self._reset_all_thumb_hover()
                self._set_cursor("")
                return

            el = self._tree_element(event)
            info = self.folder_items.get(iid, {}) if hasattr(self, "folder_items") else {}
            on_thumb = el == "image"

            if on_thumb:
                self._set_cursor("hand2")
                if info and not info.get("hover_on"):
                    hover_ph = info.get("cover_photos", {}).get("hover")
                    if hover_ph:
                        try:
                            self.tree.item(iid, image=hover_ph)
                            info["hover_on"] = True
                        except Exception:
                            pass
            else:
                self._set_cursor("pointinghand" if self.tree.get_children(iid) else "")
                if info and info.get("hover_on"):
                    norm_ph = info.get("cover_photos", {}).get("normal")
                    if norm_ph:
                        try:
                            self.tree.item(iid, image=norm_ph)
                            info["hover_on"] = False
                        except Exception:
                            pass
        except Exception:
            pass
        finally:
            self._schedule_reflow_overlays_safe(30)

    def _on_leave(self, _e=None) -> None:
        """
        Sortie du Treeview: restaure toutes les covers à l'état normal.
        """
        self._reset_all_thumb_hover()
        self._set_cursor("")
        self._schedule_reflow_overlays_safe()

    def _reset_all_thumb_hover(self) -> None:
        """
        Restaure toutes les vignettes à l'état 'normal', si elles étaient en 'hover'.
        """
        try:
            for iid, info in list(getattr(self, "folder_items", {}).items()):
                if info.get("hover_on"):
                    norm_ph = info.get("cover_photos", {}).get("normal")
                    if norm_ph:
                        try:
                            self.tree.item(iid, image=norm_ph)
                        except Exception:
                            pass
                    info["hover_on"] = False
        except Exception:
            pass

    # ---------- Helpers UI ----------
    def _thumb_click_region(self, iid: str) -> Tuple[int, int]:
        """
        Renvoie la zone cliquable (x1, x2) relative à la cellule #0
        pour considérer le clic comme un clic "sur la cover".
        """
        info = getattr(self, "folder_items", {}).get(iid) or {}
        rect = info.get("thumb_rel_rect")
        if rect and isinstance(rect, tuple) and len(rect) == 2:
            try:
                return int(rect[0]), int(rect[1])
            except Exception:
                return 0, 0
        # Valeur par défaut "prudente"
        return 10, 110

    def _reveal_path(self, path, what: str) -> bool:
        """Ouvre `path` dans le Finder ; chemin absent / introuvable -> message dans la barre d'état (jamais de modale)."""
        if not path:
            self._set_status(f"Aucun dossier local associé à {what}.", "warning")
            return False
        target = Path(path)
        if not target.exists():
            self._set_status(f"Dossier introuvable : {target}", "error")
            return False
        self._open_in_file_manager(target)
        return True

    def _reveal_release(self, iid: str) -> None:
        info = getattr(self, "folder_items", {}).get(iid) or {}
        self._reveal_path(info.get("path"), "cette release")

    def _label_folder(self, url: str = "") -> str:
        """Dossier local associé au label `url` (défaut : label actif) ; "" si aucune association."""
        from urllib.parse import unquote
        url = unquote((url or self.var_label_url.get() or "").strip())
        return (getattr(self.mem, "assoc_url2dir", None) or {}).get(url, "") if url else ""

    def _reveal_label(self, url: str = "") -> None:
        self._reveal_path(self._label_folder(url), "ce label")

    def _open_in_file_manager(self, target: Path) -> None:
        """
        Ouvre le dossier/fichier cible dans le gestionnaire de fichiers du système.
        """
        try:
            sysname = platform.system().lower()
            if "darwin" in sysname or "mac" in sysname:
                # macOS : réglage « Finder » (dossier ouvert, ou sélectionné dans son parent)
                from app.core.persistence import pref
                if target.is_dir() and pref(self.mem, "finder_reveal") != "select":
                    subprocess.Popen(["open", str(target)])
                else:
                    subprocess.Popen(["open", "-R", str(target)])
            elif "windows" in sysname or "win" in sysname:
                # Windows
                if target.is_dir():
                    subprocess.Popen(["explorer", str(target)])
                else:
                    subprocess.Popen(["explorer", "/select,", str(target)])
            else:
                # Linux / autres
                folder = target if target.is_dir() else target.parent
                subprocess.Popen(["xdg-open", str(folder)])
        except Exception as e:
            log.warning("Ouverture gestionnaire fichiers KO: %s", e)

    # ---------- Resize / Select → reflow ----------
    def _on_resize(self, _e=None) -> None:
        self._schedule_reflow_overlays_safe()

    def _on_select_line(self, _e=None) -> None:
        self._schedule_reflow_overlays_safe()

    # ---------- Safe wrapper ----------
    def _schedule_reflow_overlays_safe(self, delay_ms: int = 60) -> None:
        """
        Planifie un reflow des overlays si la méthode existe (fourni par part1).
        """
        try:
            if hasattr(self, "_schedule_reflow_overlays"):
                self._schedule_reflow_overlays(delay_ms)
        except Exception:
            pass
