from __future__ import annotations

"""Barre latérale « Mes labels » (Linear/Raycast) : labels gérés, dans l'ordre manuel de mem.recent_labels (le même que le menu du
sélecteur de label). Liste défilante (Canvas + yview, sans scrollbar), image du label, « ⋯ » (menu : renommer, supprimer, ordre)
= clic droit / Ctrl-clic, Delete/BackSpace (suppression confirmée), entrée Settings en pied."""

import re
import tkinter as tk
import webbrowser
from urllib.parse import unquote

from .widgets import Pill
from .theming import (DUR, RADIUS, SIDEBAR_GAP, SIDEBAR_ROW, SIDEBAR_W, SP1, SP2, SP3, animate, animate_color,
                      cancel_animation, ease_calm, make_hairline, make_label, make_surface)

WIDTH, ROW_H, R, GAP = SIDEBAR_W, SIDEBAR_ROW, RADIUS, SIDEBAR_GAP
CLOSE_W = ROW_H - SP1  # zone réservée au « ⋯ » (à droite de la ligne)


def label_name(url: str) -> str:
    """« …/label/6702-Royal-Fluo » -> « Royal Fluo » ; sinon l'URL telle quelle."""
    m = re.search(r"/label/(?:\d+-)?([^/?#]+)", unquote(url or ""))
    return m.group(1).replace("-", " ").replace("_", " ").strip() if m else (url or "")


def _round_rect(cv: tk.Canvas, w: int, h: int, r: int, **kw) -> None:
    x0, y0, x1, y1 = 0, 0, w - 1, h - 1
    pts = [x0 + r, y0, x1 - r, y0, x1, y0, x1, y0 + r, x1, y1 - r, x1, y1, x1 - r, y1,
           x0 + r, y1, x0, y1, x0, y1 - r, x0, y0 + r, x0, y0]
    cv.create_polygon(pts, smooth=True, **kw)


class RecentSidebar:
    def __init__(self, app: tk.Tk, parent: tk.Misc, before: tk.Misc) -> None:
        self.app, self.parent, self.before = app, parent, before
        self.open = True
        self.rows: list[dict] = []
        self.frame = make_surface(parent, "Sidebar", width=WIDTH)
        self.frame.pack(side="left", fill="y", before=before)
        self.frame.pack_propagate(False)
        make_hairline(self.frame, vertical=True).pack(side="right", fill="y")
        inner = make_surface(self.frame, "Sidebar")
        inner.pack(side="left", fill="both", expand=True)

        # Pied : Settings (packé AVANT la liste pour rester visible), filet au-dessus
        self.foot = tk.Canvas(inner, height=ROW_H, highlightthickness=0, bd=0, takefocus=1, cursor="pointinghand",
                              background=app.palette.bar)
        self.foot.pack(side="bottom", fill="x", padx=SP3, pady=SP2)
        make_hairline(inner).pack(side="bottom", fill="x")
        self.foot_row = {"cv": self.foot, "hov": False, "fill": app.palette.bar, "focus": False}
        for seq, fn in (("<Configure>", lambda _e: self._paint_foot()),
                        ("<Enter>", lambda _e: self._set_foot(hov=True)), ("<Leave>", lambda _e: self._set_foot(hov=False)),
                        ("<ButtonRelease-1>", lambda e: self._open_settings() if 0 <= e.x < self.foot.winfo_width() else None),
                        ("<FocusIn>", lambda _e: self._set_foot(focus=True)), ("<FocusOut>", lambda _e: self._set_foot(focus=False)),
                        ("<Return>", lambda _e: self._open_settings()), ("<space>", lambda _e: self._open_settings())):
            self.foot.bind(seq, fn)

        # En-tête : titre à gauche, nombre d'éléments à droite
        head = make_surface(inner, "Sidebar")
        head.pack(side="top", fill="x", padx=(SP3 + SP3, SP3), pady=(SP3, SP2))
        make_label(head, "Mes labels", "heading", "tertiary", "bar", anchor="w").pack(side="left")
        self.btn_add = Pill(head, "+", "plain", app._open_new_label, "Nouveau label (⌘N)", surface="bar", role="secondary")
        self.btn_add.pack(side="right")
        self.count = make_label(head, "", "num", "tertiary", "bar")
        self.count.pack(side="right", padx=(0, SP1))

        # Liste défilante : Canvas + yview (sans scrollbar visible)
        self.scroll = tk.Canvas(inner, highlightthickness=0, bd=0, background=app.palette.bar, yscrollincrement=ROW_H + GAP)
        self.scroll.pack(side="top", fill="both", expand=True, padx=SP3)
        self.box = make_surface(self.scroll, "Sidebar")
        self._win = self.scroll.create_window(0, 0, window=self.box, anchor="nw")
        self.scroll.bind("<Configure>", lambda e: (self.scroll.itemconfigure(self._win, width=e.width), self._region()))
        self.box.bind("<Configure>", lambda _e: self._region())
        for w in (self.scroll, self.box):
            self._bind_wheel(w)
        self.empty = make_label(self.box, "Aucun label", "meta", "tertiary", "bar", anchor="w")
        try:
            app.var_label_url.trace_add("write", lambda *_: self.sync_selection())
        except Exception:
            pass
        app.bind("<<PaletteChanged>>", lambda _e: self.recolor(), add=True)
        self.refresh()

    # ---- défilement
    def _region(self) -> None:
        h = self.box.winfo_reqheight()
        self.scroll.configure(scrollregion=(0, 0, self.scroll.winfo_width(), h))
        if h <= self.scroll.winfo_height():
            self.scroll.yview_moveto(0)

    def _bind_wheel(self, w: tk.Misc) -> None:
        w.bind("<MouseWheel>", self._wheel)
        w.bind("<TouchpadScroll>", self._touchpad)

    def _scrollable(self) -> bool:
        return self.box.winfo_reqheight() > self.scroll.winfo_height()

    def _wheel(self, e) -> str:
        if self._scrollable() and e.delta:
            self.scroll.yview_scroll(-1 if e.delta > 0 else 1, "units")
        return "break"

    def _touchpad(self, e) -> str:
        if self._scrollable() and not e.serial % 5:  # ~60 événements/s : un sur cinq (comme widgets.install_wheel_guard)
            dy = int(self.app.tk.splitlist(self.app.tk.call("tk::PreciseScrollDeltas", e.delta))[1])
            if dy:
                self.scroll.yview_scroll(-dy, "units")
        return "break"

    def _see(self, r: dict) -> None:
        """Fait défiler pour que la ligne `r` soit entièrement visible."""
        if not self._scrollable():
            return
        i, pitch = self.rows.index(r), ROW_H + GAP
        top, h = self.scroll.canvasy(0), self.scroll.winfo_height()
        y0, y1 = i * pitch, i * pitch + ROW_H
        if y0 < top:
            self.scroll.yview_moveto(y0 / self.box.winfo_reqheight())
        elif y1 > top + h:
            self.scroll.yview_moveto((y1 - h) / self.box.winfo_reqheight())

    # ---- contenu
    def _current(self) -> str:
        return unquote((self.app.var_label_url.get() or "").strip())

    def refresh(self) -> None:
        for r in self.rows:
            cancel_animation(self.app, ("rs", id(r["cv"]), "fill"))
            r["cv"].destroy()
        self.rows = []
        urls = self.app._recent_label_urls()
        self.count.configure(text=str(len(urls)) if urls else "")
        if not urls:
            self.empty.pack(side="top", fill="x", padx=SP2)
            return
        self.empty.pack_forget()
        cur = self._current()
        for url in urls:
            cv = tk.Canvas(self.box, height=ROW_H, highlightthickness=0, bd=0, takefocus=1, cursor="pointinghand",
                           background=self.app.palette.bar)
            cv.pack(side="top", fill="x", pady=(0, GAP))
            row = {"cv": cv, "url": url, "name": self.app._label_display_name(url), "sel": url == cur, "hov": False, "focus": False, "xhov": False, "photo": None}
            row["fill"] = self._target(row)
            self.rows.append(row)
            self._bind_wheel(cv)
            cv.bind("<Configure>", lambda _e, r=row: self._paint(r))
            cv.bind("<Enter>", lambda _e, r=row: self._set(r, hov=True))
            cv.bind("<Leave>", lambda _e, r=row: self._set(r, hov=False, xhov=False))
            cv.bind("<Motion>", lambda e, r=row: self._motion(r, e))
            cv.bind("<ButtonRelease-1>", lambda e, r=row: self._click(r, e))
            cv.bind("<FocusIn>", lambda _e, r=row: (self._set(r, focus=True), self._see(r)))
            cv.bind("<FocusOut>", lambda _e, r=row: self._set(r, focus=False))
            cv.bind("<Return>", lambda _e, r=row: self._load(r))
            cv.bind("<Up>", lambda _e, r=row: self._move(r, -1))
            cv.bind("<Down>", lambda _e, r=row: self._move(r, 1))
            for seq in ("<Delete>", "<BackSpace>"):
                cv.bind(seq, lambda _e, r=row: self._remove(r))
            for seq in ("<Button-2>", "<Control-Button-1>"):  # clic droit Aqua
                cv.bind(seq, lambda e, r=row: self._menu(r, e))

    def sync_selection(self) -> None:
        cur = self._current()
        for r in self.rows:
            self._set(r, sel=(r["url"] == cur))

    # ---- rendu
    def _target(self, r: dict) -> str:
        p = self.app.palette
        return p.selection if r["sel"] else (p.hover if (r["hov"] or r["focus"]) else p.bar)

    def _set(self, r: dict, **kw) -> None:
        r.update(kw)
        if set(kw) & {"focus", "xhov"}:
            self._paint(r)
        try:
            animate_color(self.app, ("rs", id(r["cv"]), "fill"), r["fill"], self._target(r), 150,
                          lambda c, r=r: (r.__setitem__("fill", c), self._paint(r)))
        except tk.TclError:
            pass

    def _paint(self, r: dict) -> None:
        cv, w = r["cv"], r["cv"].winfo_width()
        if w < 4:
            return
        p = self.app.palette
        cv.delete("all")
        if r["fill"] != p.bar or r["focus"]:
            _round_rect(cv, w, ROW_H, R, fill=r["fill"], outline=p.accent if r["focus"] else r["fill"], width=2 if r["focus"] else 1)
        font, text = self.app.font_button if r["sel"] else self.app.font_body, r["name"]
        # image du label (carré arrondi) : taille suivant la police (20 px en standard, plafonnée par la hauteur de ligne)
        s = max(20, min(ROW_H - 6, int(self.app.font_body.metrics("linespace")) + 4))
        iy = (ROW_H - s) // 2
        r["photo"] = self.app._label_photo(self.app._label_thumb_url(r["url"]), s)  # None : téléchargement en cours ou absente
        if r["photo"] is not None:
            cv.create_image(SP2, iy, image=r["photo"], anchor="nw")
        else:  # placeholder : initiale sur carré arrondi (tint sur la ligne sélectionnée, déjà « selection »)
            pts = [SP2 + 6, iy, SP2 + s - 6, iy, SP2 + s, iy, SP2 + s, iy + 6, SP2 + s, iy + s - 6, SP2 + s, iy + s, SP2 + s - 6, iy + s,
                   SP2 + 6, iy + s, SP2, iy + s, SP2, iy + s - 6, SP2, iy + 6, SP2, iy]
            cv.create_polygon(pts, smooth=True, fill=p.tint if r["sel"] else p.selection, outline="")
            cv.create_text(SP2 + s // 2, ROW_H // 2, text=(r["name"][:1].upper() or "?"), fill=p.accent_text, font=self.app.font_meta)
        tx = SP2 + s + SP2
        room = w - tx - CLOSE_W  # texte jamais sous le « ⋯ »
        n = len(text)
        while n > 1 and font.measure(text) > room:
            n -= 1
            text = r["name"][:n] + "…"
        cv.create_text(tx, ROW_H // 2, text=text, anchor="w", fill=p.accent_text if r["sel"] else p.text, font=font)
        cv.create_text(w - CLOSE_W // 2 - SP1, ROW_H // 2, text="⋯", fill=p.accent if r["xhov"] else p.tertiary, font=self.app.font_section)

    def repaint_rows(self) -> None:
        """Repeint toutes les lignes (image téléchargée entre-temps)."""
        for r in self.rows:
            try:
                self._paint(r)
            except tk.TclError:
                pass

    def recolor(self) -> None:
        p = self.app.palette
        for w in (self.scroll, self.foot):
            w.configure(background=p.bar)
        self.foot_row["fill"] = self._foot_target()
        self._paint_foot()
        for r in self.rows:
            try:
                r["cv"].configure(background=p.bar)
                r["fill"] = self._target(r)
                self._paint(r)
            except tk.TclError:
                pass

    # ---- pied : Settings
    def _foot_target(self) -> str:
        return self.app.palette.hover if (self.foot_row["hov"] or self.foot_row["focus"]) else self.app.palette.bar

    def _set_foot(self, **kw) -> None:
        self.foot_row.update(kw)
        try:
            animate_color(self.app, "sidebar_foot", self.foot_row["fill"], self._foot_target(), 150,
                          lambda c: (self.foot_row.__setitem__("fill", c), self._paint_foot()))
        except tk.TclError:
            pass

    def _paint_foot(self) -> None:
        w, p, r = self.foot.winfo_width(), self.app.palette, self.foot_row
        if w < 4:
            return
        self.foot.delete("all")
        if r["fill"] != p.bar or r["focus"]:
            _round_rect(self.foot, w, ROW_H, R, fill=r["fill"], outline=p.accent if r["focus"] else r["fill"],
                        width=2 if r["focus"] else 1)
        self.foot.create_text(SP3, ROW_H // 2, text="⚙  Settings", anchor="w", fill=p.text, font=self.app.font_body)
        self.foot.create_text(w - SP3, ROW_H // 2, text="⌘,", anchor="e", fill=p.tertiary, font=self.app.font_num)

    def _open_settings(self) -> None:
        self.app._open_settings()

    # ---- actions
    def _motion(self, r: dict, e) -> None:
        over = e.x >= r["cv"].winfo_width() - CLOSE_W - SP1
        if over != r["xhov"]:
            self._set(r, xhov=over)

    def _click(self, r: dict, e) -> None:
        w = r["cv"].winfo_width()
        if not 0 <= e.x < w or not 0 <= e.y < ROW_H:
            return
        if e.x >= w - CLOSE_W - SP1:
            self._menu(r, e)  # « ⋯ » : même menu que le clic droit
        elif r["photo"] is not None and e.x < SP2 + r["photo"].width():
            self.app._show_label_image(r["url"])  # clic sur l'image → aperçu en grand
        else:
            self._load(r)

    def _move(self, r: dict, d: int) -> str:
        i = self.rows.index(r) + d
        if 0 <= i < len(self.rows):
            self.rows[i]["cv"].focus_set()
        return "break"

    def _load(self, r: dict) -> None:
        self.app.var_label_url.set(r["url"])
        self.app.on_load_label()  # même action que « Charger »

    def _remove(self, r: dict) -> str:
        """Supprimer… (confirmation, persistance + « Annuler » gérés par l'app), puis focus sur la voisine."""
        had_focus = r["focus"]
        i = self.rows.index(r) if r in self.rows else 0
        self.app._delete_label(r["url"])
        if had_focus and self.rows:
            self.rows[min(i, len(self.rows) - 1)]["cv"].focus_set()
        return "break"

    def _menu(self, r: dict, e) -> str:
        return self.post_menu(r["url"], e.x_root, e.y_root)

    def build_menu(self, url: str) -> tk.Menu:
        """Menu natif d'un label (⋯ / clic droit), reconstruit à chaque ouverture ; l'ancien est détruit."""
        from app.core.persistence import label_position
        r = next((x for x in self.rows if x["url"] == url), {"url": url})
        old = getattr(self, "_ctx_menu", None)
        if old:
            old.destroy()
        i, n = label_position(self.app.mem, url)
        menu = self._ctx_menu = tk.Menu(self.app, tearoff=0)
        menu.add_command(label="Charger", accelerator="Entrée", command=lambda: self._load(r))
        menu.add_command(label="Copier l'URL", command=lambda: self._copy(r))
        menu.add_command(label="Ouvrir la page Discogs", command=lambda: webbrowser.open(r["url"]))
        menu.add_command(label="Ouvrir dans le Finder", command=lambda: self.app._reveal_label(r["url"]))
        menu.add_separator()
        menu.add_command(label="Renommer…", command=lambda: self.app._rename_label(url))
        menu.add_command(label="Supprimer…", accelerator="⌫", command=lambda: self.app._delete_label(url))
        menu.add_separator()
        for text, where, off in (("Monter", "up", i <= 0), ("Monter tout en haut", "top", i <= 0),
                                 ("Descendre", "down", i < 0 or i >= n - 1), ("Descendre tout en bas", "bottom", i < 0 or i >= n - 1)):
            menu.add_command(label=text, state="disabled" if off else "normal", command=lambda w=where: self.app._move_label(url, w))
        menu.add_separator()
        menu.add_command(label="Trier par ordre alphabétique", state="normal" if n > 1 else "disabled", command=self.app._sort_labels)
        return menu

    def post_menu(self, url: str, x_root: int, y_root: int) -> str:
        menu = self.build_menu(url)
        try:
            menu.tk_popup(x_root, y_root)
        finally:
            menu.grab_release()
        return "break"

    def _copy(self, r: dict) -> None:
        self.app.clipboard_clear()
        self.app.clipboard_append(r["url"])
        self.app._set_status("URL copiée")

    def toggle(self) -> None:
        opening = not self.open
        self.open = opening
        if opening:
            self.frame.pack(side="left", fill="y", before=self.before)
        animate(self.app, "sidebar", DUR, lambda t: self.frame.configure(width=max(1, int(WIDTH * (t if opening else 1 - t)))),
                done=None if opening else self.frame.pack_forget, ease=ease_calm)
