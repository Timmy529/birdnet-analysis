"""The server, every question the pages ask, and the parts that use the internet (with stand-ins for it)."""
import ast
import io
import json
import os
import re
import shutil
import subprocess
import sys
import textwrap
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from unittest import mock

from roost import analysis, area, demo, forecast, media, rarity, server
from roost.store import Problem
from tests.helpers import ROOT, WREN, Case, ago


class Http(Case):
    def setUp(self):
        super().setUp()
        self.node, _ = self.web_node("Yard", [(ago(hours=2), WREN, .9)], "topsecret")
        self.sync()
        self.srv = server.make(self.store, "127.0.0.1", 0)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)
        self.url = f"http://127.0.0.1:{self.srv.server_port}"

    def ask(self, path, body=None, **headers):
        q = urllib.request.Request(self.url + path, json.dumps(body).encode() if body is not None else None, headers)
        try:
            with urllib.request.urlopen(q, timeout=20) as r:
                return r.status, r.read(), r.headers
        except urllib.error.HTTPError as e:
            return e.code, e.read(), e.headers

    def test_other_sites_are_kept_out(self):
        self.assertEqual(self.ask("/api/boot", Host="evil.example")[0], 403)
        self.assertEqual(self.ask("/api/settings", {"site_name": "x"})[0], 403)
        self.assertEqual(self.ask("/api/settings", {"site_name": "x"}, **{"X-Roost": "1"})[0], 200)

    def test_passwords_never_reach_the_page(self):
        for path in ("/api/boot", "/api/status", "/api/export.csv?period=all"):
            self.assertNotIn(b"topsecret", self.ask(path)[1])

    def test_only_its_own_files(self):
        for path in ("/../store.py", "/%2e%2e/store.py", "/..%2f..%2fdata%2froost.db", "//etc/passwd"):
            self.assertEqual(self.ask(path)[0], 404, path)

    def test_clip_can_be_played_from_the_middle(self):
        i = self.ids("Carolina Wren")[0]
        whole = self.ask(f"/api/clip/{i}")[1]
        code, part, h = self.ask(f"/api/clip/{i}", Range="bytes=5-9")
        self.assertEqual((code, part), (206, whole[5:10]))
        self.assertTrue(h["Content-Range"].startswith("bytes 5-9/"))

    def test_own_photo(self):
        q = urllib.request.Request(self.url + "/api/photo/Thryothorus%20ludovicianus", b"\x89PNG\r\n\x1a\n" + b"0" * 50, {"X-Roost": "1"})
        urllib.request.urlopen(q).close()
        self.assertEqual(self.ask("/api/photo/Thryothorus%20ludovicianus")[0], 200)
        q = urllib.request.Request(self.url + "/api/photo/x", b"<script>", {"X-Roost": "1"})
        with self.assertRaises(urllib.error.HTTPError):
            urllib.request.urlopen(q)


class Questions(Case):
    def test_every_question_has_an_answer(self):
        """With a year of made-up birds, with one single detection, and with none at all."""
        for days in (400, 0):
            if days:
                demo.fill(self.store, days=days, light=True)
            for name, fn in server.ASK.items():
                for p in ({"period": "all"}, {"period": "day"}, {"period": "month", "nodes": "1"}, {"period": "ytd", "min_conf": "0.9"}):
                    p = {**p, "sci": WREN[0]} if name in ("detail", "area") else p
                    with self.subTest(name=name, **p):
                        try:
                            json.dumps(fn(analysis.Scope(self.store, p), p))
                        except Problem:                      # "Nothing was heard on that day." is an answer too
                            self.assertIn(name, ("suggest", "twins"))
            self.store.run("DELETE FROM detections WHERE id>1" if days else "DELETE FROM detections")

    def test_empty(self):
        s = analysis.Scope(self.store)
        for name, fn in server.ASK.items():
            if name in ("detail", "area", "twins", "suggest"):
                continue
            with self.subTest(name=name):
                json.dumps(fn(s, {}))

    def test_confirmed_bird_is_no_longer_doubted(self):
        self.file_node("Yard", [(ago(days=d), WREN, .95) for d in range(1, 90)] + [(ago(days=3, hours=1), ("Asio otus", "Long-eared Owl"), .71)])
        self.sync()
        self.assertIn("Asio otus", [r["sci"] for r in rarity.review(analysis.Scope(self.store))])
        self.store.correct(self.ids("Long-eared Owl"), "confirm")
        self.assertNotIn("Asio otus", [r["sci"] for r in rarity.review(analysis.Scope(self.store))])


class Internet(Case):
    def test_wikipedia(self):
        self.file_node("Yard", [(ago(hours=2), WREN, .9)])
        self.sync()
        photos = media.Photos(self.store)

        def answer(url):
            if "imageinfo" in url:
                return json.dumps({"query": {"pages": [{"title": "File:Wren.jpg", "imageinfo": [{"extmetadata": {
                    "Artist": {"value": '<a href="x">Jo &amp; Co</a>'}, "LicenseShortName": {"value": "CC BY 4.0"}}}]}]}}).encode()
            if "api.php" in url:
                title = urllib.parse.parse_qs(url.partition("?")[2])["titles"][0]
                return json.dumps({"query": {"redirects": [{"from": title, "to": "Carolina wren"}], "pages": [{
                    "title": "Carolina wren", "pageimage": "Wren.jpg", "thumbnail": {"source": "https://upload/x.jpg"},
                    "fullurl": "https://en.wikipedia.org/wiki/Carolina_wren", "extract": "A wren."}]}}).encode()
            return b"\xff\xd8\xff\xe0" + b"0" * 100
        with mock.patch.object(photos, "_get", answer), mock.patch("time.sleep"):
            photos._fetch([WREN[0]])
        self.assertEqual(photos.info()[WREN[0]]["credit"], "Jo & Co · CC BY 4.0 · Wikimedia Commons")
        self.assertTrue(photos.path(WREN[0]).is_file())

    def test_busy_wikipedia_is_not_a_missing_picture(self):
        self.file_node("Yard", [(ago(hours=2), WREN, .9)])
        self.sync()
        photos = media.Photos(self.store)

        def answer(url):
            if "api.php" in url:
                return json.dumps({"query": {"pages": [{"title": "Carolina wren", "thumbnail": {"source": "https://upload/x.jpg"}}]}}).encode()
            raise urllib.error.HTTPError(url, 429, "busy", {}, None)
        with mock.patch.object(photos, "_get", answer), mock.patch("time.sleep"), self.assertRaises(urllib.error.HTTPError):
            photos._fetch([WREN[0]])
        self.assertIsNone(self.store.one("SELECT 1 FROM photos"))

    def test_area_history(self):
        self.file_node("Yard", [(ago(hours=2), WREN, .9)])
        self.sync()
        asked = []

        def gbif(path, **q):
            asked.append(q)
            if path == "/species/match":
                return {"matchType": "EXACT", "usageKey": 7}
            many = q["taxonKey"] == 7
            years = {str(y): (20 * 1.1 ** (y - 2005) if many else 10000) for y in range(2005, 2025)}
            return {"count": 500, "facets": [{"field": "YEAR", "counts": [{"name": k, "count": v} for k, v in years.items()]},
                                             {"field": "MONTH", "counts": [{"name": "5", "count": 100}]}]}
        with mock.patch.object(area, "_get", gbif):
            h = area.history(self.store, WREN[0], 25, fetch=True)
        self.assertTrue(h["trend"]["clear"])
        self.assertAlmostEqual(h["trend"]["percent"], 10, 1)
        # a box in tenths of a degree is all that is sent
        self.assertTrue(all(re.fullmatch(r"-?\d+\.\d", x) for q in asked if "decimalLatitude" in q for x in q["decimalLatitude"].split(",")))
        self.assertTrue(area.history(self.store, WREN[0], 25)["saved"])
        rarity.scores(analysis.Scope(self.store))
        forecast.birds(analysis.Scope(self.store))


class Update(Case):
    """The whole update, in a copy of the program, from a stand-in for GitHub."""

    def setUp(self):
        super().setUp()
        self.copy = self.dir / "copy"
        shutil.copytree(ROOT, self.copy, ignore=shutil.ignore_patterns("data", ".git", ".venv", ".update", "__pycache__"))
        shutil.copytree(ROOT / "roost" / "data", self.copy / "roost" / "data", dirs_exist_ok=True)
        (self.copy / "data").mkdir(exist_ok=True)
        (self.copy / "data" / "mine.txt").write_text("mine")

    def release(self, version, **changes):
        z = io.BytesIO()
        with zipfile.ZipFile(z, "w") as f:
            for p in sorted(self.copy.rglob("*")):
                rel = p.relative_to(self.copy).as_posix()
                if p.is_file() and not rel.startswith("data/") and "__pycache__" not in rel:
                    data = p.read_bytes()
                    if rel == "roost/__init__.py":
                        data = re.sub(rb'VERSION = "[\d.]+"', f'VERSION = "{version}"'.encode(), data)
                    if rel == "roost/web/app.js":
                        data += changes.get("js", "").encode()
                    if rel == "roost/analysis.py":
                        data += changes.get("py", "").encode()
                    f.writestr("repo-abc/" + rel, data)
            f.writestr("repo-abc/data/mine.txt", "not yours")
            f.writestr("repo-abc/../../evil.py", "x")
        (self.dir / "z.zip").write_bytes(z.getvalue())

    def run_there(self, code):
        code = textwrap.dedent("""
            import pathlib
            from roost import updater
            updater._get = lambda url: pathlib.Path(r'%s').read_bytes()
        """) % (self.dir / "z.zip") + textwrap.dedent(code)
        r = subprocess.run([sys.executable, "-c", code], cwd=self.copy, capture_output=True, text=True, timeout=200, env=dict(os.environ))
        return r.stdout + r.stderr

    def version(self):
        return re.search(r'VERSION = "([\d.]+)"', (self.copy / "roost/__init__.py").read_text())[1]

    def test_good_then_back(self):
        old = self.version()
        self.release("9.0.0", js="\n// new\n")
        self.assertIn("restarted", self.run_there("updater.install(lambda: print('restarted'))"))
        self.assertEqual(self.version(), "9.0.0")
        self.assertEqual((self.copy / "data" / "mine.txt").read_text(), "mine")
        self.assertFalse((self.dir / "evil.py").exists())
        self.run_there("updater.put_back('undone')")
        self.assertEqual(self.version(), old)
        self.assertNotIn("// new", (self.copy / "roost/web/app.js").read_text(encoding="utf-8"))

    def test_broken_version_is_refused(self):
        old = self.version()
        self.release("9.0.0", py="\nraise RuntimeError('broken')\n")
        self.assertIn("didn't pass its test", self.run_there("updater.install(lambda: print('restarted'))"))
        self.assertEqual(self.version(), old)

    def test_same_version(self):
        self.release(self.version())
        self.assertIn("already the latest", self.run_there("updater.install(lambda: print('restarted'))"))


class Code(unittest.TestCase):
    def test_runs_on_older_pythons(self):
        for f in [ROOT / "roost.py", *(ROOT / "roost").glob("*.py")]:
            with self.subTest(file=f.name):
                ast.parse(f.read_text(encoding="utf-8"), feature_version=(3, 7) if f.name == "pi_helper.py" else (3, 9))


if __name__ == "__main__":
    unittest.main()
