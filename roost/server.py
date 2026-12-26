"""The web page's server. Only this computer can reach it, unless Roost is started with --lan."""
import csv
import io
import json
import logging
import mimetypes
import os
import pathlib
import re
import socket
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import VERSION, analysis as an, area, forecast, nearby, nodes, rarity, taxa, updater, work
from .media import Photos, folder_size
from .store import Problem

WEB = pathlib.Path(__file__).resolve().parent / "web"
log = logging.getLogger("roost")
TYPES = {".js": "text/javascript", ".css": "text/css", ".html": "text/html", ".svg": "image/svg+xml", ".mp3": "audio/mpeg",
         ".wav": "audio/wav", ".flac": "audio/flac", ".ogg": "audio/ogg", ".webp": "image/webp", ".json": "application/json"}


def num(p, key, default):
    try:
        return int(p.get(key) or default)
    except ValueError:
        return default


# name -> function of (scope, parameters)
ASK = {
    "overview": lambda s, p: an.overview(s),
    "timeline": lambda s, p: an.timeline(s, p.get("by", ""), p.get("bucket")),
    "top": lambda s, p: an.top(s, num(p, "n", 12)),
    "hours": lambda s, p: an.hours(s),
    "activity": lambda s, p: an.activity(s, num(p, "n", 15)),
    "calendar": lambda s, p: an.calendar(s, p.get("year")),
    "recent": lambda s, p: an.recent(s, num(p, "n", 12)),
    "newest": lambda s, p: an.new_species(s, num(p, "n", 12)),
    "movers": lambda s, p: an.movers(s),
    "onthisday": lambda s, p: an.on_this_day(s, p.get("date")),
    "species": lambda s, p: an.species(s),
    "detail": lambda s, p: an.species_detail(s, p.get("sci", "")),
    "accumulation": lambda s, p: an.accumulation(s),
    "years": lambda s, p: an.years(s),
    "diversity": lambda s, p: an.diversity(s),
    "dayhour": lambda s, p: an.day_hour(s),
    "seasonality": lambda s, p: an.seasonality(s, num(p, "n", 30)),
    "phenology": lambda s, p: an.phenology(s),
    "dawn": lambda s, p: an.dawn(s),
    "records": lambda s, p: an.records(s),
    "nodes": lambda s, p: an.compare_nodes(s),
    "health": lambda s, p: an.health(s),
    "explore": lambda s, p: an.explore(s, [x for x in p.get("birds", "").split("|") if x][:8], p.get("metric") or "n",
                                       p.get("bucket") or "week", p.get("split") or ""),
    "detections": lambda s, p: an.detections(s, p),
    "suggest": lambda s, p: an.suggest(s.store, num(p, "id", 0)),
    "rarity": lambda s, p: rarity.scores(s),
    "review": lambda s, p: rarity.review(s),
    "missing": lambda s, p: rarity.missing_birds(s),
    "forecast": lambda s, p: forecast.birds(s),
    "outlook": lambda s, p: forecast.activity(s),
    "arrivals": lambda s, p: forecast.arrivals(s),
    "twins": lambda s, p: area.twins(s, p.get("date"), same_season=p.get("season") == "1"),
    "area": lambda s, p: area.history(s.store, p.get("sci", ""), num(p, "km", 25)),
    "nearby": lambda s, p: nearby.around(s),
}


class App:
    """What the page can ask for and do."""

    def __init__(self, store, demo=False, lan=False):
        self.store, self.demo, self.lan = store, demo, lan
        self.jobs, self.photos = work.Jobs(), Photos(store)
        self.server = None
        self.photos.want_all()
        threading.Thread(target=work.auto_sync, args=(store, self.jobs), daemon=True).start()
        if not demo:
            threading.Thread(target=nearby.keep_fresh, args=(store, self.jobs), daemon=True).start()
        if store.settings()["check_updates"] and store.settings()["online"] and not demo:
            threading.Thread(target=self._look_for_update, daemon=True).start()

    def _look_for_update(self):
        while True:
            try:
                updater.check()
            except Exception as e:                           # no internet is fine
                log.info("update check: %s", e)
            time.sleep(24 * 3600)

    def restart(self):
        self.server.exit_code = updater.RESTART
        threading.Timer(1.0, self.server.shutdown).start()

    # ------------------------------------------------------------ reading
    def status(self):
        return {"rev": self.store.rev, "jobs": self.jobs.list(), "waiting": len(work.waiting(self.store)),
                "photos": self.photos.status(), "update": updater.status()["newer"]}

    def settings(self):
        """The settings for the page. The eBird key stays here, like the passwords."""
        s = self.store.settings()
        s["has_ebird_key"] = bool(s.pop("ebird_key"))
        return s

    def boot(self):
        s = self.settings()
        ns = self.store.nodes()
        for n in ns:
            got = self.store.one("SELECT COUNT(*) AS n, MIN(date) AS first, MAX(date) AS last FROM detections WHERE node_id=?", (n["id"],))
            n.update(rows=got["n"], first=got["first"], last=got["last"], coverage=self.store.coverage(n["id"]),
                     waiting=len(work.waiting(self.store, n["id"])))
        return {"version": VERSION, "settings": s, "nodes": ns, "states": taxa.STATES, "home_state": rarity.home_state(self.store),
                "pictures": self.photos.info(), "demo": self.demo, "status": self.status(), "data_dir": str(self.store.dir.resolve()),
                "archive_dir": s["archive_dir"] or str((self.store.dir / "archive").resolve())}

    def ask(self, name, p):
        if name not in ASK:
            raise Problem("Unknown question.")
        stamp = int(time.time() // 300)
        return self.store.memo((name, stamp, tuple(sorted(p.items()))),
                               lambda: json.dumps(ASK[name](an.Scope(self.store, p), p)).encode())

    def get(self, path, p):
        if path == "boot":
            return self.boot()
        if path == "status":
            return self.status()
        if path == "pictures":
            return self.photos.info()
        if path == "labels":
            return self.labels(p.get("text", ""))
        if path == "corrections":
            rows = self.store.q("SELECT c.*, d.date, d.time, d.conf, d.file_name, d.on_node FROM corrections c LEFT JOIN detections d ON d.id=c.det_id "
                                "WHERE c.state<>'replaced' ORDER BY c.id DESC LIMIT 1000")
            for r in rows:
                r.pop("orig")
            return rows
        if path == "rules":
            return self.store.q("SELECT r.*, (SELECT COUNT(*) FROM corrections c WHERE c.source='rule:' || r.id AND c.state NOT IN "
                                "('undone','replaced')) AS used FROM rules r ORDER BY id")
        if path == "archives":
            return self.store.q("SELECT * FROM archives ORDER BY id DESC")
        if path == "synclog":
            return self.store.q("SELECT * FROM sync_log ORDER BY id DESC LIMIT 60")
        if path == "update":
            return updater.status()
        if path == "storage":
            base = self.store.settings()["archive_dir"]
            return {"db": self.store.path.stat().st_size, "photos": folder_size(self.photos.dir),
                    "archive": folder_size(pathlib.Path(base).expanduser() if base else self.store.dir / "archive")}
        raise Problem("Unknown page.")

    def labels(self, text):
        """Species to choose from when correcting: this site's birds first, then all that BirdNET knows."""
        text = text.strip().lower()
        like = f"%{text}%"
        out, seen = [], set()
        heard = self.store.q("SELECT sci, com, COUNT(*) AS n FROM detections WHERE status='ok' AND (lower(com) LIKE ? OR lower(sci) LIKE ?) "
                             "GROUP BY sci ORDER BY n DESC LIMIT 40", (like, like))
        known = self.store.q("SELECT DISTINCT sci, com FROM labels WHERE lower(com) LIKE ? OR lower(sci) LIKE ? ORDER BY com LIMIT 60",
                             (like, like))
        if not self.store.one("SELECT 1 FROM labels LIMIT 1"):
            known = [{"sci": r["scientific"], "com": r["common"]} for r in taxa.table()[0] if r["kind"] == "S"
                     and (text in r["common"].lower() or text in r["scientific"].lower() or text == r["alpha"].lower())][:60]
        for r in heard + known:
            if r["sci"] not in seen:
                seen.add(r["sci"])
                out.append(r)
        out.sort(key=lambda r: (not r["com"].lower().startswith(text), -r.get("n", 0)))
        return out[:40]

    def clip(self, det_id, png):
        d = self.store.one("SELECT * FROM detections WHERE id=?", (det_id,))
        if not d:
            raise Problem("That detection isn't there any more.")
        return nodes.Link(self.store, self.store.node(d["node_id"])).fetch_clip(d, png)

    def export(self, p):
        s = an.Scope(self.store, p)
        names = {n["id"]: n["name"] for n in self.store.nodes()}
        f = io.StringIO()
        w = csv.writer(f)
        w.writerow(["Date", "Time", "Common name", "Scientific name", "Confidence", "Node", "Also heard by", "Checked",
                    "BirdNET said", "Latitude", "Longitude", "Clip"])
        for r in s.q("*, (SELECT GROUP_CONCAT(e.node_id) FROM detections e WHERE e.event_id=d.event_id AND e.id<>d.id AND e.status='ok') AS also",
                     "ORDER BY ts"):
            line = [r["date"], r["time"], r["com"], r["sci"], r["conf"], names.get(r["node_id"], ""),
                    ", ".join(names.get(int(i), "") for i in (r["also"] or "").split(",") if i), r["tag"], r["raw_com"], r["lat"], r["lon"],
                    r["file_name"]]
            w.writerow(["'" + x if isinstance(x, str) and x[:1] in "=+-@" else x for x in line])
        return ("\ufeff" + f.getvalue()).encode("utf-8")

    # ------------------------------------------------------------ doing
    def sync(self, job, *args):
        out = work.sync(job, self.store, *args)
        self.photos.want_all()
        return out

    def post(self, path, b):
        st, jobs = self.store, self.jobs
        if path == "settings":
            old = st.settings()
            if "ebird_key" in b:
                b["ebird_key"] = nearby.good_key(b["ebird_key"])
            st.set(b)
            if "dedupe_seconds" in b and b["dedupe_seconds"] != old["dedupe_seconds"]:
                st.dedupe()
            st.bump()
            return {"settings": self.settings()}
        if path == "nodes":
            if b.get("kind", "pi") == "pi":
                if "url" in b:
                    b["url"], b["db_path"] = nodes.tidy_address(b["url"], (b.get("db_path") or "").strip())
                if not b.get("url"):
                    raise Problem("Fill in the node's address, for example birdframe.local.")
            elif not b.get("db_path"):
                raise Problem("Fill in where the birds.db file is.")
            else:
                b["db_path"] = str(pathlib.Path(b["db_path"].strip().strip('"')).expanduser())
            for k in ("web_password", "ssh_password"):       # left empty in the form: keep the saved one
                if b.get("id") and b.get(k) == "" and not b.get("clear_" + k):
                    b.pop(k)
            return {"id": st.save_node(b, b.get("id"))}
        if path == "nodes/test":
            return {"steps": nodes.Link(st, st.node(b["id"])).test()}
        if path == "nodes/delete":
            st.delete_node(b["id"])
            return {}
        if path == "sync":
            return jobs.start("sync", "Sync", self.sync, b.get("nodes") or [], b.get("period") or "day", b.get("from"), b.get("to"))
        if path == "push":
            return jobs.start("push", "Writing corrections", work.push, st, b.get("nodes") or [])
        if path == "correct":
            ids = b.get("ids") or []
            if b.get("filter"):                              # "all 212 that match"
                ids = an.matching_ids(an.Scope(st, b["filter"]), b["filter"])
            if b.get("together"):                            # the same call, as the other nodes heard it
                ids = list({r["id"] for i in ids for r in st.q(
                    "SELECT id FROM detections WHERE id=? OR (event_id=(SELECT event_id FROM detections WHERE id=?) AND status='ok')", (i, i))})
            r = st.correct(ids, b["action"], b.get("sci", ""), b.get("com", ""), b.get("reason", ""))
            if r["count"] and b["action"] != "confirm" and st.settings()["push_mode"] == "auto":
                try:
                    jobs.start("push", "Writing corrections", work.push, st, [])
                except Problem:
                    pass
            return r
        if path == "undo":
            return {"count": st.undo(b.get("ids"), b.get("batch"))}
        if path == "rules/preview":
            return {"count": len(st.rule_matches(b))}
        if path == "rules":
            if b.get("action") == "retag" and not b.get("to_sci"):
                raise Problem("Choose which bird it really is.")
            if not b.get("sci"):
                raise Problem("Choose the bird the rule is about.")
            i = st.run("INSERT INTO rules(sci,com,node_id,below,action,to_sci,to_com,reason,created) VALUES (?,?,?,?,?,?,?,?,?)",
                       (b["sci"], b["com"], b.get("node_id") or None, b.get("below") or None, b["action"], b.get("to_sci", ""),
                        b.get("to_com", ""), b.get("reason", ""), time.time()))
            n = st.apply_rules(only=i)
            st.dedupe()
            st.bump()
            return {"id": i, "count": n}
        if path == "rules/delete":
            st.run("DELETE FROM rules WHERE id=?", (b["id"],))
            n = 0
            if b.get("undo"):
                n = st.undo([r["id"] for r in st.q("SELECT id FROM corrections WHERE source=?", (f"rule:{int(b['id'])}",))])
            return {"count": n}
        if path == "archive":
            return jobs.start("archive", "Offload", work.archive, st, int(b["node"]), b.get("from"), b.get("to"), bool(b.get("clips", True)),
                              bool(b.get("spectrograms")))
        if path == "clear/plan":
            return work.clear_plan(st, int(b["id"]))[4]
        if path == "clear":
            return jobs.start("clear", "Freeing space", work.clear, st, int(b["id"]), bool(b.get("rows")))
        if path == "nearby":
            if self.demo:
                raise Problem("The demo's surroundings are made up. With your own node this asks BirdWeather and eBird.")
            st.set({"nearby": True})
            return jobs.start("nearby", "Around you", nearby.refresh, st)
        if path == "area":
            if b.get("all"):
                return jobs.start("area", "Area history", area.fetch_all, st, int(b.get("km") or 25))
            return area.history(st, b["sci"], int(b.get("km") or 25), fetch=True)
        if path == "pictures":
            if b.get("names"):
                self.photos.want_some(b["names"][:100])
            else:
                self.photos.offline_until = 0
                self.photos.want_all()
            return self.photos.status()
        if path == "pictures/reset":
            self.photos.forget(b["sci"])
            return {}
        if path == "update/check":
            return updater.check()
        if path == "update/install":
            return jobs.start("update", "Update", lambda job: updater.install(self.restart))
        if path == "update/undo":
            updater.put_back("undone")
            self.restart()
            return {}
        raise Problem("Unknown request.")


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    app = None

    def log_message(self, *a):
        pass

    def allowed(self):
        """Other web sites open in the browser must not be able to use this page's address."""
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]").lower()
        if host in ("localhost", "127.0.0.1", "::1"):
            return True
        me = socket.gethostname().lower().removesuffix(".local")
        return self.app.lan and (re.fullmatch(r"[\d.]+|[0-9a-f:]+", host) is not None or host in (me, me + ".local"))

    def send(self, data, kind="application/json", code=200, headers=None):
        if not isinstance(data, bytes):
            data = json.dumps(data).encode()
        self.send_response(code)
        for k, v in {"Content-Type": kind, "Content-Length": len(data), "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
                     **(headers or {})}.items():
            self.send_header(k, str(v))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def send_file(self, path, cache="no-cache", download=False):
        size = path.stat().st_size
        ext = path.suffix.lower()
        kind = TYPES.get(ext) or mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        if kind.startswith("text/"):
            kind += "; charset=utf-8"
        a, b, code = 0, size - 1, 200
        m = re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range") or "")
        if m and (m[1] or m[2]) and size:                    # the audio player skips around with these
            a = int(m[1]) if m[1] else max(0, size - int(m[2]))
            b = min(int(m[2]), size - 1) if m[1] and m[2] else size - 1
            if a > b:
                return self.send(b"", code=416, headers={"Content-Range": f"bytes */{size}"})
            code = 206
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(b - a + 1 if size else 0))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Cache-Control", cache)
        self.send_header("X-Content-Type-Options", "nosniff")
        if kind.startswith("text/html"):
            self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
                                                        "media-src 'self' blob:; frame-ancestors 'none'")
        if code == 206:
            self.send_header("Content-Range", f"bytes {a}-{b}/{size}")
        self.end_headers()
        if self.command != "HEAD":
            with open(path, "rb") as f:
                f.seek(a)
                self.wfile.write(f.read(b - a + 1))

    def answer(self, fn):
        try:
            if not self.allowed():
                return self.send({"error": "This address isn't allowed. Open http://localhost instead."}, code=403)
            fn()
        except Problem as e:
            self.send({"error": str(e)}, code=400)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as e:
            log.exception("%s %s", self.command, self.path)
            self.send({"error": f"Something went wrong: {type(e).__name__}: {e}"}, code=500)

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        self.answer(self._get)

    def _get(self):
        u = urllib.parse.urlsplit(self.path)
        p = dict(urllib.parse.parse_qsl(u.query))
        path = urllib.parse.unquote(u.path)
        if path.startswith("/api/q/"):
            return self.send(self.app.ask(path[7:], p))
        if path.startswith("/api/photo/"):
            f = self.app.photos.path(path[11:])
            return self.send_file(f, "max-age=86400") if f else self.send({"error": "No picture yet"}, code=404)
        if path.startswith("/api/clip/"):
            return self.send_file(self.app.clip(int(re.sub(r"\D", "", path[10:]) or 0), p.get("png") == "1"), "max-age=3600")
        if path == "/api/export.csv":
            return self.send(self.app.export(p), "text/csv; charset=utf-8",
                             headers={"Content-Disposition": f'attachment; filename="roost-{time.strftime("%Y-%m-%d")}.csv"'})
        if path.startswith("/api/"):
            return self.send(self.app.get(path[5:], p))
        name = "index.html" if path in ("", "/") else path.lstrip("/")
        f = (WEB / name).resolve()
        if WEB.resolve() not in f.parents or not f.is_file():
            return self.send({"error": "Not found"}, code=404)
        self.send_file(f)

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > 30_000_000:
            self.close_connection = True
            return self.send({"error": "That file is too big."}, code=413)
        body = self.rfile.read(n)

        def go():
            if self.headers.get("X-Roost") != "1":           # another web site can't add this header without being let in
                return self.send({"error": "Not allowed."}, code=403)
            path = urllib.parse.unquote(urllib.parse.urlsplit(self.path).path)
            if path.startswith("/api/photo/"):
                self.app.photos.set_own(path[11:], body)
                return self.send({})
            b = json.loads(body or b"{}")
            if not isinstance(b, dict):
                raise Problem("Unknown request.")
            self.send(self.app.post(path.removeprefix("/api/"), b))
        self.answer(go)


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = os.name == "posix"                 # on Windows this would let two copies share the port
    exit_code = 0


def make(store, host, port, demo=False, lan=False):
    app = App(store, demo, lan)
    srv = Server((host, port), type("H", (Handler,), {"app": app}))
    srv.app = app
    app.server = srv
    return srv
