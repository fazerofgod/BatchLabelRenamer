from __future__ import annotations
import time
import tkinter as tk

from .theming import BTN_H, BTN_H_PRIMARY, BTN_H_ROW, BTN_PADX, DUR, RADIUS, animate, app_of, cancel_animation, mix, reduce_motion

VARIANTS = ("primary", "secondary", "plain", "icon", "tint")
# Ancien « ton » -> rôle de couleur du texte (l'état s'exprime par le texte, jamais par un fond plein)
ROLE = {"success": "success", "wait": "warning", "warning": "warning", "error": "error", "accent": "accent",
        "neutral": "secondary"}


class Pill(tk.Canvas):
    """Bouton arrondi (rayon 8, padding 10, police medium). Variantes : primary (fond accent_fill, texte blanc, 36 px),
    secondary (fond content + contour border, 36 px), icon (carré 36, transparent + contour border, pictogramme `icon`),
    tint (fond tint, texte tint_fg semi-gras, 26 px), plain (sans fond, texte accent, 26 px). Survol : fondu 150 ms ;
    appui : contenu décalé de 1 px, fond pressed ; focus clavier : anneau accent 2 px ; Espace/Entrée activent.
    `surface` = rôle de palette du fond parent (bar/bg/content) pour une pastille statique recolorée par apply_palette ;
    None = pastille de ligne (le fond est posé par set_bg d'après la ligne)."""
    R = RADIUS
    H = BTN_H_ROW  # hauteur des pilules de ligne (overlays du Treeview)
    HEIGHTS = {"primary": BTN_H_PRIMARY, "secondary": BTN_H, "icon": BTN_H, "plain": BTN_H_ROW, "tint": BTN_H_ROW}
    LEVEL = {"rest": 0.0, "hover": 1.0, "press": 1.6}
    CHEV = 16  # largeur de la zone chevron d'un split button (menu)

    def __init__(self, master, text: str, variant: str, command, tooltip: str = "", surface: str | None = None, role: str | None = None,
                 icon: str | None = None) -> None:
        self.icon = icon  # « folder » | « copy » | « external » | « refresh » : bouton icône (tooltip = libellé accessible)
        self.variant = variant if variant in VARIANTS else "secondary"  # anciens tons (accent/neutral/pacific)
        self.h = self.HEIGHTS[self.variant]
        super().__init__(master, height=self.h, highlightthickness=0, bd=0, cursor="pointinghand", takefocus=1)
        self.app = app_of(master)
        self.text, self.command, self.tooltip = text, command, tooltip
        self.state_name, self.row, self.full = "rest", "", False
        self.surface = surface
        self.bg = getattr(self.app.palette, surface or "content")
        if surface:
            self.app.__dict__.setdefault("_static_pills", []).append(self)
        self.base = {"primary": "white", "plain": "accent", "icon": "secondary", "tint": "tint_fg"}.get(self.variant, "text")
        self.role = role or self.base
        self._lvl, self._press, self._focus, self._dots, self._tip = 0.0, False, False, 0, None
        self._fg = self._role_color(self.role)
        self.swap: tuple | None = None  # (libellé, rôle) affiché au survol d'un badge « success » (ex. « Retirer »)
        self.menu = None  # split button : callable(event) appelé par un clic sur le chevron (état « rest » seulement)
        self.configure(background=self.bg, width=self._natural_width(text))
        self.bind("<Configure>", lambda _e: self._paint())
        self.bind("<Enter>", lambda _e: (self._fade_level("hover"), self._tip_later()))
        self.bind("<Leave>", lambda _e: (self._press_off(), self._fade_level("rest"), self._tip_hide()))
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<FocusIn>", lambda _e: self._set_focus(True))
        self.bind("<FocusOut>", lambda _e: self._set_focus(False))
        self.bind("<space>", lambda _e: self._fire())
        self.bind("<Return>", lambda _e: self._fire())

    # --- API
    def _natural_width(self, text: str) -> int:
        if self.variant == "icon":
            return self.h
        return self.h + 4 if self.icon else self.text_width(self.app, text)

    @staticmethod
    def text_width(app, text: str) -> int:
        return int(app.font_button.measure(text)) + 2 * BTN_PADX

    def set_bg(self, color: str) -> None:
        if color != self.bg:
            self.bg = color
            self.configure(background=color)
            self._paint()

    def set_look(self, text: str | None = None, tone: str | None = None, state: str | None = None, full: bool | None = None) -> None:
        """Libellé / couleur du texte (fondu 180 ms) / état. `full` = mise en avant (texte accent), jamais un fond plein."""
        if text is not None and text != self.text:
            self.text = text
            if self.surface:  # pastille statique : largeur naturelle
                self.configure(width=self._natural_width(text))
        if state is not None:
            self.state_name = state
            self._dots_stop()
            if state == "busy":
                self._dots_tick()
        if full is not None:
            self.full = full
        role = ROLE.get(tone, self.base) if tone is not None else self.role
        if self.variant == "tint" and role == "secondary":  # repos neutre : texte tint_fg
            role = self.base
        if tone is not None and self.full and role in ("text", "secondary"):
            role = "accent"
        if tone is None and full is not None:
            role = "accent" if full else self.base
        if role != self.role and self.variant != "primary":
            f0, self.role = self._fg, role
            f1 = self._role_color(role)
            animate(self, "tone", DUR, lambda t: (setattr(self, "_fg", mix(self, f0, f1, t)), self._paint()))
        self._paint()

    def recolor(self) -> None:
        """Après un changement d'apparence."""
        if self.surface:
            self.bg = getattr(self.app.palette, self.surface)
            self.configure(background=self.bg)
        self._fg = self._role_color(self.role)
        self._paint()

    # --- interne
    def _role_color(self, role: str) -> str:
        return "#FFFFFF" if role == "white" else getattr(self.app.palette, role)

    def _fade_level(self, name: str) -> None:
        v0, v1 = self._lvl, self.LEVEL[name]
        animate(self, "lvl", 150, lambda t: (setattr(self, "_lvl", v0 + (v1 - v0) * t), self._paint()))

    def _set_focus(self, on: bool) -> None:
        self._focus = on
        self._paint()

    def _fill(self) -> str:
        p = self.app.palette
        if self._badge():  # pilule ok_bg (err_bg au survol « Retirer »)
            return p.err_bg if self._lvl >= 0.5 else p.ok_bg
        lv = min(1.0, self._lvl)
        if self.variant == "primary":
            return mix(self, p.accent_fill, p.accent_strong, lv)
        if self.variant == "tint":
            return mix(self, p.tint, p.tint_fg, 0.10 * lv)
        if self.variant in ("secondary", "icon"):  # content (ou fond de surface pour icon) -> hover -> pressed
            base = p.content if self.variant == "secondary" else self.bg
            return mix(self, mix(self, base, p.hover, lv), p.pressed, max(0.0, (self._lvl - 1.0) / 0.6))
        return mix(self, self.bg, p.text, 0.05 * lv)

    def _split(self) -> bool:
        return self.menu is not None and self.state_name == "rest"

    def _badge(self) -> bool:
        return self.swap is not None and self.state_name == "success"

    def _paint(self) -> None:
        w = self.winfo_width()
        if w < 4:
            return
        self.delete("all")
        pr = 1 if self._press else 0  # compression ≈ scale 0.98
        x0, y0, x1, y1, r = pr, pr, w - 1 - pr, self.h - 1 - pr, self.R
        pts = [x0 + r, y0, x1 - r, y0, x1, y0, x1, y0 + r, x1, y1 - r, x1, y1, x1 - r, y1,
               x0 + r, y1, x0, y1, x0, y1 - r, x0, y0 + r, x0, y0]
        fill = self._fill()
        edge = self.app.palette.border if self.variant in ("secondary", "icon") and not self._badge() else fill
        self.create_polygon(pts, smooth=True, fill=fill, outline=edge)
        if self._focus:
            ring = [c + d for c, d in zip(pts, [1, 1, -1, 1, -1, 1, -1, 1, -1, -1, -1, -1, -1, -1,
                                                 1, -1, 1, -1, 1, -1, 1, 1, 1, 1])]
            self.create_polygon(ring, smooth=True, fill="", outline=self.app.palette.accent, width=2)
        label = self.text
        if self.state_name == "busy":
            label = ("●●●" if reduce_motion() else ["●○○", "○●○", "○○●"][self._dots % 3])
        fg = self._fg
        if self._badge():
            hot = self._lvl >= 0.5
            label, fg = (self.swap[0] if hot else label), (self.app.palette.err_fg if hot else self.app.palette.ok_fg)
        elif self.variant == "plain" and self.role == "secondary":  # pastille discrète : le texte se renforce au survol
            fg = mix(self, fg, self.app.palette.text, min(1.0, self._lvl))
        if self.icon and self.state_name != "busy":
            self._draw_icon(w // 2 + pr, self.h // 2 + pr, fg)
            return
        if self._split():  # libellé à gauche, filet puis chevron à droite
            cx = w - self.CHEV
            self.create_line(cx, y0 + 5, cx, y1 - 5, fill=mix(self, fill, fg, 0.35))
            self.create_text(cx + self.CHEV // 2, self.h // 2 + pr, text="▾", fill=fg, font=self.app.font_button)
            self.create_text(cx // 2, self.h // 2 + pr, text=label, fill=fg, font=self.app.font_button)
            return
        font = self.app.font_button  # même graisse partout : la largeur est mesurée avec font_button
        self.create_text(w // 2, self.h // 2 + pr, text=label, fill=fg, font=font)

    def _draw_icon(self, cx: int, cy: int, fg: str) -> None:
        """Pictogrammes au trait (14 px, ~19 px pour la variante icon), couleur = texte de la pastille."""
        k, lw = (1.35, 1.6) if self.variant == "icon" else (1.0, 1.4)

        def pts(*xy):  # décalages -> coordonnées absolues mises à l'échelle
            return [(cx if i % 2 == 0 else cy) + v * k for i, v in enumerate(xy)]

        if self.icon == "folder":  # dossier à onglet
            self.create_line(*pts(-7, 5, -7, -5, -2, -5, 0, -3, 7, -3, 7, 5, -7, 5), fill=fg, width=lw, joinstyle="round")
            self.create_line(*pts(-7, -1, 7, -1), fill=fg, width=lw)
        elif self.icon == "copy":  # deux feuilles décalées
            self.create_rectangle(*pts(-6, -3, 3, 6), outline=fg, width=lw)
            self.create_line(*pts(-3, -6, 6, -6, 6, 3), fill=fg, width=lw)
        elif self.icon == "external":  # flèche sortante ↗ dans un cadre ouvert
            self.create_line(*pts(1, -6, -6, -6, -6, 6, 6, 6, 6, -1), fill=fg, width=lw)
            self.create_line(*pts(-1, 1, 6, -6), fill=fg, width=lw)
            self.create_line(*pts(2, -6, 6, -6, 6, -2), fill=fg, width=lw)
        elif self.icon == "refresh":  # flèche circulaire ↻ : arc de 270° + pointe à l'extrémité
            self.create_arc(*pts(-6, -6, 6, 6), start=45, extent=270, style="arc", outline=fg, width=lw)
            self.create_line(*pts(1, 3, 5, 3, 5, -1), fill=fg, width=lw, joinstyle="round")
        else:
            self.create_text(cx, cy, text=self.text, fill=fg, font=self.app.font_button)

    def _press_off(self) -> None:
        if self._press:
            self._press = False
            self._paint()

    def _on_press(self, _e) -> None:
        self._press = True
        self._tip_hide()
        self._fade_level("press")
        self._paint()

    def _on_release(self, e) -> None:
        was, self._press = self._press, False
        self._fade_level("hover")
        self._paint()
        inside = 0 <= e.x < self.winfo_width() and 0 <= e.y < self.winfo_height()
        if was and inside:
            if self._split() and e.x >= self.winfo_width() - self.CHEV:
                self.menu(e)
            else:
                self._fire()

    def _fire(self) -> None:
        if self.state_name != "busy":
            self.command()

    def _dots_tick(self) -> None:
        if self.state_name != "busy":
            return
        self._dots += 1
        self._paint()
        self._dots_job = self.after(260, self._dots_tick)  # borné à l'état « busy »

    def _dots_stop(self) -> None:
        job = getattr(self, "_dots_job", None)
        if job:
            self.after_cancel(job)
            self._dots_job = None

    # info-bulle simple (Toplevel sans bordure après 600 ms de survol, seulement si l'app est active)
    def _tip_later(self) -> None:
        if self.tooltip:
            self._tip_job = self.after(600, self._tip_show)

    def _tip_show(self) -> None:
        if self._tip or not self.tooltip or self.focus_displayof() is None:  # app inactive : ne rien créer
            return
        tip = self._tip = tk.Toplevel(self)
        tip.wm_overrideredirect(True)
        tk.Label(tip, text=self.tooltip, font=self.app.font_meta, padx=6, pady=2, bd=1, relief="solid").pack()
        tip.wm_geometry(f"+{self.winfo_rootx()}+{self.winfo_rooty() + self.h + 4}")

    def _tip_hide(self) -> None:
        job = getattr(self, "_tip_job", None)
        if job:
            self.after_cancel(job)
            self._tip_job = None
        if self._tip:
            self._tip.destroy()
            self._tip = None

    def destroy(self) -> None:
        self._dots_stop()
        self._tip_hide()
        for k in ("tone", "lvl"):
            cancel_animation(self, k)
        super().destroy()


class LabelPicker(tk.Canvas):
    """Sélecteur de label (modèle Pill) : image 36×36 (ou placeholder initiale), nom (title), URL Discogs (meta, secondaire,
    tronquée) et chevron ▾. Survol/appui comme Pill ; un clic appelle command(self) (l'appelant poste le menu sous le widget)."""
    H, IMG, LEVEL = 52, 36, Pill.LEVEL

    def __init__(self, master, command, surface: str = "bar") -> None:
        super().__init__(master, height=self.H, highlightthickness=0, bd=0, cursor="pointinghand", takefocus=1)
        self.app = app_of(master)
        self.command, self.surface = command, surface
        self.bg = getattr(self.app.palette, surface)
        self.configure(background=self.bg)
        self.app.__dict__.setdefault("_static_pills", []).append(self)
        self.name, self.url, self.photo, self.initial = "Aucun label", "", None, "?"
        self._lvl, self._press, self._focus = 0.0, False, False
        self.bind("<Configure>", lambda _e: self._paint())
        self.bind("<Enter>", lambda _e: self._fade("hover"))
        self.bind("<Leave>", lambda _e: (self._set_press(False), self._fade("rest")))
        self.bind("<ButtonPress-1>", lambda _e: (self._set_press(True), self._fade("press")))
        self.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<FocusIn>", lambda _e: self._set_focus(True))
        self.bind("<FocusOut>", lambda _e: self._set_focus(False))
        self.bind("<space>", lambda _e: self.command(self))
        self.bind("<Return>", lambda _e: self.command(self))

    def set_content(self, name: str, url: str, photo=None, initial: str = "?") -> None:
        self.name, self.url, self.photo, self.initial = name, url, photo, initial
        self._paint()

    def recolor(self) -> None:
        self.bg = getattr(self.app.palette, self.surface)
        self.configure(background=self.bg)
        self._paint()

    def _fade(self, name: str) -> None:
        v0, v1 = self._lvl, self.LEVEL[name]
        animate(self, "lvl", 150, lambda t: (setattr(self, "_lvl", v0 + (v1 - v0) * t), self._paint()))

    def _set_press(self, on: bool) -> None:
        if self._press != on:
            self._press = on
            self._paint()

    def _set_focus(self, on: bool) -> None:
        self._focus = on
        self._paint()

    def _on_release(self, e) -> None:
        was, self._press = self._press, False
        self._fade("hover")
        self._paint()
        if was and 0 <= e.x < self.winfo_width() and 0 <= e.y < self.winfo_height():
            if self.photo is not None and e.x < 8 + 1 + self.IMG:  # clic sur l'image → aperçu en grand
                self.app._show_label_image(self.url)
            else:
                self.command(self)

    def _round_rect(self, x0, y0, x1, y1, r, fill) -> None:
        self.create_polygon([x0 + r, y0, x1 - r, y0, x1, y0, x1, y0 + r, x1, y1 - r, x1, y1, x1 - r, y1,
                             x0 + r, y1, x0, y1, x0, y1 - r, x0, y0 + r, x0, y0], smooth=True, fill=fill, outline=fill)

    def _paint(self) -> None:
        w = self.winfo_width()
        if w < 4:
            return
        from .filters import truncate_text  # import tardif : filters importe widgets
        lt, lm = self.app.font_title.metrics("linespace"), self.app.font_meta.metrics("linespace")
        h = max(LabelPicker.H, lt + lm + 14)  # « Taille du texte » : la carte grandit avec les polices
        if h != self.H:
            self.H = h
            self.configure(height=h)
        p, r, pr = self.app.palette, Pill.R, 1 if self._press else 0
        x0, y0, x1, y1 = pr, pr, w - 1 - pr, self.H - 1 - pr
        pts = [x0 + r, y0, x1 - r, y0, x1, y0, x1, y0 + r, x1, y1 - r, x1, y1, x1 - r, y1,
               x0 + r, y1, x0, y1, x0, y1 - r, x0, y0 + r, x0, y0]
        fill = mix(self, p.content, p.hover, min(1.0, self._lvl))
        self.delete("all")
        self.create_polygon(pts, smooth=True, fill=fill, outline=p.border)
        if self._focus:
            ring = [c + d for c, d in zip(pts, [1, 1, -1, 1, -1, 1, -1, 1, -1, -1, -1, -1, -1, -1,
                                                 1, -1, 1, -1, 1, -1, 1, 1, 1, 1])]
            self.create_polygon(ring, smooth=True, fill="", outline=p.accent, width=2)
        ix, cy, s = 8 + pr, self.H // 2 + pr, self.IMG
        if self.photo is not None:
            self.create_image(ix, cy - s // 2, image=self.photo, anchor="nw")
        else:  # placeholder : carré neutre + initiale
            self._round_rect(ix, cy - s // 2, ix + s, cy + s // 2, 8, p.selection)
            self.create_text(ix + s // 2, cy, text=self.initial, fill=p.accent_text, font=self.app.font_title)
        tx, chev = ix + s + 10, 22
        room = max(0, w - tx - chev - 8)
        top = (self.H - lt - lm - 2) // 2 + pr
        self.create_text(tx, top + lt // 2, text=truncate_text(self.name, room, self.app.font_title.measure), anchor="w",
                         fill=p.text, font=self.app.font_title)
        self.create_text(tx, top + lt + 2 + lm // 2, text=truncate_text(self.url or "Choisissez ou ajoutez un label", room, self.app.font_meta.measure),
                         anchor="w", fill=p.secondary, font=self.app.font_meta)
        self.create_text(w - chev // 2 - 6, cy, text="▾", fill=p.secondary, font=self.app.font_button)

    def destroy(self) -> None:
        cancel_animation(self, "lvl")
        super().destroy()


class ProgressLine(tk.Canvas):
    """Barre de progression fine (2 px, accent). Déterminée si set_value(0..100), sinon segment glissant.
    N'anime que tant que set_busy(True) ; statique si « Réduire les animations ». Place toujours réservée."""
    H, SEG, LOOP = 2, 0.25, 1.4  # hauteur, largeur du segment (part), secondes par passage

    def __init__(self, master, surface: str = "content") -> None:
        super().__init__(master, height=self.H, highlightthickness=0, bd=0)
        self.app, self.surface = master.winfo_toplevel(), surface
        self.busy, self.value, self._job, self._t0 = False, None, None, 0.0
        self.bind("<Configure>", lambda _e: self.repaint())

    def repaint(self) -> None:
        p, w = self.app.palette, self.winfo_width()
        self.configure(background=getattr(p, self.surface))
        self.delete("all")
        if not self.busy or w < 4:
            return
        if self.value is not None:
            self.create_rectangle(0, 0, w * self.value / 100, self.H, fill=p.accent, width=0)
        elif reduce_motion():
            self.create_rectangle(0, 0, w, self.H, fill=mix(self, getattr(p, self.surface), p.accent, 0.5), width=0)
        else:
            ph = ((time.monotonic() - self._t0) / self.LOOP) % 1.0
            seg = w * self.SEG
            x = -seg + ph * (w + seg)
            self.create_rectangle(max(0, x), 0, min(w, x + seg), self.H, fill=p.accent, width=0)

    def set_value(self, value: float | None) -> None:
        self.value = None if value is None else max(0, min(100, value))
        self._sync()

    def set_busy(self, busy: bool) -> None:
        if busy and not self.busy:
            self._t0 = time.monotonic()
        self.busy = busy
        self._sync()

    def _sync(self) -> None:
        if self._job:
            self.after_cancel(self._job)
            self._job = None
        self.repaint()
        if self.busy and self.value is None and not reduce_motion():
            self._job = self.after(33, self._sync)  # tant que busy et indéterminée seulement

    def destroy(self) -> None:
        if self._job:
            self.after_cancel(self._job)
        super().destroy()


# --- Molette : jamais sur une Combobox fermée ; transférée au Treeview pour ses overlays / pastilles de ligne ---
def forwards_to_tree(widget, tree) -> bool:
    """Vrai si `widget` est un overlay posé directement sur `tree` (son défilement doit alors suivre le tree)."""
    try:
        return widget.winfo_parent() == str(tree)
    except Exception:
        return False


def install_wheel_guard(app) -> None:
    """Remplace les bindings de classe TCombobox (molette = changement de valeur + <<ComboboxSelected>> en Tk 9.1)
    par un transfert au Treeview (overlays) ou un simple « break » ; les Pill de ligne (Canvas sur le tree) défilent aussi."""
    tree = app.tree

    def scroll(e, axis: str, factor: float) -> None:
        app.tk.call("tk::MouseWheel", str(tree), axis, e.delta, factor)

    def touchpad(e) -> None:
        if e.serial % 5:  # événements ~60/s : un sur cinq (comme ttk/utils.tcl)
            return
        dx, dy = (int(v) for v in app.tk.splitlist(app.tk.call("tk::PreciseScrollDeltas", e.delta)))
        if dy:
            tree.yview_scroll(-dy, "units")
        if dx:
            tree.xview_scroll(-dx, "units")

    def make(handler, *args):
        def cb(e):
            if forwards_to_tree(e.widget, tree):
                handler(e, *args)
            elif e.widget.winfo_class() == "Canvas":
                return None  # Canvas hors tree : comportement par défaut
            return "break"
        return cb

    seqs = {"<MouseWheel>": (scroll, "y", -40.0), "<Option-MouseWheel>": (scroll, "y", -12.0),
            "<Shift-MouseWheel>": (scroll, "x", -40.0), "<Shift-Option-MouseWheel>": (scroll, "x", -12.0)}
    for seq, (fn, *a) in seqs.items():
        app.bind_class("TCombobox", seq, make(fn, *a))
        app.bind_class("Canvas", seq, make(fn, *a))
    app.bind_class("TCombobox", "<TouchpadScroll>", make(touchpad))
    app.bind_class("Canvas", "<TouchpadScroll>", make(touchpad))



def show_image(app, data: bytes, title: str = "", better=None) -> None:
    """Aperçu en grand dans la fenêtre (calque plein cadre, jamais masqué par une autre fenêtre) : clic ou Échap ferme.
    `better()` (appelé dans un thread) peut renvoyer les octets d'une version plus grande, affichée dès son arrivée."""
    import threading
    from io import BytesIO
    from PIL import Image, ImageTk

    def decode(b):
        try:
            im = Image.open(BytesIO(b)).convert("RGBA")
            im.thumbnail((app.winfo_screenwidth(), app.winfo_screenheight()), Image.LANCZOS)  # borne le coût des fichiers énormes
            return im
        except Exception:  # noqa: BLE001 - image illisible
            return None

    im = decode(data) if data else None
    if im is None and better is None:
        return
    old = getattr(app, "_image_viewer", None)
    if old is not None and old.winfo_exists():
        old.destroy()  # remplacé : la liaison Échap est reposée plus bas
    p = app.palette
    ov = app._image_viewer = tk.Frame(app, background=p.content, cursor="pointinghand")
    ov.place(x=0, y=0, relwidth=1, relheight=1)
    ov.lift()
    cap = tk.Label(ov, text=title, background=p.content, foreground=p.text, font=app.font_title)
    cap.pack(side="top", pady=(16, 8))
    hint = tk.Label(ov, text="Clic ou Échap pour fermer", background=p.content, foreground=p.secondary, font=app.font_meta)
    hint.pack(side="bottom", pady=(8, 14))
    pic = tk.Label(ov, text="Chargement…", background=p.content, foreground=p.secondary, font=app.font_meta, bd=0)
    pic.pack(expand=True)
    state = {"im": im, "size": None}

    def fit(_e=None) -> None:
        im = state["im"]
        if im is None or not ov.winfo_exists() or ov.winfo_width() < 2:  # pas encore placé : <Configure> rappellera
            return
        bw = max(64, ov.winfo_width() - 64)
        bh = max(64, ov.winfo_height() - cap.winfo_reqheight() - hint.winfo_reqheight() - 64)
        k = min(bw / im.width, bh / im.height, max(1.0, 400 / max(im.width, im.height)))  # grandes : réduites seulement
        size = (max(1, round(im.width * k)), max(1, round(im.height * k)))
        if size != state["size"]:
            state["size"] = size
            ov.photo = ImageTk.PhotoImage(im if size == im.size else im.resize(size, Image.LANCZOS))
            pic.configure(image=ov.photo, text="")

    def close(_e=None) -> str:
        if ov.winfo_exists():
            ov.destroy()
            app.unbind("<Escape>")
        return "break"

    for w in (ov, cap, hint, pic):
        w.bind("<Button-1>", close)
    app.bind("<Escape>", close)  # sur la fenêtre : Échap marche quel que soit le widget qui a le focus
    ov.bind("<Configure>", fit)
    ov.focus_set()
    if better is not None:
        def upgrade(b) -> None:
            big = decode(b)
            cur = state["im"]
            if big is not None and ov.winfo_exists() and (cur is None or big.width * big.height > cur.width * cur.height):
                state["im"], state["size"] = big, None
                fit()

        def work() -> None:
            try:
                b = better()
            except Exception:  # noqa: BLE001 - réseau : on garde la vignette
                b = None
            if b:
                app.after(0, lambda: upgrade(b))
            elif state["im"] is None:
                app.after(0, lambda: ov.winfo_exists() and pic.configure(text="Image indisponible"))
        threading.Thread(target=work, daemon=True).start()
