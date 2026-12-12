from __future__ import annotations

import json
import logging
import os
import time
import hashlib
from pathlib import Path
from typing import Dict, Optional, List, Tuple

from app.core.paths import get_data_dir, get_project_root

import requests

log = logging.getLogger(__name__)

OPENAI_API_URL = "https://api.openai.com/v1/chat/completions"
DEFAULT_MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini")

# Chemin unique vers le fichier de clé (une seule ligne), relatif à la racine du projet
ABS_SECRET_FILE = Path(get_project_root()).resolve() / "data/secret/openai_key.txt"

# Throttle & Retry config (override via env si besoin)
MIN_INTERVAL_S = float(os.getenv("OPENAI_MIN_INTERVAL", "3.0"))  # délai mini entre appels
MAX_RETRIES = int(os.getenv("OPENAI_MAX_RETRIES", "5"))          # nb tentatives
BACKOFF_BASE = float(os.getenv("OPENAI_BACKOFF_BASE", "1.6"))    # multiplicateur backoff
TIMEOUT_S = int(os.getenv("OPENAI_TIMEOUT", "60"))               # timeout réseau

# Cache local pour éviter re-queries inutiles (réduit le risque 429)
AI_CACHE_DIR = Path(get_data_dir()) / "temp" / "ai_cache"
AI_CACHE_DIR.mkdir(parents=True, exist_ok=True)

# État global throttle
_last_call_ts = 0.0


def _load_api_key() -> Optional[str]:
    """
    1) Variable d'environnement OPENAI_API_KEY (si déjà exportée)
    2) Fichier unique: <racine du projet>/data/secret/openai_key.txt
    """
    key = os.getenv("OPENAI_API_KEY")
    if key:
        return key.strip()

    try:
        log.debug("[AI] Essai de lecture clé: %s", ABS_SECRET_FILE)
        if ABS_SECRET_FILE.exists():
            txt = ABS_SECRET_FILE.read_text(encoding="utf-8", errors="ignore").strip().replace("\r", "").replace("\n", "")
            if txt:
                log.info("[AI] Clé OpenAI chargée depuis: %s", ABS_SECRET_FILE)
                return txt
    except Exception as e:
        log.debug("[AI] Lecture de %s KO: %s", ABS_SECRET_FILE, e)

    log.info("[AI] Aucune clé API trouvée. Chemin testé: %s", ABS_SECRET_FILE)
    return None


def _rl_wait_min_interval() -> None:
    """Assure un intervalle minimal entre deux appels API pour limiter les 429."""
    global _last_call_ts
    now = time.monotonic()
    delta = now - _last_call_ts
    if delta < MIN_INTERVAL_S:
        time.sleep(MIN_INTERVAL_S - delta)
    _last_call_ts = time.monotonic()


def _cache_key(context: Dict, schema: str, model: str) -> Path:
    raw = json.dumps({"context": context, "schema": schema, "model": model}, ensure_ascii=False, sort_keys=True)
    h = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    return AI_CACHE_DIR / f"{h}.json"


def _cache_read(path: Path) -> Optional[Dict]:
    try:
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8", errors="ignore"))
    except Exception as e:
        log.debug("[AI] Cache read KO: %s", e)
    return None


def _cache_write(path: Path, data: Dict) -> None:
    try:
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    except Exception as e:
        log.debug("[AI] Cache write KO: %s", e)


def _extract_json(text: str) -> Optional[Dict]:
    """Essaye de parser en JSON; si code-fence/texte parasite, récupère le premier bloc { ... } plausible."""
    s = (text or "").strip()
    s = s.strip("`")
    if s.lower().startswith("json"):
        s = s[4:].strip()
    try:
        return json.loads(s)
    except Exception:
        pass
    # fallback: cherche le bloc principal
    try:
        start = s.find("{")
        end = s.rfind("}")
        if start != -1 and end != -1 and end > start:
            return json.loads(s[start : end + 1])
    except Exception:
        pass
    return None


def _post_with_retry(headers: Dict, payload: Dict) -> Tuple[Optional[Dict], Optional[str]]:
    """
    Envoie la requête avec retry/backoff/Retry-After.
    Retour: (json_content, error_reason)
    """
    delay = 1.0
    for attempt in range(1, MAX_RETRIES + 1):
        _rl_wait_min_interval()
        try:
            r = requests.post(OPENAI_API_URL, headers=headers, json=payload, timeout=TIMEOUT_S)
        except Exception as e:
            if attempt == MAX_RETRIES:
                return None, f"network_error: {e}"
            time.sleep(delay)
            delay = min(delay * BACKOFF_BASE, 20.0)
            continue

        # 429: respect Retry-After si présent
        if r.status_code == 429:
            ra = r.headers.get("Retry-After")
            try:
                wait = float(ra) if ra else delay
            except Exception:
                wait = delay
            log.warning("[AI] 429 Too Many Requests (tentative %s/%s) - attente %.1fs", attempt, MAX_RETRIES, wait)
            time.sleep(wait)
            delay = min(delay * BACKOFF_BASE, 30.0)
            continue

        # 5xx: backoff
        if 500 <= r.status_code < 600:
            if attempt == MAX_RETRIES:
                return None, f"http_{r.status_code}"
            time.sleep(delay)
            delay = min(delay * BACKOFF_BASE, 30.0)
            continue

        try:
            r.raise_for_status()
        except Exception as e:
            return None, f"http_error: {e}"

        try:
            js = r.json()
        except Exception as e:
            return None, f"json_error: {e}"

        content = (js.get("choices", [{}])[0].get("message", {}) or {}).get("content", "")
        if not content:
            # parfois la réponse est vide; on retente une fois
            if attempt == MAX_RETRIES:
                return None, "empty_content"
            time.sleep(delay)
            delay = min(delay * BACKOFF_BASE, 10.0)
            continue

        parsed = _extract_json(content)
        if parsed is None:
            if attempt == MAX_RETRIES:
                return None, "parse_failed"
            log.debug("[AI] Parsing JSON échoué, retry…")
            time.sleep(delay)
            delay = min(delay * BACKOFF_BASE, 10.0)
            continue

        return parsed, None

    return None, "exhausted"


def resolve_release_with_ai(context: Dict, schema: str, model: str = DEFAULT_MODEL, timeout: int = TIMEOUT_S) -> Optional[Dict]:
    """
    Appel OpenAI Chat completions pour obtenir un JSON de métadonnées.
    Le JSON retourné DOIT contenir:
      {
        "label": "...",
        "catalog_number": "...",
        "artist": "...",
        "release_title": "...",
        "year": 2020 | null,
        "tracklist": [{"index":1,"artist":"...","title":"..."}],
        "cover_url": "https://...jpg" | ""
      }
    - Throttle + retry automatiques
    - Cache local par (context+schema+model)
    """
    api_key = _load_api_key()
    if not api_key:
        return None

    # Cache (évite de re-frapper l'API à répétition)
    ck = _cache_key(context, schema, model)
    cached = _cache_read(ck)
    if cached:
        log.info("[AI] Résultat issu du cache: %s", ck.name)
        return cached

    sys_prompt = (
        "Tu es un assistant de tagging musical. "
        "À partir du nom de dossier, d'une tracklist et de tags partiels, "
        "déduis la meilleure meta pour une release électronique underground. "
        "Retourne STRICTEMENT un JSON avec les clés: "
        '{"label": "...", "catalog_number": "...", "artist": "...", "release_title": "...", "year": 2020, '
        '"tracklist": [{"index": 1, "artist": "...", "title": "..."}], "cover_url": "https://..."} '
        "cover_url doit être une URL http/https si connue (par exemple jaquette déduite), sinon une chaîne vide. "
        "Si des informations manquent, infère prudemment ou laisse vide. "
        "Si plusieurs artistes, utilise 'Various Artists' pour l'artiste global."
    )
    usr_payload = {
        "instruction": "Déduis les métadonnées les plus complètes possibles. Fournis cover_url si tu peux en déduire une jaquette plausible.",
        "schema": schema,
        "context": context,
        "output_format": {
            "label": "string",
            "catalog_number": "string",
            "artist": "string",
            "release_title": "string",
            "year": "int or null",
            "tracklist": [{"index": "int", "artist": "string", "title": "string"}],
            "cover_url": "string (http/https) or empty",
        },
        "constraints": [
            "Retourne UNIQUEMENT un JSON valide. Aucun texte autour.",
            "tracklist index commence à 1 et suit l'ordre naturel.",
        ],
    }

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    org = os.getenv("OPENAI_ORG") or os.getenv("OPENAI_ORGANIZATION")
    if org:
        headers["OpenAI-Organization"] = org

    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": sys_prompt},
            {"role": "user", "content": json.dumps(usr_payload, ensure_ascii=False)},
        ],
        "temperature": 0.2,
    }

    parsed, err = _post_with_retry(headers=headers, payload=payload)
    if parsed is None:
        log.warning("[AI] Appel ou parsing KO: %s", err or "unknown")
        return None

    # Ecriture en cache et retour
    _cache_write(ck, parsed)
    return parsed
