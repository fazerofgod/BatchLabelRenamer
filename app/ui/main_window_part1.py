from __future__ import annotations

"""
MixinBootAndUI
- Construit l’en-tête (sélecteur de label + Finder + Recharger)
- Construit le tableau (Treeview) et prépare le panneau de logs (MASQUÉ par défaut)
- URL du label : décodage %XX à la saisie (la trace ne charge rien ; le chargement part du menu du sélecteur, de la sidebar, du dialogue, d'AutoLink ou du démarrage)
- Hooks de reflow/tri/clear logs/clear view
- Rend la zone de log sélectionnable (copie possible), même en state=disabled
"""

import logging
import threading
import time
import tkinter as tk
from pathlib import Path
from urllib.parse import unquote

from tkinter import ttk, scrolledtext, messagebox

from .theming import (COVER_SIZE, DUR, PAD, ROW_HEIGHT, SP1, SP2, SP3, SP4, SP6, STATUS_H, TOOLBAR_H, animate, animate_color, cancel_animation, apply_palette,
                      make_hairline, make_label, make_surface, mix, row_bg, style_log_tags, style_tree_tags, sys_color)
from app.core.persistence import pref
from .filters import truncate_text
from .sidebar import RecentSidebar, label_name
from .widgets import LabelPicker, Pill, ProgressLine

log = logging.getLogger(__name__)


class UiLogHandler(logging.Handler):
    """
    Handler de logs qui pousse les messages dans un Text tkinter sans bloquer l'UI.
    Utilise un petit buffer et un after() pour rafraîchir.
    """
    def __init__(self, text: tk.Text) -> None:
        super().__init__()
        self.text = text
        self.buf: list[str] = []
        self._scheduled = False

    def handle(self, record: logging.LogRecord):
        # Sans le verrou du handler : emit appelle Tk (after), qui attend le thread principal ;
        # si le principal logge pendant ce temps, il bloquait sur ce verrou → app figée (plantage 12/12/2026).
        rv = self.filter(record)
        if rv:
            self.emit(rv if isinstance(rv, logging.LogRecord) else record)
        return rv

    def emit(self, record: logging.LogRecord) -> None:
        try:
            msg = self.format(record)
        except Exception:
            msg = record.getMessage()
        self.buf.append(msg + "\n")
        if not self._scheduled:
            self._scheduled = True
            try:
                self.text.after(100, self._flush)
            except Exception:
                self._scheduled = False

    def _flush(self) -> None:
        self._scheduled = False
        try:
            self.text.configure(state="normal")
            while self.buf:
                self.text.insert("end", self.buf.pop(0))
            self.text.see("end")
            self.text.configure(state="disabled")
        except Exception:
            pass


class MixinBootAndUI:
    # Dimensions
    COVER_SIZE = COVER_SIZE
    ROWH = ROW_HEIGHT
    LOG_WIDTH = 380

    # États internes UI
    _url_decoding_guard: bool = False
    _label_change_job: str | None = None
    _reflow_job: str | None = None

    # Logs (fichier)
    _log_path: Path | None = None
    _log_last_mtime: float = 0.0

    @staticmethod
    def _short(name: str, n: int = 24) -> str:
        return name if len(name) <= n else name[: n - 1] + "…"

    def _build_header(self) -> None:
        """Barre d'outils (surface bar, TOOLBAR_H) : sélecteur de label (image · nom · URL · menu) · Finder du label · Recharger."""
        self.header = make_surface(self, "Toolbar", height=TOOLBAR_H)
        self.header.pack(side="top", fill="x")
        self.header.pack_propagate(False)

        # Droite (packée d'abord) : Recharger · Finder
        Pill(self.header, "Recharger", "icon", lambda: getattr(self, "on_refresh", lambda: None)(),
             "Recharger le label (⌘R)", surface="bar", icon="refresh").pack(side="right", padx=(SP3, SP6))
        Pill(self.header, "Finder", "icon", self._finder_click, "Ouvrir le dossier du label dans le Finder",
             surface="bar", icon="folder").pack(side="right", padx=(SP3, 0))
        self.label_picker = LabelPicker(self.header, self._post_label_menu)
        self.label_picker.pack(side="left", fill="x", expand=True, padx=(SP6, 0))

        # Auto-décodage %XX (pas de chargement automatique) + mise à jour du sélecteur
        try:
            self.var_label_url.trace_add("write", self._on_label_url_change)
        except Exception:
            pass
        self._sync_header_label()

    def _finder_click(self) -> None:
        url = self._active_label_url()
        if not url:
            return self._set_status("Aucun label actif", "warning")
        folder = self._label_folder(url)
        if folder and Path(folder).is_dir():
            return self._reveal_label()
        self._set_status("Aucun dossier associé à ce label : choisissez-en un.")
        self.on_choose_dir()

    def _label_thumb_url(self, url: str) -> str:
        from app.core.persistence import normalize_label_url
        thumbs = getattr(self.mem, "label_thumbs", None) or {}
        return (thumbs.get(url) or thumbs.get(normalize_label_url(url)[0])) if url else ""

    def _show_label_image(self, url: str) -> None:
        """Aperçu en grand de l'image du label : la vignette (déjà en cache) tout de suite, puis l'original Discogs."""
        from app.services.discogs_utils import _download_bytes, get_label_id, label_image_full
        from .widgets import show_image
        full = self.__dict__.setdefault("_label_full_urls", {})

        def better():
            if url not in full:
                full[url] = label_image_full(get_label_id(url))
            return _download_bytes(full[url]) if full[url] else None
        show_image(self, _download_bytes(self._label_thumb_url(url) or ""), self._label_display_name(url), better)

    def _label_photo(self, img_url: str, size: int):
        """PhotoImage carré (coins arrondis) de l'image du label, ou None : le téléchargement (thread démon, cache disque)
        se lance au premier appel ; à l'arrivée l'en-tête est resynchronisé (résultat ignoré si le label actif a changé)."""
        if not img_url or not pref(self.mem, "label_images"):  # réglage « Afficher les images des labels »
            return None
        cache = self.__dict__.setdefault("_label_imgs", {})
        key = (img_url, size)
        if key in cache:
            return cache[key] or None
        cache[key] = False  # téléchargement en cours (ou échec) : pas de relance
        from app.services.discogs_utils import _download_bytes

        def build(b: bytes) -> None:
            try:
                from io import BytesIO
                from PIL import Image, ImageDraw, ImageTk
                im = Image.open(BytesIO(b)).convert("RGBA")
                im.thumbnail((size, size))
                sq = Image.new("RGBA", (size, size), (0, 0, 0, 0))
                sq.paste(im, ((size - im.width) // 2, (size - im.height) // 2))
                mask = Image.new("L", (size, size), 0)
                ImageDraw.Draw(mask).rounded_rectangle((0, 0, size - 1, size - 1), radius=size // 10, fill=255)
                sq.putalpha(Image.composite(sq.getchannel("A"), Image.new("L", (size, size), 0), mask))
                cache[key] = ImageTk.PhotoImage(sq)
                if getattr(self, "sidebar", None) is not None:
                    self.sidebar.repaint_rows()  # lignes de « Mes labels » : l'image arrive après le premier rendu
                if self._label_thumb_url(self._active_label_url()) == img_url:
                    self._sync_header_label()
            except Exception as e:  # noqa: BLE001 - image illisible : placeholder
                log.debug("Image label KO: %s", e)

        def work() -> None:
            b = _download_bytes(img_url)
            if b:
                try:
                    self.after(0, lambda: build(b))
                except Exception:
                    pass

        threading.Thread(target=work, daemon=True).start()
        return None

    def _post_label_menu(self, widget) -> None:
        """Menu natif sous le sélecteur : récents (coche sur l'actif), Ouvrir/Copier, Nouveau label…"""
        old = getattr(self, "_label_menu", None)
        if old:
            old.destroy()
        menu = self._label_menu = tk.Menu(self, tearoff=0)
        self._menu_imgs = []  # références : sinon les images du menu sont libérées
        active = self._active_label_url()
        for url in self._recent_label_urls():
            kw = {}
            ph = self._label_photo(self._label_thumb_url(url), 20)
            if ph is not None:
                self._menu_imgs.append(ph)
                kw = {"image": ph, "compound": "left"}
            menu.add_radiobutton(label=self._label_display_name(url), variable=self.var_label_url, value=url,
                                 command=lambda u=url: self._pick_label(u), **kw)
        if self._recent_label_urls():
            menu.add_separator()
        menu.add_command(label="Ouvrir sur Discogs", command=self._open_label_url, state="normal" if active else "disabled")
        menu.add_command(label="Copier l'URL", command=self._copy_label_url, state="normal" if active else "disabled")
        menu.add_separator()
        menu.add_command(label="Nouveau label…", accelerator="⌘N", command=self._open_new_label)
        try:
            menu.tk_popup(widget.winfo_rootx(), widget.winfo_rooty() + widget.winfo_height())
        finally:
            menu.grab_release()

    def _pick_label(self, url: str) -> None:
        self.var_label_url.set(url)
        self.on_load_label()

    def _active_label_url(self) -> str:
        return (self.var_label_url.get() or "").strip()

    def _label_display_name(self, url: str) -> str:
        names = getattr(self.mem, "label_names", None) or {}
        from app.core.persistence import normalize_label_url
        return names.get(url) or (url and names.get(normalize_label_url(url)[0])) or label_name(url)

    def _sync_header_label(self) -> None:
        picker = getattr(self, "label_picker", None)
        if picker is None:
            return
        url = self._active_label_url()
        name = self._label_display_name(url) if url else "Aucun label"
        picker.set_content(name, url, self._label_photo(self._label_thumb_url(url), LabelPicker.IMG),
                           (name[:1].upper() or "?") if url else "?")

    def _open_label_url(self) -> None:
        import webbrowser
        url = self._active_label_url()
        if not url.lower().startswith(("http://", "https://")):
            self._set_status("Aucune URL Discogs pour ce label.", "warning")
            return
        webbrowser.open(url)

    def _copy_label_url(self) -> None:
        url = self._active_label_url()
        if not url:
            self._set_status("Aucune URL Discogs à copier.", "warning")
            return
        self.clipboard_clear()
        self.clipboard_append(url)
        self._set_status("URL Discogs copiée")

    def _on_label_url_change(self, _name: str = "", _index: str = "", _mode: str = "") -> None:
        """Trace d'écriture de var_label_url : décode les %XX en place (garde anti-récursion), sans rien charger."""
        if self._url_decoding_guard:
            return
        try:
            cur = self.var_label_url.get()
            dec = self._pct_decode(cur) if "%" in cur else cur
            if dec != cur:
                self._url_decoding_guard = True
                try:
                    self.var_label_url.set(dec)
                finally:
                    self._url_decoding_guard = False
        except Exception:
            self._url_decoding_guard = False
        try:
            self._sync_header_label()
        except Exception:
            pass

    def _build_table(self) -> None:
        self.center = make_surface(self, "Content")
        self.center.pack(side="top", fill="both", expand=True)
        # Barre de progression 2 px : place toujours réservée (pas de saut de mise en page)
        self.progress = ProgressLine(self.center)
        self.progress.pack(side="top", fill="x")
        self.body = make_surface(self.center, "Content")
        self.body.pack(side="top", fill="both", expand=True)

        # Table (gauche)
        left = make_surface(self.body, "Content")
        left.pack(side="left", fill="both", expand=True, padx=(SP4, SP6), pady=(0, SP4))  # 0 en haut : la barre de filtres espace
        self.left_frame = left
        # Carte : fond content + liseré hairline (recoloré à <<PaletteChanged>>) autour du Treeview et de sa scrollbar
        card = self.table_card = tk.Frame(left, bd=0, highlightthickness=1, background=self.palette.content,
                                          highlightbackground=self.palette.hairline, highlightcolor=self.palette.hairline)
        card.pack(fill="both", expand=True)
        self.bind("<<PaletteChanged>>", lambda _e: card.configure(
            background=self.palette.content, highlightbackground=self.palette.hairline,
            highlightcolor=self.palette.hairline), add=True)

        cols = ("proposal", "action", "id3", "slsk", "finder")
        self.tree = ttk.Treeview(card, columns=cols, show="tree headings", selectmode="browse")
        self.tree.heading("#0", text="Nom ↑", command=self._on_click_sort_nom)
        self.tree.heading("proposal", text="Proposition")
        self.tree.heading("action", text="Action")
        self.tree.heading("id3", text="ID3")
        self.tree.heading("slsk", text="Soulseek")
        self.tree.heading("finder", text="")

        self.tree.column("#0", width=600, anchor="w")
        self.tree.column("proposal", width=640, anchor="w")
        self.tree.column("action", width=180, anchor="center")
        self.tree.column("id3", width=110, anchor="center")
        self.tree.column("slsk", width=110, anchor="center", stretch=False)
        self.tree.column("finder", width=40, anchor="center", stretch=False)

        self.vbar = ttk.Scrollbar(card, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=lambda f, l: (self.vbar.set(f, l), self._schedule_reflow_overlays()))
        self.tree.pack(side="left", fill="both", expand=True)
        self.vbar.pack(side="left", fill="y")
        self._install_indicator_glyphs()  # ►/▼ en couleur secondary (part2)

        # Tags visuels (couleurs sémantiques clair/sombre, voir theming.py)
        style_tree_tags(self, self.tree)

        # État vide : symbole fin + phrase courte + action explicite, groupés au centre
        self.empty_box = make_surface(self.tree, "Content")
        make_label(self.empty_box, "◌", "symbol", "secondary", "content").pack()
        self.empty_label = make_label(self.empty_box, "", "body", "secondary", "content", justify="center")
        self.empty_label.pack(pady=(SP2, SP3))
        self.empty_btn = Pill(self.empty_box, "Choisir un dossier…", "secondary",
                              lambda: getattr(self, "on_choose_dir", lambda: None)(), surface="content")
        self.empty_btn.pack()
        self.after(300, self._update_empty_state)  # one-shot : ensuite appelée à la demande
        # Apparence clair/sombre : <<AppearanceChanged>> (Tk 9.1 Aqua) + filets de sécurité à l'activation de la fenêtre
        for ev in ("<<ThemeChanged>>", "<<AppearanceChanged>>", "<Activate>", "<FocusIn>"):
            self.bind(ev, self._check_appearance, add=True)

        # Bindings Treeview (handlers d'autres mixins)
        self.tree.bind("<<TreeviewOpen>>", getattr(self, "_on_expand", lambda e: None), add=True)
        self.tree.bind("<<TreeviewClose>>", getattr(self, "_on_close", lambda e: None), add=True)
        self.tree.bind("<Configure>", lambda e: self._schedule_reflow_overlays(), add=True)
        self.tree.bind("<ButtonRelease-1>", getattr(self, "_on_tree_click", lambda e: None), add=True)
        self.tree.bind("<<TreeviewSelect>>", lambda e: self._schedule_reflow_overlays(), add=True)
        self.tree.bind("<Motion>", lambda e: self._schedule_reflow_overlays(30), add=True)
        self.tree.bind("<Leave>", lambda e: self._schedule_reflow_overlays(), add=True)
        # Survol : pochettes (part5) + surbrillance de ligne
        self.tree.bind("<Motion>", getattr(self, "_on_motion", lambda e: None), add=True)
        self.tree.bind("<Motion>", self._hover_row, add=True)
        self.tree.bind("<Leave>", getattr(self, "_on_leave", lambda e: None), add=True)
        self.tree.bind("<Leave>", lambda e: self._hover_row(None), add=True)
        # Double-clic = UN seul basculement : le 1er clic (release) bascule déjà ; on neutralise le Double-1 natif de ttk
        # (toggle de ttk::treeview::DoubleClick) et le 2e release sur les lignes (régions tree/cell uniquement)
        for seq in ("<Double-ButtonPress-1>", "<Double-ButtonRelease-1>"):
            self.tree.bind(seq, lambda e: "break" if self.tree.identify_region(e.x, e.y) in ("tree", "cell") else None)
        for seq in ("<Button-2>", "<Control-Button-1>"):  # clic droit Aqua : menu Soulseek
            self.tree.bind(seq, lambda e: self._slsk_menu(e), add=True)

        # Barre latérale « Récents » (gauche de la liste)
        self.sidebar = RecentSidebar(self, self.body, left)

        # Panneau Journal (surface bar, filet à gauche) : MASQUÉ par défaut, largeur animée à l'ouverture/fermeture
        self._log_open = False
        self.log_panel = make_surface(self.body, "Sidebar", width=1)
        self.log_panel.pack_propagate(False)
        make_hairline(self.log_panel, vertical=True).pack(side="left", fill="y")
        inner = make_surface(self.log_panel, "Sidebar")
        inner.pack(side="left", fill="both", expand=True)

        toolbar = make_surface(inner, "Sidebar", height=SP6 + SP1)
        toolbar.pack(side="top", fill="x", padx=SP3)
        toolbar.pack_propagate(False)
        make_label(toolbar, "Filtrer", "meta", "tertiary", "bar").pack(side="left", padx=(0, SP2))
        self.var_log_info = tk.BooleanVar(value=True)
        self.var_log_warn = tk.BooleanVar(value=True)
        self.var_log_error = tk.BooleanVar(value=True)
        ttk.Checkbutton(toolbar, text="INFO", variable=self.var_log_info, command=self._on_log_filter_changed).pack(side="left")
        ttk.Checkbutton(toolbar, text="WARN", variable=self.var_log_warn, command=self._on_log_filter_changed).pack(side="left", padx=(SP2, 0))
        ttk.Checkbutton(toolbar, text="ERROR", variable=self.var_log_error, command=self._on_log_filter_changed).pack(side="left", padx=(SP2, 0))

        bottom = make_surface(inner, "Sidebar")
        bottom.pack(side="bottom", fill="x", padx=SP3, pady=(0, SP2))
        Pill(bottom, "Vider le journal", "plain", self._on_clear_logs_clicked, surface="bar").pack(side="right")
        Pill(bottom, "Effacer la vue", "plain", self._on_clear_view_clicked, surface="bar").pack(side="right", padx=(SP2, SP2))

        body = make_surface(inner, "Sidebar")
        body.pack(side="top", fill="both", expand=True, padx=SP3, pady=(SP2, SP2))
        self.log_text = scrolledtext.ScrolledText(body, state="disabled", wrap="word", font=self.font_num)
        self.log_text.pack(fill="both", expand=True)

        # Rendre la vue sélectionnable/copier même en disabled
        self.log_text.bind("<Command-c>", self._copy_log_selection)
        self.log_text.bind("<Control-c>", self._copy_log_selection)

        style_log_tags(self, self.log_text)

        # Handler UI -> vue logs
        ui_handler = UiLogHandler(self.log_text)
        fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s", "%H:%M:%S")
        ui_handler.setFormatter(fmt)
        logging.getLogger().addHandler(ui_handler)

        # Hauteur des lignes = taille cover
        self._apply_row_height()

    def _build_footer(self) -> None:
        """Barre d'état (26 px, surface bar) : statut meta (+ « Annuler » temporaire) · Journal (plain) ·
        compteur tabulaire à droite."""
        # Doit être packé AVANT la zone extensible (side="bottom") pour rester toujours visible.
        self.footer = make_surface(self, "Status")
        self.footer.pack(side="bottom", fill="x")
        make_hairline(self.footer).pack(side="top", fill="x")
        bar = make_surface(self.footer, "Status", height=STATUS_H)
        bar.pack(side="top", fill="x", padx=SP6)
        bar.pack_propagate(False)
        self.footer_content = bar

        self.counter = make_label(bar, "", "num", "secondary", "bar")
        self.counter.pack(side="right", padx=(SP3, 0))
        Pill(bar, "Journal", "plain", self._toggle_log_panel, surface="bar").pack(side="right")
        self.status = make_label(self.footer_content, "Prêt.", "meta", "secondary", "bar", anchor="w")
        self.status.pack(side="left", fill="x", expand=True)  # occupe l'espace restant ; texte tronqué « … » au <Configure>
        self._status_full = "Prêt."
        self.status.bind("<Configure>", lambda _e: self._status_show(self._status_full), add=True)
        # « Annuler » (retrait d'un récent) : créé ici, affiché ~6 s par _undo_show
        self.btn_undo = Pill(bar, "Annuler", "plain", self._undo_recent_removal, surface="bar")
        self._status_level = "info"

    def _set_status(self, text: str, level: str = "info") -> None:
        """Message d'état (level: info | warning | error) : meta secondary, error/warning colorés."""
        try:
            self._status_level = level
            self._status_show(text)
            self._recolor_extra()
        except Exception:
            pass

    def _status_show(self, text: str) -> None:
        """Affiche `text` (conservé en entier dans _status_full), tronqué avec « … » à la largeur du libellé."""
        self._status_full = text
        w = self.status.winfo_width()
        shown = truncate_text(text, w, self.font_meta.measure) if w > 1 else text
        if shown != self.status.cget("text"):
            self.status.config(text=shown)

    def _recolor_extra(self) -> None:
        """Couleur du statut selon son niveau (rappelée par apply_palette)."""
        p = self.palette
        self.status.config(foreground={"error": p.error, "warning": p.warning}.get(self._status_level, p.secondary))

    def _alert(self, kind: str, title: str, msg: str) -> None:
        """Alerte depuis un traitement de fond : boîte de dialogue seulement si l'app est active, sinon statut + log
        (aucun appel ne doit activer la fenêtre). kind : error | warning | info."""
        if self.focus_displayof() is not None and not getattr(self, "_boot_load", False):  # démarrage : jamais de modale
            getattr(messagebox, f"show{kind}")(title, msg, parent=self)
            return
        getattr(logging.getLogger(__name__), {"error": "error", "warning": "warning"}.get(kind, "info"))("%s : %s", title, msg)
        self._set_status(f"{title} : {msg}", kind if kind in ("error", "warning") else "info")

    @staticmethod
    def _friendly_error(e: BaseException) -> str:
        """Message lisible (FR) pour les erreurs réseau/Discogs courantes."""
        try:
            import requests
            if isinstance(e, requests.HTTPError) and e.response is not None:
                code = e.response.status_code
                if code in (401, 403):
                    return f"Discogs refuse l'accès (HTTP {code}). Vérifiez le jeton Discogs."
                if code == 404:
                    return "Ressource Discogs introuvable (HTTP 404). Vérifiez l'URL du label."
                if code == 429:
                    return "Trop de requêtes Discogs (HTTP 429). Réessayez dans un instant."
                if code >= 500:
                    return f"Discogs est indisponible (HTTP {code}). Réessayez plus tard."
            if isinstance(e, (requests.ConnectionError, requests.Timeout)):
                return "Impossible de joindre Discogs. Vérifiez la connexion Internet."
        except Exception:
            pass
        if isinstance(e, (ValueError, FileNotFoundError, PermissionError, OSError)) and str(e):
            return str(e)
        return f"{type(e).__name__} : {e}"

    # ----- État vide, survol, raccourcis -----
    def _check_appearance(self, _e=None) -> None:
        """Détecte un changement d'apparence clair/sombre (liée à <<ThemeChanged>>, <Activate>, <FocusIn>)."""
        if _e is not None and _e.type == tk.EventType.FocusIn and _e.widget is not self:
            return
        try:
            sig = self.winfo_rgb(sys_color(self, "systemTextBackgroundColor", "#ffffff"))
            if sig != getattr(self, "_palette_sig", sig):
                apply_palette(self)
            self._palette_sig = sig
        except Exception:
            pass

    def _update_empty_state(self) -> None:
        """À appeler quand le contenu du tree ou l'état occupé change (pas de boucle)."""
        self._progress_sync()
        try:
            n = len(self._all_roots())
            ren = len(getattr(self, "_renamed", ()))
            miss = len(getattr(self, "missing_items", ()))
            if n and getattr(self, "_merged", False):  # label fusionné avec le scan
                own, off = n - miss, getattr(self, "_offlabel_n", 0)  # lignes, comme le filtre « Possédées » (un dossier peut couvrir plusieurs formats)
                txt = f"{own} possédée{'s' * (own > 1)} · {miss} manquante{'s' * (miss > 1)}" + (f" · {off} hors label" if off else "") + (f" · {ren} renommé{'s' * (ren > 1)}" if ren else "")
            else:
                txt = f"{n} dossier{'s' * (n > 1)} · {ren} renommé{'s' * (ren > 1)}"
            self.counter.config(text=txt if n else "")
            if n:
                self.empty_box.place_forget()
            else:
                busy = getattr(self, "_scanning", False) or getattr(self, "_label_loading", False)
                self.empty_label.configure(text="Chargement…" if busy else "Aucun dossier à afficher.\n⌘O choisir un dossier · ⌘L charger le label")
                if busy:
                    self.empty_btn.pack_forget()
                elif not self.empty_btn.winfo_manager():
                    self.empty_btn.pack()
                self.empty_box.place(relx=0.5, rely=0.5, anchor="center")
        except Exception:
            pass

    def _recolor_pills(self, *rows: str) -> None:
        """Fond des pastilles = fond de leur ligne ; `rows` : seulement ces lignes (pas d'animation sur toute la liste)."""
        for name in ("actions", "id3", "slsk", "finder"):
            ov = getattr(self, name, None)
            if ov is None:
                continue
            if not rows:
                ov.recolor(tones=False)
                continue
            for iid in rows:
                btn = ov.buttons.get(iid)
                if btn is not None and btn.winfo_ismapped():
                    btn.set_bg(row_bg(self, self.tree, iid))

    def _progress_sync(self) -> None:
        """Barre fine : active tant qu'un loader existe ou qu'un scan / chargement tourne ; déterminée si le loader
        courant l'est (valeur 0-100), sinon segment glissant."""
        try:
            stack = getattr(self, "_loader_stack", [])
            busy = bool(getattr(self, "_loaders", 0) or getattr(self, "_scanning", False)
                        or getattr(self, "_label_loading", False))
            self.progress.set_value(stack[-1]["v"] if stack and not stack[-1]["ind"] else None)
            self.progress.set_busy(busy)
        except Exception:
            pass

    def _drop_tag(self, iid: str, tag: str) -> None:
        try:
            if iid and self.tree.exists(iid):
                self.tree.item(iid, tags=tuple(t for t in self.tree.item(iid, "tags") if t != tag))
        except Exception:
            pass

    def _hover_row(self, event) -> None:
        """Survol de ligne : fondu 120 ms vers la teinte, 180 ms au départ (jamais sur la ligne sélectionnée)."""
        try:
            iid = self.tree.identify_row(event.y) if event is not None else ""
            old = getattr(self, "_hover_iid", "")
            if iid == old:
                return
            p = self.palette
            # Un seul fondu de sortie à la fois : on referme proprement le précédent (sinon tag « hover_out » orphelin)
            cancel_animation(self, "hover_out")
            self._drop_tag(getattr(self, "_out_iid", ""), "hover_out")
            self._out_iid = ""
            if old and self.tree.exists(old):
                base = row_bg(self, self.tree, old, skip=("hover", "hover_out"))
                cur = str(self.tree.tag_configure("hover", "background"))
                self._drop_tag(old, "hover")
                self.tree.item(old, tags=tuple(self.tree.item(old, "tags")) + ("hover_out",))
                self._out_iid = old

                def out_step(c):
                    self.tree.tag_configure("hover_out", background=c)
                    self._recolor_pills(old)

                def out_done(old=old):
                    self._drop_tag(old, "hover_out")
                    self._out_iid = ""
                animate_color(self, "hover_out", cur, base, 180, out_step, done=out_done)
            self._hover_iid = ""
            if iid and iid not in self.tree.selection():
                if iid == getattr(self, "_out_iid", ""):  # on revient sur la ligne en train de se vider
                    cancel_animation(self, "hover_out")
                    self._drop_tag(iid, "hover_out")
                    self._out_iid = ""
                base = row_bg(self, self.tree, iid, skip=("hover", "hover_out"))
                # "hover" en dernier = prioritaire sur even/odd/openblue/renamed
                self.tree.item(iid, tags=tuple(self.tree.item(iid, "tags")) + ("hover",))
                self._hover_iid = iid

                def in_step(c):
                    self.tree.tag_configure("hover", background=c)
                    self._recolor_pills(iid)
                animate_color(self, "hover", base, p.hover, 120, in_step)
            elif iid:
                self._recolor_pills(iid)
        except Exception:
            pass

    def _flash_row(self, iid: str) -> None:
        """Renommage réussi : la ligne s'illumine en vert puis se pose sur la teinte « renamed » (450 ms)."""
        try:
            p = self.palette
            cancel_animation(self, "flash")  # un seul flash à la fois : on referme le précédent
            self._drop_tag(getattr(self, "_flash_iid", ""), "flash")
            self._flash_iid = iid
            self.tree.item(iid, tags=tuple(self.tree.item(iid, "tags")) + ("flash",))

            def step(c):
                self.tree.tag_configure("flash", background=c)
                self._recolor_pills(iid)

            def done():
                self._drop_tag(iid, "flash")
                self._flash_iid = ""
                self._recolor_pills(iid)
            animate_color(self, "flash", mix(self, p.content, p.success, 0.45), p.renamed, 450, step, done=done)
        except Exception:
            pass

    def _set_row_state(self, iid: str, state: str) -> None:
        """Pose l'état visuel d'une ligne (even/odd/openblue) ; 'renamed' prime ; pistes gardent le tag 'track'."""
        try:
            if iid in getattr(self, "_renamed", ()):
                state = "renamed"
            if iid in getattr(self, "missing_items", ()):
                tags = (state, "missing")
            else:
                tags = (state,) if self.item_is_folder.get(iid, True) else ("track", state)
                if self._is_missing_row(iid):  # piste Discogs absente du disque
                    tags += ("missing",)
            self.tree.item(iid, tags=tags)
        except Exception:
            pass

    def _is_missing_row(self, iid: str) -> bool:
        """Release Discogs absente du disque (ligne racine) ou piste Discogs absente (enfant) : pas de chemin local."""
        return iid in getattr(self, "missing_items", ()) or iid in getattr(self, "missing_tracks", ())

    def _child_tags(self, folder_iid: str, missing: bool = False) -> tuple:
        """Tags d'une nouvelle piste : hérite de l'état (even/odd/openblue) du dossier."""
        state = next((t for t in self.tree.item(folder_iid, "tags") if t in ("even", "odd", "openblue")), "even")
        return ("track", state) + (("missing",) if missing else ())

    def _track_row_text(self, iid: str, filename: str) -> str:
        """Texte d'une ligne piste : « B1  03 │ nom.mp3 » (monospace via le tag 'track'). Utilisé aussi par renamer.py."""
        meta = getattr(self, "track_meta", {}).get(iid)
        if not meta:
            return filename
        pos, num = meta
        return f"{str(pos or ''):<3} {int(num):02d} \u2502 {filename}"

    def _bind_shortcuts(self) -> None:
        for seq, fn in (
            ("<Command-o>", self._cmd_choose_dir),
            ("<Command-n>", self._open_new_label),
            ("<Command-l>", self._cmd_load_label),
            ("<Command-Return>", self._cmd_load_label),
            ("<Command-r>", self._cmd_refresh),
            ("<Command-L>", self._toggle_log_panel),  # Cmd+Maj+L
            ("<Command-S>", self._cmd_missing),  # Cmd+Maj+S
            ("<Control-Command-s>", self._toggle_sidebar),
            ("<Command-comma>", self._open_settings),  # même garde que le menu et ShowPreferences : jamais deux ouvertures
        ):
            self.bind_all(seq, lambda _e, f=self._once(fn): (f(), "break")[1])
        self._bind_undo()

    def _on_cmd_z(self, _e=None):
        """⌘Z : annule le dernier retrait d'un récent tant que « Annuler » est affiché ; sinon laisse l'événement passer."""
        if getattr(self, "_undo", None):
            self._undo_recent_removal()
            return "break"
        return None

    def _once(self, fn):
        """Garde UNIQUE par commande (partagé menu + bind_all) : une double réception < 250 ms ne part qu'une fois."""
        guards = self.__dict__.setdefault("_guards", {})
        if fn not in guards:
            last = [0.0]

            def run() -> None:
                now = time.monotonic()
                if now - last[0] > 0.25:
                    last[0] = now
                    fn()
            guards[fn] = run
        return guards[fn]

    def _bind_undo(self) -> None:
        self.bind_all("<Command-z>", self._on_cmd_z)

    def _cmd_choose_dir(self) -> None:
        getattr(self, "on_choose_dir", lambda: None)()

    def _cmd_load_label(self) -> None:
        getattr(self, "on_load_label", lambda: None)()

    def _cmd_refresh(self) -> None:
        getattr(self, "on_refresh", lambda: None)()

    def _cmd_missing(self) -> None:
        getattr(self, "on_missing_to_soulseek", lambda: None)()

    def _build_menubar(self) -> None:
        """Barre des menus native : toutes les commandes y sont accessibles (accelerator = affichage seul, ⌘ sur mac)."""
        bar = tk.Menu(self)
        # Les clés des bind_all ET des menus passent par le même anti-doublon.
        entries = (
            ("Fichier", (("Choisir le dossier…", "Cmd+O", self._cmd_choose_dir),
                         ("Settings…", "Cmd+,", self._open_settings))),
            ("Label", (("Nouveau label…", "Cmd+N", self._open_new_label),
                       ("Charger le label", "Cmd+L", self._cmd_load_label),
                       ("Actualiser", "Cmd+R", self._cmd_refresh),
                       ("Ouvrir le dossier du label dans le Finder", "", self._reveal_label),
                       ("Ouvrir la page Discogs du label", "", self._open_label_url))),
            ("Soulseek", (("Ajouter les absentes…", "Shift+Cmd+S", self._cmd_missing),
                          ("Ajouter toutes les manquantes", "", self._slsk_add_all))),
            ("Présentation", (("Filtre : Tout", "Cmd+1", self._seg_cmds[0]),
                              ("Filtre : Possédées", "Cmd+2", self._seg_cmds[1]),
                              ("Filtre : Manquantes", "Cmd+3", self._seg_cmds[2]),
                              ("Filtre : Soulseek", "Cmd+4", self._seg_cmds[3]),
                              ("Rechercher…", "Cmd+F", self._focus_search),
                              ("Afficher/masquer le journal", "Shift+Cmd+L", self._toggle_log_panel),
                              ("Afficher/Masquer la barre latérale", "Ctrl+Cmd+S", self._toggle_sidebar))),
        )
        for title, items in entries:
            menu = tk.Menu(bar, tearoff=0)
            for label, accel, fn in items:
                menu.add_command(label=label, accelerator=accel, command=self._once(fn))
            bar.add_cascade(label=title, menu=menu)
        self.config(menu=bar)
        self._menubar = bar
        # macOS : entrée native « Réglages… » (⌘,) du menu de l'app
        self.createcommand("::tk::mac::ShowPreferences", self._once(self._open_settings))

    def _open_new_label(self) -> None:
        from .new_label_dialog import open_new_label  # import tardif : évite un cycle
        open_new_label(self)

    def _open_settings(self) -> None:
        from .settings_window import open_settings  # import tardif : évite un cycle
        open_settings(self)

    # ----- Historique des URLs -----
    def _recent_label_urls(self) -> list[str]:
        try:
            return [self._pct_decode(u) for u in getattr(self.mem, "recent_labels", [])]
        except Exception:
            return []

    def _refresh_recent_labels_combobox(self) -> None:
        try:
            self._sync_header_label()
            self.sidebar.refresh()
        except Exception:
            pass

    # ----- Retrait d'un label récent (+ annulation ~6 s) -----
    UNDO_MS = 6000
    _undo = None
    _undo_job = None

    def _remove_recent(self, url: str) -> None:
        """Retire `url` (forme décodée) de mem.recent_labels, variantes encodées comprises ; persiste ; rafraîchit la
        sidebar et la Combobox ; propose « Annuler » pendant UNDO_MS (timer one-shot)."""
        from app.core.persistence import hide_label, save_memory
        rl = list(getattr(self.mem, "recent_labels", []) or [])
        removed = [(i, u) for i, u in enumerate(rl) if self._pct_decode(u) == url]
        if not removed:
            return
        self._undo_hide(reset_status=False)
        self.mem.recent_labels = [u for i, u in enumerate(rl) if (i, u) not in removed]
        hide_label(self.mem, url)  # restaurable dans Réglages ; « Annuler » le démasque
        save_memory(self.mem)
        self._refresh_recent_labels_combobox()
        self._undo = (url, removed)
        self._set_status(f"Retiré : {self._label_display_name(url)}")
        self.btn_undo.pack(side="left", padx=(SP3, 0))
        self._undo_job = self.after(self.UNDO_MS, self._undo_hide)

    def _undo_hide(self, reset_status: bool = True) -> None:
        job = getattr(self, "_undo_job", None)
        if job:
            self.after_cancel(job)
        self._undo_job, self._undo = None, None
        try:
            self.btn_undo.pack_forget()
            if reset_status and self._status_full.startswith("Retiré : "):
                self._set_status("Prêt.")
        except Exception:
            pass

    def _undo_recent_removal(self) -> None:
        """Réinsère les URLs retirées à leur position d'origine et resauvegarde."""
        undo = getattr(self, "_undo", None)
        if not undo:
            return
        from app.core.persistence import forget_label, save_memory
        url, removed = undo
        rl = list(getattr(self.mem, "recent_labels", []) or [])
        for i, u in removed:  # indices croissants : chaque insertion retrouve sa place d'origine
            rl.insert(min(i, len(rl)), u)
        self.mem.recent_labels = rl
        forget_label(self.mem, url)
        save_memory(self.mem)
        self._undo_hide(reset_status=False)
        self._refresh_recent_labels_combobox()
        self._set_status(f"Restauré : {self._label_display_name(url)}")

    # ----- « Mes labels » : renommer / supprimer / réordonner (menu ⋯ de la barre latérale) -----
    def _is_active_label(self, url: str) -> bool:
        from app.core.persistence import label_key
        a = self._pct_decode(self._active_label_url()).strip()
        return bool(a) and (a == url or (label_key(a) != "" and label_key(a) == label_key(url)))

    def _rename_label(self, url: str) -> None:
        """Saisie du nom affiché (vide/annulé : ignoré) -> mem.label_names ; en-tête et barre latérale rafraîchis."""
        from tkinter import simpledialog
        from app.core.persistence import rename_label, save_memory
        name = simpledialog.askstring("Renommer le label", "Nom affiché :", initialvalue=self._label_display_name(url), parent=self)
        if name is None or not rename_label(self.mem, url, name):
            return
        save_memory(self.mem)
        if self._is_active_label(url):
            self.label_name = self._label_display_name(url)
        self._refresh_recent_labels_combobox()

    def _delete_label(self, url: str) -> None:
        """Après confirmation : retire le label de « Mes labels » (aucun fichier touché) ; si actif, bascule sur le premier restant."""
        from tkinter import messagebox
        if not messagebox.askyesno("Supprimer le label", f"Retirer {self._label_display_name(url)} de Mes labels ? "
                                   "Les fichiers ne sont pas modifiés.", parent=self):
            return
        active = self._is_active_label(url)
        self._remove_recent(url)
        if active:
            rest = self._recent_label_urls()
            if rest:
                self._pick_label(rest[0])
            else:
                self.var_label_url.set("")
                self.label_name = ""

    def _move_label(self, url: str, where: str) -> None:
        from app.core.persistence import move_label, save_memory
        if move_label(self.mem, url, where):
            save_memory(self.mem)
            self._refresh_recent_labels_combobox()  # barre latérale ET menu de l'en-tête (même liste, reconstruit à l'ouverture)

    def _sort_labels(self) -> None:
        from app.core.persistence import save_memory, sort_labels
        if sort_labels(self.mem, self._label_display_name):
            save_memory(self.mem)
            self._refresh_recent_labels_combobox()

    def _apply_font_size(self) -> None:
        """Applique la préférence « Taille du texte » en direct (polices nommées, hauteur de lignes, pastilles, filtres, sidebar)."""
        from .theming import apply_font_size
        apply_font_size(self, pref(self.mem, "font_size"))  # émet <<PaletteChanged>> : Pill/LabelPicker/sidebar se repeignent
        try:
            self.seg._layout()  # largeur des segments mesurée avec les polices
            self.seg.repaint()
            self.finder.reflow_now()  # pastilles de ligne repositionnées avec la nouvelle hauteur
        except Exception:
            pass
        self._refresh_recent_labels_combobox()

    # ----- Logs: actions -----
    def _on_log_filter_changed(self) -> None:
        try:
            self._load_existing_logs_to_panel()
        except Exception:
            pass

    def _on_clear_logs_clicked(self) -> None:
        # Efface le fichier + la vue
        try:
            self._ensure_log_path()
            if self._log_path and self._log_path.exists():
                self._log_path.write_text("", encoding="utf-8")
                self._log_last_mtime = 0.0
        except Exception:
            pass
        self._clear_logs()
        try:
            self.log_text.configure(state="normal")
            self.log_text.insert("end", "Logs effacés (fichier vidé).\n", ("DIM",))
            self.log_text.configure(state="disabled")
        except Exception:
            pass

    def _on_clear_view_clicked(self) -> None:
        # Efface uniquement la vue (pas le fichier)
        try:
            self.log_text.configure(state="normal")
            self.log_text.delete("1.0", "end")
            self.log_text.insert("end", "Vue effacée (fichier inchangé).\n", ("DIM",))
            self.log_text.configure(state="disabled")
        except Exception:
            pass

    def _copy_log_selection(self, event=None):
        try:
            sel = self.log_text.get("sel.first", "sel.last")
            if sel:
                self.clipboard_clear()
                self.clipboard_append(sel)
        except Exception:
            pass
        return "break"

    def _toggle_sidebar(self) -> None:
        self.sidebar.toggle()  # état non mémorisé (memory.json ne porte que des champs connus)

    # ----- Logs: helpers -----
    def _toggle_log_panel(self) -> None:
        """Affiche/masque le Journal : largeur animée 180 ms (instantanée si « Réduire les animations »)."""
        try:
            opening = not self._log_open
            self._log_open = opening
            if opening:
                self._load_existing_logs_to_panel()  # contenu chargé à l'ouverture
                self.log_panel.pack(side="right", fill="y", before=self.left_frame)  # largeur réservée en priorité

            def step(t: float) -> None:
                self.log_panel.configure(width=max(1, int(self.LOG_WIDTH * (t if opening else 1 - t))))

            animate(self, "log_panel", DUR, step,
                    done=None if opening else self.log_panel.pack_forget)
            log.info("[UI] Log panel %s", "shown" if opening else "hidden")
        except Exception as e:
            log.debug("Toggle log panel KO: %s", e)

    def _ensure_log_path(self) -> None:
        # Recherche un FileHandler
        for h in logging.getLogger().handlers:
            try:
                from logging import FileHandler
                if isinstance(h, FileHandler) and getattr(h, "baseFilename", None):
                    self._log_path = Path(h.baseFilename)
                    break
            except Exception:
                continue
        # Fallback
        if not getattr(self, "_log_path", None):
            Path("data/logs").mkdir(parents=True, exist_ok=True)
            self._log_path = Path("data/logs/app.log")

    def _clear_logs(self) -> None:
        try:
            self.log_text.configure(state="normal")
            self.log_text.delete("1.0", "end")
            self.log_text.configure(state="disabled")
        except Exception:
            pass

    def _load_existing_logs_to_panel(self, max_lines: int = 4000) -> None:
        """
        Charge les logs existants depuis le fichier dans la vue (avec simple coloration par niveau).
        """
        self._ensure_log_path()
        try:
            lines = self._log_path.read_text(encoding="utf-8", errors="ignore").splitlines() if self._log_path.exists() else []
            if len(lines) > max_lines:
                lines = lines[-max_lines:]

            self.log_text.configure(state="normal")
            self.log_text.delete("1.0", "end")
            for line in lines:
                tag = None
                if " [ERROR] " in line:
                    tag = "LEVEL_ERROR"
                elif " [WARNING] " in line:
                    tag = "LEVEL_WARNING"
                elif " [INFO] " in line:
                    tag = "LEVEL_INFO"
                self.log_text.insert("end", line + "\n", (tag,) if tag else ())
            self.log_text.see("end")
            self.log_text.configure(state="disabled")

            try:
                self._log_last_mtime = self._log_path.stat().st_mtime
            except Exception:
                self._log_last_mtime = 0.0
        except Exception as e:
            logging.getLogger(__name__).debug("Chargement logs KO: %s", e)

    # ----- Tri colonne #0 -----
    def _on_click_sort_nom(self) -> None:
        try:
            asc = getattr(self, "_sort_asc", True)
            self._filter_release()
            items = list(self.tree.get_children(""))

            def key_for(iid: str) -> str:
                try:
                    return (self.tree.item(iid, "text") or "").strip().lower()
                except Exception:
                    return ""

            ordered = sorted(items, key=lambda i: key_for(i))
            if not asc:
                ordered.reverse()
            for iid in ordered:
                self.tree.move(iid, "", "end")

            self._sort_asc = not asc
            arrow = "↑" if asc else "↓"  # sens actuellement appliqué
            self.tree.heading("#0", text=f"Nom {arrow}", command=self._on_click_sort_nom)
            self._apply_filters()
            self._schedule_reflow_overlays()
        except Exception:
            pass

    # ----- Reflow overlays -----
    def _schedule_reflow_overlays(self, delay_ms: int = 60) -> None:
        try:
            if self._reflow_job:
                self.after_cancel(self._reflow_job)
        except Exception:
            pass
        self._reflow_job = self.after(delay_ms, self._reflow_overlays)

    def _reflow_overlays(self) -> None:
        # Appelle les reflow des overlays s’ils existent
        try:
            if hasattr(self, "proposals") and hasattr(self.proposals, "reflow_now"):
                self.proposals.reflow_now()
        except Exception:
            pass
        try:
            if hasattr(self, "actions") and hasattr(self.actions, "reflow_now"):
                self.actions.reflow_now()
        except Exception:
            pass
        try:
            if hasattr(self, "id3") and hasattr(self.id3, "reflow_now"):
                self.id3.reflow_now()
        except Exception:
            pass
        try:
            if hasattr(self, "slsk") and hasattr(self.slsk, "reflow_now"):
                self.slsk.reflow_now()
            if hasattr(self, "finder"):
                self.finder.reflow_now()
        except Exception:
            pass

    # ----- Helpers UI -----
    def _apply_row_height(self) -> None:
        try:
            style = ttk.Style(self)
            style.configure("Treeview", rowheight=int(self.ROWH))
        except Exception:
            pass

    @staticmethod
    def _pct_decode(s: str) -> str:
        try:
            return unquote(s or "")
        except Exception:
            return s or ""
