"""Roost's own database on this computer: nodes, detections, corrections, settings.

The laptop keeps its own copy of every detection. A sync adds to it; clearing a node never takes
anything away from it. What a node said is kept next to what you made of it: raw_* columns are the
node's words, sci/com/conf are what every chart uses.
"""
import datetime as dt
import json
import os
import pathlib
import sqlite3
import threading
import time
from bisect import bisect_left

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS nodes(
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, slot INTEGER, kind TEXT NOT NULL DEFAULT 'pi',
  url TEXT DEFAULT '', db_path TEXT DEFAULT '', web_password TEXT DEFAULT '',
  ssh_user TEXT DEFAULT '', ssh_password TEXT DEFAULT '', ssh_key TEXT DEFAULT '', ssh_port INTEGER DEFAULT 22,
  clips_path TEXT DEFAULT '', lat REAL, lon REAL, clock_offset INTEGER DEFAULT 0, enabled INTEGER DEFAULT 1,
  notes TEXT DEFAULT '', last_ip TEXT DEFAULT '', etag TEXT DEFAULT '',
  last_sync REAL, last_try REAL, last_error TEXT DEFAULT '', info TEXT DEFAULT '{}');
CREATE TABLE IF NOT EXISTS detections(
  id INTEGER PRIMARY KEY, node_id INTEGER NOT NULL, key TEXT NOT NULL,
  date TEXT, time TEXT, ts INTEGER, year INTEGER, doy INTEGER, hour INTEGER,
  sci TEXT, com TEXT, conf REAL,
  raw_sci TEXT, raw_com TEXT, raw_conf REAL, lat REAL, lon REAL, cutoff REAL, week INTEGER, sens REAL,
  overlap REAL, file_name TEXT,
  status TEXT DEFAULT 'ok', tag TEXT DEFAULT '', on_node INTEGER DEFAULT 1, archived INTEGER DEFAULT 0,
  event_id INTEGER, event_rank INTEGER DEFAULT 0);
CREATE UNIQUE INDEX IF NOT EXISTS det_key ON detections(node_id, key);
CREATE INDEX IF NOT EXISTS det_main ON detections(status, event_rank, date);
CREATE INDEX IF NOT EXISTS det_sci ON detections(sci, date);
CREATE INDEX IF NOT EXISTS det_ts ON detections(node_id, ts);
CREATE INDEX IF NOT EXISTS det_event ON detections(event_id);
CREATE TABLE IF NOT EXISTS corrections(
  id INTEGER PRIMARY KEY, batch TEXT, node_id INTEGER NOT NULL, det_id INTEGER NOT NULL, action TEXT NOT NULL,
  from_sci TEXT, from_com TEXT, from_conf REAL, orig TEXT, to_sci TEXT, to_com TEXT, reason TEXT DEFAULT '',
  source TEXT DEFAULT 'hand', state TEXT NOT NULL, error TEXT DEFAULT '', created REAL, pushed REAL, via TEXT DEFAULT '');
CREATE INDEX IF NOT EXISTS cor_det ON corrections(det_id);
CREATE INDEX IF NOT EXISTS cor_state ON corrections(state);
CREATE TABLE IF NOT EXISTS rules(
  id INTEGER PRIMARY KEY, sci TEXT, com TEXT, node_id INTEGER, below REAL, action TEXT, to_sci TEXT, to_com TEXT,
  reason TEXT DEFAULT '', enabled INTEGER DEFAULT 1, created REAL);
CREATE TABLE IF NOT EXISTS sync_log(
  id INTEGER PRIMARY KEY, node_id INTEGER, start TEXT, stop TEXT, at REAL, added INTEGER, changed INTEGER, gone INTEGER,
  via TEXT, note TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS archives(
  id INTEGER PRIMARY KEY, node_id INTEGER, start TEXT, stop TEXT, created REAL, rows INTEGER, clips INTEGER,
  missing INTEGER, bytes INTEGER, path TEXT, state TEXT, cleared TEXT DEFAULT '', cleared_at REAL);
CREATE TABLE IF NOT EXISTS photos(
  sci TEXT PRIMARY KEY, com TEXT, file TEXT, title TEXT, page TEXT, credit TEXT, extract TEXT, state TEXT, fetched REAL);
CREATE TABLE IF NOT EXISTS area(key TEXT PRIMARY KEY, value TEXT, fetched REAL);
CREATE TABLE IF NOT EXISTS labels(sci TEXT PRIMARY KEY, com TEXT, node_id INTEGER);
"""

DEFAULTS = {
    "site_name": "Home",
    "dedupe_seconds": 15,
    "min_conf": 0.0,
    "ignore": ["Engine", "Siren", "Dog", "Gun", "Fireworks", "Power tools", "Noise", "Environmental",
               "Human vocal", "Human non-vocal", "Human whistle"],
    "state": "",
    "auto_sync": 0,                 # minutes; 0 = only when the button is pressed
    "sync_period": "day",
    "on_deleted": "mirror",         # a detection deleted on the node: "mirror" or "keep"
    "push_mode": "ssh",             # corrections go to the node by themselves: "ssh" where they can be undone, "auto" always, "ask" never
    "online": True,                 # Wikipedia pictures, update check
    "check_updates": True,
    "archive_dir": "",
    "clock24": False,
    "units": "",                    # "km" or "mi"; empty: as usual where the browser is from
    "nearby": False,                # look at BirdWeather (and eBird, with a key) twice a day
    "ebird_key": "",
    "hidden": [],                   # pages, controls and cards that aren't wanted: "page:rare", "bar:conf", "card:forecast/..."
    "dashboards": None,
    "removed_reasons": {"wrong": "Wrong bird", "unidentified": "Can't tell", "noise": "Not a bird"},
}


class Problem(Exception):
    """Something to tell the person, in plain words."""


class Store:
    def __init__(self, folder):
        self.dir = pathlib.Path(folder)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.path = self.dir / "roost.db"
        fresh = not self.path.exists()
        self.write_lock = threading.RLock()
        self.rev = int(time.time() * 10) % 10 ** 9
        self._memo = {}
        with self.con() as c:
            c.execute("PRAGMA journal_mode=WAL")
            c.executescript(SCHEMA)
        if fresh and os.name == "posix":
            os.chmod(self.path, 0o600)           # it holds the nodes' passwords

    # -------------------------------------------------------------- plumbing
    def con(self):
        c = _Con(self.path, timeout=30)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA synchronous=NORMAL")
        c.execute("PRAGMA cache_size=-65536")
        c.execute("PRAGMA temp_store=MEMORY")
        return c

    def q(self, sql, args=()):
        with self.con() as c:
            return [dict(r) for r in c.execute(sql, args)]

    def one(self, sql, args=()):
        r = self.q(sql, args)
        return r[0] if r else None

    def run(self, sql, args=()):
        with self.write_lock, self.con() as c:
            return c.execute(sql, args).lastrowid

    def bump(self):
        self.rev += 1
        self._memo.clear()

    def memo(self, key, make):
        """Remember an answer until the data changes."""
        rev, hit = self.rev, self._memo.get(key)
        if hit is not None:
            return hit
        value = make()
        if rev == self.rev:
            if len(self._memo) > 400:
                self._memo.clear()
            self._memo[key] = value
        return value

    def settings(self):
        saved = {r["key"]: json.loads(r["value"]) for r in self.q("SELECT * FROM settings")}
        return {**DEFAULTS, **{k: v for k, v in saved.items() if k in DEFAULTS}}

    def set(self, values):
        with self.write_lock, self.con() as c:
            for k, v in values.items():
                if k not in DEFAULTS:
                    raise Problem(f"There is no setting called {k}.")
                c.execute("INSERT OR REPLACE INTO settings VALUES (?,?)", (k, json.dumps(v)))

    # -------------------------------------------------------------- nodes
    NODE_FIELDS = ("name", "kind", "url", "db_path", "web_password", "ssh_user", "ssh_password", "ssh_key", "ssh_port",
                   "clips_path", "lat", "lon", "clock_offset", "enabled", "notes")

    def nodes(self, secrets=False):
        out = self.q("SELECT * FROM nodes ORDER BY id")
        for n in out:
            n["info"] = json.loads(n["info"] or "{}")
            n["can_ssh"] = bool(n["kind"] == "pi" and n["ssh_user"])
            if not secrets:
                for k in ("web_password", "ssh_password"):
                    n["has_" + k] = bool(n.pop(k))
        return out

    def node(self, node_id):
        for n in self.nodes(secrets=True):
            if n["id"] == int(node_id):
                return n
        raise Problem("That node isn't there any more.")

    def save_node(self, values, node_id=None):
        v = {k: values[k] for k in self.NODE_FIELDS if k in values}
        if "name" in v and not str(v["name"]).strip():
            raise Problem("Give the node a name.")
        for k in ("lat", "lon"):
            if k in v:
                v[k] = float(v[k]) if v[k] not in ("", None) else None
        for k in ("clock_offset", "ssh_port", "enabled"):
            if k in v:
                v[k] = int(v[k] or (22 if k == "ssh_port" else 0))
        with self.write_lock:
            if node_id:
                old = self.node(node_id)
                self.run(f"UPDATE nodes SET {', '.join(k + '=?' for k in v)} WHERE id=?", [*v.values(), node_id])
                if "clock_offset" in v and v["clock_offset"] != old["clock_offset"]:
                    self.run("UPDATE detections SET ts = ts + ? WHERE node_id=?",
                             (v["clock_offset"] - old["clock_offset"], node_id))
                    self.dedupe()
                self.bump()
                return int(node_id)
            used = {n["slot"] for n in self.nodes()}
            v["slot"] = next(i for i in range(1000) if i not in used)
            new = self.run(f"INSERT INTO nodes({', '.join(v)}) VALUES ({','.join('?' * len(v))})", list(v.values()))
            self.bump()
            return new

    def delete_node(self, node_id):
        with self.write_lock, self.con() as c:
            for t in ("detections", "corrections", "sync_log", "archives"):
                c.execute(f"DELETE FROM {t} WHERE node_id=?", (node_id,))
            c.execute("DELETE FROM nodes WHERE id=?", (node_id,))
        self.dedupe()
        self.bump()

    def archive_folder(self, node_id):
        """Where a node's archives and sound clips are kept."""
        base = self.settings()["archive_dir"]
        return (pathlib.Path(base).expanduser() if base else self.dir / "archive") / f"node-{node_id}"

    def note_sync(self, node_id, **v):
        if "info" in v:
            v["info"] = json.dumps({**self.node(node_id)["info"], **v["info"]})
        self.run(f"UPDATE nodes SET {', '.join(k + '=?' for k in v)} WHERE id=?", [*v.values(), node_id])

    # -------------------------------------------------------------- bringing detections in
    def take_in(self, node, rows, start, stop, via=""):
        """Unify a node's rows for a period (start..stop, 'YYYY-MM-DD HH:MM:SS') with what is here."""
        keep = self.settings()["on_deleted"] == "keep"
        nid, off = node["id"], node["clock_offset"] or 0
        with self.write_lock, self.con() as c:
            have = {r[0]: (r[1], r[2], r[3], r[4], r[5]) for r in c.execute(
                "SELECT key, id, on_node, raw_conf, status, archived FROM detections WHERE node_id=? "
                "AND date || ' ' || time >= ? AND date || ' ' || time <= ?", (nid, start, stop))}
            seen, new, back, conf, bad = set(), [], [], [], 0
            for r in rows:
                date, clock, sci, com, cf, lat, lon, cut, week, sens, over, name = r
                key = f"{date}|{clock}|{name}|{sci}"
                n = 2
                while key in seen:
                    key = f"{date}|{clock}|{name}|{sci}|{n}"
                    n += 1
                seen.add(key)
                old = have.get(key)
                if old:
                    if not old[1]:
                        back.append((old[0],))
                    if cf and old[2] != cf:              # 0 only means "changed by hand" in BirdNET-Pi
                        conf.append((cf, cf, old[0]))
                    continue
                try:
                    d = dt.datetime.fromisoformat(f"{date} {clock}")
                except (TypeError, ValueError):
                    bad += 1
                    continue
                ts = int((d - EPOCH).total_seconds()) + off
                cf = float(cf or 0)
                new.append((nid, key, date, clock, ts, d.year, d.timetuple().tm_yday, d.hour, sci, com, cf, sci, com, cf,
                            lat, lon, cut, week, sens, over, name))
            c.executemany("INSERT INTO detections(node_id,key,date,time,ts,year,doy,hour,sci,com,conf,raw_sci,raw_com,"
                          "raw_conf,lat,lon,cutoff,week,sens,overlap,file_name) VALUES (" + ",".join("?" * 21) + ")", new)
            c.executemany("UPDATE detections SET on_node=1 WHERE id=?", back)
            c.executemany("UPDATE detections SET raw_conf=?, conf=CASE WHEN tag='' THEN ? ELSE conf END WHERE id=?", conf)
            lost = [(v[0],) for k, v in have.items() if k not in seen and v[1]]
            # Gone from the node: deleted there by hand, or the node was cleared, purged or set up afresh.
            # Only the first should disappear here too, and only when nothing says it should stay.
            note, gone = "", 0
            on_node = sum(1 for v in have.values() if v[1])
            mass = (len(lost) > 25 and len(lost) > on_node * 0.2) or (len(lost) > 3 and len(lost) == on_node)
            c.executemany("UPDATE detections SET on_node=0 WHERE id=?", lost)
            if lost and not keep and not mass:
                gone = c.executemany("DELETE FROM detections WHERE id=? AND archived=0 AND status='ok' AND tag=''", lost).rowcount
            elif lost and mass:
                note = (f"{len(lost):,} detections of this period are no longer on the node. That looks like a cleared or "
                        "new database, so they were kept here.")
            c.execute("INSERT INTO sync_log(node_id,start,stop,at,added,changed,gone,via,note) VALUES (?,?,?,?,?,?,?,?,?)",
                      (nid, start, min(stop, dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")), time.time(), len(new), len(conf) + len(back), gone, via, note))
            loc = c.execute("SELECT lat, lon FROM detections WHERE node_id=? AND lat IS NOT NULL AND lat NOT IN (0,-1) "
                            "ORDER BY ts DESC LIMIT 1", (nid,)).fetchone()
            if loc and node["lat"] is None:
                c.execute("UPDATE nodes SET lat=?, lon=? WHERE id=?", (loc[0], loc[1], nid))
        ruled = self.apply_rules(nid) if new else 0
        if new or gone or conf or lost:
            self.dedupe()
            self.bump()
        return {"added": len(new), "gone": gone, "changed": len(conf) + len(back), "seen": len(seen), "note": note,
                "ruled": ruled, "unreadable": bad}

    def coverage(self, node_id):
        """Which stretches of time have been synced, and the holes between them."""
        spans = [(r["start"], r["stop"]) for r in self.q("SELECT start, stop FROM sync_log WHERE node_id=? ORDER BY start",
                                                         (node_id,))]
        merged = []
        for a, b in spans:
            if merged and a <= merged[-1][1]:
                merged[-1][1] = max(merged[-1][1], b)
            else:
                merged.append([a, b])
        return {"spans": merged, "gaps": [[merged[i][1], merged[i + 1][0]] for i in range(len(merged) - 1)]}

    # -------------------------------------------------------------- one bird, several nodes
    def dedupe(self):
        """The same species on different nodes within the threshold counts once in the unified picture.

        Each event holds at most one detection per node; the most confident one stands for it. Detections
        on the same node are never merged."""
        gap = int(self.settings()["dedupe_seconds"] or 0)
        with self.write_lock, self.con() as c:
            busy = c.execute("SELECT COUNT(DISTINCT node_id) FROM detections").fetchone()[0]
            if busy < 2 or gap <= 0:
                c.execute("UPDATE detections SET event_id=id, event_rank=0 WHERE event_id IS NOT id OR event_rank != 0")
                return
            changes, now, events = [], None, []

            def flush():
                for e in events:
                    e["rows"].sort(key=lambda r: (-r[1], r[0]))
                    first = e["rows"][0][0]
                    for rank, r in enumerate(e["rows"]):
                        if r[2] != first or r[3] != rank:
                            changes.append((first, rank, r[0]))

            open_from = 0
            for sci, ts, node, i, conf, ev, rank in c.execute(
                    "SELECT sci, ts, node_id, id, conf, event_id, event_rank FROM detections WHERE status='ok' "
                    "ORDER BY sci, ts, id"):
                if sci != now:
                    flush()
                    now, events, open_from = sci, [], 0
                while open_from < len(events) and events[open_from]["ts"] < ts - gap:
                    open_from += 1
                for e in events[open_from:]:
                    if node not in e["nodes"]:
                        e["nodes"].add(node)
                        e["rows"].append((i, conf or 0, ev, rank))
                        break
                else:
                    events.append({"ts": ts, "nodes": {node}, "rows": [(i, conf or 0, ev, rank)]})
            flush()
            c.executemany("UPDATE detections SET event_id=?, event_rank=? WHERE id=?", changes)

    # -------------------------------------------------------------- putting things right
    def _load(self, c, ids):
        out = []
        for k in range(0, len(ids), 500):
            part = [int(i) for i in ids[k:k + 500]]
            out += [dict(r) for r in c.execute(f"SELECT * FROM detections WHERE id IN ({','.join('?' * len(part))})", part)]
        return out

    def correct(self, ids, action, to_sci="", to_com="", reason="", source="hand"):
        """action: retag, remove or confirm. Shown at once here; the node hears of it with the next write."""
        if action not in ("retag", "remove", "confirm"):
            raise Problem("Unknown kind of correction.")
        if action == "retag" and not (to_sci.strip() and to_com.strip()):
            raise Problem("Choose which bird it really is.")
        batch, now, done = f"{time.time():.3f}", time.time(), 0
        with self.write_lock, self.con() as c:
            for d in self._load(c, ids):
                last = c.execute("SELECT * FROM corrections WHERE det_id=? AND state NOT IN ('undone','replaced') "
                                 "ORDER BY id DESC LIMIT 1", (d["id"],)).fetchone()
                if action == "retag" and d["sci"] == to_sci and d["status"] == "ok":
                    continue
                base = (last["from_sci"], last["from_com"], last["from_conf"]) if last else (d["sci"], d["com"], d["conf"])
                if last:
                    c.execute("UPDATE corrections SET state='replaced' WHERE id=?", (last["id"],))
                if action == "confirm":
                    state = "local"
                    if last and last["action"] == "retag":       # confirming a retag keeps the retag
                        c.execute("UPDATE corrections SET state=? WHERE id=?", (last["state"], last["id"]))
                        continue
                elif d["on_node"]:
                    state = "pending"
                else:
                    state = "local"
                if action == "retag" and to_sci == d["raw_sci"]:
                    state = "local"                              # the node already says so
                orig = json.dumps({"Date": d["date"], "Time": d["time"], "Sci_Name": d["raw_sci"], "Com_Name": d["raw_com"],
                                   "Confidence": d["raw_conf"], "Lat": d["lat"], "Lon": d["lon"], "Cutoff": d["cutoff"],
                                   "Week": d["week"], "Sens": d["sens"], "Overlap": d["overlap"], "File_Name": d["file_name"]})
                c.execute("INSERT INTO corrections(batch,node_id,det_id,action,from_sci,from_com,from_conf,orig,to_sci,to_com,"
                          "reason,source,state,created) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                          (batch, d["node_id"], d["id"], action, *base, orig,
                           to_sci if action == "retag" else "", to_com if action == "retag" else "", reason, source, state, now))
                if action == "retag":
                    c.execute("UPDATE detections SET sci=?, com=?, status='ok', tag='retagged' WHERE id=?",
                              (to_sci, to_com, d["id"]))
                elif action == "remove":
                    c.execute("UPDATE detections SET status='removed', tag='' WHERE id=?", (d["id"],))
                else:
                    c.execute("UPDATE detections SET status='ok', tag='confirmed' WHERE id=?", (d["id"],))
                done += 1
        if done and source == "hand":
            self.dedupe()
            self.bump()
        return {"batch": batch, "count": done}

    def undo(self, correction_ids=None, batch=None):
        """Take corrections back. Those already written to a node are queued to be reversed there."""
        with self.write_lock, self.con() as c:
            if batch:
                rows = c.execute("SELECT * FROM corrections WHERE batch=?", (batch,)).fetchall()
            else:
                rows = [r for i in correction_ids or [] for r in c.execute("SELECT * FROM corrections WHERE id=?", (int(i),))]
            done = 0
            for r in rows:
                if r["state"] in ("undone", "undo", "replaced"):
                    continue
                state = "undo" if r["state"] == "applied" else "undone"
                c.execute("UPDATE corrections SET state=?, error='' WHERE id=?", (state, r["id"]))
                c.execute("UPDATE detections SET sci=?, com=?, conf=?, status='ok', tag='' WHERE id=?",
                          (r["from_sci"], r["from_com"], r["from_conf"], r["det_id"]))
                # An earlier correction of the same bird may already be on the node: then the node still has to change.
                d = c.execute("SELECT raw_sci, on_node FROM detections WHERE id=?", (r["det_id"],)).fetchone()
                if d and state == "undone" and d["on_node"] and d["raw_sci"] != r["from_sci"]:
                    c.execute("UPDATE corrections SET state='undo' WHERE id=?", (r["id"],))
                done += 1
        self.dedupe()
        self.bump()
        return done

    def apply_rules(self, node_id=None, only=None):
        """Standing rules ("this 'owl' is always the gate"): correct what they match and nobody touched yet."""
        total = 0
        for r in self.q("SELECT * FROM rules WHERE enabled=1"):
            if only and r["id"] != only:
                continue
            ids = [x["id"] for x in self.rule_matches(r, node_id)]
            if ids:
                total += self.correct(ids, r["action"], r["to_sci"] or "", r["to_com"] or "", r["reason"] or "",
                                      source=f"rule:{r['id']}")["count"]
        return total

    def rule_matches(self, r, node_id=None):
        sql, args = "SELECT id FROM detections WHERE sci=? AND status='ok' AND tag=''", [r["sci"]]
        for n in (r.get("node_id"), node_id):
            if n:
                sql += " AND node_id=?"
                args.append(n)
        if r.get("below"):
            sql += " AND conf < ?"
            args.append(r["below"])
        # an undone correction means a person disagreed with the rule: leave that one alone
        return self.q(sql + " AND id NOT IN (SELECT det_id FROM corrections WHERE state IN ('undone','undo'))", args)


class _Con(sqlite3.Connection):
    """A connection that also closes at the end of its `with` block."""

    def __exit__(self, *exc):
        try:
            return super().__exit__(*exc)
        finally:
            self.close()


EPOCH = dt.datetime(1970, 1, 1)


def nearest(sorted_list, x):
    i = bisect_left(sorted_list, x)
    near = sorted_list[max(0, i - 1):i + 1]
    return min(near, key=lambda y: abs(y - x)) if near else None
