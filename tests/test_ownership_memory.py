import json
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from app.core import persistence
from app.core.ownership import reconcile


class ReconcileTests(unittest.TestCase):
    def test_match_prime_sur_rapidfuzz(self):
        # f1 : rapidfuzz proposait 9, match_releases dit 1 -> 1 ; f2 : repli sur 2 ; f3 voulait 1 (pris) -> rien
        out = reconcile({"f1": 1}, [("f1", 9), ("f2", 2), ("f3", 1)])
        self.assertEqual(out, {"f1": 1, "f2": 2})

    def test_release_unique_entre_replis(self):
        self.assertEqual(reconcile({}, [("a", 5), ("b", 5)]), {"a": 5})

    def test_entree_non_modifiee(self):
        m = {"f1": 1}
        reconcile(m, [("f2", 2)])
        self.assertEqual(m, {"f1": 1})


class MemoryTests(unittest.TestCase):
    def test_ecritures_concurrentes(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(persistence, "MEM_PATH", Path(d) / "data" / "memory.json"):
            mem = persistence._default_mem()
            errs = []

            def run(n):
                try:
                    for i in range(25):
                        mem.cat_map[f"c{n}-{i}"] = {"label_id": n}
                        persistence.save_memory(mem)
                except Exception as e:  # noqa: BLE001
                    errs.append(e)

            ts = [threading.Thread(target=run, args=(n,)) for n in range(8)]
            [t.start() for t in ts]
            [t.join() for t in ts]
            self.assertFalse(errs)
            self.assertEqual(len(json.loads(persistence.MEM_PATH.read_text())["cat_map"]), 200)
            self.assertEqual([p.name for p in persistence.MEM_PATH.parent.iterdir()], ["memory.json"])  # pas de temp restant

    def test_assoc_inverse_et_coherence(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(persistence, "MEM_PATH", Path(d) / "memory.json"):
            mem = persistence._default_mem()
            persistence.set_assoc(mem, "/a", "u1")
            persistence.set_assoc(mem, "/a", "u2")  # le dossier change de label : plus d'ancien inverse
            self.assertEqual(mem.assoc_url2dir, {"u2": "/a"})
            persistence.save_memory(mem)
            self.assertNotIn("assoc_url2dir", json.loads(persistence.MEM_PATH.read_text()))
            back = persistence.load_memory()
            self.assertEqual(back.assoc_url2dir, {"u2": str(Path("/a").resolve())})

    def test_recents(self):
        n = persistence.normalize_recents(["http://x/a%20b", "http://x/a b", "http://y"], new="http://y")
        self.assertEqual(n, ["http://y", "http://x/a b"])
        # plus de troncature par défaut (liste « Mes labels » illimitée) ; limit explicite toujours possible
        self.assertEqual(len(persistence.normalize_recents([f"u{i}" for i in range(30)])), 30)
        self.assertEqual(len(persistence.normalize_recents([f"u{i}" for i in range(30)], limit=20)), 20)


if __name__ == "__main__":
    unittest.main()
