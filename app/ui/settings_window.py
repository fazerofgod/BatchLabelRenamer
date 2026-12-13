"""Fenêtre « Réglages » (non modale, instance unique) : navigation latérale (Général & Bibliothèque, Discogs & Métadonnées,
Soulseek, Interface & Apparence) + contenu défilant + pied Annuler / Enregistrer. Toutes les sections sont validées
AVANT toute écriture ; le stockage des préférences est dans app/core/persistence.py (`prefs`, `hidden_labels`)."""
from __future__ import annotations

import os
import re
import threading
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Iterable, Optional

from app.core.env_file import save_env_var
from app.core.paths import app_version, get_data_dir
from app.core.persistence import DEFAULT_PREFS, FONT_MAX, FONT_MIN, forget_label, pref, restore_label, save_memory
from app.services.discogs_utils import check_token, get_token
from app.ui.theming import (DENSITY_PX, PAD, SP1, SP2, SP3, SP4, app_of, apply_appearance, apply_font_size, fade_in, follow_palette, make_hairline,
                            make_label, make_surface, set_theme)
from app.ui.widgets import Pill
from app.utils.patterns import DEFAULTS, load_patterns, render_folder_pattern, render_track_pattern, save_patterns

WIDTH, HEIGHT, NAV_W, MARGIN = 800, 600, 220, PAD
WRAP = WIDTH - NAV_W - 2 * MARGIN - 20  # largeur de texte dans la zone de contenu
SECTIONS = (("general", "Général & Bibliothèque"), ("discogs", "Discogs & Métadonnées"),
            ("slsk", "Soulseek"), ("ui", "Interface & Apparence"))
CACHE_SUBDIRS = ("cache", "temp")  # sous data/
DISCOGS_DEV_URL = "https://www.discogs.com/settings/developers"
COVER_SOURCES = {"Intégrée": "embedded", "Locale": "local", "Discogs": "discogs"}


def validate_patterns(folder: str, track: str) -> Optional[str]:
    """None si les motifs sont valides, sinon le message d'erreur à afficher."""
    folder, track = (folder or "").strip(), (track or "").strip()
    if not folder or not track:
        return "Les motifs dossier et piste ne peuvent pas être vides."
    if "{title}" not in folder:
        return "Le motif dossier doit contenir {title}."
    if "{ext}" not in track:
        return "Le motif piste doit contenir {ext}."
    try:
        render_folder_pattern(folder, "A", "T", 2020, "C 1")
        render_track_pattern(track, "A", "T", 1, ".mp3")
    except (KeyError, IndexError, ValueError):
        return "Motif invalide : placeholder inconnu ou accolades non appariées."
    return None


def validate_library_dir(path: str) -> Optional[str]:
    """None si vide ou si le dossier existe, sinon le message d'erreur."""
    p = (path or "").strip()
    return None if not p or Path(p).expanduser().is_dir() else f"Dossier introuvable : {p}"


def validate_slsk_dir(path: str) -> Optional[str]:
    """None si vide (défaut ~/.SoulseekQt/1) ou si le dossier existe et contient un soulseek-client.dat.<horodatage>."""
    p = (path or "").strip()
    if not p:
        return None
    d = Path(p).expanduser()
    if not d.is_dir():
        return f"Dossier introuvable : {p}"
    from app.services.soulseek_wishlist import dat_files
    try:
        if not dat_files(d):
            return "Aucun fichier soulseek-client.dat.* dans ce dossier (ce n'est pas un dossier de données SoulseekQt)."
    except OSError as e:
        return f"Dossier illisible : {e}"
    return None


def validate_slsk_target(path: str) -> Optional[str]:
    """None si vide (défaut data/recherches.txt) ou si le fichier est utilisable (existant, ou créable dans un dossier existant)."""
    p = (path or "").strip()
    if not p:
        return None
    f = Path(p).expanduser()
    if f.is_dir():
        return "Indiquez un fichier, pas un dossier."
    return None if f.parent.is_dir() else f"Dossier parent introuvable : {f.parent}"


def validate_token(value: str) -> Optional[str]:
    """Même règle que save_env_var : pas d'espace, de guillemet, de \\, de $ ni de `."""
    v = (value or "").strip()
    return None if not v or re.fullmatch(r"[^\s'\"\\$`]+", v) else "Jeton invalide (espaces, guillemets ou caractères spéciaux)."


def cache_dirs() -> list:
    return [Path(get_data_dir()) / d for d in CACHE_SUBDIRS]


def dir_size(paths: Iterable[Path]) -> int:
    """Taille totale (octets) des fichiers sous `paths` ; erreurs ignorées."""
    total = 0
    stack = [Path(p) for p in paths]
    while stack:
        d = stack.pop()
        try:
            with os.scandir(d) as it:
                for e in it:
                    if e.is_dir(follow_symlinks=False):
                        stack.append(Path(e.path))
                    else:
                        total += e.stat(follow_symlinks=False).st_size
        except OSError:
            continue
    return total


def clear_dirs(paths: Iterable[Path]) -> int:
    """Supprime le CONTENU des dossiers (fichiers, puis sous-dossiers vides recréés par leurs services si besoin) ;
    recrée les dossiers racines. -> octets libérés."""
    freed = dir_size(paths)
    import shutil
    for root in map(Path, paths):
        root.mkdir(parents=True, exist_ok=True)
        for child in root.iterdir():
            try:
                shutil.rmtree(child) if child.is_dir() and not child.is_symlink() else child.unlink()
            except OSError:
                pass
        root.mkdir(parents=True, exist_ok=True)
    return freed


def format_mb(n: int) -> str:
    return f"{n / 1048576:.1f} Mo".replace(".", ",")


def _openai_key_path() -> Path:
    from app.services.ai_resolver import ABS_SECRET_FILE
    return ABS_SECRET_FILE


def read_openai_key() -> str:
    try:
        return _openai_key_path().read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def write_openai_key(key: str, path: Optional[Path] = None) -> None:
    """Écrit la clé (chmod 600) ; vide = supprime le fichier."""
    path = Path(path) if path else _openai_key_path()
    key = (key or "").strip()
    if not key:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(key + "\n")
    os.chmod(path, 0o600)


def open_settings(app: tk.Tk) -> "SettingsWindow":
    """Ouvre (ou ramène au premier plan, sur action utilisateur) la fenêtre Paramètres."""
    win = getattr(app, "_settings_win", None)
    try:
        if win is not None and win.winfo_exists():
            win.lift()
            win.focus_force()
            return win
    except tk.TclError:
        pass
    app._settings_win = SettingsWindow(app)
    return app._settings_win


class SettingsWindow(tk.Toplevel):
    def __init__(self, app: tk.Tk) -> None:
        super().__init__(app)
        self.app = app
        self.title("Réglages")
        self.transient(app)
        apply_appearance(self)
        follow_palette(self, self._recolor)
        self.withdraw()
        mem = app.mem
        # --- toutes les variables (même pour les sections jamais affichées)
        self.var_token = tk.StringVar(value=get_token())
        self.var_openai = tk.StringVar(value=read_openai_key())
        pats = load_patterns()
        self.var_folder = tk.StringVar(value=pats["folder"])
        self.var_track = tk.StringVar(value=pats["track"])
        cp = getattr(mem, "cover_prefs", {}) or {}
        inv = {v: k for k, v in COVER_SOURCES.items()}
        self.var_cover = tk.StringVar(value=inv.get(cp.get("default_source", "embedded"), "Intégrée"))
        self.var_keep = tk.BooleanVar(value=bool(cp.get("dont_overwrite", True)))
        self.var_link = tk.BooleanVar(value=bool(getattr(mem, "auto_link_enabled", True)))
        self.var_dir = tk.StringVar(value=getattr(mem, "last_parent_dir", "") or "")
        self.var_restore = tk.BooleanVar(value=pref(mem, "startup_restore"))
        self.var_scan = tk.BooleanVar(value=pref(mem, "startup_scan"))
        self.var_finder = tk.StringVar(value=pref(mem, "finder_reveal"))
        self.var_autosearch = tk.BooleanVar(value=pref(mem, "autosearch"))
        self.var_images = tk.BooleanVar(value=pref(mem, "label_images"))
        self.var_slsk_dir = tk.StringVar(value=pref(mem, "slsk_dir"))
        self.var_slsk_target = tk.StringVar(value=pref(mem, "slsk_target"))
        self.var_dash = tk.StringVar(value="dash" if pref(mem, "slsk_dash") else "plain")  # plain | dash
        self.var_confirm = tk.BooleanVar(value=pref(mem, "slsk_confirm_remove"))
        self.var_theme = tk.StringVar(value=pref(mem, "theme"))
        self.var_density = tk.StringVar(value=pref(mem, "density"))
        self.var_font = tk.IntVar(value=pref(mem, "font_size"))
        self._font_orig, self._font_job, self._saved = self.var_font.get(), None, False
        self._hidden = list(getattr(mem, "hidden_labels", []) or [])  # copie de travail : appliquée à l'enregistrement
        self._restore: list = []
        self._forget: list = []
        self._err: dict = {}
        self._frames: dict = {}
        self._nav: dict = {}
        self._cur = ""
        self._clearing = False

        # --- ossature : pied (packé d'abord), navigation, contenu défilant
        self._build_footer()
        nav = make_surface(self, "Sidebar", width=NAV_W)
        nav.pack(side="left", fill="y")
        nav.pack_propagate(False)
        self.nav = nav
        make_hairline(self, vertical=True).pack(side="left", fill="y")
        self._build_nav(nav)
        right = make_surface(self, "Content")
        right.pack(side="left", fill="both", expand=True)
        self.sb = ttk.Scrollbar(right, orient="vertical")
        self.sb.pack(side="right", fill="y")
        self.cv = tk.Canvas(right, highlightthickness=0, bd=0, background=self.p.content, yscrollincrement=20,
                            yscrollcommand=self.sb.set)
        self.sb.configure(command=self.cv.yview)
        self.cv.pack(side="left", fill="both", expand=True)
        self.host = make_surface(self.cv, "Content")
        self._win = self.cv.create_window(0, 0, window=self.host, anchor="nw")
        self.cv.bind("<Configure>", lambda e: (self.cv.itemconfigure(self._win, width=e.width), self._region()))
        self.host.bind("<Configure>", lambda _e: self._region())
        self.bind("<MouseWheel>", self._wheel)
        self.bind("<TouchpadScroll>", self._touchpad)

        for key, builder in (("general", self._build_general), ("discogs", self._build_discogs),
                             ("slsk", self._build_slsk), ("ui", self._build_ui)):
            builder(self._page(key))
        self._select("general")

        self.bind("<Escape>", lambda _e: self.destroy())
        self.bind("<Command-Return>", lambda _e: self._save())
        self.protocol("WM_DELETE_WINDOW", self.destroy)
        self.update_idletasks()
        self.geometry(f"{WIDTH}x{HEIGHT}")
        self.minsize(640, 500)
        self._fit_width()
        self._center()
        fade_in(self)
        self.deiconify()

    @property
    def p(self):
        """Palette courante (jamais figée : suit l'apparence)."""
        return self.app.palette

    def _recolor(self) -> None:
        try:
            self.cv.configure(background=self.p.content)
        except (tk.TclError, AttributeError):
            pass
        self._fit_width()

    def _fit_width(self) -> None:
        """« Taille du texte » : élargit la navigation et la fenêtre pour que rien ne soit tronqué (ne rétrécit jamais)."""
        try:
            f = self.app.font_body
            nav_w = max(NAV_W, max(f.measure(t) for _k, t in SECTIONS) + 2 * (SP3 + SP2) + 12)
            self.nav.configure(width=nav_w)
            need = WIDTH + nav_w - NAV_W + max(0, int(f.cget("size")) - 13) * 40  # le contenu grandit aussi
            if self.winfo_width() < need:
                self.geometry(f"{need}x{max(self.winfo_height(), HEIGHT)}")
        except (tk.TclError, AttributeError, ValueError):
            pass  # appelé avant la construction de la navigation

    # --- helpers de mise en page
    def _center(self) -> None:
        a = self.app
        x = a.winfo_rootx() + max(0, (a.winfo_width() - WIDTH) // 2)
        y = a.winfo_rooty() + 40
        self.geometry(f"+{x}+{y}")

    def _page(self, key: str) -> tk.Frame:
        f = self._frames[key] = make_surface(self.host, "Content")
        return f

    def _section(self, parent, title: str, first: bool = False) -> tk.Frame:
        if not first:
            make_hairline(parent).pack(fill="x", pady=(SP4, 0))
        make_label(parent, title, font="section").pack(anchor="w", pady=(SP3, SP2))
        f = make_surface(parent, "Content")
        f.pack(fill="x")
        return f

    def _meta(self, parent, text: str, **kw) -> tk.Label:
        return make_label(parent, text, font="meta", fg="secondary", **kw)

    def _note(self, parent, text: str) -> tk.Label:
        lb = self._meta(parent, text, justify="left", wraplength=WRAP)
        lb.pack(anchor="w", pady=(SP1, 0))
        return lb

    def _err_label(self, parent, key: str) -> tk.Label:
        lb = self._err[key] = make_label(parent, " ", font="meta", fg="secondary", justify="left", wraplength=WRAP)
        lb.pack(anchor="w", pady=(SP1, 0))
        return lb

    def _check(self, parent, text: str, var: tk.BooleanVar) -> None:
        ttk.Checkbutton(parent, text=text, variable=var).pack(anchor="w", pady=(SP1, 0))

    def _radios(self, parent, var: tk.StringVar, choices) -> None:
        row = make_surface(parent, "Content")
        row.pack(fill="x", pady=(SP1, 0))
        for text, value in choices:
            ttk.Radiobutton(row, text=text, value=value, variable=var).pack(side="left", padx=(0, SP4))

    def _secret_row(self, parent, label: str, var: tk.StringVar) -> ttk.Entry:
        self._meta(parent, label).pack(anchor="w")
        row = make_surface(parent, "Content")
        row.pack(fill="x", pady=(SP1, 0))
        ent = ttk.Entry(row, textvariable=var, show="•")
        ent.pack(side="left", fill="x", expand=True)

        def toggle() -> None:
            hidden = ent.cget("show") == "•"
            ent.configure(show="" if hidden else "•")
            btn.set_look("Masquer" if hidden else "Afficher")

        btn = Pill(row, "Afficher", "plain", toggle, surface="content")
        btn.pack(side="left", padx=(SP2, 0))
        self._extra = row
        return ent

    def _path_row(self, parent, var: tk.StringVar, command) -> None:
        row = make_surface(parent, "Content")
        row.pack(fill="x", pady=(SP1, 0))
        ttk.Entry(row, textvariable=var).pack(side="left", fill="x", expand=True)
        Pill(row, "Choisir…", "secondary", command, surface="content").pack(side="left", padx=(SP2, 0))

    def _set_role(self, lb: tk.Label, fg: str | None = None, bg: str | None = None) -> None:
        """Change les rôles de palette d'un libellé (make_label les enregistre pour apply_palette)."""
        labels = self.app.__dict__.get("_labels", [])
        for i, (w, f, b) in enumerate(labels):
            if w is lb:
                f, b = fg or f, bg or b
                labels[i] = (w, f, b)
                lb.configure(foreground=getattr(self.p, f), background=getattr(self.p, b))
                return

    def _show(self, lb: tk.Label, text: str, role: str) -> None:
        lb.configure(text=text or " ")
        self._set_role(lb, fg=role)

    def _after(self, fn) -> None:
        """Retour thread -> UI (fenêtre éventuellement fermée entre-temps)."""
        def run() -> None:
            try:
                if self.winfo_exists():
                    fn()
            except tk.TclError:
                pass
        try:
            self.after(0, run)
        except (tk.TclError, RuntimeError):
            pass

    # --- navigation et défilement
    def _build_nav(self, nav) -> None:
        make_label(nav, "Réglages", font="heading", fg="tertiary", bg="bar", anchor="w").pack(fill="x", padx=SP3 + SP3, pady=(SP4, SP2))
        for key, title in SECTIONS:
            lb = make_label(nav, title, font="body", fg="text", bg="bar", anchor="w", cursor="pointinghand", takefocus=1)
            lb.configure(padx=SP3, pady=SP2)
            lb.pack(fill="x", padx=SP2, pady=(0, 2))
            lb.bind("<Button-1>", lambda _e, k=key: self._select(k))
            lb.bind("<Return>", lambda _e, k=key: self._select(k))
            lb.bind("<space>", lambda _e, k=key: self._select(k))
            lb.bind("<Enter>", lambda _e, k=key: self._nav_hover(k, True))
            lb.bind("<Leave>", lambda _e, k=key: self._nav_hover(k, False))
            self._nav[key] = lb
        if app_version():  # toujours visible, quelle que soit la section
            make_label(nav, f"Version {app_version()}", font="meta", fg="tertiary", bg="bar", anchor="w").pack(side="bottom", fill="x", padx=SP3 + SP3, pady=SP4)

    def _nav_hover(self, key: str, on: bool) -> None:
        if key != self._cur:
            self._set_role(self._nav[key], bg="hover" if on else "bar")

    def _select(self, key: str) -> None:
        if self._cur in self._frames:
            self._frames[self._cur].pack_forget()
        self._cur = key
        self._frames[key].pack(fill="x", padx=MARGIN, pady=(SP2, MARGIN))
        for k, lb in self._nav.items():
            on = k == key
            self._set_role(lb, fg="accent_text" if on else "text", bg="selection" if on else "bar")
            lb.configure(font=self.app.font_button if on else self.app.font_body)
        self.cv.yview_moveto(0)
        self._region()

    def _region(self) -> None:
        h = self.host.winfo_reqheight()
        self.cv.configure(scrollregion=(0, 0, self.cv.winfo_width(), h))
        if h <= self.cv.winfo_height():
            self.cv.yview_moveto(0)

    def _scrollable(self) -> bool:
        return self.host.winfo_reqheight() > self.cv.winfo_height()

    def _wheel(self, e) -> None:
        if self._scrollable() and e.delta:
            self.cv.yview_scroll(-1 if e.delta > 0 else 1, "units")

    def _touchpad(self, e) -> None:
        if self._scrollable() and not e.serial % 5:  # ~60 événements/s : un sur cinq (comme la barre latérale)
            dy = int(self.app.tk.splitlist(self.app.tk.call("tk::PreciseScrollDeltas", e.delta))[1])
            if dy:
                self.cv.yview_scroll(-dy, "units")

    # --- section 1 : Général & Bibliothèque
    def _build_general(self, page) -> None:
        f = self._section(page, "Bibliothèque", first=True)
        self._meta(f, "Dossier de la bibliothèque").pack(anchor="w")
        row = make_surface(f, "Content")
        row.pack(fill="x", pady=(SP1, 0))
        Pill(row, "Choisir…", "secondary", self._choose_dir, surface="content").pack(side="right")
        self.lbl_dir = make_label(row, "", font="num", anchor="w", width=1)  # width=1 : rétrécit au lieu de chevaucher le bouton
        self.lbl_dir.pack(side="left", fill="x", expand=True, padx=(0, SP2))
        row2 = make_surface(f, "Content")
        row2.pack(fill="x", pady=(SP1, 0))
        Pill(row2, "Ouvrir dans le Finder", "plain", self._open_dir, surface="content").pack(side="left")
        Pill(row2, "Effacer", "plain", lambda: self.var_dir.set(""), surface="content").pack(side="left", padx=(SP2, 0))
        self._err_label(f, "dir")
        self.var_dir.trace_add("write", lambda *_: self._refresh_dir())
        self._refresh_dir()
        self._check(f, "Association automatique des labels par n° de catalogue", self.var_link)

        f = self._section(page, "Renommage")
        self._meta(f, "Motif du dossier").pack(anchor="w")
        ttk.Entry(f, textvariable=self.var_folder).pack(fill="x", pady=(SP1, SP2))
        self._meta(f, "Motif des pistes").pack(anchor="w")
        ttk.Entry(f, textvariable=self.var_track).pack(fill="x", pady=(SP1, SP1))
        self._meta(f, "Dossier : {catno} {artist} {title} {year}   Piste : {nn} {artist} {title} {ext}",
                   justify="left", wraplength=WRAP).pack(anchor="w")
        self.lbl_prev = make_label(f, " ", font="num", justify="left", wraplength=WRAP)
        self.lbl_prev.pack(anchor="w", pady=(SP1, 0))
        row = make_surface(f, "Content")
        row.pack(fill="x", pady=(SP1, 0))
        self.lbl_pat_err = self._err["patterns"] = make_label(row, " ", font="meta", fg="error", justify="left", wraplength=WRAP - 140)
        self.lbl_pat_err.pack(side="left")
        Pill(row, "Rétablir les défauts", "plain", self._reset_patterns, surface="content").pack(side="right")
        self.var_folder.trace_add("write", lambda *_: self._preview())
        self.var_track.trace_add("write", lambda *_: self._preview())
        self._preview()

        f = self._section(page, "Démarrage")
        self._check(f, "Recharger le dernier label", self.var_restore)
        self._check(f, "Analyser le dossier de la bibliothèque", self.var_scan)

        f = self._section(page, "Finder")
        self._meta(f, "Les boutons « Finder » et « Ouvrir dans le Finder » :").pack(anchor="w")
        self._radios(f, self.var_finder, (("Ouvrent le dossier", "open"), ("Le sélectionnent dans le Finder", "select")))


    def _refresh_dir(self) -> None:
        d = self.var_dir.get().strip()
        self.lbl_dir.configure(text=("…" + d[-47:] if len(d) > 48 else d) or "Aucun dossier choisi")

    def _choose_dir(self) -> None:
        cur = self.var_dir.get().strip()
        path = filedialog.askdirectory(parent=self, title="Choisir le dossier de la bibliothèque",
                                       initialdir=cur if cur and Path(cur).is_dir() else str(Path.home()))
        if path:
            self.var_dir.set(path)

    def _open_dir(self) -> None:
        path = self.var_dir.get().strip()
        msg = validate_library_dir(path) or ("" if path else "Aucun dossier choisi.")
        if msg:
            self._show(self._err["dir"], msg, "error")
            return
        self._show(self._err["dir"], " ", "secondary")
        self.app._open_in_file_manager(Path(path).expanduser())

    def _preview(self) -> None:
        try:
            a = render_folder_pattern(self.var_folder.get(), "Artiste", "Titre", 2021, "CAT 001")
            b = render_track_pattern(self.var_track.get(), "Artiste", "Piste", 1, ".mp3")
            text = f"{a}\n{b}"
        except (KeyError, IndexError, ValueError):
            text = "Motif invalide"
        self.lbl_prev.configure(text=text)

    def _reset_patterns(self) -> None:
        self.var_folder.set(DEFAULTS["folder"])
        self.var_track.set(DEFAULTS["track"])

    # --- section 2 : Discogs & Métadonnées
    def _build_discogs(self, page) -> None:
        f = self._section(page, "Discogs", first=True)
        self._secret_row(f, "Jeton personnel", self.var_token)
        self._btn_test = Pill(self._extra, "Tester", "secondary", self._test_token, surface="content")
        self._btn_test.pack(side="left", padx=(SP2, 0))
        self.lbl_token = self._err_label(f, "token")
        link = make_label(f, "Obtenir un jeton", font="meta", fg="accent", cursor="pointinghand")
        link.pack(anchor="w", pady=(SP1, 0))
        link.bind("<Button-1>", lambda _e: webbrowser.open(DISCOGS_DEV_URL))

        f = self._section(page, "Intelligence artificielle")
        self._secret_row(f, "Clé API OpenAI", self.var_openai)
        if os.environ.get("OPENAI_API_KEY"):
            self._note(f, "La variable OPENAI_API_KEY de l'environnement est prioritaire sur cette clé.")

        f = self._section(page, "Recherche et images")
        self._check(f, "Rechercher pendant la saisie (nouveau label)", self.var_autosearch)
        self._check(f, "Afficher les images des labels", self.var_images)

        f = self._section(page, "Pochettes")
        row = make_surface(f, "Content")
        row.pack(fill="x")
        self._meta(row, "Source par défaut").pack(side="left")
        ttk.Combobox(row, textvariable=self.var_cover, values=list(COVER_SOURCES), state="readonly",
                     width=12).pack(side="left", padx=(SP2, 0))
        self._check(f, "Ne pas écraser une pochette existante", self.var_keep)

        f = self._section(page, "Cache local")
        row = make_surface(f, "Content")
        row.pack(fill="x")
        self.lbl_cache = self._meta(row, "Calcul…", anchor="w")
        self.lbl_cache.pack(side="left", fill="x", expand=True)
        Pill(row, "Vider le cache", "secondary", self._clear_cache, surface="content").pack(side="right")
        self._note(f, "Images de labels et pochettes téléchargées, résultats IA et métadonnées (data/cache et data/temp).")
        self._refresh_cache()

    def _test_token(self) -> None:
        token = self.var_token.get().strip()
        if not token:
            self._show(self.lbl_token, "Saisissez un jeton à tester.", "error")
            return
        self._show(self.lbl_token, "Test en cours…", "secondary")

        def work() -> None:
            ok, msg = check_token(token)
            self._after(lambda: self._show(self.lbl_token, msg, "success" if ok else "error"))

        threading.Thread(target=work, daemon=True).start()

    def _refresh_cache(self) -> None:
        self.lbl_cache.configure(text="Calcul…")

        def work() -> None:
            n = dir_size(cache_dirs())
            self._after(lambda: self.lbl_cache.configure(text=f"Taille du cache : {format_mb(n)}"))

        threading.Thread(target=work, daemon=True).start()

    def _clear_cache(self) -> None:
        """Action immédiate (hors Enregistrer) : vide data/cache et data/temp, et le lru_cache des images."""
        if self._clearing:
            return
        self._clearing = True
        self.lbl_cache.configure(text="Suppression…")
        app = self.app

        def work() -> None:
            freed = clear_dirs(cache_dirs())
            from app.services.discogs_utils import _download_bytes
            _download_bytes.cache_clear()
            try:
                app.after(0, lambda: app._set_status(f"Cache vidé ({format_mb(freed)})"))
            except (tk.TclError, RuntimeError):
                pass
            self._after(lambda: (setattr(self, "_clearing", False), self._refresh_cache()))

        threading.Thread(target=work, daemon=True).start()

    # --- section 3 : Soulseek
    def _build_slsk(self, page) -> None:
        f = self._section(page, "SoulseekQt", first=True)
        row = make_surface(f, "Content")
        row.pack(fill="x")
        self._meta(row, "Statut").pack(side="left")
        self.lbl_running = make_label(row, "Vérification…", font="body", fg="secondary")
        self.lbl_running.pack(side="left", padx=(SP2, 0))
        Pill(row, "Actualiser", "plain", self._refresh_running, surface="content").pack(side="right")
        self._refresh_running()

        f = self._section(page, "Données")
        self._meta(f, "Dossier des données SoulseekQt (vide = ~/.SoulseekQt/1)").pack(anchor="w")
        self._path_row(f, self.var_slsk_dir, self._choose_slsk_dir)
        self._err_label(f, "slsk_dir")
        self._meta(f, "Fichier des recherches (vide = data/recherches.txt)").pack(anchor="w", pady=(SP2, 0))
        self._path_row(f, self.var_slsk_target, self._choose_slsk_target)
        self._err_label(f, "slsk_target")

        f = self._section(page, "Requêtes")
        self._meta(f, "Format des recherches ajoutées à la liste de souhaits").pack(anchor="w")
        self._radios(f, self.var_dash, (("Artiste Titre", "plain"), ("Artiste - Titre", "dash")))
        self._note(f, "Les entrées existantes restent reconnues (✓ Soulseek) quel que soit le format.")
        self._check(f, "Confirmer avant de retirer de la liste de souhaits", self.var_confirm)

    def _refresh_running(self) -> None:
        self._show(self.lbl_running, "Vérification…", "secondary")

        def work() -> None:
            from tools.soulseek_wishlist import soulseek_running
            try:
                up = soulseek_running()
            except Exception:  # noqa: BLE001 - pgrep indisponible
                self._after(lambda: self._show(self.lbl_running, "Inconnu", "secondary"))
                return
            self._after(lambda: self._show(self.lbl_running, "SoulseekQt ouvert" if up else "SoulseekQt fermé",
                                           "warning" if up else "success"))

        threading.Thread(target=work, daemon=True).start()

    def _choose_slsk_dir(self) -> None:
        cur = self.var_slsk_dir.get().strip() or str(Path.home() / ".SoulseekQt")
        path = filedialog.askdirectory(parent=self, title="Dossier des données SoulseekQt",
                                       initialdir=cur if Path(cur).expanduser().is_dir() else str(Path.home()))
        if path:
            self.var_slsk_dir.set(path)

    def _choose_slsk_target(self) -> None:
        path = filedialog.asksaveasfilename(parent=self, title="Fichier des recherches", initialfile="recherches.txt",
                                            confirmoverwrite=False)
        if path:
            self.var_slsk_target.set(path)

    # --- section 4 : Interface & Apparence
    def _build_ui(self, page) -> None:
        f = self._section(page, "Thème", first=True)
        self._radios(f, self.var_theme, (("Système", "system"), ("Clair", "light"), ("Sombre", "dark")))
        f = self._section(page, "Densité")
        self._meta(f, "Hauteur des lignes de la liste").pack(anchor="w")
        self._radios(f, self.var_density, tuple((f"{t} ({DENSITY_PX[k]} px)", k) for t, k in
                                               (("Compacte", "compact"), ("Standard", "standard"), ("Confortable", "comfortable"))))
        self._note(f, "Appliqué au prochain lancement.")
        f = self._section(page, "Taille du texte")
        row = make_surface(f, "Content")
        row.pack(fill="x", pady=(SP1, 0))
        self.font_scale = ttk.Scale(row, from_=FONT_MIN, to=FONT_MAX, orient="horizontal", length=240)
        self.font_scale.set(self.var_font.get())
        self.font_scale.configure(command=self._font_moved)  # après set() : l'étiquette n'existe pas encore
        self.font_scale.pack(side="left")
        self.lbl_font = make_label(row, f"{self.var_font.get()} px", font="body")
        self.lbl_font.pack(side="left", padx=(SP3, SP3))
        Pill(row, f"Par défaut ({DEFAULT_PREFS['font_size']} px)", "plain",
             lambda: self.font_scale.set(DEFAULT_PREFS["font_size"]), surface="content").pack(side="left")
        f = self._section(page, "Labels masqués de la barre latérale")
        self.hidden_box = make_surface(f, "Content")
        self.hidden_box.pack(fill="x")
        self._render_hidden()

    def _font_moved(self, raw) -> None:
        """Pas de 1 : l'étiquette suit le curseur ; l'aperçu (polices de toute l'app) est appliqué après un court délai."""
        v = round(float(raw))
        if float(raw) != v:
            self.font_scale.set(v)  # re-déclenche cette méthode avec la valeur entière
            return
        self.var_font.set(v)
        self.lbl_font.configure(text=f"{v} px")
        if self._font_job:
            self.after_cancel(self._font_job)
        self._font_job = self.after(60, self._font_preview)

    def _font_preview(self) -> None:
        self._font_job = None
        apply_font_size(self.app, self.var_font.get())

    def destroy(self) -> None:
        """Annuler / Échap / fermeture : l'aperçu de la taille du texte est annulé (sauf après Enregistrer)."""
        if self._font_job:
            self.after_cancel(self._font_job)
            self._font_job = None
        if not self._saved and self.var_font.get() != self._font_orig:
            self.var_font.set(self._font_orig)
            apply_font_size(self.app, self._font_orig)
        super().destroy()

    def _render_hidden(self) -> None:
        for w in self.hidden_box.winfo_children():
            w.destroy()
        if not self._hidden:
            make_label(self.hidden_box, "Aucun label masqué", font="meta", fg="tertiary").pack(anchor="w")
            return
        for url in self._hidden:
            row = make_surface(self.hidden_box, "Content")
            row.pack(fill="x", pady=(0, SP2))
            txt = make_surface(row, "Content")
            txt.pack(side="left", fill="x", expand=True)
            make_label(txt, self.app._label_display_name(url), font="body", anchor="w").pack(anchor="w")
            self._meta(txt, url, anchor="w").pack(anchor="w")
            Pill(row, "Oublier", "plain", lambda u=url: self._hide_action(u, self._forget), surface="content").pack(side="right")
            Pill(row, "Restaurer", "secondary", lambda u=url: self._hide_action(u, self._restore), surface="content").pack(side="right", padx=(0, SP2))
        self._region()

    def _hide_action(self, url: str, bucket: list) -> None:
        """Mis en attente : appliqué à l'enregistrement (Annuler abandonne)."""
        bucket.append(url)
        self._hidden = [u for u in self._hidden if u != url]
        self._after(self._render_hidden)  # pas de destruction du bouton pendant son propre clic

    # --- pied
    def _build_footer(self) -> None:
        foot = make_surface(self, "Content")
        foot.pack(side="bottom", fill="x")
        make_hairline(foot).pack(fill="x")
        bar = make_surface(foot, "Content")
        bar.pack(fill="x", padx=MARGIN, pady=SP3)
        Pill(bar, "Enregistrer", "primary", self._save, "⌘↩", surface="content").pack(side="right")
        Pill(bar, "Annuler", "secondary", self.destroy, "Échap", surface="content").pack(side="right", padx=(0, SP2))
        self.lbl_err = make_label(bar, "", font="meta", fg="error", justify="left", wraplength=WIDTH - 240)
        self.lbl_err.pack(side="left")

    # --- enregistrement
    def _validate(self) -> list:
        """[(section, champ, message)] dans l'ordre des sections ; vide = tout est valide. Aucune écriture."""
        out = []
        for sec, key, msg in (
                ("general", "dir", None if self.var_dir.get().strip() == (getattr(self.app.mem, "last_parent_dir", "") or "")
                 else validate_library_dir(self.var_dir.get())),
                ("general", "patterns", validate_patterns(self.var_folder.get(), self.var_track.get())),
                ("discogs", "token", validate_token(self.var_token.get())),
                ("slsk", "slsk_dir", validate_slsk_dir(self.var_slsk_dir.get())),
                ("slsk", "slsk_target", validate_slsk_target(self.var_slsk_target.get()))):
            if msg:
                out.append((sec, key, msg))
        return out

    def _save(self) -> None:
        self.lbl_err.configure(text="")
        for lb in self._err.values():
            if lb is not self.lbl_token:  # le résultat de « Tester » reste affiché
                self._show(lb, " ", "secondary")
        errs = self._validate()
        if errs:
            sec, key, msg = errs[0]
            self._select(sec)
            self._show(self._err[key], msg, "error")
            return
        app, mem = self.app, self.app.mem
        try:
            save_env_var("DISCOGS_TOKEN", self.var_token.get())
            write_openai_key(self.var_openai.get())
            save_patterns({"folder": self.var_folder.get().strip(), "track": self.var_track.get().strip()})
        except (ValueError, OSError) as e:
            self.lbl_err.configure(text=f"Enregistrement impossible : {e}")
            return
        old_prefs = dict(getattr(mem, "prefs", None) or {})
        new_dir = str(Path(self.var_dir.get().strip()).expanduser()) if self.var_dir.get().strip() else ""
        dir_changed = new_dir != (getattr(mem, "last_parent_dir", "") or "")
        mem.cover_prefs = {"default_source": COVER_SOURCES.get(self.var_cover.get(), "embedded"),
                           "dont_overwrite": bool(self.var_keep.get())}
        mem.auto_link_enabled = bool(self.var_link.get())
        mem.prefs = {**old_prefs,
                     "startup_restore": bool(self.var_restore.get()), "startup_scan": bool(self.var_scan.get()),
                     "finder_reveal": self.var_finder.get(), "autosearch": bool(self.var_autosearch.get()),
                     "label_images": bool(self.var_images.get()),
                     "slsk_dir": self.var_slsk_dir.get().strip(), "slsk_target": self.var_slsk_target.get().strip(),
                     "slsk_dash": self.var_dash.get() == "dash", "slsk_confirm_remove": bool(self.var_confirm.get()),
                     "theme": self.var_theme.get(), "density": self.var_density.get(),
                     "font_size": self.var_font.get()}
        self._saved = True
        for url in self._restore:
            restore_label(mem, url)
        for url in self._forget:
            forget_label(mem, url)
        if dir_changed and not new_dir:
            mem.last_parent_dir = ""
            app.var_parent_dir.set("")
        save_memory(mem)
        # --- effets à chaud
        if mem.prefs["theme"] != old_prefs.get("theme", DEFAULT_PREFS["theme"]):
            set_theme(app, mem.prefs["theme"])
        if self._restore or self._forget or mem.prefs["label_images"] != old_prefs.get("label_images", True):
            app._refresh_recent_labels_combobox()  # sidebar + en-tête (images)
        if dir_changed and new_dir:
            app._apply_parent_dir(new_dir)  # même effet que « Choisir un dossier » (ancien flux), sans redemander
        if mem.prefs["font_size"] != old_prefs.get("font_size", DEFAULT_PREFS["font_size"]):
            app._apply_font_size()  # en direct : polices, hauteur de lignes, pastilles, filtres, barre latérale
        dens = mem.prefs["density"] != old_prefs.get("density", DEFAULT_PREFS["density"])
        if hasattr(app, "_set_status"):
            app._set_status("Réglages enregistrés" + (" (densité appliquée au prochain lancement)" if dens else ""))
        self.destroy()
