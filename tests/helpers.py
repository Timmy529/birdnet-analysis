"""A made-up BirdNET-Pi web server and database for the tests."""
import base64
import datetime as dt
import functools
import http.server
import pathlib
import shutil
import sqlite3
import sys
import tempfile
import threading
import unittest
import urllib.parse

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from roost import store, work  # noqa: E402

TABLE = """CREATE TABLE detections (Date DATE, Time TIME, Sci_Name VARCHAR(100) NOT NULL, Com_Name VARCHAR(100) NOT NULL,
Confidence FLOAT, Lat FLOAT, Lon FLOAT, Cutoff FLOAT, Week INT, Sens FLOAT, Overlap FLOAT, File_Name VARCHAR(100) NOT NULL)"""
CARDINAL, WREN, HAWK = ("Cardinalis cardinalis", "Northern Cardinal"), ("Thryothorus ludovicianus", "Carolina Wren"), ("Accipiter cooperii", "Cooper's Hawk")
NOW = dt.datetime.now().replace(microsecond=0)


def make_db(path, birds):
    """birds: [(when, (sci, com), confidence)]. Also writes the clips and BirdNET's species list."""
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    con = sqlite3.connect(path)
    con.execute(TABLE)
    for when, (sci, com), conf in birds:
        d, t, safe = when.strftime("%Y-%m-%d"), when.strftime("%H:%M:%S"), com.replace("'", "").replace(" ", "_")
        name = f"{safe}-{conf * 100:.0f}-{d}-birdnet-{t.replace(':', '-')}.mp3"
        folder = path.parent / "By_Date" / d / safe
        folder.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(b"ID3" + name.encode() * 20)
        con.execute(f"INSERT INTO detections VALUES ({','.join('?' * 12)})",
                    (d, t, sci, com, conf, 40.0, -83.0, 0.7, 1, 1.25, 0, name))
    con.commit()
    con.close()
    (path.parent / "labels.txt").write_text("\n".join("_".join(b) for b in (CARDINAL, WREN, HAWK)) + "\n", encoding="utf-8")
    return path


def pi_rows(path, sql="SELECT Date, Time, Com_Name, Confidence FROM detections ORDER BY Date, Time"):
    con = sqlite3.connect(path)
    try:
        return con.execute(sql).fetchall()
    finally:
        con.close()


class FakePi(http.server.BaseHTTPRequestHandler):
    """The two addresses of BirdNET-Pi that reading over the web needs."""

    def __init__(self, folder, password, *a):
        self.folder, self.password = folder, password
        super().__init__(*a)

    def log_message(self, *a):
        pass

    def do_GET(self):
        u = urllib.parse.urlsplit(self.path)
        if self.password and self.headers.get("Authorization") != "Basic " + base64.b64encode(f"birdnet:{self.password}".encode()).decode():
            self.send_response(401)
            self.send_header("WWW-Authenticate", "Basic")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        data = None
        if u.path == "/scripts/birds.db":
            data = (self.folder / "birds.db").read_bytes()
        elif u.path == "/play.php" and u.query == "getlabels=true":
            import json
            data = json.dumps((self.folder / "labels.txt").read_text(encoding="utf-8").split("\n")).encode()
        elif u.path.startswith("/By_Date/"):
            f = self.folder / urllib.parse.unquote(u.path.lstrip("/"))
            data = f.read_bytes() if f.is_file() else None
        self.send_response(200 if data is not None else 404)
        self.send_header("Content-Length", str(len(data or b"")))
        self.end_headers()
        self.wfile.write(data or b"")


class Case(unittest.TestCase):
    def setUp(self):
        self.dir = pathlib.Path(tempfile.mkdtemp(prefix="roost-test-"))
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)
        self.store = store.Store(self.dir / "data")
        self.store.set({"online": False, "check_updates": False})

    def serve(self, handler):
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        srv.daemon_threads = True
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        return f"http://127.0.0.1:{srv.server_port}"

    def file_node(self, name, birds):
        db = make_db(self.dir / name / "birds.db", birds)
        return self.store.save_node({"name": name, "kind": "file", "db_path": str(db), "clips_path": str(db.parent)}), db

    def web_node(self, name, birds, password="", given=None):
        db = make_db(self.dir / name / "birds.db", birds)
        url = self.serve(functools.partial(FakePi, db.parent, password))
        return self.store.save_node({"name": name, "kind": "pi", "url": url, "web_password": password if given is None else given}), db

    def sync(self, period="all", *more):
        job = {"text": "", "done": 0, "total": 0}
        return work.sync(job, self.store, [], period, *more)

    def push(self):
        return work.push({"text": "", "done": 0, "total": 0}, self.store)

    def ids(self, com):
        return [r["id"] for r in self.store.q("SELECT id FROM detections WHERE com=? ORDER BY ts", (com,))]


def own(real, fake):
    """A stand-in for time.sleep or time.time in this thread only: background threads of other tests keep the real one."""
    me = threading.current_thread()
    return lambda *a: (fake if threading.current_thread() is me else real)(*a)


def ago(**k):
    return NOW - dt.timedelta(**k)
