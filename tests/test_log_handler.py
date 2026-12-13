"""Régression : UiLogHandler ne doit pas tenir son verrou pendant l'appel Tk (interblocage plantage 12/12/2026)."""
import logging
import threading
import unittest

from app.ui.main_window_part1 import UiLogHandler


class _SlowText:
    """Simule Tk : after() depuis un thread attend que le thread principal soit disponible."""
    def __init__(self, main_free: threading.Event) -> None:
        self.main_free = main_free

    def after(self, _ms, _fn) -> None:
        if threading.current_thread() is not threading.main_thread():
            self.main_free.wait(2)


class UiLogHandlerDeadlock(unittest.TestCase):
    def test_main_thread_can_log_while_worker_waits_for_tk(self):
        main_free = threading.Event()
        h = UiLogHandler(_SlowText(main_free))
        rec = logging.LogRecord("t", logging.INFO, __file__, 1, "msg", None, None)
        worker = threading.Thread(target=h.handle, args=(rec,), daemon=True)
        worker.start()
        worker.join(0.1)  # le worker est dans after(), en attente du principal
        done = threading.Event()
        t = threading.Thread(target=lambda: (h.acquire(), h.release(), done.set()), daemon=True)
        t.start()  # équivaut au principal qui logge : il doit obtenir le verrou
        self.assertTrue(done.wait(1), "verrou du handler tenu pendant l'appel Tk → interblocage")
        main_free.set()
        worker.join(2)
        self.assertEqual(h.buf, ["msg\n"])


if __name__ == "__main__":
    unittest.main()
