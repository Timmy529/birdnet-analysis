"""The part of Roost that touches a BirdNET-Pi's database.

It is sent over SSH and run by the Pi's own python3 (nothing is installed there), or called
directly when a node is a birds.db file on this computer. It has to stay a single file that uses
only the standard library and runs on Python 3.7.

Rules it keeps:
  * the database is copied before the first change of a batch;
  * all changes of a batch are one transaction, and BirdNET is never locked out for long;
  * a row is only touched when it is found exactly once, by date, time, file and species;
  * clips are moved to ~/BirdSongs/Roost_Removed, not deleted, except by "clear", which only
    deletes a clip that hasn't changed since "sums" gave its checksum, and that the laptop compared.
"""
import base64
import gzip
import hashlib
import json
import os
import shutil
import sqlite3
import sys
import threading
import time

COLS = ["Date", "Time", "Sci_Name", "Com_Name", "Confidence", "Lat", "Lon", "Cutoff", "Week", "Sens",
        "Overlap", "File_Name"]
OPEN = threading.local()                       # connections of the request being answered
KEEP_BACKUPS = 3
BACKUP_LASTS = 3600                            # small corrections within an hour share the backup from before the first
KEEP_REMOVED_DAYS = 90


class Refused(Exception):
    """Something to tell the person, in plain words."""


def conf_value(name):
    """A setting from BirdNET-Pi's own configuration."""
    try:
        with open("/etc/birdnet/birdnet.conf", encoding="utf-8", errors="replace") as f:
            for line in f:
                key, eq, value = line.strip().partition("=")
                if eq and key == name:
                    return value.strip().strip("\"'")
    except OSError:
        pass
    return ""


def places(p):
    home = os.path.expanduser("~" + (conf_value("BIRDNET_USER") if not p.get("db") else ""))
    if not os.path.isdir(home):
        home = os.path.expanduser("~")
    db = os.path.expanduser(p.get("db") or os.path.join(home, "BirdNET-Pi", "scripts", "birds.db"))
    songs = p.get("extracted") or conf_value("EXTRACTED").replace("$HOME", home).replace("${HOME}", home) \
        or os.path.join(home, "BirdSongs", "Extracted")
    songs = os.path.expanduser(songs)
    return db, songs


def connect(db, write=False):
    if not os.path.isfile(db):
        raise Refused("There is no BirdNET-Pi database at %s." % db)
    if write and not os.access(db, os.W_OK):
        raise Refused("This login may not change %s. Use the account BirdNET-Pi runs under." % db)
    con = sqlite3.connect(db, timeout=30, isolation_level=None)
    OPEN.__dict__.setdefault("cons", []).append(con)
    if not write:
        con.execute("PRAGMA query_only=1")
    return con


def safe(name):
    """A species name the way BirdNET-Pi writes it in folders and file names."""
    return name.replace("'", "").replace(" ", "_")


def folder_of(file_name, date, com):
    """The species folder a clip is in. The file name says it best: it is what the clip was saved under."""
    head, mark, _ = file_name.partition("-" + date + "-")
    head = head.rsplit("-", 1)[0] if mark else ""
    return head or safe(com)


def clean_part(part):
    if not part or part in (".", "..") or "/" in part or "\\" in part or "\0" in part:
        raise Refused("Strange file name in the database: %r" % part)
    return part


def clip(songs, date, folder, file_name):
    return os.path.join(songs, "By_Date", clean_part(date), clean_part(folder), clean_part(file_name))


# ------------------------------------------------------------------ looking
def op_info(p):
    db, songs = places(p)
    con = connect(db)
    n, first, last, sp = con.execute("SELECT COUNT(*), MIN(Date), MAX(Date), COUNT(DISTINCT Sci_Name) FROM detections").fetchone()
    try:
        disk = shutil.disk_usage(songs if os.path.isdir(songs) else os.path.dirname(db))
        disk = {"total": disk.total, "free": disk.free}
    except OSError:
        disk = None
    return {"db": db, "extracted": songs, "rows": n, "first": first, "last": last, "species": sp,
            "writable": os.access(db, os.W_OK), "clips": os.path.isdir(os.path.join(songs, "By_Date")), "disk": disk,
            "clock": time.time(), "python": sys.version.split()[0], "db_bytes": os.path.getsize(db)}


def op_rows(p):
    """Detections of a period, straight from the database."""
    db, _ = places(p)
    con = connect(db)
    q = "SELECT %s FROM detections WHERE Date || ' ' || Time >= ? AND Date || ' ' || Time <= ?" % ", ".join(COLS)
    args = [p.get("from") or "0000", p.get("to") or "9999"]
    if p.get("from"):
        q += " AND Date >= ?"                    # lets SQLite use BirdNET-Pi's index
        args.append(p["from"][:10])
    if p.get("to"):
        q += " AND Date <= ?"
        args.append(p["to"][:10])
    return {"rows": con.execute(q + " ORDER BY Date, Time", args).fetchall()}


def op_labels(p):
    db, _ = places(p)
    path = os.path.join(os.path.dirname(db), "labels.txt")
    if not os.path.exists(path):
        path = os.path.join(os.path.dirname(os.path.dirname(db)), "model", "labels.txt")
    if not os.path.exists(path):
        return {"labels": []}
    with open(path, encoding="utf-8", errors="replace") as f:
        return {"labels": [x.strip() for x in f if x.strip()]}


# ------------------------------------------------------------------ changing
def backup(con, db, kind="birds", keep=KEEP_BACKUPS, lasts=0):
    where = os.path.join(os.path.expanduser("~"), "roost-backups") if "BirdNET-Pi" in db else db + "-backups"
    os.makedirs(where, exist_ok=True)
    old = sorted(f for f in os.listdir(where) if f.startswith(kind + "-") and f.endswith(".db"))
    if old and 0 <= time.time() - os.path.getmtime(os.path.join(where, old[-1])) < lasts:
        return os.path.join(where, old[-1])
    size = os.path.getsize(db)
    if shutil.disk_usage(where).free < size * 2 + 50e6:
        raise Refused("There isn't enough free space on the node to back up its database first. Nothing was changed.")
    path = os.path.join(where, kind + time.strftime("-%Y%m%d-%H%M%S.db"))
    if os.path.exists(path + ".part"):
        os.remove(path + ".part")
    out = sqlite3.connect(path + ".part")
    con.backup(out, pages=2000, sleep=0.01)
    out.close()
    os.replace(path + ".part", path)             # a backup that broke off never looks like one
    for f in [f for f in old if f != os.path.basename(path)][:1 - keep or None]:
        os.remove(os.path.join(where, f))
    return path


WHERE = "Date = ? AND Time = ? AND File_Name = ? AND Sci_Name = ?"


def move(src, dst):
    """Move a clip and its spectrogram. Returns "" or what was the matter."""
    if not os.path.exists(src):
        return "the sound clip is no longer on the node"
    if os.path.exists(dst):
        return "a clip with the new name already exists"
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    os.rename(src, dst)
    if os.path.exists(src + ".png"):
        os.rename(src + ".png", dst + ".png")
    try:
        os.rmdir(os.path.dirname(src))           # only goes when it's empty
    except OSError:
        pass
    return ""


def purge_removed(root):
    limit = time.time() - KEEP_REMOVED_DAYS * 86400
    for base, _, files in os.walk(root):
        for f in files:
            path = os.path.join(base, f)
            if f != "removed.jsonl" and os.path.getctime(path) < limit:
                os.remove(path)


def op_edit(p):
    db, songs = places(p)
    removed = os.path.join(os.path.dirname(songs.rstrip("/\\")) or songs, "Roost_Removed")
    con = connect(db, write=True)
    saved = backup(con, db, lasts=BACKUP_LASTS)
    out, moves, notes = [], [], []
    con.execute("BEGIN IMMEDIATE")
    try:
        for e in p["edits"]:
            r = {"id": e["id"], "ok": True, "note": ""}
            out.append(r)
            row, op = e["row"], e["op"]          # row: how it is on the node now (or was, for restore)
            key = [row["Date"], row["Time"], row["File_Name"], row["Sci_Name"]]
            found = con.execute("SELECT rowid, * FROM detections WHERE " + WHERE, key).fetchall()
            here = clip(songs, row["Date"], folder_of(row["File_Name"], row["Date"], row["Com_Name"]), row["File_Name"])
            away = clip(removed, row["Date"], folder_of(row["File_Name"], row["Date"], row["Com_Name"]), row["File_Name"])
            if op == "restore":
                if not found:
                    con.execute("INSERT INTO detections (%s) VALUES (%s)" % (", ".join(COLS), ",".join("?" * 12)),
                                [row[c] for c in COLS])
                moves.append((r, away, here))
                continue
            if len(found) != 1:
                r.update(ok=False, gone=not found,
                         note="it is no longer in the node's database" if not found else "the node has it more than once")
                continue
            if op == "retag":
                new = e["file"]
                con.execute("UPDATE detections SET Sci_Name = ?, Com_Name = ?, Confidence = ?, File_Name = ? WHERE rowid = ?",
                            [e["sci"], e["com"], e["conf"], new, found[0][0]])
                there = clip(songs, row["Date"], folder_of(new, row["Date"], e["com"]), new)
                if there != here:
                    moves.append((r, here, there))
            elif op == "remove":
                con.execute("DELETE FROM detections WHERE rowid = ?", [found[0][0]])
                notes.append(dict(row, removed=time.strftime("%Y-%m-%d %H:%M:%S")))
                moves.append((r, here, away))
            else:
                raise Refused("Unknown change %r" % op)
        con.execute("COMMIT")
    except BaseException:
        con.execute("ROLLBACK")
        raise
    for r, src, dst in moves:
        try:
            r["note"] = move(src, dst)
        except OSError as err:
            r["note"] = "the sound clip couldn't be moved (%s)" % err.strerror
    if notes:
        os.makedirs(removed, exist_ok=True)
        with open(os.path.join(removed, "removed.jsonl"), "a", encoding="utf-8") as f:
            for n in notes:
                f.write(json.dumps(n) + "\n")
        purge_removed(removed)
    return {"results": out, "backup": saved}


def op_sums(p):
    """Checksums of clips, for comparing them with the laptop's copies. p["items"]: [[date, folder, file name], ...]

    Per clip [size, time of change, sha256], None when it is gone, or "elsewhere" when it is in another folder."""
    _, songs = places(p)
    if not os.path.isdir(os.path.join(songs, "By_Date")):
        raise Refused("There is no folder with sound clips at %s." % songs)
    out, known = [], {}
    for date, folder, name in p["items"]:
        path = clip(songs, date, folder, name)
        try:
            st = os.stat(path)
            h = hashlib.sha256()
            with open(path, "rb") as f:
                for block in iter(lambda: f.read(1 << 20), b""):
                    h.update(block)
            out.append([st.st_size, st.st_mtime_ns, h.hexdigest()])
        except FileNotFoundError:
            if date not in known:
                known[date] = {f for _, _, files in os.walk(os.path.join(songs, "By_Date", date)) for f in files}
            out.append("elsewhere" if name in known[date] else None)
    return {"sums": out}


def op_clear(p):
    """Free up space: delete clips (or, with "rows", also records) that are safely on the laptop.

    p["items"]: [{"row": {...}, "is": [size, time of change] as "sums" found the clip, or None: it had none}]"""
    db, songs = places(p)
    con = connect(db, write=bool(p.get("rows")))
    saved = backup(con, db, "before-archive", 1) if p.get("rows") else ""
    locked = set()
    try:                                         # clips the person protected in BirdNET-Pi
        with open(os.path.join(os.path.dirname(db), "disk_check_exclude.txt"), encoding="utf-8") as f:
            locked = {x.strip() for x in f}
    except OSError:
        pass
    freed = clips = rows = 0
    skipped = {"locked": 0, "different": 0}
    drop, delete, folders = [], [], set()
    for it in p["items"]:
        row = it["row"]
        folder = folder_of(row["File_Name"], row["Date"], row["Com_Name"])
        path = clip(songs, row["Date"], folder, row["File_Name"])
        if "%s/%s/%s" % (row["Date"], folder, row["File_Name"]) in locked:
            skipped["locked"] += 1
            continue
        if os.path.exists(path):
            st = os.stat(path)
            if it.get("is") != [st.st_size, st.st_mtime_ns]:
                skipped["different"] += 1
                continue
            delete.append(path)
        drop.append([row["Date"], row["Time"], row["File_Name"], row["Sci_Name"]])
    if p.get("rows"):
        con.execute("BEGIN IMMEDIATE")
        try:
            for key in drop:
                rows += con.execute("DELETE FROM detections WHERE " + WHERE, key).rowcount
            con.execute("COMMIT")
        except BaseException:
            con.execute("ROLLBACK")
            raise
    for path in delete:
        for f in (path, path + ".png"):
            if os.path.exists(f):
                freed += os.path.getsize(f)
                os.remove(f)
        clips += 1
        folders.add(os.path.dirname(path))
    for f in sorted(folders) + sorted({os.path.dirname(f) for f in folders}):
        try:
            os.rmdir(f)                          # only goes when it's empty
        except OSError:
            pass
    return {"clips": clips, "rows": rows, "freed": freed, "skipped": skipped, "backup": saved}


OPS = {"info": op_info, "rows": op_rows, "labels": op_labels, "edit": op_edit, "sums": op_sums, "clear": op_clear}


def run(op, p):
    try:
        return dict(OPS[op](p), ok=True)
    except Refused as e:
        return {"ok": False, "error": str(e)}
    except sqlite3.Error as e:
        return {"ok": False, "error": "The node's database said: %s. Nothing was changed." % e}
    except OSError as e:
        return {"ok": False, "error": "%s: %s" % (e.strerror, e.filename)}
    finally:                                     # Windows can't replace a file that is still open
        while OPEN.__dict__.get("cons"):
            OPEN.cons.pop().close()


def main(packed):
    """Over SSH: the request comes in as base64, the answer goes out as one base64 line of gzipped JSON."""
    req = json.loads(gzip.decompress(base64.b64decode(packed)).decode("utf-8"))
    data = json.dumps(run(req["op"], req["p"])).encode("utf-8")
    print("ROOST" + base64.b64encode(gzip.compress(data, 5)).decode("ascii"))
