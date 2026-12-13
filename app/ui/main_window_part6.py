from __future__ import annotations

"""
MixinCoversCore (part6)
- Préférences des covers
- Cache disque pour images distantes
- Setters cover (bytes, URL, local)
- Extraction images intégrées (MP3/FLAC/MP4)
- Fallback covers pour les lignes sans image:
  Ordre imposé: local folder → Discogs → embedded audio
"""

import hashlib
import io
import logging
import threading
from pathlib import Path
from typing import Dict, Optional, Tuple

import requests
from PIL import Image, ImageDraw, ImageTk

from .theming import accent_rgb

log = logging.getLogger(__name__)


class MixinCoversCore:
    # ---------- Préférences covers ----------
    def _get_cover_prefs(self) -> Dict[str, object]:
        try:
            prefs = getattr(self.mem, "cover_prefs", {}) or {}
            ds = str(prefs.get("default_source", "embedded")).lower().strip()
            if ds not in {"embedded", "local", "discogs"}:
                ds = "embedded"
            return {"default_source": ds, "dont_overwrite": bool(prefs.get("dont_overwrite", True))}
        except Exception:
            return {"default_source": "embedded", "dont_overwrite": True}

    # ---------- Cache disque ----------
    def _cache_dir(self) -> Path:
        p = Path("data/cache")
        p.mkdir(parents=True, exist_ok=True)
        return p

    def _cache_path_for_url(self, url: str) -> Path:
        return self._cache_dir() / f"{hashlib.sha1(url.encode('utf-8')).hexdigest()}.bin"

    def _cache_get(self, url: str) -> Optional[bytes]:
        try:
            p = self._cache_path_for_url(url)
            if p.exists():
                return p.read_bytes()
        except Exception:
            pass
        return None

    def _cache_put(self, url: str, data: bytes) -> None:
        try:
            self._cache_path_for_url(url).write_bytes(data)
        except Exception:
            pass

    # ---------- Setters cover ----------
    def _render_cover(self, data: bytes, accent: tuple):
        """Rendu PIL pur (appelable hors du thread Tk) : (vignette, vignette survolée, marge gauche, côté)."""
        im = Image.open(io.BytesIO(data))
        try:
            im.draft("RGB", (256, 256))  # JPEG : décodage réduit à la source (gros fichiers locaux)
        except Exception:  # noqa: BLE001 - format sans mode brouillon
            pass
        im = im.convert("RGBA")
        side = min(im.width, im.height)
        left = (im.width - side) // 2
        top = (im.height - side) // 2
        size = int(getattr(self, "COVER_SIZE", 72))
        tile = im.crop((left, top, left + side, top + side)).resize((size, size), Image.LANCZOS)
        left_pad, right_pad = 6, 6
        rowh = int(getattr(self, "ROWH", 72))
        canvas = Image.new("RGBA", (left_pad + tile.width + right_pad, rowh), (0, 0, 0, 0))
        canvas.paste(tile, (left_pad, (rowh - tile.height) // 2), tile)
        hover = canvas.copy()
        y1 = (rowh - tile.height) // 2 - 1
        ImageDraw.Draw(hover, "RGBA").rectangle([left_pad - 1, y1, left_pad + tile.width, y1 + tile.height],
                                                outline=accent + (220,), width=2)
        return canvas, hover, left_pad, tile.width

    def _set_cover_from_bytes(self, iid: str, data: bytes, remote: bool = False, rendered=None) -> None:
        """Applique l'image de cover (bytes) sur la ligne iid (#0) ; `rendered` = _render_cover déjà fait en thread."""
        prefs = self._get_cover_prefs()
        info = getattr(self, "folder_items", {}).get(iid) or {}

        cover_is_loader = bool(info.get("cover_is_loader", False))
        if prefs["dont_overwrite"] and info.get("cover_photos") and not cover_is_loader:
            log.debug("[Cover] dont_overwrite actif: skip set_cover_from_bytes (iid=%s)", iid)
            return

        try:
            canvas, hover, left_pad, tile_w = rendered or self._render_cover(data, accent_rgb(self))
            photo = ImageTk.PhotoImage(canvas)
            photo_h = ImageTk.PhotoImage(hover)

            info["cover_photos"] = {"normal": photo, "hover": photo_h}
            info["cover_bytes"] = data  # aperçu en grand au clic sur la vignette
            info["cover_remote"] = remote  # vignette Discogs : l'aperçu peut charger l'original
            info["hover_on"] = False
            info["thumb_rel_rect"] = (left_pad, left_pad + tile_w)
            info["cover_is_loader"] = False
            self.folder_items[iid] = info

            try:
                self.tree.item(iid, image=photo)
            except Exception:
                pass

            log.info("[Cover] Applied (iid=%s)", iid)
        except Exception as e:
            log.debug("[Cover] set from bytes KO: %s", e)

    def _release_full_image(self, rid: int) -> Optional[bytes]:
        """Octets de la première image Discogs de la release en pleine résolution (appel thread ; détails mis en cache)."""
        from app.services.discogs_utils import _download_bytes, fetch_release_details
        det = self.release_details_cache.get(rid) or fetch_release_details(rid)
        self.release_details_cache[rid] = det
        u = next((im.get("uri") for im in (det.get("images") or []) if isinstance(im, dict) and im.get("uri")), "")
        return _download_bytes(u) if u else None

    def _set_cover_from_thumb(self, iid: str, url: str) -> None:
        if not url:
            return
        prefs = self._get_cover_prefs()
        info = getattr(self, "folder_items", {}).get(iid) or {}
        cover_is_loader = bool(info.get("cover_is_loader", False))
        if prefs["dont_overwrite"] and info.get("cover_photos") and not cover_is_loader:
            log.debug("[Cover] dont_overwrite actif: skip set_cover_from_thumb (iid=%s)", iid)
            return

        accent = accent_rgb(self)  # lu ici : pas d'appel Tk depuis le thread

        def worker():
            try:
                data = self._cache_get(url)
                if not data:
                    r = requests.get(url, timeout=12, headers={"User-Agent": "Mozilla/5.0"})
                    if not r.ok or not r.content:
                        return
                    data = r.content
                    self._cache_put(url, data)
                rendered = self._render_cover(data, accent)
                self.after(0, lambda: self._set_cover_from_bytes(iid, data, remote=True, rendered=rendered))
            except Exception as e:
                log.debug("[Cover] thumb worker KO: %s", e)

        threading.Thread(target=worker, daemon=True).start()

    def _set_cover_from_local_image(self, iid: str, img_path: Path) -> None:
        prefs = self._get_cover_prefs()
        info = getattr(self, "folder_items", {}).get(iid) or {}
        cover_is_loader = bool(info.get("cover_is_loader", False))
        if prefs["dont_overwrite"] and info.get("cover_photos") and not cover_is_loader:
            log.debug("[Cover] dont_overwrite actif: skip set_cover_from_local_image (iid=%s)", iid)
            return
        try:
            data = img_path.read_bytes()
            self._set_cover_from_bytes(iid, data)
        except Exception as e:
            log.debug("[Cover] set from local KO: %s", e)

    # ---------- Extraction images embarquées ----------
    def _extract_embedded_image_from_file(self, p: Path) -> Optional[Tuple[bytes, str]]:
        try:
            key = str(p.resolve())
            cache = getattr(self, "_embedded_cover_cache", {})
            cached = cache.get(key)
            if cached and abs(cached[0] - p.stat().st_mtime) < 1e-6:
                return cached[1]
        except Exception:
            cached = None

        try:
            ext = p.suffix.lower()
            if ext == ".mp3":
                from mutagen.id3 import ID3
                pics = ID3(p).getall("APIC")
                if pics:
                    apic = pics[0]
                    data, mime = bytes(apic.data), (apic.mime or "image/jpeg")
                    getattr(self, "_embedded_cover_cache", {}).update({str(p.resolve()): (p.stat().st_mtime, (data, mime))})
                    return data, mime
            elif ext == ".flac":
                from mutagen.flac import FLAC
                f = FLAC(p)
                if f.pictures:
                    pic = f.pictures[0]
                    data, mime = bytes(pic.data), (pic.mime or "image/jpeg")
                    getattr(self, "_embedded_cover_cache", {}).update({str(p.resolve()): (p.stat().st_mtime, (data, mime))})
                    return data, mime
            elif ext in (".m4a", ".mp4", ".alac"):
                from mutagen.mp4 import MP4
                m = MP4(p)
                covr = m.tags.get("covr")
                if covr:
                    data = covr[0]
                    mime = "image/jpeg"
                    getattr(self, "_embedded_cover_cache", {}).update({str(p.resolve()): (p.stat().st_mtime, (bytes(data), mime))})
                    return bytes(data), mime
        except Exception:
            return None
        return None

    # ---------- Fallback cover priorité imposée ----------
    def apply_default_cover(self, iid: str) -> None:
        """
        Fallback imposé quand aucune cover réelle n'est présente (loader ou vide):
        1) Image locale dans le dossier de la release (ou sous-dossiers)
        2) Première image Discogs de la release
        3) Première image intégrée dans les fichiers audio
        Recherche, lecture et rendu dans un thread : seul l'affichage passe par le thread Tk.
        """
        info = getattr(self, "folder_items", {}).get(iid) or {}
        if bool(info.get("cover_photos")) and not bool(info.get("cover_is_loader")):
            return
        folder = info.get("path") if isinstance(info.get("path"), Path) else None
        rid = info.get("release_id")
        det = getattr(self, "release_details_cache", {}).get(rid) if rid else None
        urls = [u for u in ((im.get("uri") or im.get("resource_url") or "") for im in ((det or {}).get("images") or [])
                            if isinstance(im, dict)) if u]
        accent = accent_rgb(self)

        def local() -> Optional[bytes]:
            if not folder or not folder.exists():
                return None
            for name in ["cover.jpg", "folder.jpg", "front.jpg", "cover.png", "folder.png", "front.png"]:
                for p in folder.rglob(name):
                    return p.read_bytes()
            for ext in (".jpg", ".jpeg", ".png", ".webp"):
                for p in folder.rglob(f"*{ext}"):
                    return p.read_bytes()
            return None

        def embedded() -> Optional[bytes]:
            if not folder or not folder.exists():
                return None
            for ext in (".mp3", ".flac", ".m4a", ".mp4", ".alac"):
                for p in folder.rglob(f"*{ext}"):
                    res = self._extract_embedded_image_from_file(p)
                    if res:
                        return res[0]
            return None

        def work() -> None:
            for step in (local, "discogs", embedded):
                try:
                    if step == "discogs":
                        if urls:
                            self.after(0, lambda: self._set_cover_from_thumb(iid, urls[0]))
                            return
                        continue
                    data = step()
                    if data:
                        rendered = self._render_cover(data, accent)
                        self.after(0, lambda: self._set_cover_from_bytes(iid, data, rendered=rendered))
                        return
                except Exception as e:  # noqa: BLE001 - étape suivante
                    log.debug("[Cover] Fallback step KO: %s", e)
            self.after(0, placeholder)

        def placeholder() -> None:
            # Aucune pochette (pour l'instant) : placeholder neutre ; cover_is_loader reste vrai
            # pour qu'une pochette arrivant plus tard (Discogs asynchrone) le remplace.
            try:
                if self.tree.exists(iid) and (self.folder_items.get(iid) or {}).get("cover_is_loader", True):
                    self._cover_placeholder_img = getattr(self, "_cover_placeholder_img", None) or self._make_cover_placeholder()
                    self.tree.item(iid, image=self._cover_placeholder_img)
            except Exception as e:
                log.debug("[Cover] Placeholder KO: %s", e)

        threading.Thread(target=work, daemon=True).start()

    def _cover_placeholder_pil(self) -> Image.Image:
        """Carré arrondi (rayon 8) fond `selection` + note ♪ en `accent_text` (palette courante)."""
        p = self.palette
        rgb = lambda c: tuple(v // 257 for v in self.winfo_rgb(c))  # noqa: E731
        rowh = int(getattr(self, "ROWH", 72))
        side = max(16, min(rowh - 8, int(getattr(self, "COVER_SIZE", 32))))
        pad = 6
        img = Image.new("RGBA", (pad + side + pad, rowh), (0, 0, 0, 0))
        d = ImageDraw.Draw(img, "RGBA")
        x0, y0 = pad, (rowh - side) // 2
        d.rounded_rectangle([x0, y0, x0 + side - 1, y0 + side - 1], radius=8, fill=rgb(p.selection) + (255,))
        c = rgb(p.accent_text) + (255,)
        cx, cy = x0 + side // 2, y0 + side // 2
        r = side // 8
        d.ellipse([cx - 2 * r, cy + r, cx, cy + 3 * r], fill=c)  # tête de note
        d.rectangle([cx - 1, cy - 3 * r, cx + 1, cy + 2 * r], fill=c)  # hampe
        d.polygon([(cx + 1, cy - 3 * r), (cx + 2 * r + 2, cy - r), (cx + 1, cy - 2 * r)], fill=c)  # crochet
        return img

    def _make_cover_placeholder(self) -> ImageTk.PhotoImage:
        """Placeholder unique ; au changement de palette l'image Tk est repeinte en place (paste) : les lignes suivent."""
        photo = ImageTk.PhotoImage(self._cover_placeholder_pil())
        if not getattr(self, "_cover_ph_bound", False):
            self._cover_ph_bound = True
            self.bind("<<PaletteChanged>>", lambda _e: getattr(self, "_cover_placeholder_img", None) and
                      self._cover_placeholder_img.paste(self._cover_placeholder_pil()), add=True)
        return photo

    # ---------- Helpers ----------
    def _find_folder_iid_by_path(self, folder: Path) -> str:
        try:
            for iid, info in getattr(self, "folder_items", {}).items():
                if info.get("path") == folder:
                    return iid
        except Exception:
            pass
        return ""
