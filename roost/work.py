"""The things that take a while: syncing, writing corrections back, offloading. Each runs as a job
the page can follow."""
import datetime as dt
import itertools
import logging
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
        r = store.one("SELECT MAX(at) AS at FROM sync_log WHERE node_id=?", (node["id"],))
        if r and r["at"]:                                    # overlap: BirdNET is always a little behind
            return (dt.datetime.fromtimestamp(r["at"]) - dt.timedelta(hours=1)).strftime(STAMP), end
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
            if store.settings()["push_mode"] == "auto" and waiting(store, n["id"]):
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
        if not d["on_node"]:
            return dict(base, op="restore")
        sci, com = cor["from_sci"], cor["from_com"]
    if d["raw_sci"] == sci:
        return None
    return dict(base, op="retag", sci=sci, com=com, conf=cor["from_conf"], file=renamed(d["file_name"], d["raw_com"], com))


def push_node(store, node, job=None):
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


# ------------------------------------------------------------------ offloading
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
    if clips:
        job.update(total=len(dets), done=0, text="Copying sound clips")
        need = 0
        folder = link.clip_here(dets[0]).parents[2]
        folder.mkdir(parents=True, exist_ok=True)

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
                if need == 0 and shutil.disk_usage(folder).free < 200e6:
                    raise Problem("This computer is nearly out of disk space, so copying stopped. Nothing was removed.")
    base = link.clip_here(dets[0]).parents[3]
    base.mkdir(parents=True, exist_ok=True)
    path = base / f"detections_{a[:10]}_{b[:10]}.db"
    path.unlink(missing_ok=True)
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE detections (Date DATE, Time TIME, Sci_Name VARCHAR(100) NOT NULL, Com_Name VARCHAR(100) NOT NULL, "
                "Confidence FLOAT, Lat FLOAT, Lon FLOAT, Cutoff FLOAT, Week INT, Sens FLOAT, Overlap FLOAT, "
                "File_Name VARCHAR(100) NOT NULL)")
    con.executemany(f"INSERT INTO detections VALUES ({','.join('?' * 12)})", [list(row_of(d).values()) for d in dets])
    con.commit()
    con.close()
    with store.write_lock, store.con() as c:
        c.executemany("UPDATE detections SET archived=1 WHERE id=?", [(d["id"],) for d in dets])
        i = c.execute("INSERT INTO archives(node_id,start,stop,created,rows,clips,missing,bytes,path,state) VALUES (?,?,?,?,?,?,?,?,?,?)",
                      (node_id, a[:10], b[:10], time.time(), len(dets), got, len(dets) - got if clips else 0, bytes_, str(path),
                       "saved")).lastrowid
    job["text"] = f"Saved {len(dets):,} detections and {got:,} clips" + (
        "".join(f". {n:,} without: {why}" for why, n in list(problems.items())[:3]))
    return {"archive": i, "rows": len(dets), "clips": got, "missing": problems}


def clear_plan(store, archive_id):
    """What clearing the node of an archived period would do. Today is never touched: BirdNET is still writing."""
    ar = store.one("SELECT * FROM archives WHERE id=?", (archive_id,))
    if not ar:
        raise Problem("That archive isn't in the list.")
    node = store.node(ar["node_id"])
    link = nodes.Link(store, node)
    yesterday = (dt.date.today() - dt.timedelta(days=1)).isoformat()
    dets = store.q("SELECT * FROM detections WHERE node_id=? AND on_node=1 AND archived=1 AND date BETWEEN ? AND ?",
                   (node["id"], ar["start"], min(ar["stop"], yesterday)))
    busy = {r["det_id"] for r in waiting(store, node["id"])}
    items, no_copy = [], 0
    for d in dets:
        if d["id"] in busy:
            continue
        here = link.clip_here(d)
        size = here.stat().st_size if here.exists() else None
        no_copy += size is None
        items.append((d, size))
    return ar, node, link, items, {"clips": len(items) - no_copy, "no_copy": no_copy, "waiting": len(busy),
                                   "bytes": sum(s or 0 for _, s in items), "rows": len(items),
                                   "ssh": link.ssh or link.file, "node": node["name"], "start": ar["start"],
                                   "stop": min(ar["stop"], yesterday)}


def clear(job, store, archive_id, rows=False):
    """Free up space on a node. Only what is verifiably on this computer goes."""
    ar, node, link, items, plan = clear_plan(store, archive_id)
    if not (link.ssh or link.file):
        raise Problem("Clearing a node needs its SSH login. Add it under Nodes.")
    # Without a copy of the clip here, the clip stays on the node (the helper checks sizes). A record whose
    # clip is gone from both places can still go: the record itself is in the archive.
    todo = [(d, s) for d, s in items if rows or s is not None]
    if not todo:
        raise Problem("There is nothing to clear: no clip of this period is saved on this computer.")
    job.update(total=len(todo), text=f"Clearing {node['name']}")
    total = {"clips": 0, "rows": 0, "freed": 0, "skipped": {"locked": 0, "different": 0}}
    step = len(todo) if rows else 4000                       # with rows it's one batch, so there is one backup
    for k in range(0, len(todo), step):
        part = todo[k:k + step]
        r = link.helper("clear", {"rows": rows, "items": [{"row": row_of(d), "size": s} for d, s in part]})
        for x in ("clips", "rows", "freed"):
            total[x] += r[x]
        for x in total["skipped"]:
            total["skipped"][x] += r["skipped"][x]
        job["done"] += len(part)
    if rows:                                                 # look again, so on_node is what the node really has
        left = {(r[0], r[1], r[11], r[2]) for r in link.rows(plan["start"] + " 00:00:00", plan["stop"] + " 23:59:59")[0]}
        with store.write_lock, store.con() as c:
            c.executemany("UPDATE detections SET on_node=0 WHERE id=?",
                          [(d["id"],) for d, _ in todo if (d["date"], d["time"], d["file_name"], d["raw_sci"]) not in left])
    store.run("UPDATE archives SET state='cleared', cleared=?, cleared_at=? WHERE id=?",
              ("clips and records" if rows else "clips", time.time(), archive_id))
    store.bump()
    kept = [f"{n:,} {what}" for what, n in (("protected in BirdNET-Pi", total["skipped"]["locked"]),
                                            ("different from the copy here", total["skipped"]["different"])) if n]
    job["text"] = f"Freed {total['freed'] / 1e6:,.0f} MB on {node['name']}: {total['clips']:,} clips" + (
        f" and {total['rows']:,} records" if rows else "") + (f". Left alone: {', '.join(kept)}" if kept else "")
    return total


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


__all__ = ["EPOCH", "Jobs", "sync", "push", "archive", "clear"]
