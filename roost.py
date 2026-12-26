#!/usr/bin/env python3
"""Roost - every BirdNET-Pi on the property, in one place.

    python roost.py                 start, and open the page in the browser
    python roost.py --demo          the same with made-up birds, to have a look around
    python roost.py --lan           let other devices on the home network open it too
"""
import argparse
import json
import logging
import logging.handlers
import os
import pathlib
import shutil
import subprocess
import sys
import threading
import time
import webbrowser

HERE = pathlib.Path(__file__).resolve().parent
RESTART = 42
sys.path.insert(0, str(HERE))


def arguments():
    ap = argparse.ArgumentParser(description="Roost: every BirdNET-Pi on the property, in one place.")
    ap.add_argument("--port", type=int, default=8790)
    ap.add_argument("--lan", action="store_true", help="let other devices on the network open the page (there is no password)")
    ap.add_argument("--data", help="folder for the database, clips and pictures (default: data, next to this file)")
    ap.add_argument("--demo", action="store_true", help="try it with made-up birds; your own data isn't touched")
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--check", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--serve", action="store_true", help=argparse.SUPPRESS)
    return ap.parse_args()


def check():
    """Used by the updater: does this version start at all?"""
    import tempfile
    from roost import analysis, demo, forecast, rarity, server, store, taxa  # noqa: F401
    with tempfile.TemporaryDirectory() as t:
        s = store.Store(t)
        demo.fill(s, days=30, light=True)
        analysis.overview(analysis.Scope(s))
        assert rarity.scores(analysis.Scope(s))["rows"]
        for f in ("index.html", "style.css", "app.js", "charts.js"):
            assert (HERE / "roost" / "web" / f).stat().st_size
    print("ready to run")


def go_back():
    """A freshly updated version that keeps stopping is replaced by the one before. Doesn't rely on the new code."""
    work = HERE / ".update"
    try:
        s = json.loads((work / "state.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    if s.get("result") != "trying" or not (work / "previous" / "roost.py").exists():
        return False
    print(f"Version {s.get('new')} keeps stopping. Going back to {s.get('old')}.")
    for f in (work / "previous").rglob("*"):
        if f.is_file():
            to = HERE / f.relative_to(work / "previous")
            to.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(f, to)
    shutil.rmtree(work / "previous", ignore_errors=True)
    (work / "state.json").write_text(json.dumps(dict(s, result="failed")), encoding="utf-8")
    return True


def watch():
    """Run the program and start it again after an update."""
    extra, crashes = [], 0
    while True:
        t = time.time()
        p = subprocess.Popen([sys.executable, str(HERE / "roost.py"), "--serve", *sys.argv[1:], *extra],
                             stdin=subprocess.PIPE, env=dict(os.environ, ROOST_WATCHED="1"))
        while True:
            try:
                code = p.wait()
                break
            except KeyboardInterrupt:                        # Ctrl+C reaches the program as well
                pass
        if code == RESTART:
            extra, crashes = ["--no-browser"], 0
            continue
        if code and time.time() - t < 60:
            crashes += 1
            if go_back():
                continue
        return code


def already_running(port):
    import urllib.request
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/status", timeout=4) as r:
            return "jobs" in json.load(r)
    except (OSError, ValueError):
        return False


def stop_with_parent():
    """The launcher holds the other end of stdin. When it is gone, however it went, this ends too."""
    try:
        while sys.stdin.buffer.read(1024):
            pass
    except (OSError, ValueError, AttributeError):
        pass
    os._exit(0)


def serve(a):
    from roost import VERSION, server, store, updater
    data = pathlib.Path(a.data).expanduser() if a.data else HERE / "data" / ("demo" if a.demo else "")
    data.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S", handlers=[
        logging.StreamHandler(), logging.handlers.RotatingFileHandler(data / "roost.log", maxBytes=500_000, backupCount=1,
                                                                      encoding="utf-8")])
    logging.getLogger("paramiko").setLevel(logging.WARNING)
    st = store.Store(data)
    if a.demo and not st.nodes():
        from roost import demo
        print("Making up some birds for the demo...")
        demo.fill(st)
    try:
        srv = server.make(st, "0.0.0.0" if a.lan else "127.0.0.1", a.port, demo=a.demo, lan=a.lan)
    except OSError as e:
        if already_running(a.port):
            print("Roost is already running. Opening its page.")
            if not a.no_browser:
                webbrowser.open(f"http://localhost:{a.port}")
            return 0
        print(f"Port {a.port} is used by another program ({e.strerror}). Choose another one: roost.py --port {a.port + 1}")
        return 1
    url = f"http://localhost:{a.port}"
    print(f"Roost {VERSION} is running at {url}\nKeep this window open. Closing it stops Roost.", flush=True)
    if os.environ.get("ROOST_WATCHED"):
        threading.Thread(target=stop_with_parent, daemon=True).start()
    timer = threading.Timer(45, updater.proven)
    timer.daemon = True
    timer.start()
    if not a.no_browser:
        threading.Timer(0.6, webbrowser.open, [url]).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    logging.shutdown()
    return srv.exit_code


if __name__ == "__main__":
    if sys.version_info < (3, 9):
        sys.exit("Roost needs Python 3.9 or newer.")
    args = arguments()
    if args.check:
        check()
    elif args.serve:
        code = serve(args)
        sys.stdout.flush()
        os._exit(code)                                       # don't wait for a slow node
    else:
        code = watch()
        if code and os.name == "nt" and sys.stdin and sys.stdin.isatty():
            input("Roost stopped because of the problem above. Press Enter to close this window.")
        sys.exit(code)
