"""Offline guards for the manual walkthrough. No browser or codec required."""
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import record


class RecordingChecks(unittest.TestCase):
    def test_loopback_routes(self):
        origin = record.ORIGIN
        for path in ("/", "/api/lots?item=PART014", "/api/weather", "/api/brief"):
            self.assertTrue(record.allowed(origin + path, "GET"))
        for i in range(1, 12):
            self.assertTrue(record.allowed(origin + "/api/weather/" + str(i), "POST"))
        for url in ("https://example.invalid/", origin + ".invalid/", origin + "/api/weather/0",
                    origin + "/feed/1", origin + "/api/lots?item=PART003", origin + "/?extra",
                    origin + "/api/lots?item=PART006&extra=1", origin + "/api/weather/12"):
            for method in ("POST", "GET"):
                self.assertFalse(record.allowed(url, method))
        self.assertFalse(record.allowed(origin + "/api/weather/2", "GET"))
        self.assertFalse(record.allowed(origin + "/app.js", "POST"))

    def test_unapproved_screen(self):
        snap = dict(text="Demo", item="PART006", dialog=True, ok=True)
        page = SimpleNamespace(url=record.ORIGIN + "/", frames=[1],
                               context=SimpleNamespace(pages=[1]), evaluate=lambda _: snap)
        with patch.object(record, "SCREENS", {"ok": record.fingerprint("Demo|PART006|True")}):
            record.checked_screen(page, "ok")
            for key, value in (("text", "Demo plus other data"), ("item", "PART004"),
                               ("dialog", False), ("ok", False)):
                with patch.dict(snap, {key: value}), self.assertRaises(ValueError):
                    record.checked_screen(page, "ok")
            page.context.pages.append(2)
            with self.assertRaises(ValueError):
                record.checked_screen(page, "ok")
            page.context.pages.pop()
            page.url += "?extra"
            with self.assertRaises(ValueError):
                record.checked_screen(page, "ok")

    def test_po_line_order_only(self):
        a, b = "Check PART014 · 280 due", "Check PART004 · 150 due"
        self.assertEqual(record.fingerprint(a + b), record.fingerprint(b + a))
        self.assertNotEqual(record.fingerprint(a + b), record.fingerprint(a + a))
        self.assertNotEqual(record.fingerprint(a + "PO" + b), record.fingerprint(b + "PO" + a))

    def test_movie_limits(self):
        record.validate_movie(record.LIMIT, 648, 81.0)
        for fail in ((0, 648, 81), (record.LIMIT + 1, 648, 81), (100, 647, 81),
                     (100, 648, 0), (100, 648, 300), (100, 648, float("nan"))):
            with self.assertRaises(ValueError):
                record.validate_movie(*fail)

    def test_single_file_and_integrity(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            movie = root / record.MOVIE
            movie.write_bytes(b"0000ftyp-test")
            digest = sha256(movie.read_bytes()).hexdigest()
            record.verify_output(root, digest)
            with self.assertRaises(ValueError):
                record.verify_output(root, "")
            movie.write_bytes(b"0000ftyp-edited")
            with self.assertRaises(ValueError):
                record.verify_output(root, digest)
            (root / ".hidden").touch()
            with self.assertRaises(ValueError):
                record.verify_output(root, sha256(movie.read_bytes()).hexdigest())

    def test_pinned_application(self):
        with patch.object(record, "PIN", "unexpected"), self.assertRaises(ValueError):
            record.verify_source()
        self.assertEqual(len(record.SCREENS), 19)
        self.assertEqual(len(set(record.SCREENS.values())), 19)
