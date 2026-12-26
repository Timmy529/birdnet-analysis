"""The things that take a while: syncing, writing corrections back, offloading. Each runs as a job
the page can follow."""
import collections
import datetime as dt
import hashlib
import itertools
import logging
import os
import shutil
import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from . import nodes, pi_helper
from .store import EPOCH, Problem

log = logging.getLogger("roost")
STAMP = "%Y-%m-%d %H:%M:%S"
PRESETS = {"day": "Last 24 hours", "week": "Last 7 days", "month": "Last 30 days", "ytd": "Year to date",
           "last": "Since the last sync", "all": "All time", "custom": "Custom"}
# One thing at a time per node: a sync or a correction in the middle of clearing would see half of it.
TURN = collections.defaultdict(threading.RLock)


class Jobs:
    def __init__(self):
        self.all, self.ids, self.lock = {}, itertools.count(1), threading.Lock()

    def start(self, kind, title, fn, *args):
        with self.lock:
            if any(j["kind"] == kind and j["state"] == "running" for j in self.all.values()):
                raise Problem("That is already running.")
            i = next(self.ids)
            job = self.all[i] = {"id": i, "kind": kind, "title": title, "state": "running", "text": "Starting", "done": 0,
                                 "total": 0, "started": time.time(), "result": None}
            for old in sorted(self.all)[:-30]:
                if self.all[old]["state"] != "running":
                    del self.all[old]

        def go():
            try:
                job["result"] = fn(job, *args)
                job["state"] = "done"
            except Problem as e:
                job.update(state="failed", text=str(e))
            except Exception as e:
                log.exception("job %s", kind)
                job.update(state="failed", text=f"That didn't work: {type(e).__name__}: {e}")
            job["ended"] = time.time()
        threading.Thread(target=go, daemon=True, name=kind).start()
        return job

    def list(self):
        with self.lock:
            return [dict(j) for j in self.all.values()]


def period(store, node, preset, start=None, stop=None, now=None):
    """A sync period as two 'YYYY-MM-DD HH:MM:SS' strings."""
    now = now or dt.datetime.now()
    end = (now + dt.timedelta(days=1)).strftime(STAMP)       # the node's clock may be a little ahead
    if preset == "custom":
        try:
            a, b = dt.date.fromisoformat(start), dt.date.fromisoformat(stop)
        except (TypeError, ValueError) as e:
            raise Problem("Choose the first and the last day.") from e
        if a > b:
            a, b = b, a
        return f"{a} 00:00:00", min(f"{b} 23:59:59", end)
    if preset == "last":
        # up to where it was read, not when: archiving last spring says nothing about this morning
        r = store.one("SELECT MAX(stop) AS stop FROM sync_log WHERE node_id=?", (node["id"],))
        if r and r["stop"]:                                  # overlap: BirdNET is always a little behind
            return (dt.datetime.strptime(r["stop"], STAMP) - dt.timedelta(hours=1)).strftime(STAMP), end
        return "0000-00-00 00:00:00", end
    if preset == "all":
        return "0000-00-00 00:00:00", end
    if preset == "ytd":
        return f"{now.year}-01-01 00:00:00", end
    days = {"day": 1, "week": 7, "month": 30}.get(preset)
    if not days:
        raise Problem("Unknown period.")
    return (now - dt.timedelta(days=days)).strftime(STAMP), end


def sync_node(store, node, start, stop):
    with TURN[node["id"]]:
        return _sync_node(store, node, start, stop)


def _sync_node(store, node, start, stop):
    link = nodes.Link(store, node)
    store.note_sync(node["id"], last_try=time.time())
    try:
        rows, via = link.rows(start, stop)
        out = store.take_in(node, rows, start, stop, via)
        values = {"last_sync": time.time(), "last_error": ""}
        if node["kind"] == "pi" and link.ip():
            values["last_ip"] = link.ip()
        have = store.one("SELECT COUNT(*) AS n FROM labels WHERE node_id=?", (node["id"],))["n"]
        if not have:
            try:
                found = link.labels()
                with store.write_lock, store.con() as c:
                    c.executemany("INSERT OR REPLACE INTO labels VALUES (?,?,?)", [(s, n, node["id"]) for s, n in found])
            except Problem as e:
                log.info("%s: no species list (%s)", node["name"], e)
        if link.ssh and via == "ssh":
            values["info"] = {"disk": link.helper("info").get("disk")}
        store.note_sync(node["id"], **values)
        return dict(out, via=via)
    except Problem as e:
        store.note_sync(node["id"], last_error=str(e))
        raise


def sync(job, store, node_ids, preset, start=None, stop=None):
    """Sync some or all nodes for a period. One node being away doesn't stop the others."""
    todo = [n for n in store.nodes(secrets=True) if (n["id"] in node_ids if node_ids else n["enabled"])]
    if not todo:
        raise Problem("There is no node to sync. Add one under Nodes.")
    job["total"], results = len(todo), []
    for n in todo:
        job["text"] = f"Reading {n['name']}"
        try:
            a, b = period(store, n, preset, start, stop)
            r = sync_node(store, n, a, b)
            results.append(dict(r, node=n["name"], ok=True))
            if writes_itself(store, n) and waiting(store, n["id"]):
                push_node(store, n)
        except Problem as e:
            results.append({"node": n["name"], "ok": False, "error": str(e)})
        job["done"] += 1
    good = [r for r in results if r["ok"]]
    if not good:
        raise Problem(" ".join(f"{r['node']}: {r['error']}" for r in results))
    n = sum(r["added"] for r in good)
    job["text"] = (f"{n:,} new detection{'' if n == 1 else 's'}" if n else "Nothing new") + "".join(
        f". {r['node']}: {r['error']}" for r in results if not r["ok"])
    return results


# ------------------------------------------------------------------ writing corrections to the nodes
def waiting(store, node_id=None):
    return store.q("SELECT * FROM corrections WHERE state IN ('pending','undo')" + (" AND node_id=?" if node_id else "")
                   + " ORDER BY id", (node_id,) if node_id else ())


def writes_itself(store, node):
    """Whether corrections go to this node without asking. Over the web alone they can't be taken back there."""
    mode = store.settings()["push_mode"]
    return mode == "auto" or (mode == "ssh" and (node["kind"] == "file" or bool(node["ssh_user"])))


def row_of(d, **change):
    return {**{"Date": d["date"], "Time": d["time"], "Sci_Name": d["raw_sci"], "Com_Name": d["raw_com"],
               "Confidence": d["raw_conf"], "Lat": d["lat"], "Lon": d["lon"], "Cutoff": d["cutoff"], "Week": d["week"],
               "Sens": d["sens"], "Overlap": d["overlap"], "File_Name": d["file_name"]}, **change}


def renamed(file_name, old_com, new_com):
    """The clip's new name, made the way BirdNET-Pi's own script does."""
    return file_name.replace(pi_helper.safe(old_com), pi_helper.safe(new_com))


def edit_for(cor, d):
    """What has to change on the node for one correction. None: nothing, it is like that already."""
    base = {"id": cor["id"], "row": row_of(d)}
    if cor["state"] == "pending":
        if not d["on_node"]:
            return None
        if cor["action"] == "remove":
            return dict(base, op="remove")
        sci, com = cor["to_sci"], cor["to_com"]
    else:
        if not d["on_node"]:                                 # taken off the node by this correction, or archived
            return dict(base, op="restore") if cor["action"] == "remove" else None
        sci, com = cor["from_sci"], cor["from_com"]
    if d["raw_sci"] == sci:
        return None
    return dict(base, op="retag", sci=sci, com=com, conf=cor["from_conf"], file=renamed(d["file_name"], d["raw_com"], com))


def push_node(store, node, job=None):
    with TURN[node["id"]]:
        return _push_node(store, node, job)


def _push_node(store, node, job=None):
    link = nodes.Link(store, node)
    use_web = not (link.ssh or link.file)
    counts = {"written": 0, "waiting": 0, "notes": []}
    labels = {r["sci"]: r["com"] for r in store.q("SELECT sci, com FROM labels WHERE node_id=?", (node["id"],))}
    for turn in range(2):                                    # undoing a removal can take two steps: put back, then rename
        cors = {c["id"]: c for c in waiting(store, node["id"])}
        dets = {d["id"]: d for d in store.q(
            "SELECT * FROM detections WHERE id IN (SELECT det_id FROM corrections WHERE node_id=? AND state IN ('pending','undo'))",
            (node["id"],))}
        edits, nothing = [], []
        for c in cors.values():
            d = dets.get(c["det_id"])
            e = edit_for(c, d) if d else None
            if e and e["op"] == "restore" and use_web:       # BirdNET-Pi's web page has no way to put a row back
                e = None
            (edits if e else nothing).append(e or c)
        with store.write_lock, store.con() as con:
            for c in nothing:
                con.execute("UPDATE corrections SET state=?, error='' WHERE id=?",
                            ("undone" if c["state"] == "undo" else "local", c["id"]))
        if not edits:
            break
        if job:
            job["text"] = f"Writing {len(edits)} change{'' if len(edits) == 1 else 's'} to {node['name']}"
        if use_web:
            db, _ = nodes.download_db(node, link.cache)      # a copy from before the change
            keep = store.dir / "backups"
            keep.mkdir(exist_ok=True)
            shutil.copyfile(db, keep / f"node-{node['id']}-{time.strftime('%Y%m%d-%H%M%S')}.db")
            for old in sorted(keep.glob(f"node-{node['id']}-*.db"))[:-5]:
                old.unlink()
            results = link.web_edit(edits, labels)
            after = pi_helper.run("rows", {"db": str(nodes.download_db(node, link.cache, force=True)[0])})["rows"]
            now = {(r[0], r[1], r[11], r[2]) for r in after}
            for r, e in zip(results, edits):                 # did it really happen?
                w = e["row"]
                old = (w["Date"], w["Time"], w["File_Name"], w["Sci_Name"]) in now
                new = e["op"] == "retag" and (w["Date"], w["Time"], e["file"], e["sci"]) in now
                if r["ok"] and (old or (e["op"] == "retag" and not new)):
                    r.update(ok=False, note="The node said yes, but its database didn't change. " + r["note"])
        else:
            results = link.helper("edit", {"edits": edits})["results"]
        by_id = {e["id"]: e for e in edits}
        with store.write_lock, store.con() as con:
            for r in results:
                e, c = by_id[r["id"]], cors[r["id"]]
                d = dets[c["det_id"]]
                if not r["ok"]:
                    if r.get("gone"):
                        con.execute("UPDATE detections SET on_node=0 WHERE id=?", (d["id"],))
                        con.execute("UPDATE corrections SET state=?, error=? WHERE id=?",
                                    ("undone" if c["state"] == "undo" else "local", "It was no longer on the node.", c["id"]))
                    else:
                        con.execute("UPDATE corrections SET error=? WHERE id=?", (r["note"], c["id"]))
                        counts["waiting"] += 1
                        counts["notes"].append(r["note"])
                    continue
                counts["written"] += 1
                if e["op"] == "remove":
                    con.execute("UPDATE detections SET on_node=0 WHERE id=?", (d["id"],))
                elif e["op"] == "restore":
                    con.execute("UPDATE detections SET on_node=1 WHERE id=?", (d["id"],))
                else:
                    move_local_clip(link, d, e)
                    key = f"{d['date']}|{d['time']}|{e['file']}|{e['sci']}"
                    n = 2
                    while con.execute("SELECT 1 FROM detections WHERE node_id=? AND key=? AND id<>?",
                                      (node["id"], key, d["id"])).fetchone():
                        key = f"{d['date']}|{d['time']}|{e['file']}|{e['sci']}|{n}"
                        n += 1
                    con.execute("UPDATE detections SET key=?, raw_sci=?, raw_com=?, raw_conf=?, file_name=? WHERE id=?",
                                (key, e["sci"], e["com"], 0 if use_web else e["conf"], e["file"], d["id"]))
                done = c["state"] == "pending" or (e["op"] == "restore" and d["raw_sci"] == c["from_sci"]) or e["op"] == "retag"
                state = "applied" if c["state"] == "pending" else "undone" if done else "undo"
                con.execute("UPDATE corrections SET state=?, error=?, pushed=?, via=? WHERE id=?",
                            (state, r["note"], time.time(), "web" if use_web else "file" if link.file else "ssh", c["id"]))
        if not any(c["state"] == "undo" for c in waiting(store, node["id"])) or use_web:
            break
    store.bump()
    return counts


def move_local_clip(link, d, e):
    """Keep the laptop's copy of a clip findable after a rename."""
    try:
        after = dict(d, file_name=e["file"], raw_com=e["com"])
        for png in (False, True):
            a, b = link.clip_here(d, png), link.clip_here(after, png)
            if a.exists() and not b.exists():
                b.parent.mkdir(parents=True, exist_ok=True)
                a.replace(b)
    except (OSError, Problem) as err:
        log.warning("local clip of %s not renamed: %s", d["file_name"], err)


def push(job, store, node_ids=None):
    todo = [n for n in store.nodes(secrets=True) if (not node_ids or n["id"] in node_ids) and waiting(store, n["id"])]
    job["total"], out = len(todo), []
    for n in todo:
        job["text"] = f"Writing to {n['name']}"
        try:
            out.append(dict(push_node(store, n, job), node=n["name"], ok=True))
        except Problem as e:
            out.append({"node": n["name"], "ok": False, "error": str(e), "written": 0, "waiting": 0, "notes": []})
        job["done"] += 1
    if out and not any(o["ok"] for o in out):
        raise Problem(" ".join(f"{o['node']}: {o['error']}" for o in out))
    w, left = sum(o["written"] for o in out), sum(o["waiting"] for o in out)
    job["text"] = f"{w} written" + (f", {left} still waiting: {next((o['notes'][0] for o in out if o['notes']), '')}" if left else "") + \
        "".join(f". {o['node']}: {o['error']}" for o in out if not o["ok"])
    return out


# ------------------------------------------------------------------ archiving
COLS = pi_helper.COLS


def keyed(rows):
    """Rows of a node by the key they have here."""
    out = {}
    for r in rows:
        key, n = f"{r[0]}|{r[1]}|{r[11]}|{r[2]}", 2
        while key in out:
            key, n = f"{r[0]}|{r[1]}|{r[11]}|{r[2]}|{n}", n + 1
        out[key] = list(r)
    return out


def write_db(path, rows):
    """A database like BirdNET-Pi's own. It takes the place of an earlier one only when it is complete."""
    part = path.with_name(path.name + ".part")
    part.unlink(missing_ok=True)
    con = sqlite3.connect(part)
    try:
        con.execute("CREATE TABLE detections (Date DATE, Time TIME, Sci_Name VARCHAR(100) NOT NULL, Com_Name VARCHAR(100) NOT NULL, "
                    "Confidence FLOAT, Lat FLOAT, Lon FLOAT, Cutoff FLOAT, Week INT, Sens FLOAT, Overlap FLOAT, "
                    "File_Name VARCHAR(100) NOT NULL)")
        con.executemany(f"INSERT INTO detections VALUES ({','.join('?' * 12)})", rows)
        con.commit()
    finally:
        con.close()
    os.replace(part, path)


def read_db(path):
    con = sqlite3.connect(path)
    try:
        if con.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise Problem("The saved database can't be read back. Nothing was cleared. Try again, perhaps on another drive.")
        return con.execute(f"SELECT {', '.join(COLS)} FROM detections ORDER BY rowid").fetchall()
    except sqlite3.Error as e:
        raise Problem(f"The saved database can't be read back ({e}). Nothing was cleared.") from e
    finally:
        con.close()


def archive(job, store, node_id, start, stop, clips=True, spectrograms=False):
    """Save a period of a node on this computer: a database file in BirdNET-Pi's own format, plus the sound clips."""
    node = store.node(node_id)
    a, b = period(store, node, "custom", start, stop)
    job["text"] = f"Reading {node['name']}"
    sync_node(store, node, a, b)                             # what is saved is what the node has now
    link = nodes.Link(store, node)
    dets = store.q("SELECT * FROM detections WHERE node_id=? AND on_node=1 AND date BETWEEN ? AND ? ORDER BY ts",
                   (node_id, a[:10], b[:10]))
    if not dets:
        raise Problem("The node has nothing in that period.")
    got = bytes_ = 0
    problems = {}
    folder = link.folder
    folder.mkdir(parents=True, exist_ok=True)
    if clips:
        job.update(total=len(dets), done=0, text="Copying sound clips")

        def fetch(d):
            try:
                size = link.fetch_clip(d).stat().st_size
                if spectrograms:
                    try:
                        size += link.fetch_clip(d, png=True).stat().st_size
                    except Problem:
                        pass
                return size, None
            except (Problem, OSError) as e:
                return 0, str(e)
        with ThreadPoolExecutor(3) as pool:                  # gentle on a small Pi
            away = 0
            for size, why in pool.map(fetch, dets):
                job["done"] += 1
                if why:
                    problems[why] = problems.get(why, 0) + 1
                    away = away + 1 if "reach" in why or "in time" in why else 0
                    if away > 20:
                        pool.shutdown(wait=False, cancel_futures=True)
                        raise Problem(f"The node stopped answering after {got} clips. Those are saved; start again to go on.")
                else:
                    got, bytes_, away = got + 1, bytes_ + size, 0
                job["text"] = f"Copying sound clips: {job['done']:,} of {len(dets):,}, {bytes_ / 1e6:,.0f} MB"
                if shutil.disk_usage(folder).free < 200e6:
                    raise Problem("This computer is nearly out of disk space, so copying stopped. Nothing was removed.")
    path = folder / f"detections_{a[:10]}_{b[:10]}.db"
    # The records exactly as the node has them. What an earlier run already archived and cleared stays in the file.
    fresh = keyed(link.rows(a, b)[0])
    rows, saved = [], []
    for d in store.q("SELECT * FROM detections WHERE node_id=? AND (on_node=1 OR archived=1) AND date BETWEEN ? AND ? ORDER BY ts",
                     (node_id, a[:10], b[:10])):
        r = fresh.get(d["key"])
        if r:
            r[4] = r[4] or d["raw_conf"]                     # BirdNET-Pi's own rename sets the confidence to 0
        rows.append(r or list(row_of(d).values()))
        saved.append((d["id"],))
    write_db(path, rows)
    with store.write_lock, store.con() as c:
        c.executemany("UPDATE detections SET archived=1 WHERE id=?", saved)
        old = c.execute("SELECT id, clips, bytes FROM archives WHERE node_id=? AND start=? AND stop=? AND path=?",
                        (node_id, a[:10], b[:10], str(path))).fetchone()
        have = got + len(rows) - len(dets) if old else got   # what was cleared before had its clip counted then
        values = (time.time(), len(rows), min(have, len(rows)), len(dets) - got if clips else 0,
                  max(bytes_, old["bytes"] or 0) if old else bytes_)
        if old:
            i = old["id"]
            c.execute("UPDATE archives SET created=?, rows=?, clips=?, missing=?, bytes=? WHERE id=?", (*values, i))
        else:
            i = c.execute("INSERT INTO archives(node_id,start,stop,path,state,created,rows,clips,missing,bytes) VALUES (?,?,?,?,'saved',?,?,?,?,?)",
                          (node_id, a[:10], b[:10], str(path), *values)).lastrowid
    store.bump()
    job["text"] = f"Saved {len(dets):,} detections and {got:,} clips" + (
        "".join(f". {n:,} without: {why}" for why, n in list(problems.items())[:3]))
    return {"archive": i, "rows": len(dets), "clips": got, "missing": problems}


def yesterday():
    return (dt.date.today() - dt.timedelta(days=1)).isoformat()


def plan(store, node_id, start, stop):
    """What archiving a period would do, for the question before it."""
    node = store.node(node_id)
    a, b = period(store, node, "custom", start, stop)
    a, b = a[:10], min(b[:10], yesterday())
    n = store.one("SELECT COUNT(*) AS n FROM detections WHERE node_id=? AND on_node=1 AND date BETWEEN ? AND ?", (node_id, a, b))["n"]
    return {"node": node["name"], "start": a, "stop": b, "rows": n, "ssh": node["kind"] == "file" or bool(node["ssh_user"]),
            "asks": not writes_itself(store, node) and len(waiting(store, node_id))}


def offload(job, store, node_id, start, stop, records=True, spectrograms=False):
    """Copy a period here, check the copy against the node, and only then clear it there."""
    node = store.node(node_id)
    if not (node["kind"] == "file" or node["ssh_user"]):
        raise Problem("Clearing a node needs its SSH login, so that every clip can be checked first. Add it under Nodes.")
    p = plan(store, node_id, start, stop)                    # today is never touched: BirdNET is still writing
    if p["start"] > p["stop"]:
        raise Problem("Today stays on the node, because BirdNET is still writing it. Choose an earlier last day.")
    if writes_itself(store, node) and waiting(store, node_id):
        push_node(store, node, job)                          # so that what is archived is already corrected
    saved = archive(job, store, node_id, p["start"], p["stop"], True, spectrograms)
    with TURN[node_id]:
        return check_and_clear(job, store, node, saved["archive"], records)


def same_row(a, b):
    """Two records, the first from the archive. A confidence of 0 on the node only means "renamed there"."""
    return all(x == y or (k == "Confidence" and not y) for k, x, y in zip(COLS, a, b))


def checksum(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def check_and_clear(job, store, node, archive_id, records):
    ar = store.one("SELECT * FROM archives WHERE id=?", (archive_id,))
    link, name = nodes.Link(store, node), node["name"]
    span = (ar["start"] + " 00:00:00", ar["stop"] + " 23:59:59")
    # 1. every record: what is in the file has to be what the node has at this moment
    job.update(text="Checking the records", done=0, total=0)
    in_file, on_pi = keyed(read_db(ar["path"])), keyed(link.rows(*span)[0])
    busy = {r["det_id"] for r in waiting(store, node["id"])}
    dets = store.q("SELECT * FROM detections WHERE node_id=? AND on_node=1 AND archived=1 AND date BETWEEN ? AND ? ORDER BY ts",
                   (node["id"], ar["start"], ar["stop"]))
    left = {"waiting": 0, "odd": 0}
    items, differ = [], 0
    for d in dets:
        if d["key"] not in on_pi:                            # gone from the node in the meantime
            continue
        if d["key"] not in in_file or not same_row(in_file[d["key"]], on_pi[d["key"]]):
            differ += 1
            continue
        try:
            here = link.clip_here(d)
        except Problem:
            left["odd"] += 1
            continue
        if d["id"] in busy:
            left["waiting"] += 1
            continue
        items.append({"d": d, "here": here, "is": None})
    if differ:
        raise Problem(f"{differ:,} records on {name} aren't the same as in the saved copy, so nothing was cleared there. "
                      "Archive the period again.")
    # 2. every clip, byte for byte. One that differs is fetched once more.
    job.update(total=len(items), done=0)
    for k in range(0, len(items), 300):
        part = items[k:k + 300]
        job["text"] = f"Checking the clips: {k:,} of {len(items):,}"
        bad = compare(link, part)
        if bad:
            for it in bad:
                try:
                    link.fetch_clip(it["d"], again=True)
                except (Problem, OSError) as e:
                    log.warning("fetching %s again: %s", it["d"]["file_name"], e)
            bad = compare(link, bad)
        if bad:
            raise Problem(f"{len(bad):,} clip{'' if len(bad) == 1 else 's'} on {name} couldn't be copied faithfully, for example "
                          f"{bad[0]['d']['file_name']}. Nothing was cleared there. What was copied is saved; start again to go on.")
        job["done"] += len(part)
    left["odd"] += sum(it["is"] == "elsewhere" for it in items)
    items = [it for it in items if it["is"] != "elsewhere" and (records or it["is"])]
    clips = sum(it["is"] is not None for it in items)
    # 3. now it can go. Clips first: that also makes room for the backup on a card that is full.
    job.update(text=f"Clearing {name}", total=0, done=0)
    ask = [{"row": dict(zip(COLS, on_pi[it["d"]["key"]])), "is": it["is"]} for it in items]
    total = {"clips": 0, "rows": 0, "freed": 0, "skipped": {"locked": 0, "different": 0}}
    for k in range(0, len(ask), 4000):
        r = link.helper("clear", {"rows": False, "items": ask[k:k + 4000]})
        for x in ("clips", "freed"):
            total[x] += r[x]
        for x in total["skipped"]:
            total["skipped"][x] += r["skipped"][x]
    if records:
        try:                                                 # one batch, so there is one backup and one transaction
            total["rows"] = link.helper("clear", {"rows": True, "items": ask})["rows"]
        except Problem as e:
            store.run("UPDATE archives SET state='cleared', cleared='clips', cleared_at=? WHERE id=?", (time.time(), archive_id))
            store.bump()
            raise Problem(f"The clips are checked and cleared, but the records are still on {name}: {e} Archive the period again to finish.") from e
        there = keyed(link.rows(*span)[0])                   # look again, so on_node is what the node really has
        with store.write_lock, store.con() as c:
            c.executemany("UPDATE detections SET on_node=0 WHERE id=?",
                          [(it["d"]["id"],) for it in items if it["d"]["key"] not in there])
    store.run("UPDATE archives SET state='cleared', cleared=?, cleared_at=? WHERE id=?",
              ("clips and records" if records else "clips", time.time(), archive_id))
    store.bump()
    kept = [f"{n:,} {what}" for n, what in ((total["skipped"]["locked"], "protected in BirdNET-Pi"), (total["skipped"]["different"], "changed just now"),
                                            (left["waiting"], "with corrections that aren't written yet"), (left["odd"], "with an unusual file name or folder")) if n]
    job["text"] = (f"Checked {len(items):,} detections and {clips:,} clips, all the same as the copy here. {name} is cleared of "
                   + (f"{total['rows']:,} records and " if records else "") + f"{total['clips']:,} clips, {total['freed'] / 1e6:,.0f} MB"
                   + (f". Still there: {', '.join(kept)}" if kept else ""))
    return dict(total, checked=len(items), left=left, archive=archive_id)


def compare(link, items):
    """Ask the node for the checksums of these clips. Returns the ones whose copy here isn't the same."""
    sums = link.helper("sums", {"items": [list(link.clip_parts(it["d"])) for it in items]})["sums"]
    bad = []
    for it, s in zip(items, sums):
        it["is"] = s if s is None or s == "elsewhere" else s[:2]
        if it["is"] and s != "elsewhere" and not (it["here"].is_file() and it["here"].stat().st_size == s[0] and checksum(it["here"]) == s[2]):
            bad.append(it)
    return bad


# ------------------------------------------------------------------ in the background
def auto_push(store, jobs, pause=8):
    """Corrections go to the node a few seconds after the last one. A node that is away gets them when it is back."""
    seen, due, tries = {}, {}, {}
    while True:
        time.sleep(3)
        try:
            ready, now = [], time.time()
            for n in store.nodes():
                sig = tuple((c["id"], c["state"]) for c in waiting(store, n["id"])) if writes_itself(store, n) else ()
                if sig != seen.get(n["id"], ()):
                    seen[n["id"]], due[n["id"]], tries[n["id"]] = sig, now + pause, 0
                elif sig and now >= due[n["id"]]:
                    ready.append(n["id"])
            if ready:
                again = all(tries[i] for i in ready)
                for i in ready:                              # if they are still there then, it is away, or refuses
                    tries[i] += 1
                    due[i] = now + min(60 * 2 ** tries[i], 3600)
                try:
                    jobs.start("push", "Writing corrections", push, store, ready)["quiet"] = again   # once is enough
                except Problem:                              # one is running already
                    due.update({i: now + pause for i in ready})
        except Exception:
            log.exception("auto push")


def stuck(store):
    """Corrections the person should know about: they wait for a yes, or for a node that doesn't answer."""
    ns = {n["id"]: writes_itself(store, n) for n in store.nodes()}
    old = time.time() - 60
    return sum(not ns.get(c["node_id"]) or bool(c["error"]) or (c["state"] == "pending" and c["created"] < old) for c in waiting(store))


def auto_sync(store, jobs):
    """In the background, if switched on in Settings."""
    while True:
        time.sleep(20)
        try:
            every = int(store.settings()["auto_sync"] or 0)
            due = every and [n["id"] for n in store.nodes() if n["enabled"] and time.time() - (n["last_try"] or 0) > every * 60]
            if due:
                jobs.start("sync", "Automatic sync", sync, store, due, "last")
        except Problem:
            pass
        except Exception:
            log.exception("auto sync")


__all__ = ["EPOCH", "Jobs", "sync", "push", "archive", "offload"]
