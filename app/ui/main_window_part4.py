from __future__ import annotations

import logging
import re
import threading
import tkinter as tk
import tkinter.font as tkfont
from pathlib import Path
from typing import Any, Dict, List

from tkinter import ttk, messagebox

from .main_window_part1 import MixinBootAndUI
from .main_window_part3 import MixinDataAndLoading
from .filters import MixinFilters, split_flex
from .main_window_part5 import MixinActionsAndLifecycle
from .missing_releases import MixinMissing
from .soulseek_panel import MixinSoulseek
from app.core.paths import app_version
from app.core.persistence import pref
from .theming import CB_H, DENSITY_PX, SP1, SP2, animate_color, apply_font_size, mix, row_bg, set_theme, setup_theme
from .widgets import ROLE, Pill, install_wheel_guard

# Optionnels (on protège pour éviter les erreurs en import)
try:
    from .main_window_part2 import MixinLayoutAndStyles
except Exception:  # pragma: no cover
    class MixinLayoutAndStyles:  # fallback
        pass

try:
    from .main_window_part6 import MixinCoversCore
except Exception:  # pragma: no cover
    class MixinCoversCore:
        pass

# IMPORTANT: on tente d'importer l'éditeur; si ça échoue, on loggue l'erreur.
_EDITOR_IMPORT_ERROR: str | None = None
try:
    from .main_window_part7 import MixinEditorAndTags
except Exception as _e:  # pragma: no cover
    _EDITOR_IMPORT_ERROR = f"{type(_e).__name__}: {_e}"
    logging.getLogger(__name__).error("Import MixinEditorAndTags KO: %s", _EDITOR_IMPORT_ERROR)

    class MixinEditorAndTags:  # fallback vide
        pass


log = logging.getLogger(__name__)


class MainApp(
    tk.Tk,
    MixinBootAndUI,
    MixinDataAndLoading,
    MixinActionsAndLifecycle,
    MixinLayoutAndStyles,
    MixinCoversCore,
    MixinEditorAndTags,
    MixinSoulseek,
    MixinMissing,
    MixinFilters,
):
    def __init__(self) -> None:
        super().__init__()
        self.title(f"BatchLabelRenamer {app_version()}".strip())
        setup_theme(self)  # polices, palette sémantique clair/sombre, styles ttk
        try:
            sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
            self.minsize(min(900, sw), min(560, sh))
            self.geometry(f"{min(1280, int(sw * 0.9))}x{min(800, int(sh * 0.85))}")
        except Exception:
            pass

        # États
        self._label_loading: bool = False
        self._scanning: bool = False
        self._sort_asc: bool = True
        self._discogs_sem = threading.Semaphore(1)
        self._boot_done: bool = False
        self._renamed: set[str] = set()  # iid renommés (état visuel conservé à l'ouverture/fermeture)

        # Mémoire utilisateur
        self.mem = self._load_mem_safe()
        self._density_px = DENSITY_PX.get(pref(self.mem, "density"), DENSITY_PX["standard"])  # densité : appliquée au démarrage
        apply_font_size(self, pref(self.mem, "font_size"), repaint=False)  # polices + ROWH (densité ⊕ taille du texte)
        set_theme(self, pref(self.mem, "theme"))  # apparence forcée (ou système)

        # Stores UI/données
        self.folder_items: Dict[str, Dict[str, Any]] = {}
        self.item_paths: Dict[str, Path] = {}
        self.item_is_folder: Dict[str, bool] = {}
        self.missing_items: Dict[str, Dict[str, Any]] = {}   # iid racine -> release Discogs absente du disque
        self.missing_tracks: Dict[str, Dict[str, str]] = {}  # iid piste Discogs absente -> {title, artist}
        self._slsk_texts: Dict[str, List[str]] = {}          # iid -> textes présents dans Wishlist/recherches.txt
        self._scan_ready = self._label_ready = self._merged = False
        self.release_details_cache: Dict[int, Any] = {}
        self.label_releases: list[Any] = []
        self.label_name: str = ""

        # Variables UI (header)
        self.var_label_url = tk.StringVar(value="")
        self.var_parent_dir = tk.StringVar(value="")

        # États overlay
        self.ai_mode: Dict[str, bool] = {}
        self._embedded_cover_cache: Dict[str, tuple[float, tuple[bytes, str]]] = {}

        # Construction UI
        if hasattr(self, "_prepare_images"):
            try:
                self._prepare_images()
            except Exception:
                pass
        self._build_header()
        self._build_footer()  # avant la table : le footer reste visible quelle que soit la hauteur
        self._build_table()
        self._build_filter_bar()  # rangée Tout/Possédées/Manquantes/Soulseek + recherche (avant le menu : ses commandes)
        self._init_overlay_managers()
        self._build_menubar()
        self._bind_shortcuts()
        self._bind_filter_shortcuts()

        # Bootstrap démarrage
        self.after(50, self._auto_bootstrap)
        self.after(150, self._ensure_initial_load)

    # ---------- Mémoire ----------
    def _load_mem_safe(self):
        try:
            from app.core.persistence import load_memory
            mem = load_memory()
            defaults = {
                "recent_labels": [],
                "last_parent_dir": "",
                "cat_map": {},
                "label_names": {},
                "label_thumbs": {},
                "hidden_labels": [],
                "prefs": {},
                "last_label_url": "",
                "auto_link_enabled": True,
                "cover_prefs": {"default_source": "embedded", "dont_overwrite": True},
                # Nouvelles maps d'association
                "assoc_dir2url": {},
                "assoc_url2dir": {},
            }
            for k, v in defaults.items():
                if not hasattr(mem, k):
                    setattr(mem, k, v)
            # Normalisation: forcer str pour les clés/valeurs
            try:
                mem.assoc_dir2url = {str(Path(k).resolve()): str(v) for k, v in (getattr(mem, "assoc_dir2url", {}) or {}).items()}
                mem.assoc_url2dir = {str(k): str(Path(v).resolve()) for k, v in (getattr(mem, "assoc_url2dir", {}) or {}).items()}
            except Exception:
                pass
            return mem
        except Exception:
            class _Mem:
                recent_labels: list[str] = []
                last_parent_dir: str = ""
                cat_map: dict = {}
                label_names: dict = {}
                label_thumbs: dict = {}
                hidden_labels: list = []
                prefs: dict = {}
                last_label_url: str = ""
                auto_link_enabled: bool = True
                cover_prefs: dict = {"default_source": "embedded", "dont_overwrite": True}
                assoc_dir2url: dict = {}
                assoc_url2dir: dict = {}
            log.info("Mémoire utilisateur par défaut (fallback).")
            return _Mem()

    # ---------- Overlays & styles ----------
    def _init_overlay_managers(self) -> None:
        style = ttk.Style(self)
        base_font = tkfont.nametofont("TkDefaultFont")
        hover_font = base_font.copy()
        try:
            hover_font.configure(underline=1)
        except Exception:
            pass

        style.configure("Youpi.Cell.TCombobox", padding=(6, 0), borderwidth=0, relief="flat")
        style.configure("Youpi.Cell.TButton", relief="flat", borderwidth=0, padding=0, font=base_font)
        style.configure("Youpi.Cell.Hover.TButton", relief="flat", borderwidth=0, padding=0, font=hover_font)
        # Mode « IA » : aqua ignore les couleurs de fond des boutons -> on distingue par la police grasse
        bold_font = base_font.copy()
        try:
            bold_font.configure(weight="bold")
        except Exception:
            pass
        style.configure("Youpi.Cell.Primary.TButton", relief="flat", borderwidth=0, padding=0, font=bold_font)

        # Colonnes : Nom (#0) et Proposition extensibles, les 3 autres à largeur dérivée de la police (_auto_fit_columns_now)
        for col in ("action", "id3", "slsk", "finder"):
            self.tree.column(col, stretch=False, anchor="center")
        self.tree.column("#0", stretch=True)
        self.tree.column("proposal", stretch=True)

        # Managers d'overlays
        self.proposals = self._ProposalOverlays(self, self.tree, cb_style="Youpi.Cell.TCombobox")
        self.actions = self._ButtonOverlays(
            self,
            self.tree,
            column="action",
            label="Renommer",
            on_click=self._on_action_click,
            btn_style="Youpi.Cell.TButton",
            hover_style="Youpi.Cell.Hover.TButton",
            tone="neutral",
        )
        self.id3 = self._ButtonOverlays(
            self,
            self.tree,
            column="id3",
            label="Tags",
            on_click=self._open_id3_editor_safe,
            btn_style="Youpi.Cell.TButton",
            hover_style="Youpi.Cell.Hover.TButton",
            tone="neutral",
        )
        self.slsk = self._ButtonOverlays(
            self,
            self.tree,
            column="slsk",
            label="+ SLSK",
            on_click=self._slsk_add,
            btn_style="Youpi.Cell.TButton",
            hover_style="Youpi.Cell.Hover.TButton",
            tone="neutral",
            tooltip="Ajouter à la Wishlist SoulseekQt",
            swap=("Retirer", "error"),
            menu_for=self._slsk_split_menu_for,
            variant="tint",
        )
        self.finder = self._ButtonOverlays(
            self, self.tree, column="finder", label="Finder", on_click=self._reveal_release,
            tone="neutral", tooltip="Ouvrir dans le Finder", icon="folder",
        )

        # Reflow + auto-fit colonnes
        for ev in (
            "<Configure>",
            "<<TreeviewOpen>>",
            "<<TreeviewClose>>",
            "<<TreeviewSelect>>",
            "<ButtonRelease-1>",
            "<Motion>",
            "<MouseWheel>",
        ):
            self.tree.bind(ev, lambda e: self._schedule_reflow_overlays(), add=True)
        self.tree.bind("<Configure>", lambda e: self._auto_fit_columns(), add=True)

        self.after(100, self._auto_fit_columns)
        install_wheel_guard(self)

    def _open_id3_editor_safe(self, iid: str) -> None:
        """
        Wrapper sûr pour ouvrir l'éditeur ID3. Évite l'AttributeError si le mixin part7
        n'est pas chargé (ou si la méthode n'existe pas).
        """
        if self._is_missing_row(iid):
            return
        if _EDITOR_IMPORT_ERROR:
            messagebox.showerror(
                "ID3",
                f"Éditeur indisponible (import KO):\n{_EDITOR_IMPORT_ERROR}\n\n"
                "Astuce: installe requests, beautifulsoup4, Pillow, mutagen et vérifie main_window_part7.py."
            )
            return

        try:
            fn = getattr(self, "_open_id3_editor", None)
            if callable(fn):
                fn(iid)
            else:
                messagebox.showinfo("ID3", "Éditeur de tags indisponible dans cette build.")
        except Exception as e:
            log.exception("Ouverture éditeur ID3 KO: %s", e)
            try:
                messagebox.showerror("ID3", f"Erreur: {e}")
            except Exception:
                pass

    # ---------- Classes internes overlays ----------
    class _ProposalOverlays:
        def __init__(self, app: "MainApp", tree: ttk.Treeview, cb_style: str = "TCombobox") -> None:
            self.app = app
            self.tree = tree
            self.cb_style = cb_style
            self.combos: Dict[str, ttk.Combobox] = {}
            self.values: Dict[str, list[str]] = {}
            self.SENTINEL_AI = "Résoudre par IA…"

        def ensure_dropdown(self, iid: str, values: list[str], chosen: str, _src: str = "") -> None:
            vals = list(values or [])
            if self.SENTINEL_AI not in vals:
                vals.append(self.SENTINEL_AI)
            self.values[iid] = vals

            cb = self.combos.get(iid)
            if not cb:
                cb = ttk.Combobox(self.tree, state="normal", values=vals, style=self.cb_style)
                cb.bind("<<ComboboxSelected>>", lambda _e, i=iid, c=cb: self._on_select(i, c))
                cb.bind("<Return>", lambda _e, i=iid, c=cb: self._commit(i, c))
                cb.bind("<FocusOut>", lambda _e, i=iid, c=cb: self._commit(i, c))
                self.combos[iid] = cb
            else:
                cb["values"] = vals

            try:
                initial = chosen or (vals[0] if vals else "")
                if initial:
                    cb.set(initial)
            except Exception:
                pass

            try:
                self.tree.set(iid, "proposal", chosen or (vals[0] if vals else ""))
            except Exception:
                pass

            self.reflow_now()

        def set_values(self, iid: str, values: list[str], chosen: str, _src: str = "") -> None:
            vals = list(values or [])
            if self.SENTINEL_AI not in vals:
                vals.append(self.SENTINEL_AI)
            self.values[iid] = vals
            if iid in self.combos:
                self.combos[iid]["values"] = vals
                try:
                    self.combos[iid].set(chosen or (vals[0] if vals else ""))
                except Exception:
                    pass
            try:
                self.tree.set(iid, "proposal", chosen or (vals[0] if vals else ""))
            except Exception:
                pass
            self.reflow_now()

        def _commit(self, iid: str, cb: ttk.Combobox) -> None:
            val = (cb.get() or "").strip()
            if not val:
                return
            try:
                # Si piste: préfixe NN - si absent
                if not self.app.item_is_folder.get(iid, False) and not re.match(r"^\s*\d{2}\s*-\s*", val):
                    val = f"01 - {val}"
                self.tree.set(iid, "proposal", val)
                vals = self.values.get(iid, [])
                if val not in vals:
                    self.values[iid] = [val] + vals
                    cb["values"] = self.values[iid]
            except Exception:
                pass

        def _on_select(self, iid: str, cb: ttk.Combobox) -> None:
            val = cb.get()
            try:
                self.tree.set(iid, "proposal", val)
            except Exception:
                pass

            try:
                if val == self.SENTINEL_AI:
                    self.app.ai_mode[iid] = True
                    self.app.actions.set_primary(iid, True, "Résoudre par IA")
                else:
                    self.app.ai_mode[iid] = False
                    self.app.actions.set_primary(iid, False, "Renommer")
                    if self.app.item_is_folder.get(iid, False):
                        try:
                            self.app._on_folder_proposal_change(iid, val)
                        except Exception:
                            pass
            except Exception:
                pass

            self.app._schedule_reflow_overlays()

        def remove(self, iid: str) -> None:
            cb = self.combos.pop(iid, None)
            if cb:
                cb.place_forget()
                cb.destroy()
            self.values.pop(iid, None)

        def clear(self) -> None:
            for iid in list(self.combos.keys()):
                self.remove(iid)

        def reflow_now(self) -> None:
            for iid, cb in list(self.combos.items()):
                try:
                    bbox = self.tree.bbox(iid, column="proposal")
                except Exception:
                    bbox = None
                if not bbox:
                    cb.place_forget()
                    continue
                x, y, w, h = bbox
                height = min(h - 2, max(CB_H, tkfont.nametofont("TkTextFont").metrics("linespace") + 12))  # centré, suit « Taille du texte »
                width = max(16, w - 2 * SP1)
                cb.place(x=x + SP1, y=y + (h - height) // 2, width=width, height=height)

    class _ButtonOverlays:
        """Une pastille (Pill) par ligne dans la colonne `column` ; mêmes méthodes qu'avant + set_state."""
        def __init__(self, app: "MainApp", tree: ttk.Treeview, column: str, label: str, on_click,
                     btn_style: str = "", hover_style: str = "", tone: str = "neutral", tooltip: str = "",
                     swap: tuple | None = None, menu_for=None, icon: str | None = None,
                     variant: str = "plain") -> None:
            self.app = app
            self.variant = variant  # « plain » (texte) ou « tint » (pilule teintée au repos)
            self.icon = icon
            self.menu_for = menu_for  # iid -> callable(event) | None : split button (chevron) pour cette ligne
            self.tree = tree
            self.column = column
            self.label = label
            self.on_click = on_click
            self.tone = tone
            self.tooltip = tooltip
            self.swap = swap  # (libellé, rôle) montré au survol d'une pastille « success » : ex. « Retirer »
            self.buttons: Dict[str, Pill] = {}
            self.memory: Dict[str, tuple] = {}  # iid -> (état, libellé) : survit à remove()

        def ensure_button(self, iid: str, label: str = "", reflow: bool = True) -> None:
            txt = label or self.label
            btn = self.buttons.get(iid)
            if not btn:
                btn = Pill(self.tree, txt, self.variant, lambda i=iid: self.on_click(i), self.tooltip,
                           role=None if self.variant == "tint" else ROLE.get(self.tone),
                           icon=self.icon)
                btn.swap = self.swap
                btn.menu = self.menu_for(iid) if self.menu_for else None
                self.buttons[iid] = btn
                if iid in self.memory:
                    self.set_state(iid, *self.memory[iid])
            elif btn.state_name == "rest" and btn.text != txt:
                btn.set_look(text=txt)
            if reflow:  # en lot : l'appelant fait un seul reflow à la fin (sinon N reflows de toutes les pastilles)
                self.reflow_now()

        def state(self, iid: str) -> str:
            btn = self.buttons.get(iid)
            return btn.state_name if btn else self.memory.get(iid, ("rest",))[0]

        def set_state(self, iid: str, state: str, label: str | None = None) -> None:
            """state : rest | busy | success | wait. Mémorisé par iid (la pastille peut être recréée)."""
            tone = {"success": "success", "wait": "wait"}.get(state, self.tone)
            label = label if label is not None else ("En attente" if state == "wait" else self.label)
            if state == "rest":
                self.memory.pop(iid, None)
            else:
                self.memory[iid] = (state, label)
            if self.column == "slsk":  # compteurs / segment « Soulseek » (debounce)
                self.app._on_badge_state()
            btn = self.buttons.get(iid)
            if btn:
                btn.set_look(text=label, tone=tone, state=state, full=btn.full and state == "rest")
                self.reflow_now()

        def set_label(self, iid: str, label: str) -> None:
            btn = self.buttons.get(iid)
            if btn:
                btn.set_look(text=label)
                self.reflow_now()

        def set_primary(self, iid: str, primary: bool, label: str) -> None:
            """Variante accent pleine (mode « Résoudre par IA »)."""
            btn = self.buttons.get(iid)
            if btn and btn.state_name == "rest":  # « Renommé ✓ » / « ✓ Wishlist » ne sont pas réécrits
                btn.set_look(text=label, full=primary)
                self.reflow_now()

        def remove(self, iid: str) -> None:
            b = self.buttons.pop(iid, None)
            if b:
                b.place_forget()
                b.destroy()

        def clear(self) -> None:
            for iid in list(self.buttons.keys()):
                self.remove(iid)
            self.memory.clear()

        def _desired_width(self, text: str, max_cell_w: int) -> int:
            return min(max_cell_w, max(48, Pill.text_width(self.app, text or "")))

        def _width_for(self, btn: Pill, max_cell_w: int) -> int:
            if btn.icon:
                return min(max_cell_w, btn.h + 4)
            extra = Pill.CHEV if btn.menu is not None and btn.state_name == "rest" else 0
            return min(max_cell_w, self._desired_width(btn.text, max_cell_w) + extra)

        def recolor(self, tones: bool = True) -> None:
            """Fond de chaque pastille visible = fond de sa ligne (coins arrondis invisibles)."""
            for iid, btn in list(self.buttons.items()):
                if tones:
                    btn.recolor()  # tons clair/sombre (changement d'apparence)
                if btn.winfo_ismapped():
                    btn.set_bg(row_bg(self.app, self.tree, iid))

        def reflow_now(self) -> None:
            for iid, btn in list(self.buttons.items()):
                try:
                    bbox = self.tree.bbox(iid, column=self.column)
                except Exception:
                    bbox = None
                if not bbox:
                    btn.place_forget()
                    continue
                x, y, w, h = bbox
                desired = self._width_for(btn, max(48, w - SP2))
                btn.place(x=x + (w - desired) // 2, y=y + (h - btn.h) // 2, width=desired, height=btn.h)
                btn.set_bg(row_bg(self.app, self.tree, iid))

    # ---------- Actions ----------
    def _on_action_click(self, iid: str) -> None:
        """Action Rename (ou ouvre popup si mode AI)."""
        try:
            from app.core.renamer import apply_rename
        except Exception:
            apply_rename = None

        if self._is_missing_row(iid):
            return
        if self.ai_mode.get(iid):
            # Utilise l’éditeur pour le mode AI par défaut (si présent)
            self._open_id3_editor_safe(iid)
            return

        if not apply_rename:
            messagebox.showinfo("Renommer", "Fonction de renommage indisponible.")
            return

        try:
            res = apply_rename(app=self, iid=iid)
            log.info("Renommage: %s -> %s", res.get("old"), res.get("new"))
            old_n, new_n = Path(res.get("old") or "").name, Path(res.get("new") or "").name
            if old_n == new_n:
                self._set_status(f"Déjà nommé ainsi : « {new_n} »")
                return
            # Retour visuel non limité à la couleur : teinte + libellé « Renommé ✓ » + statut
            self._renamed.add(iid)
            self._update_empty_state()  # compteur « n renommés »
            self._set_row_state(iid, "renamed")
            self._flash_row(iid)
            try:
                self.actions.set_state(iid, "success", "Renommé ✓")
            except Exception:
                pass
            self._set_status(f"Renommé : « {old_n} » → « {new_n} »")
        except Exception as e:
            log.exception("Renommage KO: %s", e)
            msg = self._friendly_error(e)
            self._set_status(f"Échec du renommage : {msg}", "error")
            messagebox.showerror("Renommer", f"Échec du renommage :\n{msg}")

    # ---------- Auto-fit colonnes ----------
    def _auto_fit_columns(self) -> None:
        """Debounce (~60 ms) : un seul recalcul pour une rafale de <Configure> / fins de chargement."""
        job = getattr(self, "_autofit_job", None)
        if job:
            try:
                self.after_cancel(job)
            except Exception:
                pass
        self._autofit_job = self.after(60, self._auto_fit_columns_now)

    def _auto_fit_columns_now(self) -> None:
        """Colonnes fixes = libellé le plus long (police) + padding ; le reste va au Nom (prioritaire, ≥ 40 % de la largeur)
        puis à la Proposition. Pas de troncature « … » dans le Treeview (texte clippé net par Tk) : réécrire le texte des
        lignes casserait les lectures de tree.item(text) (renommage, tri, Soulseek) pour un gain faible."""
        self._autofit_job = None
        try:
            if not hasattr(self, "tree"):
                return
            self.update_idletasks()
            total = self.tree.winfo_width()
            if total < 200:  # pas encore affiché
                return
            fixed = self._fixed_col_widths()
            for col, w in fixed.items():
                self.tree.column(col, width=w, minwidth=w)
            need0, need1 = self._flex_needs()
            w0, w1 = split_flex(total - 2, sum(fixed.values()), need0, need1)
            self.tree.column("#0", width=w0, anchor="w")
            self.tree.column("proposal", width=w1, anchor="w")
        except Exception as e:
            log.debug("_auto_fit_columns KO: %s", e)

    # ---------- Bootstrap ----------
    def _auto_bootstrap(self) -> None:
        """Prépare quelques valeurs par défaut (URL récente)."""
        try:
            urls = getattr(self.mem, "recent_labels", []) or []
            if urls and not self.var_label_url.get() and pref(self.mem, "startup_restore"):
                try:
                    last = getattr(self.mem, "last_label_url", "")
                    self.var_label_url.set(last if last in urls else urls[0])
                except Exception:
                    pass
        except Exception:
            pass

    def _ensure_initial_load(self) -> None:
        """
        Première population:
        - Chargement du label si URL présente (scanne le dossier associé)
        - Sinon scan dossier parent si connu
        - Sinon demande le dossier parent
        """
        if self._boot_done:
            return
        try:
            if self._all_roots():
                self._boot_done = True
                return

            if getattr(self, "_label_loading", False) or getattr(self, "_scanning", False):
                self.after(300, self._ensure_initial_load)
                return

            parent = getattr(self.mem, "last_parent_dir", "")
            url = (self.var_label_url.get() or "").strip()

            if not pref(self.mem, "startup_restore"):
                url = ""  # réglage « Recharger le dernier label » désactivé
            if url:  # on_load_label scanne déjà le dossier associé
                self._set_status("Chargement du label…")
                log.info("[Boot] Chargement label: %s", url)
                self._boot_done = True
                self._boot_load = True  # _alert : statut + log seulement (remis à False par on_load_label)
                self.after(0, lambda: self.on_load_label(scan=pref(self.mem, "startup_scan")))
                return

            if parent and Path(parent).exists() and pref(self.mem, "startup_scan"):
                self._set_status("Scan du dossier parent…")
                log.info("[Boot] Scan dossier parent: %s", parent)
                self._boot_done = True
                self.after(0, lambda p=Path(parent): self.scan_parent(p))
                return

            self._set_status("Choisissez un dossier de label… (⌘O)")
            log.info("[Boot] Aucun dossier connu : en attente d'une action utilisateur (⌘O).")
            self._boot_done = True
        except Exception as e:
            log.warning("_ensure_initial_load: %s", e)
