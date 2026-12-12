from __future__ import annotations

"""
Module alt_metadata
- Objectif: récupérer des métadonnées de releases électroniques (label, catno, artist, title, year, tracklist)
  via des sources alternatives gratuites quand Discogs/MusicBrainz n'ont rien de pertinent.
- Sources tentées dans cet ordre (selon completude): Beatport > Traxsource > Juno Download > Bandcamp > Deezer.
- Scraping HTML avec BeautifulSoup (gratuit), et API Deezer publique (gratuite).
- Cache disque: data/temp/alt_cache/*.json (TTL simple) pour éviter des re-scrapings.
- Sortie: JSON normalisé pour s'aligner avec vos structures (Discogs/MB).

Attention légale:
- Respectez les CGU des sites. Ce code fait un scraping "best-effort" léger (taux faible, UA, timeout).
  En cas de blocage (Cloudflare, reCAPTCHA), la source renvoie None (on continue avec les autres).
"""

import hashlib
import json
import logging
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import requests
from bs4 import BeautifulSoup

from app.core.paths import get_data_dir

log = logging.getLogger(__name__)

# Répertoires
DATA_DIR = Path(get_data_dir())
ALT_CACHE_DIR = DATA_DIR / "temp" / "alt_cache"
ALT_CACHE_DIR.mkdir(parents=True, exist_ok=True)

# HTTP
UA = "BatchLabelRenamer/1.0"
SESSION = requests.Session()
SESSION.headers.update(
    {
        "User-Agent": UA,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    }
)

REQ_TIMEOUT = 25
SOFT_DELAY = 0.6  # évite d'enchaîner trop vite (gentle)
CACHE_TTL_S = 3 * 24 * 3600  # 3 jours


@dataclass
class Track:
    index: int
    position: str
    artist: str
    title: str


@dataclass
class ReleaseMeta:
    label: str
    catalog_number: str
    artist: str
    release_title: str
    year: Optional[int]
    tracklist: List[Track]
    cover_url: str

    def to_json(self) -> Dict:
        return {
            "label": self.label or "",
            "catalog_number": self.catalog_number or "",
            "artist": self.artist or "",
            "release_title": self.release_title or "",
            "year": self.year if self.year else None,
            "tracklist": [
                {
                    "index": t.index,
                    "position": t.position,
                    "artist": t.artist,
                    "title": t.title,
                }
                for t in self.tracklist
            ],
            "cover_url": self.cover_url or "",
        }


# -----------------------------
# Utils généraux
# -----------------------------
def _sleep_gently():
    try:
        time.sleep(SOFT_DELAY)
    except Exception:
        pass


def _hash_key(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def _cache_path(key: str) -> Path:
    return ALT_CACHE_DIR / f"{_hash_key(key)}.json"


def _cache_read(key: str) -> Optional[Dict]:
    p = _cache_path(key)
    try:
        if p.exists():
            # TTL simple
            if time.time() - p.stat().st_mtime <= CACHE_TTL_S:
                return json.loads(p.read_text(encoding="utf-8", errors="ignore"))
    except Exception as e:
        log.debug("[ALT] Cache read KO: %s", e)
    return None


def _cache_write(key: str, data: Dict) -> None:
    p = _cache_path(key)
    try:
        p.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    except Exception as e:
        log.debug("[ALT] Cache write KO: %s", e)


def _req_get(url: str) -> Optional[requests.Response]:
    try:
        _sleep_gently()
        r = SESSION.get(url, timeout=REQ_TIMEOUT, allow_redirects=True)
        if r.status_code >= 200 and r.status_code < 400:
            return r
        log.debug("[ALT] GET %s -> %s", url, r.status_code)
        return None
    except Exception as e:
        log.debug("[ALT] GET KO %s: %s", url, e)
        return None


def _strip(s: Optional[str]) -> str:
    return (s or "").strip()


def _int_year(s: str) -> Optional[int]:
    s = (s or "").strip()
    m = re.search(r"(19|20)\d{2}", s)
    if m:
        try:
            return int(m.group(0))
        except Exception:
            return None
    return None


def _build_query(artist: str, title: str, catno: str) -> str:
    parts = []
    if catno:
        parts.append(catno)
    if artist:
        parts.append(artist)
    if title:
        parts.append(title)
    q = " ".join(p for p in parts if p).strip()
    return q


# -----------------------------
# Normalisation de sortie
# -----------------------------
def _meta(
    label: str,
    catalog_number: str,
    artist: str,
    release_title: str,
    year: Optional[int],
    tracks: List[Tuple[int, str, str, str]],
    cover_url: str = "",
) -> ReleaseMeta:
    tl = [
        Track(index=i, position=pos, artist=ta, title=tt) for (i, pos, ta, tt) in tracks
    ]
    return ReleaseMeta(
        label=_strip(label),
        catalog_number=_strip(catalog_number),
        artist=_strip(artist),
        release_title=_strip(release_title),
        year=year,
        tracklist=tl,
        cover_url=_strip(cover_url),
    )


# -----------------------------
# Providers
# -----------------------------
def _provider_beatport(query: str) -> Optional[ReleaseMeta]:
    """
    Beatport: pages releases (scraping léger). Peut être bloqué (Cloudflare). Best-effort.
    On tente:
      - recherche simple via /search?q=
      - puis parse 1ère page release trouvée
    """
    try:
        # 1) Search (HTML public) - si bloqué, retour None
        search_url = f"https://www.beatport.com/search?q={requests.utils.quote(query)}"
        r = _req_get(search_url)
        if not r:
            return None
        soup = BeautifulSoup(r.text, "lxml")
        # Cherche lien vers une release ("/release/...")
        rel_a = soup.select_one('a[href*="/release/"]')
        if not rel_a or not rel_a.get("href"):
            return None
        rel_url = rel_a["href"]
        if rel_url.startswith("/"):
            rel_url = "https://www.beatport.com" + rel_url

        # 2) Page release
        r2 = _req_get(rel_url)
        if not r2:
            return None
        s2 = BeautifulSoup(r2.text, "lxml")

        title = _strip((s2.select_one("h1") or {}).get_text() if s2.select_one("h1") else "")
        artist = _strip((s2.select_one('a[href*="/artist/"]') or {}).get_text() if s2.select_one('a[href*="/artist/"]') else "")
        label = _strip((s2.select_one('a[href*="/label/"]') or {}).get_text() if s2.select_one('a[href*="/label/"]') else "")
        year = _int_year(s2.get_text(" "))

        # Tracklist
        tracks: List[Tuple[int, str, str, str]] = []
        trs = s2.select('[data-ec-name="track"]') or s2.select(".track") or []
        for i, tr in enumerate(trs, start=1):
            t_artist = _strip((tr.select_one('a[href*="/artist/"]') or {}).get_text() if tr.select_one('a[href*="/artist/"]') else artist)
            t_title = _strip((tr.select_one(".buk-track-primary-title") or {}).get_text() if tr.select_one(".buk-track-primary-title") else "")
            if not t_title:
                # fallback
                tt = tr.get_text(" ")
                # heuristique: texte avant "Original Mix" ou similaire
                m = re.search(r"(.+?)\s+(Original|Extended|Mix|Remix|Dub)", tt, flags=re.IGNORECASE)
                t_title = _strip(m.group(1) if m else tt[:120])
            tracks.append((i, f"{i:02d}", t_artist, t_title))

        cover = ""
        img = s2.select_one("img") or s2.select_one('img[src*="jpg"]')
        if img and img.get("src"):
            cover = img["src"]

        # Pas de catno coté Beatport
        return _meta(label=label, catalog_number="", artist=artist or "", release_title=title or query, year=year, tracks=tracks, cover_url=cover)
    except Exception as e:
        log.debug("[ALT][Beatport] KO: %s", e)
        return None


def _provider_traxsource(query: str) -> Optional[ReleaseMeta]:
    """
    Traxsource: pages releases. Best-effort scraping.
    """
    try:
        search_url = f"https://www.traxsource.com/search?term={requests.utils.quote(query)}"
        r = _req_get(search_url)
        if not r:
            return None
        soup = BeautifulSoup(r.text, "lxml")
        rel_a = soup.select_one('a[href*="/title/"]')
        if not rel_a or not rel_a.get("href"):
            return None
        rel_url = rel_a["href"]
        if rel_url.startswith("/"):
            rel_url = "https://www.traxsource.com" + rel_url

        r2 = _req_get(rel_url)
        if not r2:
            return None
        s2 = BeautifulSoup(r2.text, "lxml")
        title = _strip((s2.select_one(".title-container h1") or {}).get_text() if s2.select_one(".title-container h1") else "")
        artist = _strip((s2.select_one('.artist a[href*="/artist/"]') or {}).get_text() if s2.select_one('.artist a[href*="/artist/"]') else "")
        label = _strip((s2.select_one('.label a[href*="/label/"]') or {}).get_text() if s2.select_one('.label a[href*="/label/"]') else "")
        year = _int_year(s2.get_text(" "))

        tracks: List[Tuple[int, str, str, str]] = []
        rows = s2.select(".tracklist .track") or s2.select(".tracks .track") or []
        for i, tr in enumerate(rows, start=1):
            t_artist = _strip((tr.select_one('.artists a') or {}).get_text() if tr.select_one('.artists a') else artist)
            t_title = _strip((tr.select_one('.title') or {}).get_text() if tr.select_one('.title') else "")
            tracks.append((i, f"{i:02d}", t_artist, t_title))

        cover = ""
        img = s2.select_one(".release-artwork img")
        if img and img.get("src"):
            cover = img["src"]

        return _meta(label=label, catalog_number="", artist=artist or "", release_title=title or query, year=year, tracks=tracks, cover_url=cover)
    except Exception as e:
        log.debug("[ALT][Traxsource] KO: %s", e)
        return None


def _provider_juno(query: str) -> Optional[ReleaseMeta]:
    """
    Juno Download: souvent accessible; parsing plus stable.
    """
    try:
        search_url = f"https://www.junodownload.com/search/?q%5Ball%5D%5B%5D={requests.utils.quote(query)}"
        r = _req_get(search_url)
        if not r:
            return None
        soup = BeautifulSoup(r.text, "lxml")
        rel_a = soup.select_one('a[href*="/products/"]')
        if not rel_a or not rel_a.get("href"):
            return None
        rel_url = rel_a["href"]
        if rel_url.startswith("/"):
            rel_url = "https://www.junodownload.com" + rel_url

        r2 = _req_get(rel_url)
        if not r2:
            return None
        s2 = BeautifulSoup(r2.text, "lxml")

        title = _strip((s2.select_one("h1") or {}).get_text() if s2.select_one("h1") else "")
        artist = _strip((s2.select_one('.artist_name a') or {}).get_text() if s2.select_one('.artist_name a') else "")
        label = _strip((s2.select_one('.label a') or {}).get_text() if s2.select_one('.label a') else "")
        # year: présent dans dt/dd ou dans le texte
        year = None
        for dd in s2.select("dd"):
            y = _int_year(dd.get_text(" "))
            if y:
                year = y
                break
        if not year:
            year = _int_year(s2.get_text(" "))

        tracks: List[Tuple[int, str, str, str]] = []
        rows = s2.select("#product_tracklist .product-track") or s2.select(".product-track")
        for i, tr in enumerate(rows, start=1):
            t_title = _strip((tr.select_one(".title") or {}).get_text() if tr.select_one(".title") else "")
            t_artist = _strip((tr.select_one(".artist a") or {}).get_text() if tr.select_one(".artist a") else artist)
            tracks.append((i, f"{i:02d}", t_artist, t_title))

        cover = ""
        img = s2.select_one("img#product_image") or s2.select_one(".product-image img")
        if img and img.get("src"):
            cover = img["src"]

        # Juno n'expose pas toujours catno
        return _meta(label=label, catalog_number="", artist=artist or "", release_title=title or query, year=year, tracks=tracks, cover_url=cover)
    except Exception as e:
        log.debug("[ALT][Juno] KO: %s", e)
        return None


def _provider_bandcamp(query: str) -> Optional[ReleaseMeta]:
    """
    Bandcamp: sans URL directe on tente une recherche basique (site bandcamp ayant ce titre).
    Très best‑effort; si non trouvé → None.
    """
    try:
        # Raccourci: bandcamp indexe souvent /search?q=
        search_url = f"https://bandcamp.com/search?q={requests.utils.quote(query)}&item_type=a"
        r = _req_get(search_url)
        if not r:
            return None
        soup = BeautifulSoup(r.text, "lxml")
        rel_a = soup.select_one('a[href*=".bandcamp.com/album/"]')
        if not rel_a or not rel_a.get("href"):
            return None
        rel_url = rel_a["href"]

        r2 = _req_get(rel_url)
        if not r2:
            return None
        s2 = BeautifulSoup(r2.text, "lxml")

        # JSON dans script "TralbumData"
        script = s2.find("script", string=lambda t: isinstance(t, str) and "TralbumData" in t)
        title = ""
        artist = ""
        label = ""
        year = _int_year(s2.get_text(" "))
        cover = ""
        tracks: List[Tuple[int, str, str, str]] = []

        if script:
            m = re.search(r"var TralbumData = ({.*?});\s*var", script.string, flags=re.S)
            if m:
                import json as _json

                try:
                    data = _json.loads(m.group(1))
                    title = _strip(data.get("current", {}).get("title") or "")
                    artist = _strip((s2.select_one('#name-section span[itemprop="byArtist"]') or {}).get_text() if s2.select_one('#name-section span[itemprop="byArtist"]') else "")
                    cover_el = s2.select_one("#tralbumArt img")
                    cover = cover_el["src"] if cover_el and cover_el.get("src") else ""
                    tjson = data.get("trackinfo") or []
                    for i, t in enumerate(tjson, start=1):
                        t_title = _strip(t.get("title") or "")
                        tracks.append((i, f"{i:02d}", artist, t_title))
                except Exception:
                    pass

        # label inexistant côté BC (utiliser nom d'owner si accessible)
        if not label:
            label = _strip((s2.select_one('#name-section a[href*=".bandcamp.com"]') or {}).get_text() if s2.select_one('#name-section a[href*=".bandcamp.com"]') else "")

        return _meta(label=label, catalog_number="", artist=artist, release_title=title or query, year=year, tracks=tracks, cover_url=cover)
    except Exception as e:
        log.debug("[ALT][Bandcamp] KO: %s", e)
        return None


def _provider_deezer(query: str) -> Optional[ReleaseMeta]:
    """
    Deezer API publique (gratuite): search album puis /album/{id}.
    Ne fournit pas de catno; label souvent présent; année dispo.
    """
    try:
        _sleep_gently()
        r = SESSION.get("https://api.deezer.com/search/album", params={"q": query}, timeout=REQ_TIMEOUT)
        js = r.json() if r.status_code == 200 else {}
        data = (js.get("data") or [])
        if not data:
            return None
        # prendre le plus pertinent
        alb = data[0]
        alb_id = alb.get("id")
        if not alb_id:
            return None
        _sleep_gently()
        r2 = SESSION.get(f"https://api.deezer.com/album/{alb_id}", timeout=REQ_TIMEOUT)
        if r2.status_code != 200:
            return None
        ajs = r2.json()
        title = _strip(ajs.get("title") or "")
        artist = _strip((ajs.get("artist") or {}).get("name") or "")
        label = _strip(ajs.get("label") or "")
        year = _int_year(ajs.get("release_date") or "")

        tracks: List[Tuple[int, str, str, str]] = []
        for i, t in enumerate(ajs.get("tracks", {}).get("data", []) or [], start=1):
            t_title = _strip(t.get("title") or "")
            t_artist = _strip((t.get("artist") or {}).get("name") or artist)
            tracks.append((i, f"{i:02d}", t_artist, t_title))

        cover = _strip(ajs.get("cover_xl") or ajs.get("cover_big") or ajs.get("cover_medium") or "")

        return _meta(label=label, catalog_number="", artist=artist, release_title=title or query, year=year, tracks=tracks, cover_url=cover)
    except Exception as e:
        log.debug("[ALT][Deezer] KO: %s", e)
        return None


# -----------------------------
# API publique du module
# -----------------------------
def find_release_metadata_fallback(
    artist: str = "",
    title: str = "",
    catno: str = "",
    year_hint: Optional[int] = None,
) -> Optional[Dict]:
    """
    Recherche multi-sources (ordre: Beatport > Traxsource > Juno > Bandcamp > Deezer) et renvoie un JSON normalisé.
    - Utilise un cache disque 3j.
    - Entrées: artist/title/catno/year_hint (facultatifs).
    """
    query = _build_query(artist, title, catno)
    if not query:
        # essaye quand même si catno uniquement?
        if catno:
            query = catno
        else:
            return None

    cache_key = f"ALT|{query}"
    cached = _cache_read(cache_key)
    if cached:
        return cached

    providers = [
        ("Beatport", _provider_beatport),
        ("Traxsource", _provider_traxsource),
        ("Juno", _provider_juno),
        ("Bandcamp", _provider_bandcamp),
        ("Deezer", _provider_deezer),
    ]
    for name, fn in providers:
        try:
            meta = fn(query)
            if meta and meta.release_title:
                if not meta.year and year_hint:
                    meta.year = year_hint
                out = meta.to_json()
                out["_source"] = name
                _cache_write(cache_key, out)
                log.info("[ALT] Fallback trouvé via %s: %s — %s", name, out.get("artist"), out.get("release_title"))
                return out
        except Exception as e:
            log.debug("[ALT] Provider %s KO: %s", name, e)
            continue

    log.info("[ALT] Aucun fallback trouvé pour: %s", query)
    return None


def build_rename_proposals_from_meta(meta: Dict) -> Dict:
    """
    A partir d'un JSON normalisé, renvoie des propositions de renommage:
    - folder_name: "[CATNO] Artist - ReleaseTitle (Year)"
    - tracks: liste de "NN - Artist - Title"
    """
    label = meta.get("label") or ""
    catno = (meta.get("catalog_number") or "").strip()
    artist = meta.get("artist") or ""
    title = meta.get("release_title") or ""
    year = meta.get("year")
    year_s = f" ({year})" if year else ""
    folder = f"{artist} - {title}{year_s}".strip()
    if catno:
        folder = f"[{catno}] {folder}"

    tracks_out: List[str] = []
    tr = meta.get("tracklist") or []
    for t in tr:
        idx = t.get("index") or 0
        t_artist = t.get("artist") or artist
        t_title = t.get("title") or ""
        nn = f"{int(idx):02d}"
        tracks_out.append(f"{nn} - {t_artist} - {t_title}".strip(" -"))

    return {"folder_name": folder, "tracks": tracks_out}
