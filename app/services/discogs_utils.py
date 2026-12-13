from __future__ import annotations

import io
import hashlib
import logging
import os
import threading
import time
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
from typing import Dict, List, Optional

import requests
from PIL import Image, ImageDraw, ImageFont, ImageTk
from requests import Response

from app.core.paths import get_data_dir

log = logging.getLogger(__name__)

BASE_API = "https://api.discogs.com"
UA = "BatchLabelRenamer/1.2"


def get_token() -> str:
    """Jeton lu à chaque appel : un changement (fenêtre Paramètres) prend effet sans redémarrage."""
    return os.environ.get("DISCOGS_TOKEN") or os.environ.get("DISCogs_TOKEN") or ""


TOKEN = get_token()  # alias rétro-compatible (valeur à l'import) ; le code interne utilise get_token()

# Cache disques pour images
CACHE_DIR = Path(get_data_dir()) / "cache" / "images"  # même base que cache_dirs() (réglages)
CACHE_DIR.mkdir(parents=True, exist_ok=True)

# -----------------------------
# Limitation de débit globale
# -----------------------------
# Discogs guidelines:
# - Auth (token): 60 req/min ≈ 1 req/s
# - Anon: 25 req/min ≈ 2.4 s / req
_RL_LOCK = threading.Lock()
_LAST_TS = 0.0  # timestamp de la dernière requête autorisée
_RETRY_UNTIL = 0.0  # fenêtre imposée suite à 429 (Retry-After)
_API_SEM = threading.Semaphore(int(os.getenv("DISCOGS_MAX_CONCURRENCY", "1")))  # 1 par défaut

def _now() -> float:
    return time.monotonic()

def _sleep_s(seconds: float) -> None:
    if seconds > 0:
        time.sleep(seconds)

def _min_interval() -> float:
    return 1.1 if get_token() else 2.5  # secondes entre requêtes API


def _headers(token: Optional[str] = None) -> Dict[str, str]:
    h = {"Accept": "application/json", "User-Agent": UA}
    token = get_token() if token is None else token
    if token:
        h["Authorization"] = f"Discogs token={token}"
    return h


def check_token(token: str) -> tuple[bool, str]:
    """Teste un jeton via /oauth/identity -> (ok, message). Ne journalise jamais le jeton."""
    try:
        r = requests.get(f"{BASE_API}/oauth/identity", headers=_headers(token), timeout=10)
    except Exception:
        return False, "Discogs injoignable"
    if r.status_code == 200:
        try:
            name = r.json().get("username") or "?"
        except Exception:
            name = "?"
        return True, f"Connecté en tant que {name}"
    if r.status_code == 401:
        return False, "Jeton refusé par Discogs"
    return False, f"Réponse inattendue de Discogs ({r.status_code})"

def _wait_for_slot() -> None:
    """Attend si nécessaire pour respecter:
    - Retry-After global (après 429)
    - Intervalle minimal entre requêtes."""
    global _LAST_TS, _RETRY_UNTIL
    with _RL_LOCK:
        now = _now()
        # Respect Retry-After (si actif)
        if _RETRY_UNTIL > now:
            wait = max(0.0, _RETRY_UNTIL - now)
            log.warning("[Discogs][RateLimit] Pause globale (Retry-After): %.2fs", wait)
            _sleep_s(wait)
            now = _now()
        # Respect intervalle minimal entre appels
        delta = now - _LAST_TS
        interval = _min_interval()
        if delta < interval:
            wait = interval - delta
            _sleep_s(wait)
        # Marque le passage
        _LAST_TS = _now()

@contextmanager
def _api_slot():
    """Réduit la concurrence: 1 requête API active à la fois (par défaut)."""
    _API_SEM.acquire()
    try:
        yield
    finally:
        _API_SEM.release()

def _get_with_retry(url: str, params: Optional[Dict] = None, retries: int = 5, timeout: float = 30) -> Response:
    """
    GET avec:
    - Sémaphore globale (concurrence limitée).
    - Rate limit côté client (intervalle mini).
    - Gestion 429 (Retry-After) globale (partagée entre threads).
    """
    global _RETRY_UNTIL
    params = params or {}
    with _api_slot():
        delay = 1.0  # backoff local si pas de Retry-After
        for attempt in range(1, retries + 1):
            _wait_for_slot()
            try:
                r = requests.get(url, headers=_headers(), params=params, timeout=timeout)
            except Exception as e:
                if attempt == retries:
                    raise
                log.warning("[Discogs] Exception réseau (tentative %s/%s): %s", attempt, retries, e)
                _sleep_s(delay)
                delay = min(delay * 2, 16.0)
                continue

            if r.status_code == 429:
                # Respecte Retry-After, sinon backoff exponentiel
                ra = r.headers.get("Retry-After")
                wait = float(ra) if ra and str(ra).isdigit() else delay
                with _RL_LOCK:
                    _RETRY_UNTIL = max(_RETRY_UNTIL, _now() + wait)
                log.warning("[Discogs] 429: attente %.1fs (tentative %s/%s)", wait, attempt, retries)
                _sleep_s(wait)
                delay = min(delay * 2, 16.0)
                continue

            # Statut non 429 → ok ou erreur
            try:
                r.raise_for_status()
            except Exception:
                # erreur serveur/HTTP → backoff court puis retry
                if 500 <= r.status_code < 600 and attempt < retries:
                    back = min(delay, 4.0)
                    log.warning("[Discogs] HTTP %s: backoff %.1fs (tentative %s/%s)", r.status_code, back, attempt, retries)
                    _sleep_s(back)
                    delay = min(delay * 2, 16.0)
                    continue
                # lève l'erreur pour remontée claire
                raise

            # Pacing doux post-succès
            _sleep_s(0.05)
            return r

        # Dernière chance (devrait être retourné avant)
        r = requests.get(url, headers=_headers(), params=params, timeout=30)
        r.raise_for_status()
        return r

# -----------------------------
# Endpoints API
# -----------------------------
def get_label_id(input_str: str) -> int:
    s = (input_str or "").strip()
    if s.isdigit():
        return int(s)
    if "/label/" in s:
        seg = s.split("/label/")[1].split("/")[0]
        if "-" in seg and seg.split("-")[0].isdigit():
            return int(seg.split("-")[0])
        if seg.isdigit():
            return int(seg)
    raise ValueError("Label introuvable: id ou URL /label/<id>-slug attendu.")

def search_labels(query: str, per_page: int = 10, timeout: float = 10) -> List[Dict]:
    """Recherche de labels par nom (jeton requis). Lève en cas d'échec : l'appelant gère l'erreur."""
    r = _get_with_retry(f"{BASE_API}/database/search",
                        params={"q": query, "type": "label", "per_page": per_page}, retries=2, timeout=timeout)
    out: List[Dict] = []
    for it in (r.json() or {}).get("results", []) or []:
        try:
            lid, uri = int(it.get("id")), str(it.get("uri") or "")
        except (TypeError, ValueError, AttributeError):
            continue
        if lid and uri.startswith("/label/"):
            out.append({"id": lid, "title": str(it.get("title") or ""),
                        "url": "https://www.discogs.com" + uri, "thumb": str(it.get("thumb") or "")})
    return out


def _fold(s: str) -> str:
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFKD", s or "") if not unicodedata.combining(c)).casefold().strip()


def rank_label_results(query: str, results: List[Dict]) -> List[Dict]:
    """Tri par pertinence (exact insensible casse/accents en tête, puis rapidfuzz) ; stable ; ajoute « score » 0-100."""
    from rapidfuzz import fuzz
    q = _fold(query)
    out = []
    for r in results:
        t = _fold(r.get("title", ""))
        score = 100 if t == q else int(min(99, max(fuzz.token_set_ratio(q, t), fuzz.ratio(q, t))))
        out.append({**r, "score": score})
    return sorted(out, key=lambda r: -r["score"])  # sorted est stable


def fetch_label_info(label_id: int) -> Dict[str, str]:
    """Un seul GET /labels/{id} : {"name", "image"} (image primary de préférence, uri150 sinon uri ; "" si aucune)."""
    js = _get_with_retry(f"{BASE_API}/labels/{label_id}").json() or {}
    imgs = [i for i in (js.get("images") or []) if isinstance(i, dict)]
    imgs.sort(key=lambda i: i.get("type") != "primary")  # tri stable : primary en tête
    image = next((i.get("uri150") or i.get("uri") for i in imgs if i.get("uri150") or i.get("uri")), "")
    return {"name": js.get("name", "") or "", "image": image or ""}


def label_image_full(label_id: int) -> str:
    """URL de l'image du label en pleine résolution (primary de préférence), "" si aucune."""
    js = _get_with_retry(f"{BASE_API}/labels/{label_id}").json() or {}
    imgs = sorted((i for i in (js.get("images") or []) if isinstance(i, dict)), key=lambda i: i.get("type") != "primary")
    return next((i.get("uri") for i in imgs if i.get("uri")), "")


def fetch_label_name(label_id: int) -> str:
    return fetch_label_info(label_id)["name"]


def fetch_label_releases(label_id: int) -> List[Dict]:
    items: List[Dict] = []
    page, pages = 1, 1
    while page <= pages:
        url = f"{BASE_API}/labels/{label_id}/releases"
        r = _get_with_retry(url, params={"page": page, "per_page": 100, "sort": "year", "sort_order": "asc"})
        js = r.json()
        if page == 1:
            pages = int((js.get("pagination", {}) or {}).get("pages", 1) or 1)
        for it in js.get("releases", []) or []:
            rid = it.get("id") or it.get("main_release")
            title = it.get("title") or ""
            thumb = it.get("thumb") or ""
            if rid and title:
                items.append({"id": int(rid), "title": title, "thumb_url": thumb,
                              "artist": it.get("artist") or "", "catno": it.get("catno") or "",
                              "year": it.get("year") or 0})
        page += 1
    return items

def fetch_release_details(release_id: int) -> Dict:
    url = f"{BASE_API}/releases/{release_id}"
    js = _get_with_retry(url).json()

    artist = ""
    try:
        if js.get("artists"):
            artist = ", ".join(a.get("name", "") for a in js["artists"] if a.get("name"))
    except Exception:
        artist = js.get("artist", "") or ""

    title = js.get("title") or ""
    year = js.get("year") or None
    catno = ""
    try:
        if js.get("labels"):
            catno = (js["labels"][0].get("catno") or "").strip()
    except Exception:
        pass

    # Discogs : "heading" = intertitre (pas une piste) ; "index" = piste regroupant des sous-pistes (A1a, A1b...)
    entries = []
    for t in js.get("tracklist") or []:
        kind = t.get("type_") or "track"
        if kind == "heading":
            continue
        if kind == "index" and t.get("sub_tracks"):
            entries.extend(t["sub_tracks"])
        else:
            entries.append(t)
    entries = [t for t in entries if (t.get("title") or "").strip()]
    tracklist = [t.get("title") or "" for t in entries]
    positions = [(t.get("position") or "").strip() for t in entries]
    # artiste propre à la piste (compilations, featurings) ; "" = celui de la release
    track_artists = [", ".join(a.get("name", "") for a in (t.get("artists") or []) if a.get("name")) for t in entries]
    images = js.get("images") or []
    cover_url = ""
    if images:
        cover_url = images[0].get("uri") or images[0].get("resource_url") or ""

    genres = js.get("genres") or []
    styles = js.get("styles") or []

    return {
        "id": int(release_id),
        "artist": artist,
        "title": title,
        "year": int(year) if year else None,
        "catno": catno,
        "tracklist": tracklist,
        "positions": positions,
        "track_artists": track_artists,
        "images": images,
        "cover_url": cover_url,
        "genres": genres,
        "styles": styles,
    }

# -----------------------------
# Images (cache disque)
# -----------------------------
def _cache_path(url: str) -> Path:
    h = hashlib.sha256(url.encode("utf-8")).hexdigest()
    return CACHE_DIR / f"{h}.bin"

@lru_cache(maxsize=1024)
def _download_bytes(url: str) -> Optional[bytes]:
    try:
        if not url:
            return None
        cp = _cache_path(url)
        if cp.exists():
            return cp.read_bytes()
        r = requests.get(url, headers=_headers(), timeout=30)  # images: pas de 429 API (CDN)
        r.raise_for_status()
        cp.write_bytes(r.content)
        return r.content
    except Exception as e:
        log.debug("Download image KO: %s", e)
        return None

def download_tiles(urls: List[str], target_size: int) -> List[Image.Image]:
    tiles: List[Image.Image] = []
    for u in urls or []:
        b = _download_bytes(u)
        if not b:
            continue
        try:
            im = Image.open(io.BytesIO(b)).convert("RGBA")
            w0, h0 = im.size
            side = min(w0, h0)
            left = (w0 - side) // 2
            top = (h0 - side) // 2
            im = im.crop((left, top, left + side, top + side)).resize((target_size, target_size), Image.LANCZOS)
            tiles.append(im)
        except Exception:
            continue
    return tiles

def _measure(draw: ImageDraw.ImageDraw, text: str, font: Optional[ImageFont.ImageFont]) -> tuple[int, int]:
    try:
        if hasattr(draw, "textbbox"):
            x0, y0, x1, y1 = draw.textbbox((0, 0), text, font=font)
            return max(0, x1 - x0), max(0, y1 - y0)
    except Exception:
        pass
    try:
        w = int(draw.textlength(text, font=font)) if hasattr(draw, "textlength") else max(1, len(text) * 7)
        h = 12
        return w, h
    except Exception:
        return max(1, len(text) * 7), 12

def make_loading_chip(text: str, row_h: int, cover_size: int = 0, palette=None, widget=None) -> ImageTk.PhotoImage:
    """
    Petite puce “chargement” discrète. Intègre 10 px avant et après l’image.
    Avec cover_size/palette/widget : suit la taille de pochette et la palette courante (fond `selection`).
    """
    h = max(16, min(row_h - 8, cover_size)) if cover_size else max(20, row_h - 8)
    fill = (200, 200, 200, 255)
    if palette is not None and widget is not None:
        try:
            fill = tuple(v // 257 for v in widget.winfo_rgb(palette.selection)) + (255,)
        except Exception:
            pass
    left_pad = 10
    right_pad = 10
    w = left_pad + h + right_pad
    canvas = Image.new("RGBA", (w, row_h), (0, 0, 0, 0))
    body = Image.new("RGBA", (h, h), fill)
    canvas.paste(body, (left_pad, (row_h - h) // 2))
    return ImageTk.PhotoImage(canvas)
