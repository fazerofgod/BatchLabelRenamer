from __future__ import annotations
import io
import logging
from pathlib import Path
from typing import Dict, List, Optional, Tuple, Any, Iterable, Union

from PIL import Image

logger = logging.getLogger(__name__)

# Mutagen (ID3/FLAC/MP4)
try:
    from mutagen.id3 import (
        ID3, APIC, TIT2, TPE1, TALB, TDRC, TRCK, TCON, COMM, ID3NoHeaderError
    )
    from mutagen.flac import FLAC, Picture
    from mutagen.mp4 import MP4, MP4Cover
    HAS_MUTAGEN = True
except Exception:
    HAS_MUTAGEN = False


AUDIO_EXTS = {".mp3", ".flac", ".wav", ".aiff", ".aif", ".m4a", ".mp4", ".alac", ".ogg", ".opus", ".wv"}


def _need_mutagen() -> None:
    if not HAS_MUTAGEN:
        logger.error("La fonctionnalité ID3 nécessite 'mutagen'. Installez-le (pip install mutagen).")
        raise RuntimeError("La fonctionnalité ID3 nécessite le paquet 'mutagen'.")


def _detect_image_format(data: bytes) -> Tuple[str, Optional[int]]:
    """
    Détecte le MIME (et pour MP4, le code imageformat de MP4Cover).
    Retour: (mime, mp4_format or None)
    """
    if not data or len(data) < 8:
        return "image/jpeg", None
    b0 = data[:12]
    if b0.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png", (MP4Cover.FORMAT_PNG if HAS_MUTAGEN else None)
    if b0.startswith(b"\xff\xd8\xff"):
        return "image/jpeg", (MP4Cover.FORMAT_JPEG if HAS_MUTAGEN else None)
    if b0[:4] == b"RIFF" and b0[8:12] == b"WEBP":
        # WEBP: FLAC ok, APIC/MP4 préfèrent JPEG/PNG
        return "image/webp", None
    return "image/jpeg", (MP4Cover.FORMAT_JPEG if HAS_MUTAGEN else None)


def _normalize_tags_map(tags: Any) -> Dict[str, str]:
    """
    Accepte dict, liste de tuples (k, v), liste de dicts → dict plat {k: v}.
    Ignore les valeurs None; convertit en str.
    """
    if tags is None:
        return {}
    if isinstance(tags, dict):
        src = tags.items()
    elif isinstance(tags, (list, tuple)):
        # liste de tuples [(k, v)] ou liste de dicts [{"k":"v"}, ...]
        collected: List[Tuple[str, Any]] = []
        for it in tags:
            if isinstance(it, dict):
                collected.extend(list(it.items()))
            elif isinstance(it, (list, tuple)) and len(it) == 2:
                collected.append((it[0], it[1]))
        src = collected
    else:
        # type inconnu
        try:
            src = list(tags.items())  # mapping-like
        except Exception:
            return {}
    out: Dict[str, str] = {}
    for k, v in src:
        if k is None or v is None:
            continue
        ks = str(k).strip()
        vs = str(v).strip()
        if ks:
            out[ks] = vs
    return out


def _ensure_cover_bytes(cover_input: Any) -> Optional[bytes]:
    """
    Retourne des bytes pour la jaquette à partir de:
    - bytes
    - Path / str chemin
    - URL (str http/https)
    - PIL.Image.Image
    - ReleaseDetails-like (avec attribut cover_url ou images[0].url)
    """
    if cover_input is None:
        return None
    # bytes
    if isinstance(cover_input, (bytes, bytearray)):
        return bytes(cover_input)
    # Path ou str chemin
    if isinstance(cover_input, Path):
        try:
            return cover_input.read_bytes()
        except Exception:
            return None
    if isinstance(cover_input, str):
        s = cover_input.strip()
        # URL
        if s.lower().startswith(("http://", "https://")):
            try:
                import requests
                headers = {"User-Agent": "BatchLabelRenamer/1.0"}
                r = requests.get(s, timeout=30, headers=headers)
                r.raise_for_status()
                return r.content
            except Exception as e:
                logger.warning("Téléchargement cover URL KO (%s): %s", s, e)
                return None
        # chemin fichier
        p = Path(s)
        if p.exists() and p.is_file():
            try:
                return p.read_bytes()
            except Exception:
                return None
        return None
    # PIL Image
    try:
        from PIL.Image import Image as PILImage
        if isinstance(cover_input, PILImage):
            bio = io.BytesIO()
            fmt = "PNG"
            try:
                fmt = "PNG" if cover_input.mode in ("RGBA", "LA") else "JPEG"
            except Exception:
                fmt = "PNG"
            cover_input.save(bio, format=fmt)
            return bio.getvalue()
    except Exception:
        pass
    # ReleaseDetails-like
    try:
        url = None
        if hasattr(cover_input, "cover_url") and cover_input.cover_url:
            url = cover_input.cover_url
        elif hasattr(cover_input, "images") and cover_input.images:
            img0 = cover_input.images[0]
            url = getattr(img0, "url", None) or getattr(img0, "resource_url", None)
        if url:
            return _ensure_cover_bytes(str(url))
    except Exception:
        pass
    return None


def read_cover(p: Path) -> Optional[bytes]:
    _need_mutagen()
    try:
        ext = p.suffix.lower()
        if ext == ".mp3":
            try:
                tags = ID3(p)
                for k in tags.getall("APIC"):
                    if isinstance(k, APIC) and getattr(k, "type", 3) == 3:
                        return bytes(k.data or b"")
            except ID3NoHeaderError:
                return None
        elif ext == ".flac":
            f = FLAC(p)
            if f.pictures:
                return bytes(f.pictures[0].data or b"")
        elif ext in (".m4a", ".mp4", ".alac"):
            mp = MP4(p)
            covr = mp.tags.get("covr") if mp.tags else None
            if covr:
                return bytes(covr[0])
    except Exception as e:
        logger.debug("read_cover: %s", e)
    return None


def read_tags(p: Path) -> Dict[str, str]:
    _need_mutagen()
    out: Dict[str, str] = {}
    try:
        ext = p.suffix.lower()
        if ext == ".mp3":
            try:
                t = ID3(p)
            except ID3NoHeaderError:
                return out
            out["title"] = str(t.get("TIT2", ""))
            out["artist"] = str(t.get("TPE1", ""))
            out["album"] = str(t.get("TALB", ""))
            out["year"] = str(t.get("TDRC", ""))
            out["track"] = str(t.get("TRCK", ""))
            out["genre"] = str(t.get("TCON", ""))
            out["comment"] = str(t.get("COMM::eng", ""))
        elif ext == ".flac":
            f = FLAC(p)
            for k in ("title", "artist", "album", "date", "tracknumber", "genre", "comment"):
                if k in f:
                    out_map = {"date": "year", "tracknumber": "track"}
                    out[out_map.get(k, k)] = f[k][0]
        elif ext in (".m4a", ".mp4", ".alac"):
            m = MP4(p)
            mp4_map = {
                "\xa9nam": "title",
                "\xa9ART": "artist",
                "\xa9alb": "album",
                "\xa9day": "year",
                "\xa9gen": "genre",
                "desc": "comment",
            }
            for k, to in mp4_map.items():
                if k in m.tags:
                    v = m.tags[k]
                    if k == "trkn" and isinstance(v, list) and v and isinstance(v[0], tuple):
                        out["track"] = str(v[0][0])
                    else:
                        out[to] = v[0] if isinstance(v, list) else v
    except Exception as e:
        logger.debug("read_tags: %s", e)
    return out


def clear_tags(p: Path) -> None:
    _need_mutagen()
    try:
        ext = p.suffix.lower()
        if ext == ".mp3":
            try:
                t = ID3(p)
            except ID3NoHeaderError:
                t = ID3()
            for frame in list(t.keys()):
                if frame.startswith(("T", "COMM", "APIC")):
                    try:
                        del t[frame]
                    except Exception:
                        pass
            t.save(p)
        elif ext == ".flac":
            f = FLAC(p)
            f.delete()
            f.save()
        elif ext in (".m4a", ".mp4", ".alac"):
            m = MP4(p)
            for k in list(m.tags.keys()) if m.tags else []:
                if k in ("\xa9nam", "\xa9ART", "\xa9alb", "\xa9day", "\xa9gen", "trkn", "desc", "covr"):
                    try:
                        del m.tags[k]
                    except Exception:
                        pass
            m.save()
    except Exception as e:
        logger.warning("clear_tags(%s): %s", p, e)


def write_tags(p: Path, new_tags: Any, cover_bytes: Optional[bytes] = None, remove_cover: bool = False) -> None:
    """
    Écrit les tags (title/artist/album/year/track/genre/comment) + jaquette si cover_bytes fourni.
    - MP3: APIC type=3 (front cover), remplacement propre des APIC.
    - FLAC: Picture type=3.
    - MP4/M4A: 'covr' avec MP4Cover (JPEG/PNG).
    """
    _need_mutagen()
    tags_map = _normalize_tags_map(new_tags)
    ext = p.suffix.lower()
    try:
        if ext == ".mp3":
            try:
                t = ID3(p)
            except ID3NoHeaderError:
                t = ID3()

            # Remove frames before rewriting (évite doublons)
            for code in ("TIT2", "TPE1", "TALB", "TDRC", "TRCK", "TCON", "COMM"):
                try:
                    t.delall(code)
                except Exception:
                    pass

            def add_text(frame_cls, key: str):
                val = (tags_map.get(key) or "").strip()
                if val:
                    t.add(frame_cls(encoding=3, text=val))

            add_text(TIT2, "title")
            add_text(TPE1, "artist")
            add_text(TALB, "album")
            add_text(TDRC, "year")
            add_text(TRCK, "track")
            add_text(TCON, "genre")
            com = (tags_map.get("comment") or "").strip()
            if com:
                t.add(COMM(encoding=3, desc="", text=com, lang="eng"))

            # Cover
            if remove_cover:
                try:
                    t.delall("APIC")
                except Exception:
                    pass
            if cover_bytes:
                mime, _fmt = _detect_image_format(cover_bytes)
                try:
                    t.delall("APIC")
                except Exception:
                    pass
                t.add(APIC(encoding=3, mime=mime, type=3, desc="Cover", data=cover_bytes))

            t.save(p)

        elif ext == ".flac":
            f = FLAC(p)
            def set_v(key_file: str, key_map: str):
                val = (tags_map.get(key_map) or "").strip()
                if val:
                    f[key_file] = [val]
                elif key_file in f:
                    try:
                        del f[key_file]
                    except Exception:
                        pass

            set_v("title", "title")
            set_v("artist", "artist")
            set_v("album", "album")
            set_v("date", "year")
            set_v("tracknumber", "track")
            set_v("genre", "genre")
            set_v("comment", "comment")

            if remove_cover:
                f.clear_pictures()
            if cover_bytes:
                mime, _fmt = _detect_image_format(cover_bytes)
                pic = Picture()
                pic.data = cover_bytes
                pic.type = 3
                pic.mime = mime
                try:
                    im = Image.open(io.BytesIO(cover_bytes))
                    pic.width, pic.height = im.size
                    pic.depth = 24
                except Exception:
                    pass
                f.clear_pictures()
                f.add_picture(pic)
            f.save()

        elif ext in (".m4a", ".mp4", ".alac"):
            m = MP4(p)
            # Clear
            for k in ("\xa9nam", "\xa9ART", "\xa9alb", "\xa9day", "\xa9gen", "trkn", "desc"):
                try:
                    if m.tags and k in m.tags:
                        del m.tags[k]
                except Exception:
                    pass

            mp4_map = {
                "\xa9nam": "title",
                "\xa9ART": "artist",
                "\xa9alb": "album",
                "\xa9day": "year",
                "\xa9gen": "genre",
                "desc": "comment",
            }
            for atom, key in mp4_map.items():
                val = (tags_map.get(key) or "").strip()
                if val:
                    m.tags[atom] = [val]

            trk = (tags_map.get("track") or "").strip()
            if trk:
                try:
                    n = int(trk.split("/")[0])
                    m.tags["trkn"] = [(n, 0)]
                except Exception:
                    pass

            if remove_cover and m.tags.get("covr"):
                try:
                    del m.tags["covr"]
                except Exception:
                    pass
            if cover_bytes:
                mime, fmt = _detect_image_format(cover_bytes)
                if fmt is not None:
                    m.tags["covr"] = [MP4Cover(cover_bytes, imageformat=fmt)]
                else:
                    m.tags["covr"] = [MP4Cover(cover_bytes, imageformat=MP4Cover.FORMAT_JPEG)]
            m.save()
        else:
            logger.info("write_tags: format non supporté pour %s", p.suffix)
    except Exception as e:
        logger.warning("write_tags(%s) KO: %s", p, e)


def update_tags(
    p: Path,
    *,
    album: Optional[str] = None, artist: Optional[str] = None, albumartist: Optional[str] = None,
    label: Optional[str] = None, catno: Optional[str] = None, year: Optional[str] = None,
    genre: Optional[str] = None, title: Optional[str] = None, track: Optional[str] = None,
    disc: Optional[str] = None, cover_bytes: Optional[bytes] = None,
) -> None:
    """
    MISE À JOUR PARTIELLE : ne touche que les champs fournis (non-None et non vides après strip) ;
    tous les autres tags (titre, n° de piste...) sont conservés. cover_bytes remplace la jaquette.
    MP3 (ID3), FLAC (Vorbis), MP4/M4A ; autres formats : mutagen « easy » si possible, sinon ignoré (log).
    """
    _need_mutagen()
    vals = {k: v.strip() for k, v in dict(
        album=album, artist=artist, albumartist=albumartist, label=label, catno=catno, year=year,
        genre=genre, title=title, track=track, disc=disc).items() if v is not None and str(v).strip()}
    if not vals and not cover_bytes:
        return
    ext = p.suffix.lower()
    if ext == ".mp3":
        from mutagen.id3 import TPE2, TPOS, TPUB, TXXX
        try:
            t = ID3(p)
        except ID3NoHeaderError:
            t = ID3()
        frames = {"album": TALB, "artist": TPE1, "albumartist": TPE2, "label": TPUB, "year": TDRC,
                  "genre": TCON, "title": TIT2, "track": TRCK, "disc": TPOS}
        for k, v in vals.items():
            if k == "catno":
                t.add(TXXX(encoding=3, desc="CATALOGNUMBER", text=v))
            else:
                t.setall(frames[k].__name__, [frames[k](encoding=3, text=v)])
        if cover_bytes:
            mime, _fmt = _detect_image_format(cover_bytes)
            t.delall("APIC")
            t.add(APIC(encoding=3, mime=mime, type=3, desc="Cover", data=cover_bytes))
        t.save(p)
    elif ext == ".flac":
        f = FLAC(p)
        keys = {"album": "ALBUM", "artist": "ARTIST", "albumartist": "ALBUMARTIST", "label": "LABEL",
                "catno": "CATALOGNUMBER", "year": "DATE", "genre": "GENRE", "title": "TITLE",
                "track": "TRACKNUMBER", "disc": "DISCNUMBER"}
        for k, v in vals.items():
            f[keys[k]] = [v]
        if cover_bytes:
            mime, _fmt = _detect_image_format(cover_bytes)
            pic = Picture()
            pic.data, pic.type, pic.mime = cover_bytes, 3, mime
            try:
                pic.width, pic.height = Image.open(io.BytesIO(cover_bytes)).size
                pic.depth = 24
            except Exception:
                pass
            f.clear_pictures()
            f.add_picture(pic)
        f.save()
    elif ext in (".m4a", ".mp4", ".alac"):
        from mutagen.mp4 import MP4FreeForm
        m = MP4(p)
        if m.tags is None:
            m.add_tags()
        atoms = {"album": "\xa9alb", "artist": "\xa9ART", "albumartist": "aART", "year": "\xa9day",
                 "genre": "\xa9gen", "title": "\xa9nam"}
        for k, v in vals.items():
            if k in atoms:
                m.tags[atoms[k]] = [v]
            elif k in ("label", "catno"):
                m.tags[f"----:com.apple.iTunes:{'LABEL' if k == 'label' else 'CATALOGNUMBER'}"] = [MP4FreeForm(v.encode("utf-8"))]
            else:  # track / disc : (n, total) — le total existant est conservé
                atom = "trkn" if k == "track" else "disk"
                try:
                    n = int(v.split("/")[0])
                except ValueError:
                    continue
                old = (m.tags.get(atom) or [(0, 0)])[0]
                m.tags[atom] = [(n, old[1] if len(old) > 1 else 0)]
        if cover_bytes:
            _mime, fmt = _detect_image_format(cover_bytes)
            m.tags["covr"] = [MP4Cover(cover_bytes, imageformat=fmt if fmt is not None else MP4Cover.FORMAT_JPEG)]
        m.save()
    else:
        import mutagen
        f = mutagen.File(p, easy=True)
        if f is None or f.tags is None:
            logger.info("update_tags: format non supporté pour %s", p.suffix)
            return
        easy = {"album": "album", "artist": "artist", "albumartist": "albumartist", "label": "organization",
                "catno": "catalognumber", "year": "date", "genre": "genre", "title": "title",
                "track": "tracknumber", "disc": "discnumber"}
        for k, v in vals.items():
            try:
                f[easy[k]] = [v]
            except Exception as e:
                logger.debug("update_tags(%s): champ %s ignoré (%s)", p.name, k, e)
        f.save()


def save_cover_to_folder(folder: Path, cover_input: Any, filename: Optional[str] = None) -> Path:
    """
    Sauvegarde la cover dans le dossier sous forme cover.jpg/cover.png selon le type.
    cover_input: bytes | Path/str | URL | PIL.Image | ReleaseDetails-like
    """
    folder.mkdir(parents=True, exist_ok=True)
    cover_bytes = _ensure_cover_bytes(cover_input)
    if not cover_bytes:
        raise ValueError("Aucune image utilisable pour la cover.")
    mime, _fmt = _detect_image_format(cover_bytes)
    if not filename:
        filename = "cover.png" if mime == "image/png" else "cover.jpg"
    out = folder / filename
    try:
        im = Image.open(io.BytesIO(cover_bytes))
        if mime == "image/png":
            im.save(out, format="PNG", optimize=True)
        else:
            im = im.convert("RGB")
            im.save(out, format="JPEG", quality=92, optimize=True)
    except Exception:
        out.write_bytes(cover_bytes)
    return out


def _scan_audio_files(folder: Path, recursive: bool = False) -> List[Path]:
    if not recursive:
        try:
            files = [p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in AUDIO_EXTS]
        except Exception:
            files = []
        return files
    res: List[Path] = []
    try:
        for p in folder.rglob("*"):
            if p.is_file() and p.suffix.lower() in AUDIO_EXTS:
                res.append(p)
    except Exception:
        pass
    return res


def apply_tags_to_folder(
    folder: Path,
    tags: Any = None,
    cover: Any = None,
    remove_cover: bool = False,
    recursive: bool = False,
) -> Dict[str, object]:
    """
    Applique 'tags' et éventuellement 'cover' à tous les fichiers audio du dossier.
    - tags: dict | liste de tuples | liste de dicts
    - cover: bytes | Path/str | URL | PIL.Image | ReleaseDetails-like
    - recursive: inclut les sous-dossiers si True.
    Retour: {"ok": int, "total": int, "cover_path": Optional[Path]}
    """
    _need_mutagen()
    tags_map = _normalize_tags_map(tags)
    cover_bytes = _ensure_cover_bytes(cover)
    files = _scan_audio_files(folder, recursive=recursive)
    ok = 0
    for f in files:
        try:
            write_tags(f, tags_map, cover_bytes=cover_bytes, remove_cover=remove_cover)
            ok += 1
        except Exception as e:
            logger.warning("apply_tags_to_folder: %s KO: %s", f, e)
    cover_path: Optional[Path] = None
    if cover_bytes:
        try:
            cover_path = save_cover_to_folder(folder, cover_bytes)
        except Exception as e:
            logger.warning("save_cover_to_folder KO: %s", e)
    return {"ok": ok, "total": len(files), "cover_path": cover_path}
