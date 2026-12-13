"""Fenêtre « Nouveau label » (ouverte par l'utilisateur) : dossier local (obligatoire, choisi en premier) -> nom déduit ->
recherche Discogs (suggestion validable en un clic) -> URL Discogs (auto ou manuelle). À l'ajout : mémorise le label
(récents + association dossier), le sélectionne et le charge (on_load_label scanne le dossier associé)."""
from __future__ import annotations

import threading
import tkinter as tk
import webbrowser
from tkinter import font as tkfont
from io import BytesIO
from pathlib import Path
from tkinter import filedialog, ttk

from PIL import Image, ImageTk

from app.services import discogs_utils
from app.services.label_guess import deduce_label_name, may_autofill
from app.core.persistence import label_key, normalize_label_url, pref, register_label, registered_dirs, save_memory, visible_label_urls
from app.core.utils import list_subdirs
from app.ui.theming import PAD, SP1, SP2, SP3, SP4, apply_appearance, fade_in, follow_palette, make_label, make_surface
from app.ui.widgets import Pill, ProgressLine

WIDTH = 480
DEBOUNCE_MS = 450
MAX_ROWS = 5


def open_new_label(app: tk.Tk) -> "NewLabelDialog":
    win = getattr(app, "_new_label_win", None)
    try:
        if win is not None and win.winfo_exists():
            win.lift()  # action explicite de l'utilisateur
            return win
    except tk.TclError:
        pass
    app._new_label_win = NewLabelDialog(app)
    return app._new_label_win


class NewLabelDialog(tk.Toplevel):
    def __init__(self, app: tk.Tk) -> None:
        super().__init__(app)
        self.app = app
        self.title("Nouveau label")
        self.transient(app)
        apply_appearance(self)
        follow_palette(self, lambda: hasattr(self, "box") and hasattr(self, "_results") and (self.prog.repaint(), self._render(), self._style_list()))  # désabonné à la destruction
        self.withdraw()
        self.var_name = tk.StringVar()
        self.var_url = tk.StringVar()
        self.var_dir = tk.StringVar()
        self._job = None  # debounce (un seul job)
        self._gen = 0  # jeton de génération : ignore les réponses périmées
        self._results: list[dict] = []
        self._thumbs: dict[int, ImageTk.PhotoImage] = {}
        self._deduced = ""  # dernier nom déduit du dossier (rempli automatiquement)
        self._filling = False
        self._dir_applied = ""
        self._ulfont = tkfont.Font(root=self, font=app.font_meta)  # police des liens : soulignée au survol
        self._ulfont.configure(underline=True)
        self._sel = -1
        self._url_manual = False
        self._auto_val = ""
        self._auto_setting = False
        self.parent_dir = ""  # dossier parent (n-1) dont la liste affiche les sous-dossiers
        self._subdirs: list[str] = []
        self._taken: dict[str, str] = {}  # sous-dossier -> nom du label qui le possède déjà

        body = make_surface(self, "Content")
        body.pack(fill="both", expand=True, padx=PAD, pady=(PAD, 0))
        make_label(body, "Nouveau label", font="section").pack(anchor="w", pady=(0, SP3))

        hdr = make_surface(body, "Content")
        hdr.pack(fill="x")
        self.lbl_parent = make_label(hdr, "", font="meta", fg="secondary")
        self.lbl_parent.pack(side="left")
        Pill(hdr, "Changer…", "plain", self._choose_parent, surface="content").pack(side="right")
        lrow = make_surface(body, "Content")
        lrow.pack(fill="x", pady=(SP1, SP3))
        sb = ttk.Scrollbar(lrow)
        sb.pack(side="right", fill="y")
        self.lst_dirs = tk.Listbox(lrow, height=7, activestyle="none", exportselection=False, bd=0, highlightthickness=0,
                                   font=app.font_body, yscrollcommand=sb.set)
        self.lst_dirs.pack(side="left", fill="x", expand=True)
        sb.configure(command=self.lst_dirs.yview)
        self.lst_dirs.bind("<ButtonRelease-1>", self._pick_dir)

        make_label(body, "Dossier du label", font="meta", fg="secondary").pack(anchor="w")
        row = make_surface(body, "Content")
        row.pack(fill="x", pady=(SP1, 0))
        self.ent_dir = ttk.Entry(row, textvariable=self.var_dir)
        self.ent_dir.pack(side="left", fill="x", expand=True, ipady=3)
        self.ent_dir.bind("<FocusOut>", lambda _e: self._apply_dir())
        Pill(row, "Autre dossier…", "secondary", self._choose_dir, surface="content").pack(side="left", padx=(SP2, 0))
        self.lbl_dirhint = make_label(body, "", font="meta", fg="secondary", justify="left", wraplength=WIDTH - 2 * PAD)
        self.lbl_direrr = make_label(body, "", font="meta", fg="error", justify="left", wraplength=WIDTH - 2 * PAD)
        self.dir_anchor = make_surface(body, "Content")  # repère : les notes du dossier s'insèrent juste avant
        self.dir_anchor.pack(fill="x", pady=(0, SP3))

        make_label(body, "Nom du label", font="meta", fg="secondary").pack(anchor="w")
        self.ent_name = ttk.Entry(body, textvariable=self.var_name)
        self.ent_name.pack(fill="x", pady=(SP1, 0), ipady=3)
        self.prog = ProgressLine(body, surface="content")
        self.prog.app = app  # ProgressLine lit la palette sur la fenêtre principale, pas sur ce Toplevel
        self.prog.pack(fill="x")
        self.lbl_state = make_label(body, " " if pref(app.mem, "autosearch") else "Appuyez sur Entrée pour lancer la recherche.", font="meta", fg="secondary", justify="left", wraplength=WIDTH - 2 * PAD)
        self.lbl_state.pack(anchor="w", pady=(SP1, 0))
        self.box = make_surface(body, "Content")
        self.box.pack(fill="x")

        make_label(body, "URL Discogs", font="meta", fg="secondary").pack(anchor="w", pady=(SP3, 0))
        self.ent_url = ttk.Entry(body, textvariable=self.var_url)
        self.ent_url.pack(fill="x", pady=(SP1, 0), ipady=3)
        src = make_surface(body, "Content")
        src.pack(fill="x", pady=(SP1, SP3))
        self.lbl_src = make_label(src, "ex. discogs.com/label/782-…", font="meta", fg="tertiary")
        self.lbl_src.pack(side="left")
        Pill(src, "Saisir l'URL manuellement", "plain", self._go_manual, surface="content").pack(side="right")

        self.lbl_msg = make_label(body, " ", font="meta", fg="error", justify="left", wraplength=WIDTH - 2 * PAD)
        self.lbl_msg.pack(anchor="w", pady=(SP2, 0))

        foot = make_surface(self, "Content")
        foot.pack(fill="x", padx=PAD, pady=(SP3, PAD))
        Pill(foot, "Ajouter et analyser", "primary", self._submit, surface="content").pack(side="right")
        Pill(foot, "Annuler", "secondary", self.destroy, surface="content").pack(side="right", padx=(0, SP2))

        self.var_name.trace_add("write", lambda *_: None if self._filling else self._schedule())
        self.var_url.trace_add("write", lambda *_: self._on_url_write())
        self.bind("<Escape>", lambda _e: self.destroy())
        self.bind("<Return>", self._on_return)
        self.protocol("WM_DELETE_WINDOW", self.destroy)
        self._load_parent(self._initial_parent())
        self._select_next_dir()
        self.update_idletasks()
        self.geometry(f"{WIDTH}x{self.winfo_reqheight()}+{app.winfo_rootx() + max(0, (app.winfo_width() - WIDTH) // 2)}+{app.winfo_rooty() + 60}")
        self.resizable(False, False)
        fade_in(self)
        self.deiconify()
        self.lst_dirs.focus_set()  # focus dans SA fenêtre (ouverte par l'utilisateur), sans activer l'app

    # --- liste des dossiers du parent (n-1) -------------------------------------------------------------------------
    def _initial_parent(self) -> str:
        mem = self.app.mem
        base = (getattr(mem, "assoc_url2dir", None) or {}).get(self.app._active_label_url()) or getattr(mem, "last_parent_dir", "") or str(Path.home())
        return str(Path(base).parent)

    def _load_parent(self, parent: str) -> None:
        """Affiche les sous-dossiers de `parent` ; les dossiers déjà enregistrés sont grisés."""
        self.parent_dir = parent
        home = str(Path.home())
        self.lbl_parent.configure(text="Dossiers dans " + ("~" + parent[len(home):] if parent.startswith(home) else parent))
        try:
            self._subdirs = list_subdirs(parent)
            note = "Aucun sous-dossier" if not self._subdirs else ""
        except OSError:
            self._subdirs, note = [], "Dossier introuvable ou illisible"
        taken = registered_dirs(self.app.mem)
        self._taken = {n: self.app._label_display_name(taken[d]) for n in self._subdirs
                       if (d := self.app._norm_dir(Path(parent) / n)) in taken}
        self.lst_dirs.delete(0, "end")
        for n in self._subdirs:
            self.lst_dirs.insert("end", f"{n} — déjà ajouté ({self._taken[n]})" if n in self._taken else n)
        if note:
            self.lst_dirs.insert("end", note)
        self._style_list()
        self._fit()

    def _select_next_dir(self) -> None:
        """Présélectionne le premier dossier libre qui suit celui du label actif (le dernier ajouté)."""
        cur = (getattr(self.app.mem, "assoc_url2dir", None) or {}).get(self.app._active_label_url())
        if not cur or self.app._norm_dir(Path(cur).parent) != self.app._norm_dir(self.parent_dir):
            return
        names = [self.app._norm_dir(Path(self.parent_dir) / n) for n in self._subdirs]
        start = names.index(self.app._norm_dir(cur)) + 1 if self.app._norm_dir(cur) in names else len(names)
        i = next((j for j in range(start, len(names)) if self._subdirs[j] not in self._taken), None)
        if i is not None:  # dernier dossier ou tous les suivants déjà ajoutés : pas de présélection
            self.lst_dirs.selection_set(i)
            self.lst_dirs.see(i)
            self._pick_dir()

    def _style_list(self) -> None:
        p = self.app.palette
        lb = self.lst_dirs
        lb.configure(bg=p.content, fg=p.text, selectbackground=p.selection, selectforeground=p.text)
        for i in range(lb.size()):
            dim = i >= len(self._subdirs) or self._subdirs[i] in self._taken
            lb.itemconfig(i, fg=p.tertiary if dim else p.text, selectforeground=p.tertiary if dim else p.text)

    def _choose_parent(self) -> None:
        path = filedialog.askdirectory(parent=self, title="Dossier contenant les labels", initialdir=self.parent_dir if Path(self.parent_dir).is_dir() else str(Path.home()))
        if path:
            self._load_parent(path)

    def _pick_dir(self, e=None) -> None:
        if e is not None:  # clic sous la dernière ligne : Tk sélectionne la dernière, on l'ignore
            box = self.lst_dirs.bbox(self.lst_dirs.nearest(e.y))
            if not box or not box[1] <= e.y <= box[1] + box[3]:
                self.lst_dirs.selection_clear(0, "end")
                return
        sel = self.lst_dirs.curselection()
        if not sel or sel[0] >= len(self._subdirs):
            return
        name = self._subdirs[sel[0]]
        if name in self._taken:
            self.lst_dirs.selection_clear(0, "end")
            return self._dir_note(err=f"Ce dossier est déjà enregistré pour {self._taken[name]}")
        self.var_dir.set(str(Path(self.parent_dir) / name))
        self._apply_dir()

    def destroy(self) -> None:
        self._gen += 1  # invalide toute réponse en vol
        if self._job is not None:
            try:
                self.after_cancel(self._job)
            except tk.TclError:
                pass
            self._job = None
        super().destroy()

    # --- recherche -------------------------------------------------------------------------------------------------
    def _on_return(self, _e=None) -> None:
        f = self.focus_get()
        if f is self.lst_dirs:
            self._pick_dir()
        elif f is self.ent_dir:
            self._apply_dir()
        elif f is self.ent_name:
            self._search_now()
        else:
            self._submit()

    def _schedule(self) -> None:
        if not pref(self.app.mem, "autosearch"):  # réglage « Rechercher pendant la saisie » : seule Entrée lance la recherche
            return
        if self._job is not None:
            self.after_cancel(self._job)
        self._job = self.after(DEBOUNCE_MS, self._search_now)

    def _search_now(self) -> None:
        if self._job is not None:
            self.after_cancel(self._job)
            self._job = None
        self._gen += 1
        gen, q = self._gen, self.var_name.get().strip()
        self.prog.set_busy(False)
        if len(q) < 2:
            self._show([], "")
            return
        if not discogs_utils.get_token():
            self._show([], "Jeton Discogs absent : saisissez l'URL manuellement (ou ajoutez un jeton dans Paramètres).")
            return
        self._show([], "Recherche sur Discogs…")
        self.prog.set_busy(True)
        threading.Thread(target=self._worker, args=(gen, q), daemon=True).start()

    def _worker(self, gen: int, q: str) -> None:
        try:
            res, err = discogs_utils.rank_label_results(q, discogs_utils.search_labels(q)), None
        except Exception as e:  # remonté à l'UI
            res, err = [], e
        try:
            self.after(0, lambda: self._done(gen, q, res, err))
        except (tk.TclError, RuntimeError):
            pass  # fenêtre fermée

    def _done(self, gen: int, q: str, res: list, err) -> None:
        try:
            if gen != self._gen or not self.winfo_exists():
                return
            self.prog.set_busy(False)
            if err is not None:
                self._show([], f"{self.app._friendly_error(err)} — saisie manuelle possible")
            elif not res:
                self._show([], f"Aucun label trouvé pour « {q} ». Collez l'URL Discogs ci-dessous.")
            else:
                self._show(res[:MAX_ROWS], "")
        except tk.TclError:
            pass

    # --- résultats -------------------------------------------------------------------------------------------------
    def _show(self, results: list, msg: str) -> None:
        vis = visible_label_urls(self.app.mem)
        first = next((i for i, r in enumerate(results) if label_key(r["url"]) not in vis), 0)  # préfère un label absent de l'app
        self._results, self._sel = results, (first if results else -1)
        self._thumbs = {}
        self.lbl_state.configure(text=msg or " ")
        self._render()
        if results and pref(self.app.mem, "label_images"):
            threading.Thread(target=self._thumb_worker, args=(self._gen, [r.get("thumb") or "" for r in results]), daemon=True).start()
        if not self._url_manual:  # sans résultat, l'URL d'une ancienne suggestion ne doit pas survivre au nouveau nom
            self._set_auto(results[first]["url"] if results else "")

    def _thumb_worker(self, gen: int, urls: list) -> None:
        raw = {i: discogs_utils._download_bytes(u) for i, u in enumerate(urls) if u}
        raw = {i: b for i, b in raw.items() if b}
        if not raw:
            return
        try:
            self.after(0, lambda: self._set_thumbs(gen, raw))
        except (tk.TclError, RuntimeError):
            pass  # fenêtre fermée

    def _set_thumbs(self, gen: int, raw: dict) -> None:
        try:
            if gen != self._gen or not self.winfo_exists():
                return
            for i, b in raw.items():
                try:
                    im = Image.open(BytesIO(b)).convert("RGBA")
                    im.thumbnail((32, 32))
                    sq = Image.new("RGBA", (32, 32), (0, 0, 0, 0))  # carré fixe : textes alignés quel que soit le ratio
                    sq.paste(im, ((32 - im.width) // 2, (32 - im.height) // 2))
                    self._thumbs[i] = ImageTk.PhotoImage(sq)
                except Exception:
                    pass  # image illisible : ligne sans vignette
            self._render()
        except tk.TclError:
            pass

    def _render(self) -> None:
        for w in self.box.winfo_children():
            w.destroy()
        p = self.app.palette
        vis = visible_label_urls(self.app.mem)
        for i, r in enumerate(self._results):
            bg = "selection" if i == self._sel else "content"
            row = tk.Frame(self.box, bg=getattr(p, bg), cursor="pointinghand")
            row.pack(fill="x", pady=(SP1, 0))
            thumb = self._thumb_widget(row, i, r["title"], bg)
            thumb.pack(side="left", padx=SP2, pady=2)
            txt = tk.Frame(row, bg=getattr(p, bg), cursor="pointinghand")
            txt.pack(side="left", fill="x", expand=True, pady=2)
            slug = r["url"].replace("https://www.", "")
            meta = f"ID {r['id']} · {slug}" + (" · correspondance exacte" if r.get("score") == 100 else "") + (" · déjà dans l'app" if label_key(r["url"]) in vis else "")
            parts = [make_label(txt, r["title"], font="body", bg=bg, anchor="w"),
                     make_label(txt, meta, font="meta", fg="tertiary" if label_key(r["url"]) in vis else "secondary", bg=bg, anchor="w")]
            for w in parts:
                w.pack(fill="x", padx=(0, SP2))
            self._link(txt, r["url"], bg).pack(anchor="w")
            for w in (row, thumb, txt, *parts):
                w.bind("<Button-1>", lambda _e, i=i: self._pick(i))
                w.bind("<Double-Button-1>", lambda _e, i=i: (self._pick(i), self._submit()))
        self._fit()

    def _thumb_widget(self, parent: tk.Misc, i: int, title: str, bg: str) -> tk.Widget:
        """Image Discogs si disponible, sinon initiale du label sur carré arrondi."""
        p = self.app.palette
        if i in self._thumbs:
            return tk.Label(parent, image=self._thumbs[i], bg=getattr(p, bg), bd=0, cursor="pointinghand")
        c = tk.Canvas(parent, width=32, height=32, bg=getattr(p, bg), highlightthickness=0, bd=0, cursor="pointinghand")
        r = 8  # ligne sélectionnée : « selection » se confondrait avec le fond, on prend « tint »
        x0, y0, x1, y1 = 0, 0, 31, 31
        pts = [x0 + r, y0, x1 - r, y0, x1, y0, x1, y0 + r, x1, y1 - r, x1, y1, x1 - r, y1, x0 + r, y1, x0, y1, x0, y1 - r, x0, y0 + r, x0, y0]
        c.create_polygon(pts, smooth=True, fill=p.tint if bg == "selection" else p.selection, outline="")
        c.create_text(16, 16, text=(title.strip()[:1] or "?").upper(), fill=p.accent_text, font=self.app.font_body)
        return c

    def _link(self, parent: tk.Misc, url: str, bg: str) -> tk.Label:
        """« Voir sur Discogs ↗ » : ouvre le navigateur sans sélectionner ni valider la ligne."""
        lb = make_label(parent, "Voir sur Discogs ↗", font="meta", fg="accent_text", bg=bg, cursor="hand2")
        lb.bind("<Enter>", lambda _e: lb.configure(font=self._ulfont))
        lb.bind("<Leave>", lambda _e: lb.configure(font=self.app.font_meta))
        lb.bind("<Button-1>", lambda _e: (webbrowser.open(url), "break")[1])
        lb.bind("<Double-Button-1>", lambda _e: "break")
        return lb

    def _fit(self) -> None:
        self.update_idletasks()
        self.geometry(f"{WIDTH}x{self.winfo_reqheight()}")

    def _pick(self, i: int) -> None:
        changed = i != self._sel
        self._sel, self._url_manual = i, False  # clic = choix explicite
        if changed:  # ne pas recréer les widgets sous le curseur : le double-clic doit rester reconnu
            self._render()
        self._set_auto(self._results[i]["url"])

    # --- URL -------------------------------------------------------------------------------------------------------
    def _set_auto(self, url: str) -> None:
        self._auto_val, self._auto_setting = url, True
        self.var_url.set(url)
        self._auto_setting = False
        self._refresh_src()

    def _on_url_write(self) -> None:
        if not self._auto_setting and self.var_url.get() != self._auto_val:
            self._url_manual = True
        self._refresh_src()
        self._error(self._url_dup_msg() or " ")

    def _url_dup_msg(self) -> str:
        k = label_key(self.var_url.get())
        if not k or k not in visible_label_urls(self.app.mem):
            return ""
        url = next((u for u in self.app.mem.recent_labels if label_key(u) == k), k)
        return f"Ce label est déjà dans l'app : {self.app._label_display_name(url)}"

    def _refresh_src(self) -> None:
        if self._url_manual:
            self.lbl_src.configure(text="Saisie manuelle")
        elif self.var_url.get():
            self.lbl_src.configure(text="Suggestion Discogs")

    def _go_manual(self) -> None:
        self._url_manual = True
        self.var_url.set("")
        self._refresh_src()
        self.ent_url.focus_set()

    def _choose_dir(self) -> None:
        initial = self.parent_dir
        path = filedialog.askdirectory(parent=self, title="Dossier du label",
                                       initialdir=initial if Path(initial).is_dir() else str(Path.home()))
        if path:
            self.var_dir.set(path)
            self._apply_dir()

    def _dir_note(self, hint: str = "", err: str = "") -> None:
        for lb, txt in ((self.lbl_dirhint, hint), (self.lbl_direrr, err)):
            if txt:
                lb.configure(text=txt)
                lb.pack(before=self.dir_anchor, anchor="w", pady=(SP1, 0))
            else:
                lb.pack_forget()
        self._fit()

    def _apply_dir(self) -> None:
        """Dossier saisi/choisi : validation, note d'association existante, nom déduit puis recherche immédiate."""
        d = self.var_dir.get().strip()
        if d == self._dir_applied:
            return
        if not d:
            self._dir_applied = d
            return self._dir_note()
        if not Path(d).is_dir():
            return self._dir_note(err=f"Dossier introuvable : {d}")  # non mémorisé : réévalué à la prochaine Entrée
        self._dir_applied = d
        url = registered_dirs(self.app.mem).get(self.app._norm_dir(d), "")
        self._dir_note(err=f"Ce dossier est déjà enregistré pour {self.app._label_display_name(url)}" if url else "")
        if url:
            return
        name = deduce_label_name(Path(d).name)
        if name and may_autofill(self.var_name.get(), self._deduced):
            self._deduced, self._filling = name, True
            self.var_name.set(name)
            self._filling = False
            self._search_now()  # cœur du flux : indépendant du réglage « rechercher pendant la saisie »

    def _error(self, msg: str) -> None:
        self.lbl_msg.configure(text=msg)

    def _submit(self) -> None:
        if not self._url_manual and (self._job is not None or self.prog.busy):  # suggestion pas encore à jour du nom
            return self._error("Recherche en cours : patientez ou saisissez l'URL manuellement.")
        url, err = normalize_label_url(self.var_url.get())
        if err:
            return self._error(err)
        folder = self.var_dir.get().strip()
        if not folder or not Path(folder).is_dir():
            self.ent_dir.focus_set()
            return self._dir_note(err=f"Dossier introuvable : {folder}" if folder else "Le dossier du label est obligatoire.")
        taken = registered_dirs(self.app.mem).get(self.app._norm_dir(folder), "")
        if taken:
            self.ent_dir.focus_set()
            return self._dir_note(err=f"Ce dossier est déjà enregistré pour {self.app._label_display_name(taken)}")
        if msg := self._url_dup_msg():
            return self._error(msg)
        name = self.var_name.get().strip()
        name = next((r["title"] for r in self._results if r["title"] and normalize_label_url(r["url"])[0] == url), name)
        app = self.app
        thumb = next((r.get("thumb") or "" for r in self._results if normalize_label_url(r["url"])[0] == url), "")
        register_label(app.mem, url, folder, name, thumb)
        app.mem.last_parent_dir = folder
        app.var_parent_dir.set(folder)
        save_memory(app.mem)
        app._refresh_recent_labels_combobox()
        app.var_label_url.set(url)  # header + sélection de la barre latérale
        self.destroy()
        app._set_status(f"Label ajouté : {app._label_display_name(url)}")
        app.on_load_label()  # comme une sélection dans la barre latérale
