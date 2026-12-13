"""Releases du label absentes du disque : lignes « manquantes » mêlées aux dossiers locaux, triées par catno.

Fusion idempotente (thread Tk) une fois le scan ET le chargement du label terminés (les deux ordres sont possibles)."""
from __future__ import annotations

import logging
import re
import threading
import time
from pathlib import Path
from typing import Dict, List

from rapidfuzz import process

from app.core.ownership import reconcile
from app.services.discogs_utils import fetch_release_details
from tools import releases_manquantes as rm

log = logging.getLogger(__name__)


def missing_label(rel: Dict) -> str:
    """« [CATNO] Artiste – Titre (année) » (parties absentes omises)."""
    artist = rm.clean_query(rel.get("artist") or "")
    head = " – ".join(x for x in (artist, rel.get("title") or "") if x)
    cat = (rel.get("catno") or "").strip()
    cat = "" if cat.lower() == "none" else cat
    return " ".join(x for x in (f"[{cat}]" if cat else "", head, f"({rel['year']})" if rel.get("year") else "") if x)


class MixinMissing:
    # ---------- Déclencheurs (thread Tk) ----------
    def _on_label_ready(self) -> None:
        self._label_ready = True
        self._merge_label_releases()

    def _on_scan_ready(self) -> None:
        self._scan_ready = True
        self._merge_label_releases()

    # ---------- Fusion ----------
    def _remove_missing_rows(self) -> None:
        for iid in list(self.missing_items):
            for c in self.tree.get_children(iid):
                self.missing_tracks.pop(c, None)
                self.item_is_folder.pop(c, None)
            self.slsk.remove(iid)
            self.slsk.memory.pop(iid, None)
            self.item_is_folder.pop(iid, None)
            if self.tree.exists(iid):
                self.tree.delete(iid)
        self.missing_items.clear()

    def _folder_catno(self, iid: str, by_id: Dict) -> str:
        """Catno d'un dossier : release appariée, sinon premier [CATNO] du nom."""
        info = self.folder_items.get(iid) or {}
        rel = by_id.get(info.get("release_id"))
        if rel and rel.get("catno"):
            return rel["catno"]
        m = re.search(r"\[([^\]]+)\]", info["path"].name if info.get("path") else "")
        return m.group(1) if m else ""

    def _fuzzy_pairs(self, rels: List[Dict], iids: List[str]) -> List[tuple]:
        """Repli rapidfuzz (seuil 60, comme _enrich_folder) -> [(iid, release_id)] par score décroissant."""
        titles = [r.get("title") or "" for r in rels]
        hits = []
        for iid in iids:
            best = process.extractOne(self.folder_items[iid]["path"].name, titles)
            if best and best[1] >= 60:
                hits.append((best[1], iid, rels[best[2]].get("id")))
        return [(i, r) for _s, i, r in sorted(hits, key=lambda h: -h[0])]

    def _merge_label_releases(self) -> None:
        """Idempotent : retire les lignes manquantes, rapparie, les réinsère, retrie les racines par catno."""
        if not getattr(self, "_scan_ready", False):
            return
        try:
            self._filter_release()  # tri/suppression sur l'ensemble des racines ; filtre réappliqué en fin de fusion
            self._remove_missing_rows()
            rels = self.label_releases if getattr(self, "_label_ready", False) else []
            by_id = {r.get("id"): r for r in rels}
            self._merged = bool(rels)
            missing: List[Dict] = []
            owned_paths: set = set()
            self._owned_n = self._offlabel_n = 0
            if rels:
                paths = [i["path"] for i in self.folder_items.values()]
                owned, missing = rm.match_releases(rels, paths)  # source de vérité
                by_path: Dict[Path, int] = {}
                for rid, p in owned.items():
                    by_path.setdefault(p, rid)  # 1er format = release de référence
                match_owned = {iid: by_path[i["path"]] for iid, i in self.folder_items.items() if i["path"] in by_path}
                final = reconcile(match_owned, self._fuzzy_pairs(rels, [i for i in self.folder_items if i not in match_owned]))
                # release appariée par rapidfuzz seul : retirée des manquantes (avec les autres formats de sa sortie)
                fuzzy_ids = {r for i, r in final.items() if i not in match_owned}
                groups = rm._classify(rels, paths)  # noqa: SLF001
                gone = {id(g[0]) for g, _k, _h in groups if any(r.get("id") in fuzzy_ids for r in g)}
                missing = [m for m in missing if id(m) not in gone]
                self._owned_n = sum(1 for _g, k, _h in groups if k != "missing") + len(gone)
                for iid, rid in final.items():
                    info = self.folder_items[iid]
                    old = info.get("release_id")
                    if old != rid:
                        info["release_id"] = rid
                        if old:  # id corrigé : métadonnées/tracks à refaire pour la bonne release
                            self._enrich_folder(iid, rid)
                for iid, info in self.folder_items.items():
                    if iid not in final and info.get("release_id"):  # repli rapidfuzz perdu (release prise ailleurs)
                        info["release_id"] = None
                        self._fallback_enrich(iid)
                owned_paths = {self.folder_items[i]["path"] for i in final} | set(owned.values())
                self._offlabel_n = sum(1 for i in self.folder_items.values() if i["path"] not in owned_paths)
            for iid, info in self.folder_items.items():  # marque discrète (un renommage la réécrit : revient à la prochaine fusion)
                owned_here = info["path"] in owned_paths
                self.tree.item(iid, text=info["path"].name + ("  ✓" if owned_here else ""))
            self._insert_missing_rows(missing)

            roots = list(self.tree.get_children(""))

            def key(iid: str) -> tuple:
                if iid in self.missing_items:
                    r = self.missing_items[iid]
                    return rm.catno_sort_key(r.get("catno") or "", r.get("title") or "")
                name = self.folder_items.get(iid, {}).get("path")
                return rm.catno_sort_key(self._folder_catno(iid, by_id), name.name if name else "")

            for iid in sorted(roots, key=key):
                self.tree.move(iid, "", "end")
            self._sort_asc = True  # le prochain clic sur l'en-tête trie par nom
            self.tree.heading("#0", text="Réf. ↑")
        except Exception as e:  # noqa: BLE001
            log.exception("Fusion label/scan KO: %s", e)
        self._apply_filters()
        self._update_empty_state()
        self._schedule_reflow_overlays()
        self._auto_fit_columns()
        self._refresh_slsk_status()

    def _insert_missing_rows(self, missing: List[Dict]) -> None:
        if not missing:
            return
        self._cover_placeholder_img = getattr(self, "_cover_placeholder_img", None) or self._make_cover_placeholder()
        iids = []
        for rel in missing:
            iid = self.tree.insert("", "end", text=missing_label(rel), values=("Manquant", "", ""),
                                   tags=("even", "missing"), image=self._cover_placeholder_img)
            self.missing_items[iid] = rel
            self.item_is_folder[iid] = False
            self.tree.insert(iid, "end", text="__placeholder__", values=("", "", ""))
            iids.append(iid)
        self._missing_buttons_in_batches(iids)

    def _missing_buttons_in_batches(self, iids: List[str], size: int = 25) -> None:
        """Pastilles « + SLSK » créées par paquets (une pastille = un widget) : l'interface respire entre deux paquets."""
        batch = [i for i in iids[:size] if i in self.missing_items]  # lignes retirées entre-temps (nouvelle fusion) : ignorées
        for iid in batch:
            self.slsk.ensure_button(iid, "+ SLSK", reflow=False)
        if batch:
            self.slsk.reflow_now()
        if iids[size:]:
            self.after(1, lambda: self._missing_buttons_in_batches(iids[size:], size))

    # ---------- Dépliage d'une release manquante : tracklist Discogs ----------
    def _populate_missing(self, iid: str) -> None:
        rel = self.missing_items.get(iid)
        if not rel:
            return
        for c in self.tree.get_children(iid):  # ligne d'attente gardée jusqu'à la tracklist : la release s'ouvre et garde son chevron
            if (self.tree.item(c, "text") or "") == "__placeholder__":
                self.tree.item(c, text="Chargement des pistes…")
        rid = rel.get("id")

        def work() -> None:
            det, err = self.release_details_cache.get(rid), None
            if not det:
                try:  # clic de l'utilisateur : hors de la file _discogs_sem (le limiteur de discogs_utils suffit)
                    det = self.release_details_cache.get(rid) or fetch_release_details(rid)
                    self.release_details_cache[rid] = det
                except Exception as e:  # noqa: BLE001
                    err = self._friendly_error(e)
            self.after(0, lambda: apply(det, err))

        def apply(det, err) -> None:
            if iid not in self.missing_items or not self.tree.exists(iid):
                return
            if err or not det:
                self.tree.item(iid, open=False)
                for c in self.tree.get_children(iid):
                    self.tree.item(c, text="__placeholder__")  # nouvel essai possible
                self.__dict__.setdefault("_pending_open", set()).discard(iid)
                self._set_status(f"Tracklist indisponible : {err or 'vide'}", "error")
                return
            titles, positions = det.get("tracklist") or [], det.get("positions") or []
            for c in self.tree.get_children(iid):
                self.missing_tracks.pop(c, None)
                self.tree.delete(c)
            for n, title in enumerate(titles, 1):
                pos = positions[n - 1] if n - 1 < len(positions) else ""
                child = self.tree.insert(iid, "end", text=f"{pos:<3} {n:02d} │ {title}", values=("", "", ""),
                                         tags=self._child_tags(iid, missing=True))
                self.item_is_folder[child] = False
                arts = det.get("track_artists") or []  # compilation : artiste de la piste plutôt que « Various »
                self.missing_tracks[child] = {"title": title, "artist": (arts[n - 1] if n - 1 < len(arts) else "")
                                              or det.get("artist") or rel.get("artist") or ""}
                self.slsk.ensure_button(child, "+ SLSK")  # ajout Soulseek à l'unité
            self._refresh_slsk_status(self.tree.get_children(iid))
            if iid in getattr(self, "_pending_open", ()):
                self._pending_open.discard(iid)
                self.tree.item(iid, open=True)
            self._schedule_reflow_overlays()

        threading.Thread(target=work, daemon=True).start()
