"""Pictures of the birds, from Wikipedia. Each is fetched once and kept, so they are there offline."""
import html
import json
import logging
import pathlib
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from . import taxa
from .store import Problem

API = "https://en.wikipedia.org/w/api.php"
UA = {"User-Agent": "Roost/1.0 (personal bird dashboard; a few hundred requests once)"}
WIDTH = 500                                      # one of the sizes Wikimedia keeps ready
KINDS = {b"\xff\xd8\xff": ".jpg", b"\x89PNG": ".png", b"RIFF": ".webp", b"GIF8": ".gif"}
log = logging.getLogger("roost")


def kind_of(data):
    return next((ext for magic, ext in KINDS.items() if data.startswith(magic)), None)


class Photos:
    def __init__(self, store):
        self.store, self.dir = store, store.dir / "photos"
        self.dir.mkdir(exist_ok=True)
        self.queue, self.lock, self.wake = {}, threading.Lock(), threading.Event()
        self.offline_until, self.busy = 0, False
        threading.Thread(target=self._work, daemon=True, name="photos").start()

    def path(self, sci):
        """The saved picture, or None (and it is queued)."""
        r = self.store.one("SELECT * FROM photos WHERE sci=?", (sci,))
        if r and r["file"] and (self.dir / r["file"]).exists():
            return self.dir / r["file"]
        if not r or r["state"] != "none" or time.time() - r["fetched"] > 30 * 86400:
            self.want(sci)
        return None

    def want(self, *names):
        if self.store.settings()["online"]:
            with self.lock:
                for sci in names:
                    self.queue[sci] = True
            self.wake.set()

    def _have(self):
        return {r["sci"] for r in self.store.q("SELECT sci FROM photos WHERE file<>'' OR (state='none' AND fetched>?)",
                                               (time.time() - 30 * 86400,))}

    def want_some(self, names):
        have = self._have()
        self.want(*[str(n) for n in names if n not in have])

    def want_all(self):
        ignore, have = set(self.store.settings()["ignore"]), self._have()
        self.want(*[r["sci"] for r in self.store.q("SELECT sci, com, COUNT(*) AS n FROM detections WHERE status='ok' "
                                                  "GROUP BY sci ORDER BY n DESC") if r["com"] not in ignore and r["sci"] not in have])

    def info(self):
        return {r["sci"]: {"credit": r["credit"], "page": r["page"], "v": int(r["fetched"])} for r in
                self.store.q("SELECT sci, credit, page, fetched FROM photos WHERE file<>''")}

    def status(self):
        return {"waiting": len(self.queue), "offline": time.time() < self.offline_until}

    def set_own(self, sci, data):
        ext = kind_of(data)
        if not ext:
            raise Problem("That isn't a picture Roost can show (JPEG, PNG, WebP or GIF).")
        name = "own-" + re.sub(r"\W+", "_", sci) + ext
        (self.dir / name).write_bytes(data)
        self.store.run("INSERT INTO photos(sci,file,credit,page,state,fetched) VALUES (?,?,'Your photo','','own',?) "
                       "ON CONFLICT(sci) DO UPDATE SET file=excluded.file, credit='Your photo', page='', state='own', "
                       "fetched=excluded.fetched", (sci, name, time.time()))

    def forget(self, sci):
        self.store.run("DELETE FROM photos WHERE sci=?", (sci,))
        self.want(sci)

    def text(self, sci):
        r = self.store.one("SELECT title, page, extract FROM photos WHERE sci=?", (sci,))
        return {"title": r["title"], "url": r["page"], "text": r["extract"], "sections": [], "facts": []} if r and r["extract"] else None

    # -------------------------------------------------------------- fetching
    def _work(self):
        while True:
            self.wake.wait()
            with self.lock:
                batch = list(self.queue)[:20]
            if not batch:
                self.wake.clear()
                continue
            if time.time() < self.offline_until:
                time.sleep(5)
                continue
            try:
                self._fetch(batch)
                with self.lock:
                    for sci in batch:
                        self.queue.pop(sci, None)
            except (urllib.error.URLError, OSError, ValueError, KeyError) as e:
                log.info("pictures: no answer from Wikipedia (%s); trying again later", e)
                asked = (e.headers.get("Retry-After") or "") if isinstance(e, urllib.error.HTTPError) and e.headers else ""
                self.offline_until = time.time() + max(300, int(asked) if asked.isdigit() else 0)
            except Exception:
                log.exception("pictures")
                self.offline_until = time.time() + 300

    def _get(self, url):
        with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30) as r:
            return r.read(12_000_000)

    def _api(self, **q):
        return json.loads(self._get(API + "?" + urllib.parse.urlencode({"action": "query", "format": "json", "formatversion": 2,
                                                                       "redirects": 1, **q})))["query"]

    def _fetch(self, batch):
        names = {}
        for sci in batch:
            r = self.store.one("SELECT com FROM detections WHERE sci=? LIMIT 1", (sci,))
            t = taxa.find(sci, r["com"] if r else "")
            names[sci] = (t and t["wiki"]) or sci
        a = self._api(titles="|".join(dict.fromkeys(names.values())), prop="pageimages|extracts|info|pageprops", piprop="thumbnail|name",
                      pithumbsize=WIDTH, pilicense="free", pilimit=50, exintro=1, explaintext=1, exlimit=20, inprop="url",
                      ppprop="disambiguation")
        step = {x["from"]: x["to"] for x in a.get("normalized", []) + a.get("redirects", [])}
        pages = {p["title"]: p for p in a.get("pages", []) if not p.get("missing") and not p.get("pageprops")}
        found = {}
        for sci, title in names.items():
            for _ in range(3):
                title = step.get(title, title)
            found[sci] = pages.get(title)
        files = {p["pageimage"].replace("_", " ") for p in found.values() if p and p.get("pageimage")}
        credit = {}
        if files:
            b = self._api(titles="|".join("File:" + f for f in sorted(files)), prop="imageinfo", iiprop="extmetadata|url",
                          iiextmetadatafilter="Artist|LicenseShortName")
            for p in b.get("pages", []):
                i = (p.get("imageinfo") or [{}])[0]
                meta = i.get("extmetadata") or {}
                who = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", meta.get("Artist", {}).get("value", ""))).split())[:80]
                credit[p["title"].split(":", 1)[-1]] = (f"{who or 'Unknown'} · {meta.get('LicenseShortName', {}).get('value', 'free licence')}"
                                                        " · Wikimedia Commons")
        for sci, p in found.items():
            file = ""
            if p and p.get("thumbnail"):
                time.sleep(0.5)                              # be polite
                try:
                    data = self._get(p["thumbnail"]["source"])
                except urllib.error.HTTPError as e:
                    if e.code == 429 or e.code >= 500:       # busy, not missing: the whole batch comes back later
                        raise
                    log.info("pictures: %s for %s", e, sci)
                    data = b""
                ext = kind_of(data)
                if ext:
                    file = re.sub(r"\W+", "_", sci) + ext
                    (self.dir / file).write_bytes(data)
            self.store.run("INSERT OR REPLACE INTO photos VALUES (?,?,?,?,?,?,?,?,?)",
                           (sci, names[sci], file, p["title"] if p else "", p.get("fullurl", "") if p else "",
                            credit.get((p.get("pageimage") or "").replace("_", " "), "Wikipedia") if p else "",
                            (p.get("extract") or "")[:1500] if p else "", "ok" if file else "none", time.time()))


def folder_size(path):
    return sum(f.stat().st_size for f in pathlib.Path(path).rglob("*") if f.is_file())
