"""
Lecture / écriture de la Wishlist SoulseekQt dans ~/.SoulseekQt/1/soulseek-client.dat.<epoch_ms>.

Format (rétro-ingénierie prouvée : relecture exacte jusqu'au dernier octet + réécriture identique
octet pour octet sur 4 sauvegardes du client, déc. 2026) — little-endian, ni compression ni checksum :
    u32 nb_tables
    nb_tables × ( str type, u32 n, n × (u32 id, str valeur) )
    u32 nb_liens
    nb_liens × ( u32 id_a, u32 id_b )          # id_a < id_b, triés, uniques
    str = u32 longueur + octets UTF-8
Modèle : graphe de nœuds dédupliqués (un nœud par couple (type, valeur)) reliés par des liens non orientés.
Les id vont de 1 à N, attribués table après table dans l'ordre des tables ; le client les réattribue
à chaque sauvegarde (rotation de 3 fichiers). Une recherche = nœud "wish_list_item" (valeur = texte)
relié à "wish_list_item_enabled"="1" et éventuellement à un filtre, un compteur de résultats, etc.

Le fichier contient aussi l'identifiant et le mot de passe du compte : ce module ne les lit pas
et les réécrit à l'identique (seuls les nœuds de la wishlist sont touchés).
"""
from __future__ import annotations

import re
import struct
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

DATA_DIR = Path.home() / ".SoulseekQt" / "1"
DAT_PREFIX = "soulseek-client.dat."

WISH = "wish_list_item"
WISH_ENABLED = "wish_list_item_enabled"
# Types d'attributs de recherche : le client ne laisse jamais ces nœuds orphelins
WISH_ATTR_TYPES = {WISH_ENABLED, "wish_list_item_filter_text", "received_results_from_users", "discard_repeated_results"}


class DatFormatError(ValueError):
    pass


# ---------------------------------------------------------------- binaire
def parse_dat(data: bytes) -> Tuple[List[Tuple[str, List[Tuple[int, bytes]]]], List[Tuple[int, int]]]:
    o = 0
    size = len(data)

    def u32() -> int:
        nonlocal o
        if o + 4 > size:
            raise DatFormatError(f"fin de fichier inattendue à l'octet {o}")
        v = struct.unpack_from("<I", data, o)[0]
        o += 4
        return v

    def string() -> bytes:
        nonlocal o
        n = u32()
        if o + n > size:
            raise DatFormatError(f"chaîne de {n} octets hors fichier à l'octet {o}")
        b = data[o:o + n]
        o += n
        return b

    tables = []
    for _ in range(u32()):
        key = string().decode("utf-8")
        rows = []
        for _ in range(u32()):
            rid = u32()
            rows.append((rid, string()))
        tables.append((key, rows))
    n = u32()
    if o + 8 * n != size:
        raise DatFormatError(f"taille incohérente : {o + 8 * n} attendus, {size} lus (format inconnu ?)")
    links = list(struct.iter_unpack("<II", data[o:]))
    return tables, links


def serialize_dat(tables, links) -> bytes:
    out = [struct.pack("<I", len(tables))]
    for key, rows in tables:
        kb = key.encode("utf-8")
        out.append(struct.pack("<I", len(kb)) + kb + struct.pack("<I", len(rows)))
        out.extend(struct.pack("<II", rid, len(val)) + val for rid, val in rows)
    out.append(struct.pack("<I", len(links)))
    out.append(b"".join(struct.pack("<II", a, b) for a, b in links))
    return b"".join(out)


# ---------------------------------------------------------------- textes
def norm_key(text: str) -> str:
    """Clé de comparaison : NFC (accents macOS), espaces compressés, sans casse."""
    return " ".join(unicodedata.normalize("NFC", text).split()).casefold()


def clean_text(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", text).split())


# ---------------------------------------------------------------- graphe
@dataclass
class DatGraph:
    order: List[str]
    rows: Dict[str, List[Tuple[int, bytes]]]
    links: Set[Tuple[int, int]] = field(default_factory=set)

    @classmethod
    def from_bytes(cls, data: bytes) -> "DatGraph":
        tables, links = parse_dat(data)
        if serialize_dat(tables, links) != data:  # garde-fou : on ne réécrit que ce qu'on sait relire à l'identique
            raise DatFormatError("réécriture non identique : format différent de celui analysé")
        if WISH not in dict(tables):
            raise DatFormatError("table wish_list_item absente")
        return cls([k for k, _ in tables], {k: list(r) for k, r in tables}, set(links))

    def to_bytes(self) -> bytes:
        """Renumérote 1..N table par table (convention du client) puis sérialise."""
        mapping: Dict[int, int] = {}
        tables = []
        for key in self.order:
            rows = []
            for rid, val in sorted(self.rows[key], key=lambda r: r[0]):
                mapping[rid] = len(mapping) + 1
                rows.append((mapping[rid], val))
            tables.append((key, rows))
        links = sorted({tuple(sorted((mapping[a], mapping[b]))) for a, b in self.links})
        return serialize_dat(tables, links)

    # -- lecture
    def wishlist(self) -> List[str]:
        return [v.decode("utf-8") for _, v in sorted(self.rows[WISH])]

    def _find_wish(self, text: str) -> Optional[int]:
        k = norm_key(text)
        for rid, val in self.rows[WISH]:
            if norm_key(val.decode("utf-8")) == k:
                return rid
        return None

    def _next_id(self) -> int:
        return max(rid for rows in self.rows.values() for rid, _ in rows) + 1

    # -- écriture
    def add(self, text: str) -> bool:
        text = clean_text(text)
        if not text or self._find_wish(text) is not None:
            return False
        enabled = next((rid for rid, v in self.rows.get(WISH_ENABLED, []) if v == b"1"), None)
        if enabled is None:
            if WISH_ENABLED not in self.rows:
                raise DatFormatError("table wish_list_item_enabled absente : ajoutez d'abord une recherche à la main")
            enabled = self._next_id()
            self.rows[WISH_ENABLED].append((enabled, b"1"))
        rid = self._next_id()
        self.rows[WISH].append((rid, text.encode("utf-8")))
        self.links.add((min(rid, enabled), max(rid, enabled)))
        return True

    def rename(self, old: str, new: str) -> bool:
        """Change le texte en conservant les options de la recherche (filtre, activation...)."""
        rid = self._find_wish(old)
        new = clean_text(new)
        if rid is None or not new:
            return False
        other = self._find_wish(new)
        if other is not None and other != rid:
            raise ValueError(f"« {new} » existe déjà dans la Wishlist")
        self.rows[WISH] = [(r, new.encode("utf-8") if r == rid else v) for r, v in self.rows[WISH]]
        return True

    def remove(self, text: str) -> bool:
        rid = self._find_wish(text)
        if rid is None:
            return False
        self.rows[WISH] = [(r, v) for r, v in self.rows[WISH] if r != rid]
        self.links = {(a, b) for a, b in self.links if rid not in (a, b)}
        linked = {x for ab in self.links for x in ab}
        for t in WISH_ATTR_TYPES & set(self.rows):
            self.rows[t] = [(r, v) for r, v in self.rows[t] if r in linked]
        return True

    def signature_hors_wishlist(self) -> Tuple:
        """Empreinte (indépendante des id) de tout ce que les opérations wishlist ne doivent pas toucher :
        tous les nœuds sauf les recherches et leurs attributs exclusifs, et tous les liens sans recherche."""
        node = {rid: (t, v) for t, rows in self.rows.items() for rid, v in rows}
        wish = {rid for rid, _ in self.rows[WISH]}
        kept_links = [(a, b) for a, b in self.links if a not in wish and b not in wish]
        linked_outside = {x for ab in kept_links for x in ab}
        exclusive = {rid for t in WISH_ATTR_TYPES & set(self.rows) for rid, _ in self.rows[t] if rid not in linked_outside}
        nodes = sorted(node[r] for r in node if r not in wish and r not in exclusive)
        links = sorted(tuple(sorted((node[a], node[b]))) for a, b in kept_links)
        return tuple(self.order), tuple(nodes), tuple(links)


# ---------------------------------------------------------------- fichiers
_TS_RE = re.compile(r"^soulseek-client\.dat\.(\d+)$")


def dat_files(data_dir: Path = DATA_DIR) -> List[Path]:
    """Sauvegardes du client, de la plus ancienne à la plus récente (horodatage ms dans le nom)."""
    files = [p for p in data_dir.iterdir() if _TS_RE.match(p.name) and p.is_file()]
    return sorted(files, key=lambda p: int(_TS_RE.match(p.name).group(1)))


def latest_dat(data_dir: Path = DATA_DIR) -> Path:
    files = dat_files(data_dir)
    if not files:
        raise FileNotFoundError(f"aucun {DAT_PREFIX}* dans {data_dir}")
    return files[-1]
