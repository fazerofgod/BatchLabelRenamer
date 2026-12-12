from __future__ import annotations

import logging
from typing import Dict, List, Optional, Tuple

import requests

from rapidfuzz import fuzz

from app.core.models import ReleaseDetails, ReleaseSummary, TrackInfo
from app.core.utils import normalize_text

logger = logging.getLogger(__name__)

MB_BASE = "https://musicbrainz.org/ws/2"
CAA_BASE = "https://coverartarchive.org"
HEADERS = {"User-Agent": "DiscogsLabelRenamer-MB/1.0 (+local)"}

# IDs internes négatifs pour MB (map MBID -> int_id)
_INT_ID_COUNTER_START = -10_000_000


def resolve_label_mbid_by_name(name: str) -> Optional[str]:
    """
    Recherche MBID d'un label par nom.
    """
    if not name:
        return None
    try:
        params = {"query": f'name:"{name}"', "fmt": "json", "limit": 25}
        r = requests.get(f"{MB_BASE}/label", params=params, headers=HEADERS, timeout=30)
        logger.info("[MB] GET /label?q=%s status=%s", name, r.status_code)
        r.raise_for_status()
        js = r.json()
        labels = js.get("labels", []) or []
        if not labels:
            return None
        # choisir le meilleur par similarité
        norm_query = normalize_text(name)
        best = None
        best_score = -1
        for lab in labels:
            lb_name = lab.get("name") or ""
            score = int(fuzz.token_set_ratio(norm_query, normalize_text(lb_name)))
            if score > best_score:
                best = lab
                best_score = score
        return best.get("id") if best else None
    except Exception as e:
        logger.exception("[MB] resolve_label_mbid_by_name KO: %s", e)
        return None


def _make_int_id_gen() -> int:
    """
    Générateur d'ID négatifs stables en session.
    """
    current = _INT_ID_COUNTER_START
    while True:
        yield current
        current -= 1


_id_gen = _make_int_id_gen()


def fetch_label_releases_mb(label_mbid: str) -> Tuple[List[ReleaseSummary], Dict[int, str]]:
    """
    Récupère les releases d'un label MusicBrainz et renvoie:
      - Liste ReleaseSummary avec id interne négatif
      - mapping int_id -> MBID
    """
    out: List[ReleaseSummary] = []
    id_map: Dict[int, str] = {}
    offset = 0
    limit = 100
    try:
        while True:
            params = {
                "label": label_mbid,
                "inc": "labels+artist-credits",
                "fmt": "json",
                "limit": limit,
                "offset": offset,
            }
            r = requests.get(f"{MB_BASE}/release", params=params, headers=HEADERS, timeout=30)
            logger.info("[MB] GET /release?label=%s offset=%s status=%s", label_mbid, offset, r.status_code)
            r.raise_for_status()
            js = r.json()
            rels = js.get("releases", []) or []
            for it in rels:
                mbid = it.get("id")
                title = it.get("title") or ""
                # artist-credit -> "name" + joinphrase
                ac = it.get("artist-credit") or []
                artist = "".join((a.get("name") or "") + (a.get("joinphrase") or "") for a in ac) or ""
                date = it.get("date") or ""
                year = int(date[:4]) if len(date) >= 4 and date[:4].isdigit() else None
                catno = None
                for li in it.get("label-info", []) or []:
                    c = li.get("catalog-number")
                    if c:
                        catno = c
                        break
                # thumb via CAA (peut 404)
                thumb_url = f"{CAA_BASE}/release/{mbid}/front-250"

                int_id = next(_id_gen)
                id_map[int_id] = mbid

                key = normalize_text(f"{artist} {title} {catno or ''}")
                out.append(ReleaseSummary(
                    id=int_id,
                    title=title,
                    artist=artist,
                    year=year,
                    catno=catno,
                    thumb_url=thumb_url,
                    normalized_key=key,
                ))
            if len(rels) < limit:
                break
            offset += limit
    except Exception as e:
        logger.exception("[MB] fetch_label_releases_mb KO: %s", e)
    return out, id_map


def fetch_release_details_mb(mbid: str) -> ReleaseDetails:
    """
    Détails d'une release MB (tracklist, artist, year, catno, thumb_url CAA).
    """
    r = requests.get(f"{MB_BASE}/release/{mbid}", params={"inc": "recordings+artist-credits+labels+media", "fmt": "json"},
                     headers=HEADERS, timeout=30)
    logger.info("[MB] GET /release/%s status=%s", mbid, r.status_code)
    r.raise_for_status()
    js = r.json()
    title = js.get("title") or ""
    ac = js.get("artist-credit") or []
    artist = "".join((a.get("name") or "") + (a.get("joinphrase") or "") for a in ac) or ""
    date = js.get("date") or ""
    year = int(date[:4]) if len(date) >= 4 and date[:4].isdigit() else None
    catno = None
    labels = js.get("label-info", []) or js.get("label-info-list", []) or []
    for li in labels:
        c = li.get("catalog-number")
        if c:
            catno = c
            break

    tracklist: List[TrackInfo] = []
    idx = 0
    for medium in js.get("media", []) or []:
        for tr in medium.get("tracks", []) or []:
            pos = tr.get("position") or ""
            tr_title = tr.get("title") or ""
            dur_ms = tr.get("length")
            tracklist.append(TrackInfo(
                position=str(pos),
                title=tr_title,
                duration=None if dur_ms is None else str(int(dur_ms // 1000)),
                index=idx,
            ))
            idx += 1

    thumb_url = f"{CAA_BASE}/release/{js.get('id')}/front-250"

    return ReleaseDetails(
        id=-1,
        title=title,
        artist=artist,
        year=year,
        catno=catno,
        tracklist=tracklist,
        thumb_url=thumb_url,
    )
