"""Action « Absentes → Soulseek… » : ajoute à la Wishlist SoulseekQt les sorties du label absentes du dossier local."""
from __future__ import annotations

import threading
import tkinter as tk
from pathlib import Path
from tkinter import ttk, messagebox
from typing import Dict, List, Optional, Tuple

import re
import time

from app.core.persistence import pref
from app.ui.theming import PAD, SP1, SP2, SP3, apply_appearance, fade_in, follow_palette, make_hairline, make_label, make_surface
from app.ui.widgets import Pill
from app.core.vinyl import strip_position_prefix
from app.services.discogs_utils import fetch_release_details
from app.services.heuristics_utils import parse_release_tokens_from_folder
from app.services.soulseek_wishlist import DatFormatError, DatGraph, latest_dat, norm_key
from tools import releases_manquantes as rm
from tools import soulseek_wishlist as sw

_AUDIO_EXT = re.compile(r"\.(mp3|flac|wav|aiff?|m4a|ogg|opus|aac|wma|alac)$", re.I)
_AI = "Résoudre par IA…"


def build_rows(missing: List[Dict], by_title: List[Tuple[Dict, str]], dash: bool = False) -> List[Tuple[str, str, str, str, bool]]:
    """-> [(texte recherche, réf., année, note, sélectionnée)] : absentes d'abord, puis « à vérifier »."""
    rows = [(rm.search_text(r, dash), r.get("catno") or "", str(r.get("year") or ""), "", True) for r in missing]
    rows += [(rm.search_text(r, dash), r.get("catno") or "", str(r.get("year") or ""), f"≈ {folder}", False) for r, folder in by_title]
    return rows


def release_artist(proposal: str, folder_name: str) -> str:
    """Artiste d'une release : proposition affichée d'abord, sinon nom du dossier."""
    for src in (proposal, folder_name):
        if src and src != _AI:
            art = parse_release_tokens_from_folder(src).get("artist", "")
            if art:
                return art
    return ""


def _join(artist: str, title: str, dash: bool) -> str:
    """« Artiste Titre » ou, si dash et les deux présents, « Artiste - Titre » (parties nettoyées séparément)."""
    a, t = rm.clean_query(artist or ""), rm.clean_query(title or "")
    return f"{a} - {t}" if dash and a and t else rm.clean_query(f"{a} {t}")


def release_query(proposal: str, folder_name: str, dash: bool = False) -> str:
    """« Artiste Titre » d'une release (tokens de la proposition, sinon du dossier, sinon texte brut)."""
    for src in (proposal, folder_name):
        if src and src != _AI:
            tok = parse_release_tokens_from_folder(src)
            q = _join(tok.get("artist", ""), tok.get("title", ""), dash)
            if q:
                return q
    return rm.clean_query(folder_name or "")


def track_query(filename: str, parent_artist: str = "", dash: bool = False) -> str:
    """Morceau : nom de fichier sans extension ni position (« A1. », « 03 - »), « Artiste - Titre » -> « Artiste Titre »
    (ou garde le tiret si dash) ; sans artiste dans le nom, on préfixe celui de la release parente."""
    s = strip_position_prefix(_AUDIO_EXT.sub("", filename or ""))
    if " - " in s:
        return _join(*s.split(" - ", 1), dash)
    return _join(parent_artist, s, dash)


def release_track_texts(det: Dict, release_artist_name: str = "", dash: bool = False) -> List[str]:
    """Une recherche par piste Discogs : « Artiste Titre » (artiste de la piste, sinon celui de la release ;
    le « - » est omis comme partout : Soulseek lit « -mot » comme une exclusion). Sans doublon, ordre conservé."""
    titles = det.get("tracklist") or []
    artists = det.get("track_artists") or []
    fallback = release_artist_name or det.get("artist") or ""
    out: Dict[str, str] = {}
    for n, title in enumerate(titles):
        art = (artists[n] if n < len(artists) else "") or fallback
        if art.casefold() in ("various", "various artists", "unknown artist"):
            art = ""
        q = _join(art, title, dash)
        if q:
            out.setdefault(norm_key(q), q)
    return list(out.values())


def loose_key(text: str) -> str:
    """Clé insensible au format « Artiste Titre » / « Artiste - Titre » (tiret entouré d'espaces ignoré)."""
    return norm_key(re.sub(r"\s+-\s+", " ", text or ""))


def match_present(cands: List[str], present: Dict[str, List[str]]) -> List[str]:
    """Textes RÉELLEMENT présents (dans leur format d'origine) correspondant aux candidats, quel que soit le format."""
    return list(dict.fromkeys(t for c in cands for t in present.get(loose_key(c), [])))


def slsk_paths(mem) -> Tuple[Optional[Path], Optional[Path]]:
    """(dossier des données SoulseekQt, fichier des recherches) configurés ; None = défaut de l'outil."""
    d, t = pref(mem, "slsk_dir"), pref(mem, "slsk_target")
    return (Path(d).expanduser() if d else None, Path(t).expanduser() if t else None)


_WISH_CACHE: Dict[tuple, List[str]] = {}


def _wishlist(data_dir: Optional[Path]) -> List[str]:
    """Wishlist du dernier .dat, décodée une fois par version du fichier (décodage Python pur ≈ 0,2 s : il ralentit l'UI via le GIL)."""
    p = latest_dat(data_dir) if data_dir else latest_dat()
    st = p.stat()
    key = (str(p), st.st_mtime_ns, st.st_size)
    if key not in _WISH_CACHE:
        items = list(DatGraph.from_bytes(p.read_bytes()).wishlist())
        _WISH_CACHE.clear()
        _WISH_CACHE[key] = items
    return _WISH_CACHE[key]


def present_texts(data_dir: Optional[Path] = None, target: Optional[Path] = None) -> Dict[str, List[str]]:
    """loose_key -> textes présents : Wishlist du dernier .dat ∪ recherches.txt. Partiel si illisible."""
    out: Dict[str, List[str]] = {}

    def put(t: str) -> None:
        out.setdefault(loose_key(t), []).append(t)

    try:
        for t in _wishlist(data_dir):
            put(t)
    except (FileNotFoundError, DatFormatError, OSError):
        pass
    try:
        tgt = target or rm.DEFAULT_TARGET
        if tgt.is_file():
            src = sw.read_source(tgt)
            for t in [*src.wanted, *(new for _old, new in src.renames)]:
                put(t)
    except OSError:
        pass
    return out


def present_keys(data_dir: Optional[Path] = None, target: Optional[Path] = None) -> set:
    """Clés loose_key des recherches déjà présentes (les deux formats se confondent)."""
    return set(present_texts(data_dir, target))


class SlskQueue:
    """Un seul thread travailleur : regroupe les ajouts/retraits rapprochés en UN envoi (recherches.txt puis Wishlist),
    ordre préservé (la dernière opération sur un texte l'emporte). Items : (op "add"|"remove", iid, texte).
    notify(kind, items, payload) est appelé DEPUIS LE THREAD : l'appelant repasse par after(0).
    kind : ok | wait | err | timeout (attente de SoulseekQt abandonnée après max_wait secondes)."""

    def __init__(self, notify, delay: float = 0.4, retry: float = 4.0, max_wait: float = 600.0, paths=None) -> None:
        self.notify, self.delay, self.retry, self.max_wait = notify, delay, retry, max_wait
        self.paths = paths  # callable -> (dossier SoulseekQt | None, fichier de recherches | None) ; None = défauts
        self.pending: List[Tuple[str, str, str]] = []
        self.lock = threading.Lock()
        self.running = False
        self.thread = None

    def add(self, iid: str, text: str) -> None:
        self._push("add", iid, text)

    def remove(self, iid: str, text: str) -> None:
        self._push("remove", iid, text)

    def _push(self, op: str, iid: str, text: str) -> None:
        with self.lock:
            self.pending.append((op, iid, text))
            if not self.running:
                self.running = True
                self.thread = threading.Thread(target=self._run, daemon=True)
                self.thread.start()

    def _emit(self, kind: str, items: List[Tuple[str, str, str]], payload) -> None:
        try:
            self.notify(kind, items, payload)
        except Exception:  # noqa: BLE001  un notify en échec ne doit jamais tuer le travailleur
            pass

    def _run(self) -> None:
        try:
            while True:
                time.sleep(self.delay)  # laisse les clics rapprochés s'accumuler
                with self.lock:
                    batch, self.pending = self.pending, []
                    if not batch:
                        self.running = False
                        return
                self._send(batch)
        finally:
            with self.lock:  # sortie anormale : la file doit pouvoir redémarrer
                self.running = False

    @staticmethod
    def _net(items: List[Tuple[str, str, str]]) -> Tuple[List[str], List[str]]:
        """-> (textes à ajouter, textes à retirer) : une seule opération par clé, la dernière."""
        last = {norm_key(t): (op, t) for op, _i, t in items}
        return ([t for op, t in last.values() if op == "add"], [t for op, t in last.values() if op == "remove"])

    def _send(self, batch: List[Tuple[str, str, str]]) -> None:
        waiting, written, deadline = False, 0, 0.0
        data_dir, target = self.paths() if self.paths else (None, None)
        target = target or rm.DEFAULT_TARGET
        kw = {"data_dir": data_dir} if data_dir else {}
        while True:
            with self.lock:  # clics arrivés pendant l'attente : rejoignent le lot
                new, self.pending = self.pending, []
            batch += new
            if new and waiting:
                self._emit("wait", new, None)
            try:
                if written < len(batch):  # n'écrit que ce qui ne l'est pas encore (nouveaux clics compris)
                    adds, rems = self._net(batch[written:])
                    if rems:
                        rm.remove_searches(target, rems)
                    if adds:
                        rm.append_searches(target, adds, "Ajouts manuels")
                    written = len(batch)
                if sw.soulseek_running():
                    raise RuntimeError("SoulseekQt ouvert")
                adds, rems = self._net(batch)
                if rems:
                    sw.remove_from_wishlist(rems, **kw)
                if adds:
                    sw.add_to_wishlist(adds, **kw)
                self._emit("ok", batch, None)
                return
            except Exception as e:  # noqa: BLE001
                if isinstance(e, RuntimeError) and sw.soulseek_running():  # (re)tente quand SoulseekQt est quitté
                    if not waiting:
                        waiting, deadline = True, time.monotonic() + self.max_wait
                        self._emit("wait", batch, None)
                    if time.monotonic() >= deadline:
                        self._emit("timeout", batch, None)
                        return
                    time.sleep(self.retry)
                    continue
                self._emit("err", batch, str(e))
                return


class MixinSoulseek:
    # ---------- Colonne « + SLSK » ----------
    def _slsk_text(self, iid: str) -> str:
        proposal = lambda i: self.tree.set(i, "proposal")
        name = lambda i: self.item_paths[i].name if i in self.item_paths else ""
        dash = pref(self.mem, "slsk_dash")  # format des requêtes : « Artiste - Titre » si activé
        if iid in self.missing_items:
            return rm.search_text(self.missing_items[iid], dash)
        if iid in self.missing_tracks:
            art = self.missing_tracks[iid]["artist"]
            art = "" if art.casefold() in ("various", "various artists", "unknown artist") else art  # comme release_track_texts
            return track_query(self.missing_tracks[iid]["title"], art, dash)
        if self.item_is_folder.get(iid, True):
            return release_query(proposal(iid), name(iid), dash)
        parent = self.tree.parent(iid)
        return track_query(name(iid) or self.tree.item(iid, "text"), release_artist(proposal(parent), name(parent)), dash)

    def _slsk_candidates(self, iid: str) -> List[str]:
        """Textes de recherche possibles d'une ligne (ceux que l'ajout a pu écrire)."""
        if not self._slsk_is_release(iid):  # piste : sa seule requête
            return [self._slsk_text(iid)]
        if iid in self.missing_items:
            return [rm.search_text(self.missing_items[iid])]  # la comparaison ignore le format (loose_key)
        info = self.folder_items.get(iid) or {}
        name = info["path"].name if info.get("path") else ""
        cands = [release_query(self.tree.set(iid, "proposal"), name), release_query("", name)]
        rel = next((r for r in self.label_releases if r.get("id") == info.get("release_id")), None) if info.get("release_id") else None
        if rel:
            cands.append(rm.search_text(rel))
        return [c for c in dict.fromkeys(cands) if c]

    def _refresh_slsk_status(self, iids=None) -> None:
        """Pose « ✓ Soulseek » sur les lignes (racines par défaut) déjà présentes dans la Wishlist / recherches.txt (lecture en thread)."""
        roots = iids is None
        cands = {iid: self._slsk_candidates(iid) for iid in (self._all_roots() if roots else iids) if roots or iid in self.slsk.buttons}
        data_dir, target = slsk_paths(self.mem)

        def work() -> None:
            present = present_texts(data_dir, target)
            hits = {i: match_present(ts, present) for i, ts in cands.items()}  # textes réels : le retrait vise le bon format
            self.after(0, lambda: apply(hits))

        def apply(hits: Dict[str, List[str]]) -> None:
            n = 0
            for iid, texts in hits.items():
                if texts and self.tree.exists(iid) and self.slsk.state(iid) == "rest":
                    self._slsk_texts[iid] = texts
                    self.slsk.set_state(iid, "success", "✓ Soulseek")
                    n += 1

        threading.Thread(target=work, daemon=True).start()

    def _slsk_queue_get(self) -> SlskQueue:
        if getattr(self, "_slsk_queue", None) is None:
            self._slsk_queue = SlskQueue(lambda k, its, pl: self.after(0, lambda: self._slsk_event(k, its, pl)),
                                         paths=lambda: slsk_paths(self.mem))
        return self._slsk_queue

    def _slsk_add(self, iid: str) -> None:
        """Clic sur une pastille : « + SLSK » ajoute, « ✓ … » retire ; occupé / en attente -> rien."""
        state = self.slsk.state(iid)
        if state == "success":
            self._slsk_remove(iid)
            return
        if state != "rest":
            return
        text = self._slsk_text(iid)
        if not text:
            self._set_status("Rien à chercher pour cette ligne.", "error")
            return
        self.slsk.set_state(iid, "busy")
        self._slsk_texts[iid] = [text]
        self._slsk_queue_get().add(iid, text)

    def _slsk_remove(self, iid: str) -> None:
        """Retire de recherches.txt (tout de suite) et de la Wishlist (dès que SoulseekQt est fermé) ; confirmation
        préalable si le réglage « Confirmer avant de retirer » est actif."""
        texts = self._slsk_texts.get(iid) or [self._slsk_text(iid)]
        texts = [t for t in texts if t]
        if not texts:
            return
        if pref(self.mem, "slsk_confirm_remove"):
            what = f"« {texts[0]} »" if len(texts) == 1 else f"{len(texts)} recherches"
            if not messagebox.askyesno("Retirer de Soulseek", f"Retirer {what} de la liste de souhaits SoulseekQt ?", parent=self):
                return
        self.slsk.set_state(iid, "busy", "Retrait…")
        for t in texts:
            self._slsk_queue_get().remove(iid, t)

    # ---------- Split button des releases : « + SLSK » = la release, ▾ = toutes ses pistes ----------
    def _slsk_is_release(self, iid: str) -> bool:
        return iid in self.missing_items or (iid in self.folder_items and not self.tree.parent(iid))

    def _slsk_split_menu_for(self, iid: str):
        return (lambda e: self._slsk_split_popup(iid, e)) if self._slsk_is_release(iid) else None

    def _slsk_split_popup(self, iid: str, event) -> None:
        menu = tk.Menu(self, tearoff=0)
        menu.add_command(label="Ajouter la release", command=lambda: self._slsk_add(iid))
        menu.add_command(label="Ajouter toutes les tracks (une entrée par track)", command=lambda: self._slsk_add_tracks(iid))
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()

    def _slsk_track_source(self, iid: str):
        """-> (id release Discogs | None, artiste de la release, dossier local | None)."""
        if iid in self.missing_items:
            rel = self.missing_items[iid]
            return rel.get("id"), rel.get("artist") or "", None
        info = self.folder_items.get(iid) or {}
        path = info.get("path")
        return info.get("release_id"), release_artist(self.tree.set(iid, "proposal"), path.name if path else ""), path

    def _slsk_add_tracks(self, iid: str) -> None:
        """Une entrée Soulseek par piste (tracklist Discogs, sinon fichiers audio du dossier) ; ignore celles déjà présentes."""
        if self.slsk.state(iid) not in ("rest", "success"):
            return
        rid, artist, folder = self._slsk_track_source(iid)
        prev = self.slsk.state(iid), self.slsk.memory.get(iid, ("rest",))[1:]
        self.slsk.set_state(iid, "busy")

        def work() -> None:
            texts, err = [], None
            try:
                if rid:
                    det = self.release_details_cache.get(rid)
                    if not det or "track_artists" not in det:  # anciens détails en cache : sans artistes par piste
                        with self._discogs_sem:
                            det = fetch_release_details(rid)
                            self.release_details_cache[rid] = det
                    texts = release_track_texts(det, artist, pref(self.mem, "slsk_dash"))
                elif folder and folder.is_dir():
                    files = sorted((f for f in folder.rglob("*") if _AUDIO_EXT.search(f.name)), key=lambda f: str(f).casefold())
                    texts = list(dict.fromkeys(t for t in (track_query(f.name, artist, pref(self.mem, "slsk_dash")) for f in files) if t))
                keys = present_keys(*slsk_paths(self.mem))
                texts = [t for t in texts if loose_key(t) not in keys]  # déjà là : pas réécrit, donc jamais retiré par « Retirer »
            except Exception as e:  # noqa: BLE001
                err = self._friendly_error(e) if hasattr(self, "_friendly_error") else str(e)
            self.after(0, lambda: done(texts, err))

        def done(texts: List[str], err) -> None:
            if not self.tree.exists(iid):
                return
            if err or not texts:
                self.slsk.set_state(iid, prev[0], *prev[1])
                self._set_status(f"Tracks indisponibles : {err}" if err else "Aucune nouvelle track à ajouter.",
                                 "error" if err else "info")
                return
            self._slsk_texts[iid] = list(dict.fromkeys((self._slsk_texts.get(iid) if prev[0] == "success" else []) + texts))
            queue = self._slsk_queue_get()
            for t in texts:
                queue.add(iid, t)

        threading.Thread(target=work, daemon=True).start()

    def _slsk_menu(self, event) -> None:
        """Clic droit (Button-2 / Ctrl+clic Aqua) sur une ligne racine : Ajouter à / Retirer de Soulseek."""
        iid = self.tree.identify_row(event.y)
        if not iid or iid not in self.slsk.buttons:
            return
        state = self.slsk.state(iid)
        menu = tk.Menu(self, tearoff=0)
        if state == "success":
            menu.add_command(label="Retirer de Soulseek", command=lambda: self._slsk_add(iid))
        elif state == "rest":
            menu.add_command(label="Ajouter à Soulseek", command=lambda: self._slsk_add(iid))
        else:
            menu.add_command(label="En cours…", state="disabled")
        if state in ("rest", "success") and self._slsk_is_release(iid):
            menu.add_command(label="Ajouter toutes les tracks", command=lambda: self._slsk_add_tracks(iid))
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()

    def _slsk_event(self, kind: str, items: List[Tuple[str, str, str]], payload) -> None:
        """Résultat du travailleur (thread Tk)."""
        removed = [t for op, _i, t in items if op == "remove"]
        if kind == "ok":
            for op, i, _t in items:
                if op == "add":
                    self.slsk.set_state(i, "success", "✓ Soulseek")
                else:
                    self.slsk.set_state(i, "rest")
                    self._slsk_texts.pop(i, None)
            added = sum(1 for op, _i, _t in items if op == "add")
            kids = [c for i in dict.fromkeys(i for op, i, _t in items if op == "add") if self.tree.exists(i) for c in self.tree.get_children(i)]
            if kids:  # « Ajouter toutes les tracks » : les pistes dépliées passent à « ✓ Soulseek »
                self._refresh_slsk_status(kids)
            if removed:
                self._set_status("Retiré de Soulseek : " + " ; ".join(dict.fromkeys(removed)))
            if added:
                self._set_status(f"{added} ajoutée{'s' * (added > 1)} à Soulseek.")
        elif kind == "wait":
            for _op, i, _t in items:
                self.slsk.set_state(i, "wait", "En attente")
            self._set_status("En attente : SoulseekQt ouvert (quitte-le via l'icône de la barre des menus, "
                             "les changements partiront tout seuls).")
        elif kind == "timeout":
            for op, i, _t in items:  # Wishlist inchangée : on revient à l'état d'avant le clic
                self.slsk.set_state(i, *(("rest",) if op == "add" else ("success", "✓ Soulseek")))
            self._set_status("SoulseekQt ouvert : en attente annulée (recherches.txt est à jour, "
                             "la Wishlist SoulseekQt n'a pas changé).", "warning")
        else:
            for op, i, _t in items:
                self.slsk.set_state(i, *(("rest",) if op == "add" else ("success", "✓ Soulseek")))
            self._set_status(f"Échec de la mise à jour de la Wishlist : {payload}", "error")

    def on_missing_to_soulseek(self) -> None:
        releases = getattr(self, "label_releases", None) or []
        parent = Path(getattr(self.mem, "last_parent_dir", "") or "")
        if not releases:
            self._set_status("Charge d'abord un label Discogs.", "error")
            return
        if not str(parent) or str(parent) == "." or not parent.is_dir():
            self._set_status("Choisis d'abord un dossier parent valide.", "error")
            return
        missing, by_title, by_cat = rm.compare(releases, rm.list_folders(parent))
        rows = build_rows(missing, by_title, pref(self.mem, "slsk_dash"))
        if not rows:
            self._set_status("Aucune sortie absente.")
            return

        old = getattr(self, "_soulseek_top", None)
        if old is not None and old.winfo_exists():  # une seule fenêtre à la fois (Cmd+Maj+S répété)
            old.lift()
            return
        top = self._soulseek_top = tk.Toplevel(self)
        top.title(f"Sorties absentes de {parent.name}")
        top.transient(self)
        apply_appearance(top)
        top.geometry("720x460")
        top.configure(background=self.palette.content)
        fade_in(top)
        frm = make_surface(top, "Content")
        frm.pack(fill="both", expand=True, padx=PAD, pady=(PAD, 0))
        make_label(frm, f"{len(missing)} absentes, {by_cat} présentes par référence, {len(by_title)} à vérifier",
                   "section", "text", "content", anchor="w").pack(fill="x")
        make_label(frm, "Coche les sorties à ajouter à la Wishlist SoulseekQt.", "meta", "secondary", "content",
                   anchor="w").pack(fill="x", pady=(SP1, SP2))
        box = make_surface(frm, "Content")
        box.pack(fill="both", expand=True)
        tree = ttk.Treeview(box, columns=("q", "ref", "year"), show="headings", selectmode="extended")
        for col, txt, w in (("q", "Recherche", 420), ("ref", "Réf.", 110), ("year", "Année", 60)):
            tree.heading(col, text=txt)
            tree.column(col, width=w, stretch=(col == "q"))
        sb = ttk.Scrollbar(box, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=sb.set)
        tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        follow_palette(top, lambda: tree.tag_configure("verify", foreground=self.palette.tertiary))
        sel = []
        for i, (text, ref, year, note, on) in enumerate(rows):
            label = f"{text}   {note}" if note else text
            tree.insert("", "end", iid=str(i), values=(label, ref, year), tags=(() if on else ("verify",)))
            if on:
                sel.append(str(i))
        tree.selection_set(sel)

        bar = make_surface(top, "Content")
        bar.pack(side="bottom", fill="x", before=frm, padx=PAD, pady=SP3)
        make_hairline(top).pack(side="bottom", fill="x", before=frm)
        count = make_label(bar, "", "num", "secondary", "content")
        count.pack(side="left")
        btn_add = Pill(bar, "Ajouter à la Wishlist", "primary", lambda: do_add(), surface="content")
        btn_add.pack(side="right")
        Pill(bar, "Annuler", "secondary", top.destroy, surface="content").pack(side="right", padx=(0, SP2))

        def refresh_state(_e=None) -> None:
            count.configure(text=f"{len(tree.selection())} / {len(rows)} sélectionnées")

        def do_add() -> None:
            if not tree.selection():
                return
            texts = [rows[int(i)][0] for i in tree.selection()]
            while sw.soulseek_running():
                if not messagebox.askretrycancel(
                    "SoulseekQt ouvert",
                    "SoulseekQt est ouvert. Quitte-le via l'icône de la barre des menus → Quitter "
                    "(fermer la fenêtre ne suffit pas), puis Réessayer.", parent=top):
                    return
            self._soulseek_run(top, texts, parent.name)

        tree.bind("<<TreeviewSelect>>", refresh_state)
        top.bind("<Return>", lambda _e: do_add())
        top.bind("<Escape>", lambda _e: top.destroy())
        refresh_state()
        try:
            top.grab_set()
            tree.focus_set()
        except Exception:
            pass

    def _soulseek_run(self, top: tk.Toplevel, texts: List[str], folder: str) -> None:
        loader = self._make_loader("Wishlist SoulseekQt", "Ajout des recherches…", indeterminate=True)
        header = f"Absentes de « {folder} » — {getattr(self, 'label_name', '') or ''}"

        data_dir, target = slsk_paths(self.mem)

        def work() -> None:
            try:
                rm.append_searches(target or rm.DEFAULT_TARGET, texts, header)
                plan, newfile = sw.add_to_wishlist(texts, **({"data_dir": data_dir} if data_dir else {}))
                res: tuple = ("ok", plan, newfile)
            except Exception as e:  # noqa: BLE001
                res = ("err", str(e), None)
            self.after(0, lambda: done(res))

        def done(res: tuple) -> None:
            loader.destroy()
            if res[0] == "err":
                self._alert("error", "Wishlist SoulseekQt", res[1])
                return
            _, plan, newfile = res
            n, m = len(plan.add), len(plan.unchanged)
            try:
                top.destroy()
            except Exception:
                pass
            self._set_status(f"{n} recherche(s) ajoutée(s) à la Wishlist SoulseekQt.")
            self._alert(
                "info", "Wishlist SoulseekQt",
                f"{n} ajoutée(s) à la Wishlist, {m} déjà présente(s).\n"
                f"Nouveau fichier : {newfile or '—'}\nRelance SoulseekQt pour les voir.")

        threading.Thread(target=work, daemon=True).start()
