"""The update button: fetch the latest version from GitHub, try it out, switch over, and go back if it won't run.

Works for a copy downloaded as a zip and for a git clone. Nothing under data/ is ever touched.
"""
import io
import json
import logging
import os
import pathlib
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import zipfile

from . import REPO, VERSION
from .store import Problem

HOME = pathlib.Path(__file__).resolve().parent.parent
WORK = HOME / ".update"                          # new/ = being tested, previous/ = the version before, state.json
RAW = f"https://raw.githubusercontent.com/{REPO}/HEAD/"
ZIP = f"https://codeload.github.com/{REPO}/zip/HEAD"      # HEAD: whatever the repository's main branch is
KINDS = {".py", ".html", ".css", ".js", ".md", ".txt", ".tsv", ".bin", ".fmw", ".svg", ".bat", ".sh", ".command"}
RESTART = 42                                     # exit code that tells roost.py to start the program again
log = logging.getLogger("roost")
_busy = threading.Lock()
NOW = {"step": "", "error": "", "latest": None, "notes": "", "checked": 0}


def ours(path):
    """One of the program's own files, never your data."""
    parts = path.split("/")
    return (all(re.fullmatch(r"\w[\w.-]*", p) for p in parts) and parts[0] not in ("data", "venv", "python", "build")
            and pathlib.PurePosixPath(path).suffix in KINDS)


def number(v):
    return tuple(int(x) for x in re.findall(r"\d+", v or ""))


def _get(url):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Roost"}), timeout=60) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        raise Problem("There is no released version on GitHub yet." if e.code == 404 else
                      f"GitHub answered with an error ({e.code}). Try again later.") from e
    except (urllib.error.URLError, OSError) as e:
        raise Problem("Couldn't reach GitHub. Is this computer online?") from e


def check():
    """Is there a newer version? Two small text files."""
    m = re.search(r'^VERSION = "([\d.]+)"', _get(RAW + "roost/__init__.py").decode(), re.M)
    if not m:
        raise Problem("GitHub's answer made no sense. Try again later.")
    notes = ""
    if number(m[1]) > number(VERSION):
        try:
            text = _get(RAW + "CHANGELOG.md").decode("utf-8", "replace")
            notes = re.split(r"^## ", text, flags=re.M)[1].partition("\n")[2].strip() if "\n## " in text else ""
        except Problem:
            pass
    NOW.update(latest=m[1], notes=notes[:3000], checked=time.time())
    return status()


def state():
    try:
        return json.loads((WORK / "state.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_state(**v):
    WORK.mkdir(exist_ok=True)
    (WORK / "state.part").write_text(json.dumps(v), encoding="utf-8")
    (WORK / "state.part").replace(WORK / "state.json")


def status():
    return {"version": VERSION, "latest": NOW["latest"], "newer": number(NOW["latest"]) > number(VERSION), "notes": NOW["notes"],
            "checked": NOW["checked"], "step": NOW["step"], "error": NOW["error"], "last": state() or None,
            "can_undo": (WORK / "previous" / "roost.py").exists(), "git": (HOME / ".git").exists()}


def _step(text):
    NOW["step"] = text
    if text:
        log.info("update: %s", text)


def program(root):
    return [p for p in (f.relative_to(root).as_posix() for f in root.rglob("*") if f.is_file()) if ours(p)]


def copy(src, dst, paths):
    for p in paths:
        (dst / p).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src / p, dst / p)
        if p.endswith((".sh", ".command")) and os.name == "posix":
            (dst / p).chmod(0o755)                           # a zip forgets this


def try_out(folder):
    """Start the new version's own check in a separate process."""
    _step("testing the new version")
    try:
        r = subprocess.run([sys.executable, "-B", str(folder / "roost.py"), "--check"], cwd=folder, capture_output=True, text=True,
                           timeout=120)
        good, said = r.returncode == 0 and "ready to run" in r.stdout, r.stderr
    except subprocess.TimeoutExpired:
        good, said = False, "no answer within 2 minutes"
    if not good:
        log.warning("update: the new version failed its test:\n%s", said[-3000:])
        raise Problem("The new version didn't pass its test, so nothing was changed.")


def requirements(path):
    r = subprocess.run([sys.executable, "-m", "pip", "install", "-q", "-r", str(path)], capture_output=True, text=True, timeout=900)
    if r.returncode:
        log.warning("update: pip said:\n%s", r.stderr[-2000:])
        raise Problem("The new version needs something that couldn't be installed. Nothing was changed.")


def _git(*args):
    r = subprocess.run(["git", "-C", str(HOME), *args], capture_output=True, text=True, timeout=300,
                       env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
    if r.returncode:
        raise Problem("git said: " + (r.stderr.strip().splitlines() or ["no reason given"])[-1])
    return r.stdout.strip()


def install(restart):
    """Fetch, test and switch to the version on GitHub, then call restart()."""
    if not _busy.acquire(blocking=False):
        raise Problem("An update is already on its way.")
    try:
        NOW["error"] = ""
        _step("getting the latest version from GitHub")
        files = {}
        try:
            with zipfile.ZipFile(io.BytesIO(_get(ZIP))) as z:
                for f in z.infolist():
                    path = f.filename.partition("/")[2]      # everything is in one folder
                    if not f.is_dir() and ours(path) and f.file_size < 50e6:
                        files[path] = z.read(f)
        except zipfile.BadZipFile as e:
            raise Problem("The download didn't arrive in one piece. Nothing was changed; try again.") from e
        if "roost.py" not in files or "roost/__init__.py" not in files:
            raise Problem("The program wasn't found on GitHub.")

        def same(p, data):                                   # git and Windows may have changed the line ends
            f = HOME / p
            return f.is_file() and f.read_bytes().replace(b"\r\n", b"\n") == data.replace(b"\r\n", b"\n")
        changed = [p for p, data in files.items() if not same(p, data)]
        latest = re.search(rb'^VERSION = "([\d.]+)"', files["roost/__init__.py"], re.M)
        latest = latest[1].decode() if latest else "?"
        if not changed or number(latest) < number(VERSION):
            NOW.update(latest=latest)
            raise Problem("This is already the latest version.")
        use_git = (HOME / ".git").exists()
        if use_git and _git("status", "--porcelain", "--untracked-files=no"):
            raise Problem("This is a git copy with changes of your own. Commit them, or drop them with: git checkout . Then update.")
        new = WORK / "new"
        shutil.rmtree(new, ignore_errors=True)
        for p, data in files.items():
            (new / p).parent.mkdir(parents=True, exist_ok=True)
            (new / p).write_bytes(data)
        if "requirements.txt" in changed:
            _step("installing what the new version needs")
            requirements(new / "requirements.txt")
        try_out(new)
        shutil.rmtree(WORK / "previous", ignore_errors=True)
        copy(HOME, WORK / "previous", program(HOME))
        save_state(result="trying", old=VERSION, new=latest, when=time.time(), starts=0)
        _step(f"switching to version {latest}")
        if use_git:
            try:
                _git("pull", "--ff-only")
            except (Problem, OSError, subprocess.TimeoutExpired) as e:
                save_state(result="failed", old=VERSION, new=latest, when=time.time())
                raise Problem(f"This copy is managed with git and couldn't be brought up to date. {e}") from e
        else:
            copy(new, HOME, changed)
        shutil.rmtree(new, ignore_errors=True)
        _step(f"restarting with version {latest}")
        restart()
    except Problem as e:
        NOW["error"] = str(e)
        _step("")
        raise
    except Exception as e:
        NOW["error"] = f"That didn't work: {e}"
        _step("")
        raise
    finally:
        _busy.release()


def put_back(result):
    """Back to the version from before the last update. Only standard library: roost.py calls it too."""
    old = WORK / "previous"
    if not (old / "roost.py").exists():
        raise Problem("There is no earlier version to go back to.")
    last = state()
    copy(old, HOME, program(old))
    shutil.rmtree(old, ignore_errors=True)
    save_state(result=result, old=last.get("new"), new=last.get("old"), when=time.time())


def proven():
    """Called when a version has been running for a while."""
    s = state()
    if s.get("result") == "trying":
        save_state(**{**s, "result": "ok"})
