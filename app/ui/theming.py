from __future__ import annotations

"""
Module de style central (macOS, ttk « aqua » natif).
Design system « Calme » (docs/design/DESIGN-SYSTEM.md) : SOURCE UNIQUE des tokens.
- TOKENS (clair/sombre) -> Palette ; polices nommées ; styles ttk « Calm.* » ; easing ease_calm.
- Le choix clair/sombre suit la luminance du fond système ; tout est recalculé par apply_palette
  (<<ThemeChanged>> / <<AppearanceChanged>>).
"""

import subprocess
import time
import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk

from app.core.persistence import coerce_font_size

# Espacements (grille de 4 px)
SP1, SP2, SP3, SP4, SP5, SP6 = 4, 8, 12, 16, 20, 24
PAD = SP5  # padding des conteneurs / modales

# Tailles de police (échelle compacte : la hiérarchie passe par la graisse, la couleur et l'espace)
SIZE_TITLE, SIZE_SECTION, SIZE_BODY, SIZE_META, SIZE_NUM, SIZE_HEADER, SIZE_SYMBOL = 14, 13, 13, 12, 12, 11, 20
SIZE_WINDOW_TITLE = 20  # titre de fenêtre (semi-gras)
FONT_FLOOR = 7  # plancher des plus petites polices (meta, en-têtes) quand « Taille du texte » est au minimum
FONT_ATTRS = {"font_title": SIZE_TITLE, "font_section": SIZE_SECTION, "font_button": SIZE_BODY, "font_body": SIZE_BODY,
              "font_meta": SIZE_META, "font_num": SIZE_NUM, "font_symbol": SIZE_SYMBOL, "font_heading": SIZE_HEADER,
              "font_window_title": SIZE_WINDOW_TITLE}

# Dimensions (px)
ROW_HEIGHT = 48  # lignes de la liste (standard)
DENSITY_PX = {"compact": 40, "standard": ROW_HEIGHT, "comfortable": 56}  # réglage « Densité » (appliqué au démarrage)
COVER_SIZE = 32  # pochettes (vignettes centrées dans la ligne)
CB_H, CB_PAD = 30, (8, 3)  # dropdowns : hauteur dans les lignes, padding interne (Combobox du header / modales)
TOOLBAR_H, STATUS_H, FILTERBAR_H = 72, 26, 52  # barre d'outils, barre d'état, rangée de filtres
SIDEBAR_W, SIDEBAR_ROW, SIDEBAR_GAP, RADIUS = 220, 32, 2, 8
BTN_H, BTN_H_PRIMARY, BTN_H_ROW, BTN_PADX = 36, 36, 26, 10  # boutons (Pill) ; BTN_H_ROW = pilules de ligne / texte seul
DUR = 180  # durée standard des animations (ms), 150-200 selon la spec

_MONO_FAMILIES = ("SF Mono", "Menlo", "Monaco", "Courier")

# Tokens de la spec (§1-§2) : la Palette et les tests de contraste lisent CETTE table.
TOKENS = {
    "light": {"bg": "#FAFAFA", "bar": "#FAFAFA", "content": "#FFFFFF", "hairline": "#E5E7EB", "border": "#D1D5DB",
              "hover": "#F4F4F5", "pressed": "#E5E7EB", "selection": "#EEF2FF", "text": "#0F172A",
              "secondary": "#475569", "tertiary": "#5B6577", "accent": "#4F46E5", "accent_fill": "#4F46E5",
              "accent_text": "#4338CA", "accent_strong": "#4338CA", "tint": "#E0E7FF", "tint_fg": "#3730A3",
              "success": "#047857", "warning": "#B45309", "error": "#B91C1C",
              "ok_bg": "#D1FAE5", "ok_fg": "#065F46", "neutral_bg": "#F1F5F9", "neutral_fg": "#475569",
              "warn_bg": "#FEF3C7", "warn_fg": "#92400E", "err_bg": "#FEE2E2", "err_fg": "#991B1B"},
    "dark": {"bg": "#111113", "bar": "#111113", "content": "#18181B", "hairline": "#27272A", "border": "#3F3F46",
             "hover": "#27272A", "pressed": "#3F3F46", "selection": "#26264F", "text": "#F4F4F5",
             "secondary": "#A1A1AA", "tertiary": "#8B8B94", "accent": "#818CF8", "accent_fill": "#4F46E5",
             "accent_text": "#A5B4FC", "accent_strong": "#4338CA", "tint": "#312E81", "tint_fg": "#C7D2FE",
             "success": "#34D399", "warning": "#FBBF24", "error": "#F87171",
             "ok_bg": "#064E3B", "ok_fg": "#A7F3D0", "neutral_bg": "#27272A", "neutral_fg": "#A1A1AA",
             "warn_bg": "#451A03", "warn_fg": "#FCD34D", "err_bg": "#450A0A", "err_fg": "#FCA5A5"},
}


def font_delta(size) -> int:
    """Écart au corps par défaut (SIZE_BODY) pour une taille du texte (entier 8-16, ancienne valeur texte ou invalide : défaut)."""
    return (coerce_font_size(size) or SIZE_BODY) - SIZE_BODY


def font_sizes(size) -> dict:
    """{attribut de police de l'app: taille en px} pour une taille du texte ; chaque taille suit l'écart, plancher FONT_FLOOR."""
    d = font_delta(size)
    return {k: max(FONT_FLOOR, v + d) for k, v in FONT_ATTRS.items()}


def row_height(density_px: int, linespace: int) -> int:
    """Hauteur de ligne du Treeview : la densité, jamais moins que la police + une marge (SP4)."""
    return max(int(density_px), int(linespace) + SP4)


def apply_font_size(root: tk.Tk, choice: int, repaint: bool = True) -> None:
    """Applique « Taille du texte » en direct : polices nommées (configure(size)), polices Tk par défaut, hauteur de
    ligne (densité de lancement `root._density_px` + police), largeur des pastilles statiques, puis repeint
    (apply_palette émet <<PaletteChanged>> : Pill, LabelPicker, barre latérale, filtres s'y abonnent)."""
    for attr, size in font_sizes(choice).items():
        getattr(root, attr).configure(size=size)
    for name in ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont", "TkCaptionFont"):
        try:
            tkfont.nametofont(name).configure(size=SIZE_BODY + font_delta(choice))
        except tk.TclError:
            pass
    root.ROWH = row_height(getattr(root, "_density_px", ROW_HEIGHT), root.font_body.metrics("linespace"))
    for w in list(root.__dict__.get("_static_pills", ())):
        try:
            if hasattr(w, "_natural_width"):  # Pill : largeur mesurée avec font_button
                w.configure(width=w._natural_width(w.text))
        except tk.TclError:
            pass
    if repaint:
        apply_palette(root)


def sys_color(root: tk.Misc, name: str, fallback: str) -> str:
    """Nom de couleur système si Tk le connaît, sinon hex de repli."""
    try:
        root.winfo_rgb(name)
        return name
    except Exception:
        return fallback


def _rgb(root: tk.Misc, color: str) -> tuple:
    r, g, b = root.winfo_rgb(color)
    return r // 257, g // 257, b // 257


def lerp_hex(ra: tuple, rb: tuple, t: float) -> str:
    """Interpolation linéaire de deux triplets RGB (0-255) -> '#rrggbb' (fonction pure)."""
    return "#%02x%02x%02x" % tuple(int(round(x + (y - x) * t)) for x, y in zip(ra, rb))


def ease_out(t: float) -> float:
    """Ease-out cubique, borné à [0, 1]."""
    t = min(1.0, max(0.0, t))
    return 1 - (1 - t) ** 3


def ease_calm(t: float) -> float:
    """cubic-bezier(0.22, 1, 0.36, 1) : x(s) résolu par bissection, borné à [0, 1]."""
    t = min(1.0, max(0.0, t))
    x1, y1, x2, y2 = 0.22, 1.0, 0.36, 1.0

    def bez(a: float, b: float, s: float) -> float:
        return 3 * (1 - s) ** 2 * s * a + 3 * (1 - s) * s ** 2 * b + s ** 3

    lo, hi = 0.0, 1.0
    for _ in range(40):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if bez(x1, x2, mid) < t else (lo, mid)
    return bez(y1, y2, (lo + hi) / 2)


def mix(root: tk.Misc, a: str, b: str, t: float) -> str:
    """Mélange hex de a vers b (t=0 -> a, t=1 -> b), calculé dans l'apparence courante."""
    try:
        return lerp_hex(_rgb(root, a), _rgb(root, b), t)
    except Exception:
        return a


# ---------------------------------------------------------------- animation
_REDUCE: bool | None = None


def reduce_motion() -> bool:
    """Réglage macOS « Réduire les animations » (lu une seule fois) -> toutes les durées passent à 0."""
    global _REDUCE
    if _REDUCE is None:
        try:
            out = subprocess.run(["defaults", "read", "com.apple.universalaccess", "reduceMotion"],
                                 capture_output=True, text=True, timeout=2).stdout.strip()
            _REDUCE = out == "1"
        except Exception:
            _REDUCE = False
    return _REDUCE


def cancel_animation(root: tk.Misc, key) -> None:
    job = getattr(root, "_anim_jobs", {}).pop(key, None)
    if job:
        try:
            root.after_cancel(job)
        except Exception:
            pass


def animate(root: tk.Misc, key, ms: int, step, done=None, ease=ease_calm) -> None:
    """Appelle step(t) avec t eased de 0 à 1 (~60 i/s). Une animation de même clé est remplacée."""
    jobs = root.__dict__.setdefault("_anim_jobs", {})
    cancel_animation(root, key)
    if ms <= 0 or reduce_motion():
        step(1.0)
        if done:
            done()
        return
    t0 = time.monotonic()

    def tick() -> None:
        t = min(1.0, (time.monotonic() - t0) * 1000 / ms)
        try:
            step(ease(t))
            if t >= 1.0:
                jobs.pop(key, None)
                if done:
                    done()
            else:
                jobs[key] = root.after(16, tick)
        except tk.TclError:  # widget détruit en cours de route
            jobs.pop(key, None)

    tick()


def animate_color(root: tk.Tk, key, c0: str, c1: str, ms: int, target, done=None, ease=ease_calm) -> None:
    """Fondu c0 -> c1 ; target = widget (fond) ou callback(couleur)."""
    apply = target if callable(target) else (lambda c: target.configure(background=c))
    try:
        r0, r1 = _rgb(root, c0), _rgb(root, c1)
    except Exception:
        apply(c1)
        return
    animate(root, key, ms, lambda t: apply(lerp_hex(r0, r1, t)), done, ease)


def fade_in(top: tk.Toplevel) -> None:
    """Apparition d'une modale : alpha 0 -> 1 sur DUR ms (immédiat si « Réduire les animations »). N'active rien."""
    if reduce_motion():
        return
    try:
        top.attributes("-alpha", 0.0)
        animate(top, "fade_in", DUR, lambda t: top.attributes("-alpha", t),
                done=lambda: top.attributes("-alpha", 1.0))
    except tk.TclError:
        pass


def accent_rgb(root: tk.Misc) -> tuple:
    try:
        return _rgb(root, root.palette.accent)  # une seule couleur d'accent : celle du design system
    except Exception:
        return (0, 98, 204)


class Palette:
    """Tokens de la spec (attributs = clés de TOKENS) + quelques dérivés ; `dark` = apparence courante."""

    def __init__(self, root: tk.Misc) -> None:
        r, g, b = _rgb(root, sys_color(root, "systemTextBackgroundColor", "#ffffff"))
        forced = getattr(root, "theme_forced", None)  # réglage Thème : « light » / « dark » l'emporte sur le système
        self.dark = (forced == "dark") if forced else (r * 299 + g * 587 + b * 114) / 1000 < 128
        for k, v in TOKENS["dark" if self.dark else "light"].items():
            setattr(self, k, v)
        # Dérivés (états de lignes)
        self.open = mix(root, self.content, self.selection, 0.5)
        self.bar_hover = mix(root, self.bar, self.text, 0.05)  # survol sur surface bar (hover est calibré pour content)
        self.renamed = mix(root, self.content, self.success, 0.18 if self.dark else 0.12)
        # Alias des anciens noms (appelants historiques)
        self.alt, self.green, self.orange, self.red, self.link = (
            self.content, self.success, self.warning, self.error, self.accent)


# Faces dédiées (Tk n'a pas de graisse intermédiaire) : sondées dans tkfont.families(), sinon repli bold/normal
SEMIBOLD_FACES = ("SF Pro Text Semibold", "SF Pro Display Semibold", ".SF NS Text Semibold", "Inter Semi Bold", "Inter SemiBold")
MEDIUM_FACES = ("SF Pro Text Medium", "SF Pro Display Medium", ".SF NS Text Medium", "Inter Medium")


def _face(root: tk.Misc, default_family: str, names: tuple) -> str:
    """Première face de `names` réellement listée par Tk (un nom inconnu retombe silencieusement sur la police système)."""
    try:
        fams = {f.lower(): f for f in tkfont.families(root)}
    except tk.TclError:
        return ""
    return next((fams[n.lower()] for n in names if n.lower() in fams), "")


def _font(root: tk.Misc, name: str, **kw) -> tkfont.Font:
    try:
        f = tkfont.nametofont(name, root=root)
        f.configure(**kw)
        return f
    except tk.TclError:
        return tkfont.Font(root=root, name=name, **kw)


def setup_theme(root: tk.Tk) -> Palette:
    """Appelé une fois depuis MainApp.__init__ : polices, palette, styles ttk « Calm.* »."""
    for name in ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont", "TkCaptionFont"):
        try:
            tkfont.nametofont(name).configure(size=SIZE_BODY)
        except Exception:
            pass
    fam = tkfont.nametofont("TkDefaultFont").cget("family")
    try:
        families = {f.lower(): f for f in tkfont.families()}
    except Exception:
        families = {}
    semibold, medium = _face(root, fam, SEMIBOLD_FACES), _face(root, fam, MEDIUM_FACES)
    root.font_faces = {"semibold": semibold or "bold (repli)", "medium": medium or "normal (repli)"}
    sb = {"family": semibold, "weight": "normal"} if semibold else {"family": fam, "weight": "bold"}
    md = {"family": medium, "weight": "normal"} if medium else {"family": fam, "weight": "normal"}
    mono = next((families[f.lower()] for f in _MONO_FAMILIES if f.lower() in families), "Courier")
    root.font_title = _font(root, "CalmTitle", size=SIZE_TITLE, **sb)
    root.font_section = _font(root, "CalmSection", size=SIZE_SECTION, **sb)
    root.font_button = _font(root, "CalmButton", size=SIZE_BODY, **md)
    root.font_body = _font(root, "CalmBody", family=fam, size=SIZE_BODY)
    root.font_meta = _font(root, "CalmMeta", family=fam, size=SIZE_META)
    root.font_num = _font(root, "CalmNum", family=mono, size=SIZE_NUM)
    root.font_symbol = _font(root, "CalmSymbol", family=fam, size=SIZE_SYMBOL)
    root.font_heading = _font(root, "CalmHeading", size=SIZE_HEADER, **sb)
    root.font_window_title = _font(root, "CalmWindowTitle", size=SIZE_WINDOW_TITLE, **sb)
    # Alias (anciens noms)
    root.font_mono, root.font_small, root.font_bold, root.font_pill = (
        root.font_num, root.font_meta, root.font_section, root.font_button)

    root.palette = Palette(root)
    _configure_styles(root)
    root.configure(background=root.palette.bg)
    root.bind("<<ThemeChanged>>", lambda _e: apply_palette(root), add=True)
    return root.palette


def _configure_styles(root: tk.Tk) -> None:
    """Styles ttk « Calm.* » (re)colorés depuis la palette courante."""
    s, p = ttk.Style(root), root.palette
    for name, col in (("Toolbar", p.bar), ("Status", p.bar), ("Sidebar", p.bar), ("Content", p.content)):
        s.configure(f"Calm.{name}.TFrame", background=col)
    # Libellés : variante « content » (Calm.X.TLabel) et « bar » (Calm.Bar.X.TLabel)
    for surf, col in (("", p.content), ("Bar.", p.bar)):
        for name, font, fg in (("Title", root.font_title, p.text), ("Section", root.font_section, p.text),
                               ("Body", root.font_body, p.text), ("Meta", root.font_meta, p.secondary),
                               ("Num", root.font_num, p.secondary)):
            s.configure(f"Calm.{surf}{name}.TLabel", font=font, foreground=fg, background=col)
    s.configure("TCombobox", padding=CB_PAD)  # dropdowns plus hauts (Aqua dessine le champ à la hauteur du widget)
    s.configure("Calm.Symbol.TLabel", font=root.font_symbol, foreground=p.secondary, background=p.content)
    s.configure("Treeview", rowheight=int(getattr(root, "ROWH", ROW_HEIGHT)), background=p.content, fieldbackground=p.content,
                foreground=p.text, borderwidth=0, relief="flat")
    # Map réduite à « selected » : la map Aqua d'origine (états « background »/« !disabled ») écrasait les tags
    s.map("Treeview", background=[("selected", p.selection)], foreground=[("selected", p.text)])
    s.configure("Treeview.Heading", font=root.font_heading, foreground=p.secondary, background=p.content)
    # Noms utilisés par les modales (étape suivante)
    s.configure("Youpi.Heading.TLabel", font=root.font_section)
    s.configure("Youpi.Secondary.TLabel", font=root.font_meta, foreground=p.secondary)


_SURF = {"Toolbar": "bar", "Status": "bar", "Sidebar": "bar", "Content": "content"}


def app_of(w: tk.Misc) -> tk.Tk:
    """Fenêtre principale (porteuse de palette/polices), y compris depuis un Toplevel enfant."""
    r = w.winfo_toplevel()
    while not hasattr(r, "palette") and getattr(r, "master", None) is not None:
        r = r.master.winfo_toplevel()
    return r


def follow_palette(top: tk.Toplevel, extra=None) -> None:
    """Toplevel (Settings/Tags/Soulseek) : fond `content` + `extra()` rejoués à chaque <<PaletteChanged>> de l'app.
    Les make_* sont déjà recolorés par apply_palette ; seul ce qui est propre à la fenêtre passe par `extra`."""
    root = app_of(top)

    def recolor(_e=None) -> None:
        try:
            top.configure(background=root.palette.content)
            if extra:
                extra()
        except tk.TclError:
            pass

    fid = root.bind("<<PaletteChanged>>", recolor, add=True)

    def gone(e) -> None:
        if e.widget is top:
            try:
                root.unbind("<<PaletteChanged>>", fid)
            except tk.TclError:
                pass

    top.bind("<Destroy>", gone, add=True)
    recolor()


def apply_appearance(win: tk.Misc, theme: str | None = None) -> None:
    """Apparence native de `win` (wm attributes -appearance) d'après le réglage Thème ; à appeler à la création
    de chaque Toplevel de l'app. Valeurs Tk 9 : light | dark | auto."""
    theme = theme or getattr(app_of(win), "theme_pref", "system")
    try:
        win.tk.call("wm", "attributes", win.winfo_toplevel()._w, "-appearance", theme if theme in ("light", "dark") else "auto")
    except tk.TclError:
        pass


def set_theme(root: tk.Tk, theme: str) -> None:
    """Applique le thème (system|light|dark) : fenêtre principale + Toplevels existants, puis recalcul de la palette."""
    root.theme_pref = theme if theme in ("system", "light", "dark") else "system"
    root.theme_forced = None if root.theme_pref == "system" else root.theme_pref
    apply_appearance(root)
    stack = list(root.winfo_children())
    while stack:
        w = stack.pop()
        if isinstance(w, tk.Toplevel):
            apply_appearance(w)
        stack.extend(w.winfo_children())
    root.update_idletasks()
    apply_palette(root)


def make_surface(parent: tk.Misc, kind: str, **kw) -> tk.Frame:
    """Conteneur coloré (Toolbar/Status/Sidebar = bar, Content = content). Limite Aqua : ttk.Frame ignore
    la couleur de fond du style -> tk.Frame recoloré par apply_palette (les styles Calm.*.TFrame restent déclarés)."""
    root, role = app_of(parent), _SURF[kind]
    f = tk.Frame(parent, background=getattr(root.palette, role), bd=0, highlightthickness=0, **kw)
    root.__dict__.setdefault("_surfaces", []).append((f, role))
    return f


def make_label(parent: tk.Misc, text: str, font: str = "body", fg: str = "text", bg: str = "content", **kw) -> tk.Label:
    """Libellé (font = title|section|body|meta|num|symbol ; fg/bg = rôles de palette). tk.Label : aqua ignore le
    fond des ttk.Label. Recoloré par apply_palette."""
    root = app_of(parent)
    lb = tk.Label(parent, text=text, font=getattr(root, f"font_{font}"), foreground=getattr(root.palette, fg),
                  background=getattr(root.palette, bg), bd=0, highlightthickness=0, padx=0, pady=0, **kw)
    root.__dict__.setdefault("_labels", []).append((lb, fg, bg))
    return lb


def make_hairline(parent: tk.Misc, vertical: bool = False) -> tk.Frame:
    """Filet 1 px (un tk.Frame coloré : aqua ignore la couleur des TSeparator), recoloré par apply_palette."""
    root = app_of(parent)
    kw = {"width": 1} if vertical else {"height": 1}
    f = tk.Frame(parent, background=root.palette.hairline, bd=0, highlightthickness=0, **kw)
    root.__dict__.setdefault("_hairlines", []).append(f)
    return f


def apply_palette(root: tk.Tk) -> None:
    """Recalcule la palette et réapplique les couleurs sur tous les widgets concernés."""
    try:
        root.palette = Palette(root)
        _configure_styles(root)
        root.configure(background=root.palette.bg)
    except Exception:
        return
    p = root.palette
    for lst, fn in (("_labels", lambda w: w[0].configure(foreground=getattr(p, w[1]), background=getattr(p, w[2]))),
                    ("_surfaces", lambda w: w[0].configure(background=getattr(p, w[1]))),
                    ("_hairlines", lambda w: w.configure(background=p.hairline)),
                    ("_static_pills", lambda w: w.recolor())):
        for w in list(root.__dict__.get(lst, ())):
            try:
                fn(w)
            except tk.TclError:  # widget détruit
                root.__dict__[lst].remove(w)
    tree = getattr(root, "tree", None)
    if tree is not None:
        style_tree_tags(root, tree)
    for name in ("actions", "id3", "slsk", "finder"):  # pastilles de ligne
        ov = getattr(root, name, None)
        if ov is not None and hasattr(ov, "recolor"):
            ov.recolor()
    for name, fn in (("progress", "repaint"), ("_recolor_indicators", None), ("_recolor_extra", None)):
        obj = getattr(root, name, None)
        if obj is not None:
            try:
                getattr(obj, fn)() if fn else obj()
            except Exception:
                pass
    log_text = getattr(root, "log_text", None)
    if log_text is not None:
        style_log_tags(root, log_text)
    root.event_generate("<<PaletteChanged>>")  # étape suivante : sidebar/modales peuvent s'y abonner


def style_tree_tags(root: tk.Tk, tree: ttk.Treeview) -> None:
    """Tags de ligne. CAUSE du « foreground ignoré » : constaté : un tag d'état (même créé avant) l'emportait sur `missing` ; les tags d'état
    (even/odd/hover…) posaient un foreground et écrasaient `missing`. Les tags d'état ne portent donc que le FOND ;
    la couleur du texte vient du style (text, lignes possédées) ou du tag `missing` (seul à définir un foreground)."""
    p = root.palette
    for t, bg in (("even", p.content), ("odd", p.content), ("openblue", p.open), ("renamed", p.renamed),
                  ("hover", p.hover), ("hover_out", p.hover), ("flash", p.renamed)):
        tree.tag_configure(t, background=bg, foreground="")
    tree.tag_configure("track", font=root.font_num)
    tree.tag_configure("missing", foreground=p.tertiary)  # release / piste absente : atténuée
    tree.tag_configure("missing_sel", foreground=p.secondary)  # même ligne sélectionnée : tertiary/selection ≈ 2.8:1, secondary ≥ 4.5:1


ROW_TAGS = ("missing", "even", "odd", "openblue", "renamed", "hover", "hover_out", "flash")  # ordre de priorité


def row_bg(root: tk.Tk, tree: ttk.Treeview, iid: str, skip: tuple = ()) -> str:
    """Couleur de fond effective d'une ligne (tag d'état le plus prioritaire, sélection comprise)."""
    p = root.palette
    try:
        if iid in tree.selection():
            return p.selection
        tags = tree.item(iid, "tags")
        for t in reversed(ROW_TAGS):
            if t in tags and t not in skip:
                bg = str(tree.tag_configure(t, "background"))
                if bg:  # « missing » ne définit que le texte
                    return bg
    except Exception:
        pass
    return p.content


def style_log_tags(root: tk.Tk, text: tk.Text) -> None:
    p = root.palette
    try:
        text.configure(background=p.content, foreground=p.text, insertbackground=p.text,
                       font=root.font_num, relief="flat", highlightthickness=0, borderwidth=0)
    except Exception:
        pass
    text.tag_configure("LEVEL_INFO", foreground=p.accent)
    text.tag_configure("LEVEL_WARNING", foreground=p.warning)
    text.tag_configure("LEVEL_ERROR", foreground=p.error, underline=1)
    text.tag_configure("DIM", foreground=p.tertiary)
