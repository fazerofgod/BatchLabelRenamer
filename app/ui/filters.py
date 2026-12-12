"""Filtres rapides (Tout · Possédées · Manquantes · Soulseek), recherche ⌘F, ajout groupé à Soulseek, ajustement des colonnes.

Fonctions pures en tête (testées) ; MixinFilters = câblage Tk. Seules les lignes RACINES sont filtrées, via
tree.detach / tree.move (ordre courant conservé dans `_roots_all`). Tout code qui trie / insère / supprime des racines
appelle d'abord `_filter_release()` puis `_apply_filters()`."""
from __future__ import annotations

import tkinter as tk
from typing import Callable, Iterable

from app.core.utils import normalize_text

from .theming import BTN_H, COVER_SIZE, FILTERBAR_H, RADIUS, SP1, SP2, SP3, SP4, SP5, SP6, make_surface
from .widgets import Pill

SEGMENTS = (("all", "Tout"), ("owned", "Possédées"), ("missing", "Manquantes"), ("slsk", "Soulseek"))
INDENT = SP5  # indentation d'un niveau du Treeview (px)


# ---------------------------------------------------------------- fonctions pures
def make_haystack(*parts: str) -> str:
    """Texte de recherche normalisé (minuscules, sans accents) d'une ligne : texte + catno + proposition."""
    return normalize_text(" ".join(p for p in parts if p))


def row_visible(kind: str, in_slsk: bool, segment: str, haystack: str, query: str) -> bool:
    """Prédicat ligne × segment × requête. kind : "owned" | "missing" ; haystack/query déjà normalisés."""
    if segment == "owned" and kind != "owned":
        return False
    if segment == "missing" and kind != "missing":
        return False
    if segment == "slsk" and not in_slsk:
        return False
    return not query or query in haystack


def segment_counts(rows: Iterable[tuple]) -> dict:
    """[(kind, in_slsk)] -> compteurs des 4 segments (sans tenir compte de la requête)."""
    c = {"all": 0, "owned": 0, "missing": 0, "slsk": 0}
    for kind, in_slsk in rows:
        c["all"] += 1
        c[kind] += 1
        c["slsk"] += bool(in_slsk)
    return c


def truncate_text(text: str, max_px: int, measure: Callable[[str], int], ell: str = "…") -> str:
    """Plus long préfixe de `text` + « … » tenant dans max_px (recherche dichotomique sur `measure`)."""
    if max_px <= 0:
        return ""
    if measure(text) <= max_px:
        return text
    if measure(ell) > max_px:
        return ""
    lo, hi = 0, len(text)  # invariant : text[:lo] + ell tient
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if measure(text[:mid].rstrip() + ell) <= max_px:
            lo = mid
        else:
            hi = mid - 1
    return text[:lo].rstrip() + ell


def split_flex(total: int, fixed: int, need0: int, need1: int, floor0: float = 0.4, min1: int = 100) -> tuple:
    """Largeurs (Nom, Proposition) : Nom prioritaire (≥ floor0 × largeur totale), Proposition jamais sous
    max(min1, 20 % de l'espace flexible) ; le surplus éventuel va à 60 % au Nom. w0 + w1 == total - fixed."""
    avail = max(0, total - fixed)
    min1 = max(min1, avail // 5)
    if need0 + need1 <= avail:
        w0 = need0 + int((avail - need0 - need1) * 0.6)
    else:
        w0 = need0
    w0 = max(w0, int(total * floor0))
    w0 = max(0, min(w0, avail - min1))
    return w0, avail - w0


# ---------------------------------------------------------------- câblage Tk
class Segmented(tk.Canvas):
    """Contrôle segmenté (un cadre arrondi border, séparateurs 1 px) : libellé + compteur par segment.
    Actif = selection + accent_text ; survol = hover ; actif + survol = tint. `app` porte palette et polices."""
    H, R = BTN_H, RADIUS

    def __init__(self, master, app, segments, on_select) -> None:
        super().__init__(master, height=self.H, highlightthickness=0, bd=0, cursor="pointinghand")
        self.app, self.segments, self.on_select = app, segments, on_select
        self.counts = {k: "0" for k, _ in segments}
        self.hover: str | None = None
        self._cells: list = []  # (clé, x0, x1)
        self._layout()
        self.bind("<Motion>", lambda e: self._set_hover(self._at(e.x)))
        self.bind("<Leave>", lambda _e: self._set_hover(None))
        self.bind("<ButtonRelease-1>", lambda e: self._at(e.x) and self.on_select(self._at(e.x)))

    def _layout(self) -> None:
        x, self._cells = 0, []
        for k, label in self.segments:
            w = 2 * SP4 + int(self.app.font_body.measure(label)) + SP1 + int(self.app.font_num.measure(self.counts[k]))
            self._cells.append((k, x, x + w))
            x += w
        self.configure(width=x)

    def _at(self, x: int):
        return next((k for k, x0, x1 in self._cells if x0 <= x < x1), None)

    def _set_hover(self, key) -> None:
        if key != self.hover:
            self.hover = key
            self.repaint()

    def set_counts(self, counts: dict) -> None:
        new = {k: str(counts[k]) for k in self.counts}
        if new != self.counts:
            self.counts = new
            self._layout()
            self.repaint()

    def repaint(self) -> None:
        p, app, r, h = self.app.palette, self.app, self.R, self.H - 1
        self.configure(background=p.content)
        self.delete("all")
        w = self._cells[-1][2] - 1

        def poly(x0, x1, rl, rr, **kw):
            self.create_polygon([x0 + rl, 0, x1 - rr, 0, x1, 0, x1, rr, x1, h - rr, x1, h, x1 - rr, h, x0 + rl, h, x0, h,
                                 x0, h - rl, x0, rl, x0, 0], smooth=True, **kw)

        poly(0, w, r, r, fill=p.content, outline="")
        for i, (k, x0, x1) in enumerate(self._cells):
            on, hov = k == self.app._segment, k == self.hover
            fill = p.tint if on and hov else p.selection if on else p.hover if hov else ""
            if fill:
                first, last = i == 0, i == len(self._cells) - 1
                poly(x0, w if last else x1, r if first else 0, r if last else 0, fill=fill, outline="")
            if i:
                self.create_line(x0, 0, x0, h, fill=p.border)
            name = dict(self.segments)[k]
            self.create_text(x0 + SP4, h // 2 + 1, text=name, anchor="w", font=app.font_body, fill=p.accent_text if on else p.secondary)
            self.create_text(x0 + SP4 + int(app.font_body.measure(name)) + SP1, h // 2 + 1, text=self.counts[k], anchor="w",
                             font=app.font_num, fill=p.tertiary)
        poly(0, w, r, r, fill="", outline=p.border)


class MixinFilters:
    _segment = "all"
    _query = ""
    _filter_job = None
    _search_job = None

    # ----- construction -----
    def _build_filter_bar(self) -> None:
        """Rangée 52 px au-dessus de la carte : contrôle segmenté à gauche, recherche extensible, « Tout ajouter » à droite."""
        self._detached: set = set()
        self._roots_all: list = []
        self._seg_counts = {k: 0 for k, _ in SEGMENTS}
        bar = self.filter_bar = make_surface(self.center, "Content", height=FILTERBAR_H)
        bar.pack(side="top", fill="x", before=self.body)  # pas de filet : la carte du tableau délimite
        bar.pack_propagate(False)
        row = make_surface(bar, "Content")
        row.pack(fill="both", expand=True, padx=SP6, pady=SP2)  # marges 24 / 8 -> contrôles de 36 px

        self.seg = Segmented(row, self, SEGMENTS, lambda k: self._set_segment(k))
        self.seg.pack(side="left")

        # Recherche : cadre 36 px (contour border, anneau accent au focus) = loupe + Entry + placeholder
        self._search_box = box = tk.Frame(row, height=BTN_H, bd=0, highlightthickness=1)
        box.pack(side="left", fill="x", expand=True, padx=(SP3, 0))
        box.pack_propagate(False)
        self._search_icon = tk.Label(box, text="⌕", font=self.font_body, bd=0, padx=0, pady=0)
        self._search_icon.pack(side="left", padx=(SP3, 0))
        self.var_search = tk.StringVar()
        self.entry_search = tk.Entry(box, textvariable=self.var_search, font=self.font_body, bd=0, relief="flat",
                                     highlightthickness=0, takefocus=1)
        self.entry_search.pack(side="left", fill="both", expand=True, padx=(SP2, SP3))
        self._search_ph = tk.Label(self.entry_search, text="Filtrer…", font=self.font_body, bd=0, padx=0, pady=0, anchor="w")
        self._search_ph.place(x=0, y=0, relheight=1, relwidth=1)
        self._search_ph.bind("<Button-1>", lambda _e: self.entry_search.focus_set())
        self.var_search.trace_add("write", self._on_query_change)
        self.entry_search.bind("<Escape>", self._on_search_escape)
        self.entry_search.bind("<FocusIn>", lambda _e: box.configure(highlightbackground=self.palette.accent), add=True)
        self.entry_search.bind("<FocusOut>", lambda _e: box.configure(highlightbackground=self.palette.border), add=True)

        self.btn_bulk = Pill(row, "Tout ajouter à Soulseek (0)", "secondary", self._slsk_add_all, surface="content")
        # affiché par _update_bulk (seulement s'il y a des manquantes absentes de Soulseek)

        self._seg_cmds = [(lambda k=k: self._set_segment(k)) for k, _ in SEGMENTS]
        self.bind("<<PaletteChanged>>", self._filter_repaint, add=True)
        self.tree.bind("<<TreeviewSelect>>", self._on_select_contrast, add=True)
        self._filter_repaint()

    def _bind_filter_shortcuts(self) -> None:
        for i, fn in enumerate(self._seg_cmds, 1):
            self.bind_all(f"<Command-Key-{i}>", lambda _e, f=self._once(fn): (f(), "break")[1])
        self.bind_all("<Command-f>", lambda _e, f=self._once(self._focus_search): (f(), "break")[1])

    def _filter_repaint(self, _e=None) -> None:
        p = self.palette
        self.seg.repaint()
        try:  # focus_get lève KeyError quand le focus est dans un popdown de Combobox
            focused = self.focus_get() is self.entry_search  # ne pas écraser l'anneau de focus accent
        except KeyError:
            focused = False
        self._search_box.configure(background=p.content, highlightbackground=p.accent if focused else p.border, highlightcolor=p.accent)
        self._search_icon.configure(background=p.content, foreground=p.tertiary)
        self.entry_search.configure(background=p.content, foreground=p.text, insertbackground=p.text)
        self._search_ph.configure(background=p.content, foreground=p.tertiary)

    # ----- état : segment / requête -----
    def _set_segment(self, key: str) -> None:
        self._segment = key
        self._filter_repaint()
        self._apply_filters()

    def _focus_search(self) -> None:
        self.entry_search.focus_set()
        self.entry_search.selection_range(0, "end")

    def _on_search_escape(self, _e=None) -> str:
        self.var_search.set("")
        self.tree.focus_set()
        return "break"

    def _on_query_change(self, *_a) -> None:
        if self.var_search.get():
            self._search_ph.place_forget()
        else:
            self._search_ph.place(x=0, y=0, relheight=1, relwidth=1)
        self._schedule_filters(120)

    def _schedule_filters(self, delay_ms: int = 50) -> None:
        """Debounce one-shot (after annulé et recréé à chaque appel)."""
        if self._filter_job:
            try:
                self.after_cancel(self._filter_job)
            except Exception:
                pass
        self._filter_job = self.after(delay_ms, self._apply_filters)

    def _on_badge_state(self) -> None:
        """Un badge Soulseek a changé : compteurs et segment « Soulseek » à jour."""
        if getattr(self, "seg", None):
            self._schedule_filters(50)

    # ----- filtrage des racines -----
    def _all_roots(self) -> list:
        """Toutes les racines (visibles + masquées) dans l'ordre courant."""
        if getattr(self, "_detached", None):
            return [i for i in self._roots_all if self.tree.exists(i)]
        return list(self.tree.get_children(""))

    def _filter_release(self) -> None:
        """Réattache toutes les racines masquées (ordre complet restauré) : à appeler AVANT tri / insertion / suppression."""
        if not getattr(self, "_detached", None):
            return
        for iid in self._roots_all:
            if self.tree.exists(iid):
                self.tree.move(iid, "", "end")
        self._detached = set()

    def _apply_filters(self) -> None:
        """Recalcule compteurs + visibilité des racines ; réappliqué après fusion, scan, tri et changement de badge."""
        if self._filter_job:
            try:
                self.after_cancel(self._filter_job)
            except Exception:
                pass
            self._filter_job = None
        if not getattr(self, "seg", None):
            return
        tree = self.tree
        by_id = {r.get("id"): r for r in (self.label_releases or [])}
        roots = self._all_roots()
        query = normalize_text(self.var_search.get())
        rows, keep = [], []
        for iid in roots:
            kind = "missing" if iid in self.missing_items else "owned"
            in_slsk = self.slsk.state(iid) == "success"
            rows.append((kind, in_slsk))
            if self._segment == "all" and not query:
                keep.append(iid)
                continue
            catno = (self.missing_items[iid].get("catno") or "") if kind == "missing" else self._folder_catno(iid, by_id)
            hay = make_haystack(tree.item(iid, "text") or "", str(catno), tree.set(iid, "proposal"))
            if row_visible(kind, in_slsk, self._segment, hay, query):
                keep.append(iid)
        hidden = set(roots) - set(keep)
        if hidden != self._detached:
            self._roots_all = roots
            self._filter_release()
            if hidden:
                tree.detach(*hidden)
            self._detached = hidden
            self._schedule_reflow_overlays()  # les overlays des lignes masquées sont cachés par le reflow (bbox vide)
            self._auto_fit_columns()
        self._seg_counts = segment_counts(rows)
        self.seg.set_counts(self._seg_counts)
        self._update_bulk(keep)
        self._update_empty_state()

    # ----- ajout groupé -----
    def _bulk_targets(self, iids: Iterable[str]) -> list:
        return [i for i in iids if i in self.missing_items and self.slsk.state(i) == "rest"]

    def _update_bulk(self, visible: Iterable[str]) -> None:
        n = len(self._bulk_targets(visible))
        if n:
            self.btn_bulk.set_look(text=f"Tout ajouter à Soulseek ({n})")
            if not self.btn_bulk.winfo_manager():
                self.btn_bulk.pack(side="right", padx=(SP3, 0), before=self._search_box)
        elif self.btn_bulk.winfo_manager():
            self.btn_bulk.pack_forget()

    def _slsk_add_all(self) -> None:
        """Ajoute toutes les manquantes VISIBLES (filtre + recherche) non encore présentes : un seul lot SlskQueue."""
        n = 0
        queue = self._slsk_queue_get()
        for iid in self._bulk_targets(self.tree.get_children("")):
            text = self._slsk_text(iid)
            if not text:
                continue
            self.slsk.set_state(iid, "busy")
            self._slsk_texts[iid] = [text]
            queue.add(iid, text)
            n += 1
        self._set_status(f"{n} ajoutée{'s' * (n > 1)} à Soulseek" if n else "Aucune manquante à ajouter.")
        self._schedule_filters(0)

    # ----- lisibilité de la ligne manquante sélectionnée -----
    def _on_select_contrast(self, _e=None) -> None:
        """Texte tertiary sur fond « selection » ≈ 2.8:1 : la ligne sélectionnée passe au tag missing_sel (secondary ≥ 4.5:1)."""
        tree, sel = self.tree, set(self.tree.selection())
        swapped = self.__dict__.setdefault("_sel_swapped", set())
        for iid, a, b in [(i, "missing_sel", "missing") for i in swapped - sel] + [(i, "missing", "missing_sel") for i in sel - swapped]:
            if tree.exists(iid):
                tags = tree.item(iid, "tags")
                if a in tags:
                    tree.item(iid, tags=tuple(b if t == a else t for t in tags))
        self._sel_swapped = {i for i in sel if tree.exists(i) and "missing_sel" in tree.item(i, "tags")}

    # ----- colonnes -----
    def _fixed_col_widths(self) -> dict:
        """Largeur minimale de chaque colonne fixe = plus long libellé de pastille (police button) + padding, ou en-tête."""
        head = self.font_heading
        spec = {"action": ("Renommer", "Renommé ✓", "Résoudre par IA"), "id3": ("Tags",),
                "slsk": ("+ SLSK", "✓ Soulseek", "Retirer", "En attente")}
        out = {}
        for col, labels in spec.items():
            pill = max(Pill.text_width(self, t) for t in labels) + SP2 + (Pill.CHEV if col == "slsk" else 0)
            out[col] = max(pill, int(head.measure(self.tree.heading(col, "text"))) + 2 * SP3)
        out["finder"] = Pill.H + 4 + 2 * SP2  # bouton icône
        return out

    def _flex_needs(self) -> tuple:
        """(besoin Nom, besoin Proposition) en px : plus long texte des lignes visibles (racines + enfants des dépliées)."""
        tree, body, num = self.tree, self.font_body, self.font_num
        n0 = n1 = 0
        stack = [(i, 0) for i in tree.get_children("")]
        seen = 0
        while stack and seen < 1500:
            iid, lvl = stack.pop()
            seen += 1
            font = num if lvl else body
            n0 = max(n0, int(font.measure(tree.item(iid, "text") or "")) + (lvl + 1) * INDENT + (COVER_SIZE + SP2 if lvl == 0 else 0))
            n1 = max(n1, int(body.measure(tree.set(iid, "proposal") or "")) + SP5)  # + flèche de la combobox
            if tree.item(iid, "open"):
                stack += [(c, lvl + 1) for c in tree.get_children(iid)]
        return n0 + 2 * SP2, n1 + 2 * SP2
