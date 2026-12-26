"""Talking to the nodes: over BirdNET-Pi's own web server, over SSH, or a birds.db file on this computer.

Reading works with the web address alone (BirdNET-Pi serves scripts/birds.db as a plain file, which
costs the Pi next to nothing). Writing goes over SSH when there is a login: that way is exact, makes a
backup first and can be undone. Without one, BirdNET-Pi's own "delete" and "change identification"
pages are used, with their limits (see web_edit).
"""
import base64
import contextlib
import gzip
import json
import logging
import pathlib
import re
import shutil
import socket
import sqlite3
import time
import urllib.error
import urllib.parse
import urllib.request

from . import pi_helper
from .store import Problem

log = logging.getLogger("roost")
LAN = urllib.request.build_opener(urllib.request.ProxyHandler({}))
DB_PATH = "/scripts/birds.db"


def tidy_address(url, db_path=""):
    """'birdframe.local' or a full link to the database -> (http://birdframe.local, /scripts/birds.db)."""
    url = (url or "").strip()
    if not url:
        return "", db_path
    if "://" not in url:
        url = "http://" + url
    u = urllib.parse.urlsplit(url)
    if u.scheme not in ("http", "https") or not u.hostname:
        raise Problem("That doesn't look like an address. Something like birdframe.local or 192.168.1.40 works.")
    path = u.path.rstrip("/")
    if path.endswith(".db"):
        path, db_path = "", path
    return f"{u.scheme}://{u.netloc}{path}", db_path


def host_of(node):
    return urllib.parse.urlsplit(node["url"]).hostname or ""


# ------------------------------------------------------------------ web
def web(node, path, headers=None, timeout=30, method="GET"):
    """Ask the node's web server. Falls back to its last known IP address when .local names don't resolve."""
    if not node["url"]:
        raise Problem("This node has no web address.")
    h = {"User-Agent": "Roost", **(headers or {})}
    h["Authorization"] = "Basic " + base64.b64encode(f"birdnet:{node['web_password'] or ''}".encode()).decode()
    base = urllib.parse.urlsplit(node["url"])
    try:
        return LAN.open(urllib.request.Request(node["url"] + path, headers=h, method=method), timeout=timeout)
    except urllib.error.HTTPError as e:
        if e.code == 304:
            return None
        if e.code == 401:
            raise Problem("The node wants a password (BirdNET-Pi: Tools > Settings > Advanced > Password). "
                          "Add it to this node's connection.") from e
        if e.code == 404:
            raise Problem(f"The node answered, but has nothing at {path.split('?')[0]}.") from e
        raise Problem(f"The node's web server answered with an error ({e.code}).") from e
    except urllib.error.URLError as e:
        if isinstance(e.reason, socket.gaierror) and node.get("last_ip"):
            ip = node["last_ip"]
            host = f"[{ip}]" if ":" in ip else ip
            port = f":{base.port}" if base.port else ""
            again = dict(node, url=f"{base.scheme}://{host}{port}{base.path}", last_ip="")
            return web(again, path, {**(headers or {}), "Host": base.netloc}, timeout, method)
        if isinstance(e.reason, socket.gaierror):
            raise Problem(f"Couldn't find {base.hostname} on this network. Is the node on, and is this computer on the "
                          "same network? If the name won't work, try its IP address.") from e
        raise Problem(f"Couldn't reach {base.hostname} ({getattr(e.reason, 'strerror', None) or e.reason}).") from e
    except (TimeoutError, OSError) as e:
        raise Problem(f"{base.hostname} didn't answer in time.") from e


def download_db(node, folder, force=False):
    """The node's database as a file here. Unchanged since last time: nothing is transferred."""
    folder = pathlib.Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    here, tag = folder / "birds.db", folder / "birds.etag"
    path = node["db_path"] or DB_PATH
    why = ""
    for attempt in range(3):
        headers = {}
        if here.exists() and tag.exists() and not force:
            headers["If-None-Match"] = tag.read_text()
        r = web(node, urllib.parse.quote(path), headers, timeout=60)
        if r is None:
            return here, False
        part = folder / "birds.part"
        try:
            with r, open(part, "wb") as f:
                shutil.copyfileobj(r, f, 1 << 20)
        except (OSError, TimeoutError) as e:
            why = f"the transfer broke off ({e})"
            continue
        with open(part, "rb") as f:
            magic = f.read(16)
        if magic != b"SQLite format 3\0":
            raise Problem(f"What the node has at {path} isn't a BirdNET-Pi database.")
        try:
            with contextlib.closing(sqlite3.connect(part)) as con:   # Windows can't replace an open file
                fine = con.execute("PRAGMA quick_check(1)").fetchone()[0] == "ok"
                con.execute("SELECT COUNT(*) FROM detections").fetchone()
        except sqlite3.DatabaseError as e:
            if "no such table" in str(e):
                raise Problem(f"The database at {path} has no detections table, so it isn't BirdNET-Pi's.") from e
            fine = False
        if fine:
            here.unlink(missing_ok=True)
            part.replace(here)
            if r.headers.get("ETag"):
                tag.write_text(r.headers["ETag"])
            else:
                tag.unlink(missing_ok=True)
            return here, True
        why = "BirdNET was writing to it at that moment"       # a half-written copy: fetch it again
        time.sleep(1.5)
    raise Problem(f"Couldn't get a clean copy of the database: {why}. Try again.")


# ------------------------------------------------------------------ ssh
def ssh_client(node, known_hosts):
    try:
        import paramiko
    except ImportError as e:
        raise Problem("The SSH part isn't installed. Run: python -m pip install paramiko (or start Roost with its start "
                      "file, which does that).") from e

    class TrustFirst(paramiko.MissingHostKeyPolicy):
        def missing_host_key(self, client, hostname, key):
            client.get_host_keys().add(hostname, key.get_name(), key)
            client.save_host_keys(str(known_hosts))
            log.info("remembering the SSH key of %s", hostname)

    c = paramiko.SSHClient()
    known_hosts = pathlib.Path(known_hosts)
    known_hosts.touch()
    c.load_host_keys(str(known_hosts))
    c.set_missing_host_key_policy(TrustFirst())
    host = host_of(node)
    last = None
    for h in dict.fromkeys([host, node.get("last_ip")]):
        if not h:
            continue
        try:
            c.connect(h, port=node["ssh_port"] or 22, username=node["ssh_user"], password=node["ssh_password"] or None,
                      key_filename=str(pathlib.Path(node["ssh_key"]).expanduser()) if node["ssh_key"] else None,
                      timeout=15, banner_timeout=20, auth_timeout=20)
            return c
        except paramiko.BadHostKeyException as e:
            raise Problem(f"{h} identifies itself differently than before. If you set the Pi up afresh, delete its line in "
                          f"{known_hosts} and try again; if not, something else is answering at that address.") from e
        except paramiko.AuthenticationException as e:
            raise Problem("The node didn't accept the SSH user name and password (or key).") from e
        except (OSError, paramiko.SSHException) as e:
            last = e
    raise Problem(f"Couldn't open an SSH connection to {host} ({last}). Is SSH switched on there?")


def ssh_run(node, op, params, known_hosts, timeout=600):
    """Run the helper on the node with its own python3."""
    source = pathlib.Path(pi_helper.__file__).read_text(encoding="utf-8")
    packed = base64.b64encode(gzip.compress(json.dumps({"op": op, "p": params}).encode())).decode()
    c = ssh_client(node, known_hosts)
    try:
        stdin, stdout, stderr = c.exec_command("python3 -", timeout=timeout)
        stdin.write(f"{source}\n\nmain('{packed}')\n")
        stdin.channel.shutdown_write()
        out = stdout.read().decode("utf-8", "replace")
        err = stderr.read().decode("utf-8", "replace")
    except (OSError, socket.timeout) as e:
        raise Problem("The SSH connection broke off before the node answered.") from e
    finally:
        c.close()
    line = next((x for x in out.splitlines() if x.startswith("ROOST")), None)
    if not line:
        log.warning("ssh %s: no answer; stderr: %s", op, err[-1500:])
        raise Problem("The node didn't run the request: " + (err.strip().splitlines() or ["no answer"])[-1])
    return json.loads(gzip.decompress(base64.b64decode(line[5:])))


class Link:
    """One node, however it is connected."""

    def __init__(self, store, node):
        self.store, self.node = store, node
        self.known = store.dir / "known_hosts"
        self.cache = store.dir / "nodes" / f"node-{node['id']}"
        self.ssh = node["kind"] == "pi" and bool(node["ssh_user"])
        self.file = node["kind"] == "file"

    def helper(self, op, params=None):
        p = dict(params or {})
        if self.file:
            p["db"] = self.node["db_path"]
            p["extracted"] = self.node["clips_path"] or str(pathlib.Path(self.node["db_path"]).parent / "Extracted")
            r = pi_helper.run(op, p)
        else:
            if self.node["db_path"] and not self.node["db_path"].startswith("/scripts"):
                p["db"] = self.node["db_path"]
            r = ssh_run(self.node, op, p, self.known)
        if not r.pop("ok", False):
            raise Problem(r.get("error") or "The node couldn't do that.")
        return r

    # ---------------------------------------------------------- reading
    def rows(self, start, stop):
        """(rows, how) for a period."""
        trouble = None
        if self.file or self.ssh:
            try:
                return self.helper("rows", {"from": start, "to": stop})["rows"], "file" if self.file else "ssh"
            except Problem as e:
                if self.file or not self.node["url"]:
                    raise
                trouble = e
                log.warning("%s: SSH didn't work (%s), trying the web server", self.node["name"], e)
        try:
            db, _ = download_db(self.node, self.cache)
        except Problem as e:
            raise trouble or e
        r = pi_helper.run("rows", {"db": str(db), "from": start, "to": stop})
        if not r["ok"]:
            raise Problem(r["error"])
        return r["rows"], "web"

    def labels(self):
        """The names this node's BirdNET knows, as (scientific, common)."""
        if self.file or self.ssh:
            got = self.helper("labels")["labels"]
        else:
            with web(self.node, "/play.php?getlabels=true") as r:
                try:
                    got = json.loads(r.read().decode("utf-8", "replace"))
                except ValueError:
                    got = []
        return [tuple(x.split("_", 1)) for x in got if "_" in x]

    def info(self):
        if self.file or self.ssh:
            return self.helper("info")
        db, _ = download_db(self.node, self.cache)
        r = pi_helper.run("info", {"db": str(db), "extracted": str(self.cache)})
        if not r["ok"]:
            raise Problem(r["error"])
        return {k: r[k] for k in ("rows", "first", "last", "species", "db_bytes")}

    def ip(self):
        try:
            return socket.getaddrinfo(host_of(self.node), None, type=socket.SOCK_STREAM)[0][4][0].split("%")[0]
        except (OSError, IndexError):
            return ""

    def test(self):
        """Try everything this connection is meant to do, one line each."""
        steps = []

        def step(name, fn):
            try:
                steps.append({"name": name, "ok": True, "text": fn()})
                return True
            except Problem as e:
                steps.append({"name": name, "ok": False, "text": str(e)})
            except Exception as e:
                log.exception("connection test")
                steps.append({"name": name, "ok": False, "text": f"{type(e).__name__}: {e}"})
            return False

        def say(i):
            return (f"{i['rows']:,} detections of {i['species']} species, {i['first']} to {i['last']}" if i["rows"]
                    else "Found the database. It has no detections yet.")

        if self.file:
            step("Database file", lambda: say(self.helper("info")))
            step("Writing to it", lambda: "Allowed" if self.helper("info")["writable"] else "Read-only: corrections stay in Roost")
            return steps
        if self.node["url"]:
            step("Database over the web", lambda: say(pi_helper.run(
                "info", {"db": str(download_db(self.node, self.cache)[0]), "extracted": str(self.cache)})))
            step("BirdNET-Pi's species list", lambda: f"{len(self._web_labels()):,} species")
        if self.ssh:
            def over_ssh():
                i = self.helper("info")
                if not i["writable"]:
                    raise Problem("Connected, but this user can't change the database. Use the account BirdNET-Pi runs under.")
                gap = abs(i["clock"] - time.time())
                free = f", {i['disk']['free'] / 1e9:.1f} GB free of {i['disk']['total'] / 1e9:.0f}" if i["disk"] else ""
                return "Reading and safe edits work" + free + (f". Its clock is {gap:.0f} s off from this computer's." if gap > 20 else "")
            step("SSH", over_ssh)
        return steps

    def _web_labels(self):
        ssh, self.ssh = self.ssh, False
        try:
            return self.labels()
        finally:
            self.ssh = ssh

    # ---------------------------------------------------------- clips
    def clip_parts(self, d):
        return d["date"], pi_helper.folder_of(d["file_name"], d["date"], d["raw_com"]), d["file_name"]

    def clip_here(self, d, png=False):
        """Where the laptop's copy of a clip is (or would be). ':' isn't allowed in Windows file names."""
        base = self.store.settings()["archive_dir"]
        base = pathlib.Path(base).expanduser() if base else self.store.dir / "archive"
        parts = [re.sub(r'[<>:"/\\|?*\x00-\x1f]', "-", p) for p in self.clip_parts(d)]
        if any(p in ("", ".", "..") for p in parts):
            raise Problem("This detection has no sound clip.")
        return base / f"node-{self.node['id']}" / "clips" / parts[0] / parts[1] / (parts[2] + (".png" if png else ""))

    def fetch_clip(self, d, png=False):
        """The clip (or its spectrogram) as a file on this computer, fetched the first time."""
        here = self.clip_here(d, png)
        if here.exists():
            return here
        if not d["on_node"]:
            raise Problem("This clip is no longer on the node, and wasn't saved here.")
        parts = self.clip_parts(d)
        here.parent.mkdir(parents=True, exist_ok=True)
        part = here.with_name(here.name + ".part")
        if self.file:
            src = pathlib.Path(self.node["clips_path"] or pathlib.Path(self.node["db_path"]).parent / "Extracted",
                               "By_Date", *parts)
            src = src.with_name(src.name + ".png") if png else src
            if not src.is_file():
                raise Problem("The node has no sound clip for this detection any more.")
            shutil.copyfile(src, part)
        else:
            path = "/By_Date/" + "/".join(urllib.parse.quote(p) for p in parts) + (".png" if png else "")
            with web(self.node, path, timeout=60) as r:
                if "text/html" in (r.headers.get("Content-Type") or ""):
                    raise Problem("The clip is no longer on the node.")
                size = r.headers.get("Content-Length")
                with open(part, "wb") as f:
                    shutil.copyfileobj(r, f)
            if part.stat().st_size == 0 or (size and int(size) != part.stat().st_size):
                part.unlink()
                raise Problem("The clip didn't arrive in one piece. Try again.")
        part.replace(here)
        return here

    # ---------------------------------------------------------- writing
    def web_edit(self, edits, labels):
        """BirdNET-Pi's own web functions. They can't undo, and they set the confidence of a renamed detection to 0.

        Its rename script also breaks on names with an apostrophe (the clip moves, the database doesn't follow),
        so those are refused here instead of leaving the node half changed."""
        out = []
        for e in edits:
            r = {"id": e["id"], "ok": False, "note": ""}
            out.append(r)
            row = e["row"]
            folder = pi_helper.folder_of(row["File_Name"], row["Date"], row["Com_Name"])
            rel = f"{row['Date']}/{folder}/{row['File_Name']}"
            if e["op"] == "restore":
                r["note"] = ("BirdNET-Pi's web page can't put a deleted detection back. It is back in Roost; add an SSH login "
                             "to put it back on the node too.")
                continue
            if not re.fullmatch(r"[\w\-:.+/]+", rel):        # it ends up in a shell command there
                r["note"] = "The file name has characters BirdNET-Pi's web page can't handle. Add an SSH login for this one."
                continue
            if e["op"] == "remove":
                url = "/play.php?deletefile=" + urllib.parse.quote(rel)
            else:
                if not re.fullmatch(r"[\w .\-]+", e["sci"] + e["com"]):
                    r["note"] = (f"BirdNET-Pi's own rename breaks on names like {e['com']}. Add an SSH login to this node and "
                                 "it will go through; until then it is right in Roost only.")
                    continue
                if labels and e["sci"] not in labels:
                    r["note"] = "This node's BirdNET doesn't know that species. Add an SSH login to write it anyway."
                    continue
                label = f"{e['sci']}_{labels.get(e['sci'], e['com'])}"
                url = "/play.php?changefile=" + urllib.parse.quote(rel) + "&newname=" + urllib.parse.quote(label)
            try:
                with web(self.node, url, timeout=60) as res:
                    said = re.sub(r"<[^>]+>", " ", res.read().decode("utf-8", "replace")).strip()
            except Problem as err:
                r["note"] = str(err)
                if "password" in r["note"] or "reach" in r["note"]:
                    raise
                continue
            r["ok"] = True                                   # checked against the database afterwards
            r["note"] = "" if said == "OK" else said[:200]
        return out
