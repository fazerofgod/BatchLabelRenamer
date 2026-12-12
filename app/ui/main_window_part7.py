from __future__ import annotations

"""
MixinEditorAndTags (part7) — Google only + cookies navigateur + fallback Playwright
- Popup d’édition Tags: Release / Track / Covers
- Onglet Covers: preview, liste, Extract from this track, Load image…, Get it from Google, Open in browser, Previous/Next, Associate with the release
- Recherche Google Images uniquement:
  * Injecte les cookies navigateur (browser-cookie3)
  * Fait une requête HTTP (requests). Si Google renvoie la page de consentement (len~108) ou 0 image, on bascule sur un navigateur headless (Playwright)
  * Playwright clique le consent (“Tout accepter”/“I agree”), récupère la première image et la renvoie
  * Validation image: Content-Type image/* ou décodage PIL
  * Ajoute et affiche immédiatement le premier résultat
"""

import base64
import hashlib
import io
import json
import logging
import re
import threading
import webbrowser
from pathlib import Path
from typing import Any, Dict, List, Optional

import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from PIL import Image, ImageTk

from .theming import PAD, SP1, SP2, SP3, SP4, apply_appearance, fade_in, follow_palette, make_hairline, make_label, make_surface
from .widgets import Pill

log = logging.getLogger(__name__)


class MixinEditorAndTags:
    # --------- NOTE contexte: ces helpers _prefill_* existent dans cette classe ---------
    # (ils doivent déjà être présents; je les réutilise tels quels dans l’éditeur)
    # Si besoin, conserve tes versions existantes.

    # -------------------- UI popup (Release/Track/Covers) --------------------
    def _open_id3_editor(self, any_iid: str) -> None:
        top: Optional[tk.Toplevel] = None
        if self._is_missing_row(any_iid):
            return
        try:
            is_folder = self.item_is_folder.get(any_iid, False)
            folder_iid = any_iid if is_folder else self.tree.parent(any_iid)
            folder = self.folder_items.get(folder_iid, {}).get("path")
            if not folder:
                messagebox.showerror("Tags", "Dossier introuvable.")
                return
            track_path = None if is_folder else self.item_paths.get(any_iid)

            top = tk.Toplevel(self)
            top.title(f"Tags — {folder.name}")
            top.transient(self)
            apply_appearance(top)
            follow_palette(top)
            fade_in(top)
            try:
                top.grab_set()
            except Exception:
                pass

            nb = ttk.Notebook(top)
            nb.pack(fill="both", expand=True, padx=PAD, pady=(PAD, SP3))
            frm_rel = make_surface(nb, "Content"); nb.add(frm_rel, text="Release")
            frm_trk = make_surface(nb, "Content"); nb.add(frm_trk, text="Track")
            frm_cov = make_surface(nb, "Content"); nb.add(frm_cov, text="Covers")

            # Release
            var_album = tk.StringVar(value="")
            var_artist = tk.StringVar(value="")
            var_label = tk.StringVar(value=getattr(self, "label_name", "") or "")
            var_catno = tk.StringVar(value="")
            var_year = tk.StringVar(value="")
            var_genre = tk.StringVar(value="")
            self._prefill_release_from_context(folder_iid, folder, var_album, var_artist, var_year, var_genre, var_catno, var_label)
            var_albumartist = tk.StringVar(value=getattr(self, "_guess_albumartist", lambda *_: var_artist.get())(folder_iid, folder, var_artist.get()))

            self._rel_cover_bytes: Optional[bytes] = None
            self._rel_cover_mime: str = "image/jpeg"
            self._rel_cover_photo: Optional[ImageTk.PhotoImage] = None

            self._trk_cover_bytes: Optional[bytes] = None
            self._trk_cover_mime: str = "image/jpeg"
            self._trk_cover_photo: Optional[ImageTk.PhotoImage] = None

            left_rel = make_surface(frm_rel, "Content"); left_rel.pack(side="left", fill="both", expand=True, padx=(0, SP3))
            make_label(left_rel, "Album", "meta", "secondary", "content").grid(row=0, column=0, sticky="w", pady=SP1); ttk.Entry(left_rel, textvariable=var_album).grid(row=0, column=1, sticky="we", padx=(SP3, 0), pady=SP1)
            make_label(left_rel, "AlbumArtist", "meta", "secondary", "content").grid(row=1, column=0, sticky="w", pady=SP1); ttk.Entry(left_rel, textvariable=var_albumartist).grid(row=1, column=1, sticky="we", padx=(SP3, 0), pady=SP1)
            make_label(left_rel, "Artist", "meta", "secondary", "content").grid(row=2, column=0, sticky="w", pady=SP1); ttk.Entry(left_rel, textvariable=var_artist).grid(row=2, column=1, sticky="we", padx=(SP3, 0), pady=SP1)
            make_label(left_rel, "Label", "meta", "secondary", "content").grid(row=3, column=0, sticky="w", pady=SP1); ttk.Entry(left_rel, textvariable=var_label).grid(row=3, column=1, sticky="we", padx=(SP3, 0), pady=SP1)
            make_label(left_rel, "Catalog #", "meta", "secondary", "content").grid(row=4, column=0, sticky="w", pady=SP1); ttk.Entry(left_rel, textvariable=var_catno).grid(row=4, column=1, sticky="we", padx=(SP3, 0), pady=SP1)
            make_label(left_rel, "Year", "meta", "secondary", "content").grid(row=5, column=0, sticky="w", pady=SP1); ttk.Entry(left_rel, textvariable=var_year).grid(row=5, column=1, sticky="we", padx=(SP3, 0), pady=SP1)
            make_label(left_rel, "Genre", "meta", "secondary", "content").grid(row=6, column=0, sticky="w", pady=SP1); ttk.Entry(left_rel, textvariable=var_genre).grid(row=6, column=1, sticky="we", padx=(SP3, 0), pady=SP1)
            left_rel.columnconfigure(1, weight=1)

            right_rel = make_surface(frm_rel, "Content"); right_rel.pack(side="left", fill="y")
            make_label(right_rel, "Release cover", "section", "text", "content").pack(anchor="w")
            img_rel = make_label(right_rel, "", "body", "text", "content"); img_rel.pack(pady=(SP2, SP2))

            def set_rel_cover_from_bytes(data: bytes, mime: str = "image/jpeg"):
                from PIL import Image as PILImage
                try:
                    im = PILImage.open(io.BytesIO(data)).convert("RGBA").resize((200, 200))
                    photo = ImageTk.PhotoImage(im)
                    self._rel_cover_bytes = data
                    self._rel_cover_mime = mime
                    self._rel_cover_photo = photo
                    img_rel.configure(image=photo)
                    img_rel_trk.configure(image=photo)
                    img_rel_cov.configure(image=photo)
                except Exception:
                    pass

            # Track: choisir une piste existante si pas de sélection
            if not track_path or not Path(track_path).exists():
                try:
                    for ext in (".mp3", ".flac", ".m4a", ".mp4", ".alac"):
                        files = sorted(folder.rglob(f"*{ext}"), key=lambda p: str(p.relative_to(folder)).lower())
                        if files:
                            track_path = files[0]
                            break
                except Exception:
                    track_path = None

            track_files: List[Path] = []
            for ext in (".mp3", ".flac", ".m4a", ".mp4", ".alac"):
                track_files += sorted(folder.rglob(f"*{ext}"), key=lambda p: str(p.relative_to(folder)).lower())
            trk_names = [str(p.relative_to(folder)) for p in track_files]
            var_trk_select = tk.StringVar(value=(str(Path(track_path).relative_to(folder)) if track_path else (trk_names[0] if trk_names else "")))

            def _select_track_path() -> Optional[Path]:
                rel = var_trk_select.get().strip()
                return next((x for x in track_files if str(x.relative_to(folder)) == rel), None)

            def _on_select_track(*_a):
                p = _select_track_path()
                self._prefill_track_from_context(folder, p, var_t_title, var_t_artist, var_t_trackno, var_t_discno)

            sel_trk = make_surface(frm_trk, "Content"); sel_trk.pack(fill="x", padx=(0, SP3), pady=(0, SP2))
            make_label(sel_trk, "Track file", "meta", "secondary", "content").pack(side="left")
            cb_trk = ttk.Combobox(sel_trk, state="readonly", values=trk_names, textvariable=var_trk_select, width=50)
            cb_trk.pack(side="left", padx=(SP2, 0))
            cb_trk.bind("<<ComboboxSelected>>", lambda _e=None: _on_select_track())

            var_t_title = tk.StringVar(value=(Path(track_path).stem if track_path else ""))
            var_t_artist = tk.StringVar(value=var_albumartist.get() if var_albumartist.get() else var_artist.get())
            var_t_trackno = tk.StringVar(value=""); var_t_discno = tk.StringVar(value="")
            self._prefill_track_from_context(folder, Path(track_path) if track_path else None, var_t_title, var_t_artist, var_t_trackno, var_t_discno)

            left_trk = make_surface(frm_trk, "Content"); left_trk.pack(side="left", fill="both", expand=True, padx=(0, SP3))
            make_label(left_trk, "Title", "meta", "secondary", "content").grid(row=0, column=0, sticky="w", pady=SP1); ttk.Entry(left_trk, textvariable=var_t_title).grid(row=0, column=1, sticky="we", padx=(SP3, 0), pady=SP1)
            make_label(left_trk, "Artist", "meta", "secondary", "content").grid(row=1, column=0, sticky="w", pady=SP1); ttk.Entry(left_trk, textvariable=var_t_artist).grid(row=1, column=1, sticky="we", padx=(SP3, 0), pady=SP1)
            make_label(left_trk, "Track #", "meta", "secondary", "content").grid(row=2, column=0, sticky="w", pady=SP1); ttk.Entry(left_trk, textvariable=var_t_trackno, font=self.font_num).grid(row=2, column=1, sticky="we", padx=(SP3, 0), pady=SP1)
            make_label(left_trk, "Disc #", "meta", "secondary", "content").grid(row=3, column=0, sticky="w", pady=SP1); ttk.Entry(left_trk, textvariable=var_t_discno, font=self.font_num).grid(row=3, column=1, sticky="we", padx=(SP3, 0), pady=SP1)
            left_trk.columnconfigure(1, weight=1)

            right_trk = make_surface(frm_trk, "Content"); right_trk.pack(side="left", fill="y")
            make_label(right_trk, "Release cover", "section", "text", "content").pack(anchor="w")
            img_rel_trk = make_label(right_trk, "", "body", "text", "content"); img_rel_trk.pack(pady=(SP2, SP1))
            make_label(right_trk, "Track cover", "section", "text", "content").pack(anchor="w", pady=(SP2, 0))
            img_trk = make_label(right_trk, "", "body", "text", "content"); img_trk.pack(pady=(SP2, SP2))

            def _set_trk_preview(lbl: ttk.Label, data: bytes, mime: str):
                from PIL import Image as PILImage
                try:
                    im = PILImage.open(io.BytesIO(data)).convert("RGBA").resize((200, 200))
                    ph = ImageTk.PhotoImage(im)
                    self._trk_cover_bytes = data
                    self._trk_cover_mime = mime
                    self._trk_cover_photo = ph
                    lbl.configure(image=ph)
                except Exception:
                    pass

            # Covers
            left_cov = make_surface(frm_cov, "Content"); left_cov.pack(side="left", padx=SP3, pady=SP3)
            cov_preview = make_label(left_cov, "", "body", "text", "content"); cov_preview.pack()
            sidebar = make_surface(frm_cov, "Content"); sidebar.pack(side="left", fill="y", padx=SP3, pady=SP3)
            make_label(sidebar, "Release cover", "section", "text", "content").pack(anchor="w")
            img_rel_cov = make_label(sidebar, "", "body", "text", "content"); img_rel_cov.pack(pady=(SP2, SP2))

            self._covers_gallery: Dict[str, Any] = {"items": [], "index": 0, "google": [], "google_idx": 0, "iid": folder_iid, "listbox": None, "preview": cov_preview}

            # Remplissage initial (Embedded + Local + Discogs)
            self._fill_covers_gallery(folder_iid, folder)

            def _covers_add_and_select(name: str, data: bytes, mime: str = "image/jpeg"):
                self._add_cover_item_to_gallery(name, data, mime)
                lb: Optional[tk.Listbox] = self._covers_gallery.get("listbox")
                if lb:
                    lb.selection_clear(0, "end"); lb.selection_set("end")
                    self._covers_gallery["index"] = lb.size() - 1
                cov_preview.configure(image=self._covers_gallery["items"][-1]["photo"])

            def _extract_from_selected_track():
                p = _select_track_path()
                if not p:
                    messagebox.showinfo("Cover", "Select a track first (onglet Track)."); return
                res = self._extract_embedded_image_from_file(p)
                if not res:
                    messagebox.showinfo("Cover", "No embedded cover found in selected track."); return
                data, mime = res; _covers_add_and_select(f"From track: {p.name}", data, mime)

            def _load_image_from_file():
                fp = filedialog.askopenfilename(title="Choose an image", filetypes=[("Images", "*.jpg *.jpeg *.png *.webp")], initialdir=str(folder))
                if not fp: return
                try:
                    data = Path(fp).read_bytes(); _covers_add_and_select(f"Local: {Path(fp).name}", data, "image/jpeg")
                except Exception as e:
                    messagebox.showerror("Cover", f"Error: {e}")

            Pill(sidebar, "Extract from this track", "secondary", _extract_from_selected_track, surface="content").pack(fill="x")
            Pill(sidebar, "Load image…", "secondary", _load_image_from_file, surface="content").pack(fill="x", pady=(SP1, SP2))
            Pill(sidebar, "Get it from Google", "secondary", lambda: self._google_search(folder.name, cov_preview), surface="content").pack(fill="x")

            def _open_in_browser():
                url = f"https://www.google.com/search?tbm=isch&q={self._url_encode(folder.name)}"
                try: webbrowser.open(url)
                except Exception: messagebox.showinfo("Browser", f"Open: {url}")
            Pill(sidebar, "Open in browser", "secondary", _open_in_browser, surface="content").pack(fill="x", pady=(SP1, 0))

            nav = make_surface(sidebar, "Content"); nav.pack(fill="x", pady=(SP2, 0))
            Pill(nav, "Previous", "secondary", self._google_prev, surface="content").pack(side="left", expand=True, fill="x", padx=(0, SP1))
            Pill(nav, "Next", "secondary", self._google_next, surface="content").pack(side="left", expand=True, fill="x")

            def _associate_release():
                items = self._covers_gallery["items"]; 
                if not items: messagebox.showinfo("Covers", "No image to associate."); return
                data = items[self._covers_gallery["index"]]["bytes"]
                try:
                    self._apply_release_tags(folder, var_album.get(), var_albumartist.get(), var_label.get(), var_catno.get(), var_year.get(), var_genre.get(), data, "image/jpeg")
                    self._set_cover_from_bytes(folder_iid, data); set_rel_cover_from_bytes(data, "image/jpeg")
                    messagebox.showinfo("Covers", "Image associated to release (tags).")
                except Exception as e:
                    messagebox.showerror("Covers", f"Error: {e}")

            Pill(sidebar, "Associate with the release", "secondary", _associate_release, surface="content").pack(fill="x", pady=(SP3, 0))

            listbox = tk.Listbox(sidebar, height=12, bg=self.palette.content, fg=self.palette.text, highlightthickness=0, bd=0); listbox.pack(fill="both", expand=True, pady=(SP2, 0))
            self._covers_gallery["listbox"] = listbox
            follow_palette(top, lambda: listbox.configure(bg=self.palette.content, fg=self.palette.text, selectbackground=self.palette.selection, selectforeground=self.palette.text))
            for it in self._covers_gallery["items"]: listbox.insert("end", it["name"])
            listbox.bind("<<ListboxSelect>>", lambda _e=None: (lambda i=list(listbox.curselection())[0]: self._show_cover_index(i, cov_preview))() if listbox.curselection() else None)

            # Sync release cover preview
            if self._rel_cover_photo:
                img_rel.configure(image=self._rel_cover_photo); img_rel_trk.configure(image=self._rel_cover_photo); img_rel_cov.configure(image=self._rel_cover_photo)

            if self._covers_gallery["items"]:
                listbox.selection_set(0); self._show_cover_index(0, cov_preview)

            def _save() -> None:
                self._save_tags_dialog(folder_iid, folder, _select_track_path(), var_album.get(), var_artist.get(), var_label.get(), var_catno.get(), var_year.get(), var_genre.get(), True, var_albumartist.get(), var_t_title.get(), var_t_artist.get(), var_t_trackno.get(), var_t_discno.get(), top)

            bar = make_surface(top, "Content"); bar.pack(side="bottom", fill="x", before=nb, padx=PAD, pady=SP3)
            make_hairline(top).pack(side="bottom", fill="x", before=nb)
            Pill(bar, "Save", "primary", _save, surface="content").pack(side="right")
            Pill(bar, "Close", "secondary", top.destroy, surface="content").pack(side="right", padx=(0, SP2))
            top.bind("<Escape>", lambda _e: top.destroy())
            top.bind("<Command-Return>", lambda _e: _save())
            top.update_idletasks()
            top.geometry(f"{max(860, top.winfo_reqwidth()+20)}x{min(int(self.winfo_screenheight()*0.9), top.winfo_reqheight()+20)}")
        except Exception as e:
            log.exception("ID3 editor KO: %s", e)
            if top is not None:  # sinon une fenêtre modale vide (avec grab) resterait ouverte
                try: top.destroy()
                except Exception: pass
            try: messagebox.showerror("Tags", f"Impossible d'ouvrir l'éditeur: {e}")
            except Exception: pass

    def _show_cover_index(self, idx: int, preview: ttk.Label) -> None:
        items = self._covers_gallery.get("items") or []
        if not items: preview.configure(image="", text="No cover collected.\nTry Google.", justify="center"); return
        idx = max(0, min(len(items)-1, idx))
        self._covers_gallery["index"] = idx
        preview.configure(image=items[idx]["photo"])

    # -------------------- Google only: HTTP puis fallback Playwright --------------------
    def _google_search(self, query: str, cov_preview: ttk.Label) -> None:
        def worker():
            try:
                keys = self._search_google_images(query)   # HTTP requests (+ cookies navigateur)
                if not keys:
                    # Fallback navigateur headless (Google seulement) pour accepter le consent
                    log.info("[Google] HTTP n'a rien renvoyé, fallback Playwright…")
                    data = self._google_headless_first_image(query)
                    if data:
                        key = f"data:{hashlib.sha1(data).hexdigest()}"
                        if hasattr(self, "_cache_put"): self._cache_put(key, data)
                        keys = [key]
                if not keys:
                    raise RuntimeError("Google n'a renvoyé aucun résultat (consent/antibot ?)")
                # Premier résultat uniquement
                keys = keys[:1]
                self.after(0, lambda ks=keys: self._google_apply_keys(ks))
            except Exception as ex:
                log.exception("[Google] Erreur: %s", ex)
                self.after(0, lambda msg=str(ex): cov_preview.configure(text=f"Google error: {msg}\nClick 'Open in browser' then retry.", image=""))
        threading.Thread(target=worker, daemon=True).start()

    def _google_apply_keys(self, keys: List[str]) -> None:
        self._covers_gallery["google"] = keys
        self._covers_gallery["google_idx"] = 0
        self._load_google_current()

    def _load_google_current(self) -> None:
        arr = self._covers_gallery.get("google") or []
        if not arr: return
        i = max(0, min(len(arr)-1, int(self._covers_gallery.get("google_idx", 0))))
        self._covers_gallery["google_idx"] = i
        key = arr[i]
        log.info("[Google] Load #%d/%d: %s", i+1, len(arr), key)
        try:
            data = None
            if hasattr(self, "_cache_get"): data = self._cache_get(key)
            if not data and key.lower().startswith("http"):
                import requests
                r = requests.get(key, timeout=10, headers={"User-Agent": "Mozilla/5.0"})
                if r.ok and r.content: data = r.content; 
                if data and hasattr(self, "_cache_put"): self._cache_put(key, data)
            from PIL import Image as PILImage
            valid = False
            try: PILImage.open(io.BytesIO(data or b"")).verify(); valid = True
            except Exception: valid = False
            if data and valid:
                name = "Google #1"
                items = self._covers_gallery["items"]
                if not (items and items[-1]["name"] == name):
                    self._add_cover_item_to_gallery(name, data, "image/jpeg")
                lb: Optional[tk.Listbox] = self._covers_gallery.get("listbox")
                if lb:
                    lb.selection_clear(0, "end"); lb.selection_set("end")
                    self._covers_gallery["index"] = lb.size()-1
                    prev: Optional[tk.Label] = self._covers_gallery.get("preview")
                    if prev: prev.configure(image=self._covers_gallery["items"][-1]["photo"])
        except Exception as e:
            log.debug("[Google] Load KO: %s", e)

    def _search_google_images(self, query: str) -> List[str]:
        import requests
        from PIL import Image as PILImage

        def parse_candidates(html: str) -> List[str]:
            cands: List[str] = []
            for m in re.finditer(r'<img[^>]+(?:data-iurl|data-src|srcset|src)=["\']([^"\']+)', html, re.IGNORECASE):
                u = (m.group(1) or "").strip()
                if u.startswith("http"): cands.append(u)
                elif "http" in u and ("," in u or " " in u):  # srcset
                    for p in [p.strip().split(" ")[0] for p in u.split(",")]:
                        if p.startswith("http"): cands.append(p)
            for m in re.finditer(r'/imgres\?[^"]*?imgurl=(https?[^&"]+)', html):
                from requests.utils import unquote
                u = unquote(m.group(1) or "")
                if u.startswith("http"): cands.append(u)
            for m in re.finditer(r'"ou":"(https?://[^"]+)"', html):
                u = (m.group(1) or "").strip()
                if u.startswith("http"): cands.append(u)
            cands += re.findall(r'(data:image/(?:jpeg|jpg|png|webp|gif);base64,[A-Za-z0-9+/=]+)', html, re.IGNORECASE)
            cands += re.findall(r'https?://[^\s"\'<>]+?\.(?:jpg|jpeg|png|webp|gif)(?:\?[^\s"\'<>]*)?', html, re.IGNORECASE)
            seen, uniq = set(), []
            for u in cands:
                if u not in seen:
                    seen.add(u); uniq.append(u)
            return uniq

        try:
            s = requests.Session()
            # Cookies navigateur + json local éventuel
            injected = self._load_google_cookies(s)
            log.info("[Google] Cookies from browser: %s", injected)

            headers = {
                "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Safari/605.1.15",
                "Accept-Language": "fr-FR,fr;q=0.9,en;q=0.8",
                "Referer": "https://www.google.com/",
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            }
            params = {"q": query, "tbm": "isch", "hl": "fr", "gl": "fr", "safe": "off", "udm": "2", "gbv": "1", "ijn": "0"}
            url = "https://www.google.com/search"
            log.info("[Google] Req: url=%s, params=%s", url, params)
            r = s.get(url, params=params, headers=headers, timeout=12)
            log.info("[Google] Status: %s, len=%s", r.status_code, len(r.text or ""))

            html = r.text or ""
            if len(html) < 300:
                params2 = {"q": query, "tbm": "isch", "hl": "en", "gl": "us", "safe": "off", "udm": "2", "gbv": "1", "ijn": "0"}
                r = s.get(url, params=params2, headers=headers, timeout=12)
                log.info("[Google] Retry Status: %s, len=%s", r.status_code, len(r.text or ""))
                html = r.text or ""

            cands = parse_candidates(html)
            if not cands:
                return []

            # On ne garde que le premier résultat valable
            keys: List[str] = []
            for u in cands:
                try:
                    if u.lower().startswith("data:image/"):
                        raw = u.split("base64,", 1)[1]
                        data = base64.b64decode(raw)
                        ok = False
                        try: PILImage.open(io.BytesIO(data)).verify(); ok = True
                        except Exception: ok = False
                        if ok:
                            key = f"data:{hashlib.sha1(data).hexdigest()}"
                            if hasattr(self, "_cache_put"): self._cache_put(key, data)
                            keys.append(key); break
                    else:
                        rr = s.get(u, timeout=8, headers={"User-Agent": headers["User-Agent"]}, stream=True)
                        if not rr.ok or not rr.content: continue
                        data = rr.content
                        ct = (rr.headers.get("Content-Type") or "").lower()
                        ok = ct.startswith("image/")
                        if not ok:
                            try: PILImage.open(io.BytesIO(data)).verify(); ok = True
                            except Exception: ok = False
                        if ok:
                            if hasattr(self, "_cache_put"): self._cache_put(u, data)
                            keys.append(u); break
                except Exception:
                    continue
            return keys
        except Exception as e:
            log.debug("[Google] search KO: %s", e)
            return []

    def _google_headless_first_image(self, query: str) -> Optional[bytes]:
        """
        Fallback Google-only via Playwright: ouvre la page, clique le consent, récupère la première image exploitable.
        Retourne les bytes de l’image (ou None).
        """
        try:
            from playwright.sync_api import sync_playwright  # type: ignore
        except Exception:
            log.info("[Google] Playwright non installé. pip install playwright && python -m playwright install chromium")
            return None

        def _pick_first_url(page) -> List[str]:
            urls = []
            try:
                # 1) img tags (data-iurl, data-src, src)
                urls1 = page.evaluate("""
                    () => Array.from(document.querySelectorAll('img'))
                    .map(e => e.getAttribute('data-iurl') || e.getAttribute('data-src') || e.src || '')
                    .filter(u => u && u.startsWith('http'))
                """)
                urls.extend(urls1 or [])
            except Exception:
                pass
            try:
                # 2) anchors /imgres?imgurl
                urls2 = page.evaluate("""
                    () => Array.from(document.querySelectorAll('a[href*="/imgres?imgurl="]'))
                    .map(a => {
                        try { return decodeURIComponent(new URL(a.href, location.href).searchParams.get('imgurl')||''); } catch(e){ return ''; }
                    }).filter(u => u && u.startsWith('http'));
                """)
                urls.extend(urls2 or [])
            except Exception:
                pass
            try:
                # 3) "ou":"..."
                urls3 = page.evaluate("""
                    () => Array.from(document.body.innerHTML.matchAll(/"ou":"(https?:\\/\\/[^"]+)"/g)).map(m => m[1]);
                """)
                urls.extend(urls3 or [])
            except Exception:
                pass
            # Dédup
            seen, uniq = set(), []
            for u in urls:
                if u not in seen:
                    seen.add(u); uniq.append(u)
            return uniq

        data: Optional[bytes] = None
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(
                user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Safari/605.1.15",
                locale="fr-FR",
                viewport={"width": 1200, "height": 900},
            )
            page = context.new_page()
            url = f"https://www.google.com/search?tbm=isch&q={self._url_encode(query)}"
            try:
                page.goto(url, timeout=20000, wait_until="domcontentloaded")
            except Exception:
                try: page.goto(url, timeout=20000)
                except Exception: pass

            # Tenter de cliquer le consent
            try:
                # Plusieurs variantes selon région/langue
                consent_selectors = [
                    'button:has-text("Tout accepter")',
                    'button:has-text("J’accepte")',
                    'button:has-text("Accepter tout")',
                    'button:has-text("I agree")',
                    'button:has-text("Accept all")',
                    'form[action*="consent"] button[type="submit"]',
                    '#L2AGLb',  # ancien id
                ]
                for sel in consent_selectors:
                    try:
                        loc = page.locator(sel)
                        if loc.count() > 0:
                            loc.first.click(timeout=2000)
                            page.wait_for_timeout(800)
                            break
                    except Exception:
                        continue
            except Exception:
                pass

            # Laisser charger des vignettes
            try: page.wait_for_selector("img", timeout=6000)
            except Exception: pass

            urls = _pick_first_url(page)
            log.info("[Google] Headless candidates: %d", len(urls))

            if urls:
                first = urls[0]
                try:
                    import requests
                    r = requests.get(first, timeout=10, headers={"User-Agent": "Mozilla/5.0"})
                    if r.ok and r.content:
                        # Validation PIL
                        from PIL import Image as PILImage
                        try:
                            PILImage.open(io.BytesIO(r.content)).verify()
                            data = r.content
                        except Exception:
                            data = None
                except Exception:
                    data = None

            try:
                context.close()
                browser.close()
            except Exception:
                pass

        return data

    # -------------------- Cookies navigateur + JSON local --------------------
    def _load_google_cookies(self, session) -> int:
        """
        Charge automatiquement les cookies Google depuis le navigateur (browser-cookie3).
        Fallback facultatif: data/google_cookies.json si présent.
        Retourne le nombre de cookies injectés.
        """
        count = 0
        # browser-cookie3
        try:
            import browser_cookie3 as bc3  # type: ignore
            try:
                jar = bc3.load(domain_name=".google.com")
            except Exception:
                jar = bc3.load()
            for c in jar:
                try:
                    dom = c.domain or ".google.com"
                    if "google" not in dom:
                        continue
                    session.cookies.set(c.name, c.value, domain=dom, path=(getattr(c, "path", "/") or "/"))
                    count += 1
                except Exception:
                    continue
            log.info("[Google] browser-cookie3 injected %d cookies", count)
        except Exception as e:
            log.debug("[Google] browser-cookie3 KO: %s", e)

        # Fallback fichier (optionnel)
        try:
            p = Path("data/google_cookies.json")
            if p.exists():
                obj = json.loads(p.read_text(encoding="utf-8"))
                for k, v in (obj.items() if isinstance(obj, dict) else []):
                    session.cookies.set(str(k), str(v), domain=".google.com", path="/")
                    count += 1
                log.info("[Google] json cookies injected (total=%d)", count)
        except Exception as e:
            log.debug("[Google] json cookies KO: %s", e)

        return count

    # -------------------- Navigation (facultative) --------------------
    def _google_prev(self) -> None:
        arr = self._covers_gallery.get("google") or []
        if not arr: return
        self._covers_gallery["google_idx"] = max(0, int(self._covers_gallery["google_idx"]) - 1)
        self._load_google_current()

    def _google_next(self) -> None:
        arr = self._covers_gallery.get("google") or []
        if not arr: return
        self._covers_gallery["google_idx"] = min(len(arr) - 1, int(self._covers_gallery["google_idx"]) + 1)
        self._load_google_current()

    # -------------------- Préremplissage --------------------
    _AUDIO_EXTS = (".mp3", ".flac", ".m4a", ".mp4", ".alac")

    def _folder_audio_files(self, folder: Path) -> List[Path]:
        files: List[Path] = []
        try:
            for ext in self._AUDIO_EXTS:
                files += sorted(folder.rglob(f"*{ext}"), key=lambda p: str(p.relative_to(folder)).lower())
        except Exception:
            pass
        return files

    def _prefill_release_from_context(self, folder_iid: str, folder: Path, var_album, var_artist, var_year, var_genre, var_catno, var_label) -> None:
        """Préremplit les champs Release : cache Discogs (sans réseau) > tags de la 1re piste > proposition/nom du dossier.
        N'écrase var_label (déjà initialisé au nom du label) que s'il est vide. Ne pose pas la pochette."""
        found: Dict[str, str] = {}

        def put(key: str, val: Any) -> None:
            val = str(val).strip() if val not in (None, "") else ""
            if val and not found.get(key):
                found[key] = val

        try:  # 1) release Discogs déjà en cache
            rid = (self.folder_items.get(folder_iid) or {}).get("release_id")
            det = self.release_details_cache.get(rid) if rid else None
            if det:
                put("album", det.get("title")); put("artist", det.get("artist")); put("year", det.get("year"))
                put("catno", det.get("catno")); put("genre", ", ".join(det.get("genres") or det.get("styles") or []))
        except Exception as e:
            log.debug("prefill release (discogs) KO: %s", e)
        try:  # 2) tags de la première piste
            files = self._folder_audio_files(folder)
            if files:
                from app.features.id3.id3_utils import read_tags
                t = read_tags(files[0])
                put("album", t.get("album")); put("artist", t.get("artist")); put("genre", t.get("genre"))
                put("year", (re.match(r"\d{4}", t.get("year") or "") or [""])[0])
        except Exception as e:
            log.debug("prefill release (tags) KO: %s", e)
        try:  # 3) proposition courante puis nom du dossier
            from app.services.heuristics_utils import parse_release_tokens_from_folder
            prop = self.tree.set(folder_iid, "proposal") if self.tree.exists(folder_iid) else ""
            for src in (prop, folder.name):
                tok = parse_release_tokens_from_folder(src or "")
                put("album", tok.get("title")); put("artist", tok.get("artist")); put("year", tok.get("year")); put("catno", tok.get("cat"))
        except Exception as e:
            log.debug("prefill release (tokens) KO: %s", e)

        for var, key in ((var_album, "album"), (var_artist, "artist"), (var_year, "year"), (var_genre, "genre"), (var_catno, "catno")):
            var.set(found.get(key, ""))
        if not (var_label.get() or "").strip() and found.get("label"):
            var_label.set(found["label"])

    def _prefill_track_from_context(self, folder: Path, track_path: Optional[Path], var_t_title, var_t_artist, var_t_trackno, var_t_discno) -> None:
        """Préremplit l'onglet Track depuis les tags du fichier, track_meta (n° global) et la position du nom de fichier.
        track_path None : champs laissés tels quels."""
        if not track_path:
            return
        from app.core.vinyl import parse_position, position_from_filename, strip_position_prefix
        p = Path(track_path)
        tags: Dict[str, str] = {}
        try:
            from app.features.id3.id3_utils import read_tags
            tags = read_tags(p)
        except Exception as e:
            log.debug("prefill track (tags) KO: %s", e)
        iid = next((i for i, f in self.item_paths.items() if f == p), "")
        shown_pos, global_no = (getattr(self, "track_meta", {}).get(iid) or ("", 0))
        pos = parse_position(shown_pos or position_from_filename(p.stem))

        var_t_title.set(tags.get("title") or strip_position_prefix(p.stem))
        if tags.get("artist"):
            var_t_artist.set(tags["artist"])
        no = (tags.get("track") or "").split("/")[0].strip() or (str(global_no) if global_no else (str(pos.num) if pos.num else ""))
        var_t_trackno.set(no)
        # Disque : seulement s'il est explicite dans la position (« 1-03 »)
        var_t_discno.set(str(pos.disc) if pos.kind == "number" and re.search(r"[-.]", pos.raw) else "")

    # -------------------- Galerie de covers --------------------
    def _fill_covers_gallery(self, folder_iid: str, folder: Path) -> None:
        """Remplit self._covers_gallery["items"] : embarquée, images locales (synchrone), puis Discogs (thread)."""
        gal = self._covers_gallery
        try:
            for f in self._folder_audio_files(folder):
                res = self._extract_embedded_image_from_file(f)
                if res:
                    self._add_cover_item_to_gallery(f"Embedded: {f.name}", res[0], res[1])
                    break
        except Exception as e:
            log.debug("gallery embedded KO: %s", e)
        try:
            n = 0
            for ext in (".jpg", ".jpeg", ".png", ".webp"):
                for img in sorted(folder.rglob(f"*{ext}")):
                    if n >= 8 or img.stat().st_size > 15_000_000:
                        continue
                    self._add_cover_item_to_gallery(f"Local: {img.name}", img.read_bytes(), "image/png" if ext == ".png" else "image/jpeg")
                    n += 1
        except Exception as e:
            log.debug("gallery local KO: %s", e)

        det = None
        try:
            rid = (self.folder_items.get(folder_iid) or {}).get("release_id")
            det = self.release_details_cache.get(rid) if rid else None
        except Exception:
            pass
        urls = [u for u in ((im.get("uri") or im.get("resource_url") or "") for im in ((det or {}).get("images") or [])) if u][:6]
        if not urls:
            return

        def worker() -> None:
            import requests
            for i, url in enumerate(urls, 1):
                try:
                    data = self._cache_get(url)
                    if not data:
                        r = requests.get(url, timeout=12, headers={"User-Agent": "Mozilla/5.0"})
                        if not r.ok or not r.content:
                            continue
                        data = r.content
                        self._cache_put(url, data)
                    # Fenêtre fermée entre-temps : la galerie n'est plus la courante
                    self.after(0, lambda d=data, n=i: self._covers_gallery is gal and self._add_cover_item_to_gallery(f"Discogs #{n}", d, "image/jpeg"))
                except Exception as e:
                    log.debug("gallery discogs KO: %s", e)

        threading.Thread(target=worker, daemon=True).start()

    def _add_cover_item_to_gallery(self, name: str, data: bytes, mime: str = "image/jpeg") -> None:
        """Ajoute un item {name, bytes, mime, photo} (miniature) et l'insère dans le listbox s'il existe."""
        try:
            im = Image.open(io.BytesIO(data)).convert("RGBA")
            im.thumbnail((280, 280))
            photo = ImageTk.PhotoImage(im)  # référence gardée dans l'item (sinon GC)
        except Exception as e:
            log.debug("gallery item illisible (%s): %s", name, e)
            return
        self._covers_gallery["items"].append({"name": name, "bytes": data, "mime": mime, "photo": photo})
        lb = self._covers_gallery.get("listbox")
        try:
            if lb is not None and lb.winfo_exists():
                lb.insert("end", name)
        except tk.TclError:
            pass

    # -------------------- Écriture des tags --------------------
    def _apply_release_tags(self, folder: Path, album: str, albumartist: str, label: str, catno: str, year: str, genre: str,
                            cover_bytes: Optional[bytes], mime: str = "image/jpeg") -> int:
        """Applique les tags de release à tous les fichiers audio du dossier SANS toucher aux tags de piste
        (update_tags = mise à jour partielle). `mime` est détecté depuis les octets. Retourne le nombre de fichiers
        écrits ; lève RuntimeError si certains ont échoué."""
        from app.features.id3.id3_utils import _scan_audio_files, update_tags
        ok, errs = 0, []
        for f in _scan_audio_files(folder, recursive=True):
            try:
                update_tags(f, album=album, albumartist=albumartist, label=label, catno=catno, year=year, genre=genre, cover_bytes=cover_bytes)
                ok += 1
            except Exception as e:
                errs.append(f"{f.name}: {e}")
        if errs:
            raise RuntimeError(f"{len(errs)} fichier(s) en erreur — " + "; ".join(errs[:3]))
        return ok

    def _save_tags_dialog(self, folder_iid: str, folder: Path, track_path: Optional[Path], album: str, artist: str, label: str,
                          catno: str, year: str, genre: str, apply_release_to_folder: bool, albumartist: str,
                          t_title: str, t_artist: str, t_trackno: str, t_discno: str, top: tk.Toplevel) -> None:
        """Enregistre : release sur tout le dossier (si apply_release_to_folder), puis la piste choisie, puis la pochette
        associée (self._rel_cover_bytes). Écriture en thread ; erreur → messagebox sans fermer la fenêtre."""
        if getattr(self, "_saving_tags", False):
            return
        self._saving_tags = True
        cover, mime = self._rel_cover_bytes, self._rel_cover_mime

        def work() -> None:
            errs: List[str] = []
            n = 0
            try:
                if apply_release_to_folder:
                    n = self._apply_release_tags(folder, album, albumartist or artist, label, catno, year, genre, cover, mime)
            except Exception as e:
                errs.append(str(e))
            if track_path:
                try:
                    from app.features.id3.id3_utils import update_tags
                    update_tags(Path(track_path), title=t_title, artist=t_artist, track=t_trackno, disc=t_discno)
                except Exception as e:
                    errs.append(f"{Path(track_path).name}: {e}")
            self.after(0, lambda: done(errs, n))

        def done(errs: List[str], n: int) -> None:
            self._saving_tags = False
            if errs:
                messagebox.showerror("Tags", "Enregistrement incomplet :\n" + "\n".join(errs[:5]), parent=top)
                return
            if cover:
                try: self._set_cover_from_bytes(folder_iid, cover)
                except Exception: pass
            try: top.destroy()
            except Exception: pass
            self._set_status(f"Tags enregistrés — {folder.name} ({n} fichier{'s' * (n > 1)})")

        threading.Thread(target=work, daemon=True).start()

    # -------------------- Utilitaires --------------------
    @staticmethod
    def _url_encode(s: str) -> str:
        try:
            from urllib.parse import quote
            return quote(s or "")
        except Exception:
            return s or ""
