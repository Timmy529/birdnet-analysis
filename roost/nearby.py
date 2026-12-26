"""What is going on around the site: which birds are on the move, and what was heard or seen close by.

BirdWeather  live detections of thousands of public sound stations (many are BirdNET-Pis), no key needed.
             Counts per station in five belts from far north to far south of the site, week by week, show
             a species' centre of gravity moving. That is what "heading your way" is worked out from.
eBird        the Cornell Lab's sightings by people, with your own free key: unusual birds within 50 km and
             what else was seen there lately.

Nothing is asked until it is switched on. What is sent is a rough place, never the exact spot: rounded to
a tenth of a degree (about 11 km) for the neighbourhood, and to a whole degree for the belts.
The answers are kept, so the page works offline.
"""
import datetime as dt
import json
import logging
import math
import re
import time
import urllib.error
import urllib.parse
import urllib.request

from . import area, taxa
from .analysis import iso, place
from .store import Problem

log = logging.getLogger("roost")
BIRDWEATHER = "https://app.birdweather.com/graphql"
EBIRD = "https://api.ebird.org/v2"
BELTS = ((4.5, 7.5), (1.5, 4.5), (-1.5, 1.5), (-4.5, -1.5), (-7.5, -4.5))      # degrees from the site, north first
HOME = 2
WEEKS = 5
KM = 111.0
STALE = 12 * 3600
ENOUGH = 150            # detections a week in all belts together: fewer says little about where a bird is
MOVED = 150             # km its centre has to shift in four weeks to call it moving
DIRECTIONS = ("north", "northeast", "east", "southeast", "south", "southwest", "west", "northwest")


# ------------------------------------------------------------------ asking
def _open(req, who):
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        if who == "eBird" and e.code in (401, 403):
            raise Problem("eBird didn't accept the key. Check it under Settings, Around you.") from e
        raise Problem(f"{who} is busy. Try again later." if e.code == 429 else f"{who} answered with an error ({e.code}). Try again later.") from e
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise Problem(f"Couldn't reach {who}. This needs the internet; the last answer is kept.") from e


def _birdweather(query):
    a = _open(urllib.request.Request(BIRDWEATHER, json.dumps({"query": query}).encode(), {"Content-Type": "application/json", **area.UA}),
              "BirdWeather")
    if not a.get("data") or a.get("errors"):
        log.warning("BirdWeather: %s", str(a.get("errors"))[:600])
        raise Problem("BirdWeather didn't understand the question. An update of Roost may be needed.")
    return a["data"]


def _ebird(path, key, **q):
    a = _open(urllib.request.Request(f"{EBIRD}{path}?{urllib.parse.urlencode(q)}", headers={"x-ebirdapitoken": key, **area.UA}), "eBird")
    if not isinstance(a, list):
        raise Problem("eBird's answer wasn't a list of birds. Try again later.")
    return a


def good_key(key):
    key = (key or "").strip()
    if key and not re.fullmatch(r"[A-Za-z0-9_-]{6,64}", key):
        raise Problem("That doesn't look like an eBird key: it is one word of letters and digits.")
    return key


def _box(south, west, north, east):
    lat, lon = (lambda v: max(-90, min(90, round(v, 1)))), (lambda v: max(-180, min(180, round(v, 1))))
    return f"sw:{{lat:{lat(south)},lon:{lon(west)}}},ne:{{lat:{lat(north)},lon:{lon(east)}}}"


BIRDS = 'classifications:["avian"],stationTypes:["puc","birdnetpi"]'


def _belts(lat, lon, first, last, only=None):
    """One period: per belt how many stations took part, and the detections of every species."""
    parts = []
    for i, (lo, hi) in enumerate(BELTS):
        if only is None or i == only:
            where = f'{_box(lat + lo, lon - 5, lat + hi, lon + 5)},period:{{from:"{first}",to:"{last}"}},{BIRDS}'
            parts.append(f"s{i}:topSpecies(limit:500,{where}){{count species{{scientificName commonName}}}} c{i}:counts({where}){{stations}}")
    d = _birdweather("{" + " ".join(parts) + "}")
    out = {"from": first, "to": last, "stations": [], "species": {}}
    for i in range(len(BELTS)):
        out["stations"].append(d[f"c{i}"]["stations"] if f"c{i}" in d else 0)
        for r in d.get(f"s{i}", ()):
            s = r["species"]
            if s and s["scientificName"]:
                out["species"].setdefault(s["scientificName"], [s["commonName"], [0] * len(BELTS)])[1][i] = r["count"]
    return out


def distance(lat, lon, lat2, lon2):
    """(km, direction) from the first place to the second."""
    a, b, d = math.radians(lat), math.radians(lat2), math.radians(lon2 - lon)
    x = math.sin((b - a) / 2) ** 2 + math.cos(a) * math.cos(b) * math.sin(d / 2) ** 2
    angle = math.degrees(math.atan2(math.sin(d) * math.cos(b), math.cos(a) * math.sin(b) - math.sin(a) * math.cos(b) * math.cos(d)))
    return 12742 * math.asin(math.sqrt(x)), DIRECTIONS[round(angle / 45) % 8]


def _close(lat, lon, today):
    """Species heard by stations within roughly 50 km this week, and how many times the week before."""
    y, x = 0.45, 0.45 / max(0.2, math.cos(math.radians(lat)))
    where = f"{_box(lat - y, lon - x, lat + y, lon + x)},{BIRDS}"
    week = [(today - dt.timedelta(days=7 * k + 6), today - dt.timedelta(days=7 * k)) for k in range(2)]
    ask = " ".join(f'w{k}:topSpecies(limit:400,{where},period:{{from:"{a}",to:"{b}"}}){{count species{{id scientificName commonName}}}}'
                   for k, (a, b) in enumerate(week))
    d = _birdweather("{" + ask + f' c:counts({where},period:{{from:"{week[0][0]}",to:"{week[0][1]}"}}){{stations}}' + "}")
    before = {r["species"]["scientificName"]: r["count"] for r in d["w1"] if r["species"]}
    return {"stations": d["c"]["stations"], "where": where, "from": iso(week[0][0]), "to": iso(week[0][1]),
            "species": {r["species"]["scientificName"]: {"id": r["species"]["id"], "com": r["species"]["commonName"], "n": r["count"],
                                                         "before": before.get(r["species"]["scientificName"], 0)}
                        for r in d["w0"] if r["species"] and r["species"]["scientificName"]}}


def _where_heard(close, names, lat, lon):
    """For a few species: at how many stations, how far the nearest one is, and when it last was."""
    if not names:
        return
    period = f'period:{{from:"{close["from"]}",to:"{close["to"]}"}}'
    d = _birdweather("{" + " ".join(f'd{i}:detections(first:50,speciesId:{json.dumps(str(close["species"][s]["id"]))},{close["where"]},{period})'
                                    "{nodes{timestamp coords{lat lon} station{id}}}" for i, s in enumerate(names)) + "}")
    for i, s in enumerate(names):
        got = [n for n in d[f"d{i}"]["nodes"] if n and n["coords"]]
        if got:
            km, way = min(distance(lat, lon, n["coords"]["lat"], n["coords"]["lon"]) for n in got)
            close["species"][s].update(km=round(km), way=way, last=max(n["timestamp"] or "" for n in got)[:16].replace("T", " "),
                                       at=len({(n["station"] or {}).get("id") for n in got}))


def _seen(rows, lat, lon):
    """eBird's list, one entry per species: the latest sighting, the nearest place and the number of places."""
    out = {}
    for r in rows:
        sci = r.get("sciName") or ""
        if not sci or "sp." in sci or "/" in sci or " x " in sci or r.get("lat") is None:
            continue
        sci = " ".join(sci.split()[:2])
        km, way = distance(lat, lon, r["lat"], r["lng"])
        spot = "" if r.get("locationPrivate") else r.get("locName") or ""
        e = out.setdefault(sci, {"com": re.sub(r" \(.*\)$", "", r.get("comName") or sci), "last": "", "km": 1e9, "places": []})
        e["last"] = max(e["last"], (r.get("obsDt") or "")[:16])
        if r.get("locId") not in e["places"]:
            e["places"].append(r.get("locId"))
        if km < e["km"]:
            e.update(km=km, way=way, spot=spot)
        e["checked"] = e.get("checked", False) or bool(r.get("obsReviewed") and r.get("obsValid"))
    for e in out.values():
        e["km"], e["places"] = round(e["km"]), len(e["places"])
    return out


def refresh(job, store, today=None):
    """Ask everything again. Under twenty questions, half a minute."""
    lat, lon = place(store)
    if lat is None:
        raise Problem("No node has a location yet. Set it under Nodes.")
    set_ = store.settings()
    today = today or dt.date.today()
    job.update(total=WEEKS + 3, text="Asking BirdWeather which birds are moving")
    a, b = float(round(lat)), float(round(lon))              # the belts are hundreds of km wide: a whole degree will do
    lat, lon = round(lat, 1), round(lon, 1)
    weeks = []
    for k in range(WEEKS):                                   # newest first; whole days only
        last = today - dt.timedelta(days=7 * k + 1)
        weeks.append(_belts(a, b, iso(last - dt.timedelta(days=6)), iso(last)))
        job["done"] += 1
    # the same weeks to come, a year ago, close to home: when it was their time here
    job["text"] = "Asking when they came last year"
    year_ago, usual = today - dt.timedelta(days=364), []
    for k in range(-1, WEEKS):
        first = year_ago + dt.timedelta(days=7 * k)
        u = _belts(a, b, iso(first), iso(first + dt.timedelta(days=6)), only=HOME)
        usual.append({"from": iso(first + dt.timedelta(days=364)), "stations": u["stations"][HOME],
                      "species": {s: v[1][HOME] for s, v in u["species"].items()}})
    job["done"] += 1
    job["text"] = "Looking at the stations near you"
    close = _close(lat, lon, today)
    mine = {taxa.key(r["sci"], r["com"]) for r in store.q("SELECT DISTINCT sci, com FROM detections WHERE status='ok' AND date>=?",
                                                          (iso(today - dt.timedelta(days=30)),))}
    news = [s for s, v in close["species"].items() if v["n"] >= 5 and taxa.key(s, v["com"]) not in mine]
    news.sort(key=lambda s: (close["species"][s]["before"] > 0, -close["species"][s]["n"]))
    for k in range(0, min(len(news), 15), 3):                # BirdWeather answers three such lists at a time
        _where_heard(close, news[k:k + 3], lat, lon)
    job["done"] += 1
    out = {"lat": lat, "lon": lon, "day": iso(today), "weeks": weeks, "usual": usual, "close": close, "ebird": None}
    key, trouble = set_["ebird_key"], ""
    if key:
        job["text"] = "Asking eBird what was seen near you"
        try:
            at = {"lat": lat, "lng": lon, "dist": 50, "back": 14}
            out["ebird"] = {"notable": _seen(_ebird("/data/obs/geo/recent/notable", key, **at), lat, lon),
                            "recent": _seen(_ebird("/data/obs/geo/recent", key, **at), lat, lon)}
        except Problem as e:                                 # BirdWeather's half is still worth having
            trouble = out["ebird_error"] = str(e)
    job["done"] += 1
    area.save(store, "around", out)
    job["text"] = trouble or "Up to date with what is around you"
    return len(close["species"])


# ------------------------------------------------------------------ making sense of it
def _load(store):
    return store.memo("around", lambda: area.saved(store, "around") or {}) or None


def _rate(n, stations):
    return n / stations / 7 if stations else 0.0             # detections per station per day


def _mine(s):
    """What this site knows of every species: the last time, and the days heard."""
    return {taxa.key(r["sci"], r["com"]): r for r in
            s.q("sci, com, MAX(date) AS last, MIN(date) AS first, COUNT(DISTINCT date) AS days", "GROUP BY sci", period=False)}


def season(today):
    """-1 when birds go south, 1 when they go north, 0 in between: then they only wander, and looking back at
    past Decembers a forecast was no better than chance."""
    t = (today.month, today.day)
    return 1 if (1, 15) <= t <= (6, 10) else -1 if (7, 10) <= t <= (11, 30) else 0


def movement(d, mine, today):
    """Every species on its way north or south, and what that means here. None when there are too few stations.

    Two signs count. Its centre of gravity shifts the way the season goes. Or it is building up on the side it
    comes from while last year's calendar says its time here is still ahead: early in a migration the numbers
    grow at the far end first, which would look like a shift backwards."""
    if not season(today) and not d.get("made_up"):
        return []
    weeks = d["weeks"][::-1]                                 # oldest first
    mid = [(lo + hi) / 2 * KM for lo, hi in BELTS]
    # a belt nearly without stations can't tell where birds are
    belts = [i for i in range(len(BELTS)) if min(w["stations"][i] for w in weeks) >= 8]
    if HOME not in belts or len(belts) < 3:
        return None
    ways = [season(today)] if season(today) else [-1, 1]
    names = {s: v[0] for w in weeks for s, v in w["species"].items()}
    out = []
    for sci, com in names.items():
        counts = [w["species"].get(sci, (0, [0] * len(BELTS)))[1] for w in weeks]
        if min(map(sum, counts[-2:])) < ENOUGH:
            continue
        table = [[_rate(c[i], w["stations"][i]) if i in belts else None for i in range(len(BELTS))] for c, w in zip(counts, weeks)]
        home = [r[HOME] for r in table]
        then = [_rate(u["species"].get(sci, 0), u["stations"]) for u in d["usual"]]       # last year: the week before, this one, the next four
        peak = max(then[1:])
        when = then.index(peak, 1)
        due = next(i for i in range(1, len(then)) if then[i] >= 0.4 * peak)              # by when they were clearly here
        if max(home[-1], peak) < 0.05:                       # it doesn't come through here
            continue
        centre = [sum(r[i] * mid[i] for i in belts) / sum(r[i] for i in belts) if sum(r[i] for i in belts) else 0 for r in table]
        shift = centre[-1] - centre[0]
        steps = [b - a for a, b in zip(centre, centre[1:])]
        sure = min(map(sum, counts)) >= ENOUGH and abs(shift) >= MOVED and sum(x * shift > 0 for x in steps) >= 3
        way = next((w for w in ways if w * shift > 0), None) if sure else None
        if way is None:
            for w in ways:
                far = [i for i in belts if mid[i] * w < 0]
                now, was = (max((r[i] for i in far), default=0) for r in (table[-1], table[0]))
                if when >= 2 and peak >= 3 * home[-1] and now >= 2 * home[-1] and now >= was:
                    way = w
        if way is None:
            continue
        source = max((table[-1][i] for i in belts if mid[i] * way < 0), default=0)        # the side it comes from
        m = mine.get(taxa.key(sci, com))
        away = (today - dt.date.fromisoformat(m["last"])).days if m else None
        fading = home[-1] < 0.6 * max(home) and home[-1] <= home[-2]
        ahead = when >= 2 and (peak > home[-1] * 1.6 or (source > home[-1] * 1.5 and peak >= home[-1]))
        if away is not None and away <= 10:
            state = "leaving" if fading and not ahead else "here"
        else:
            # on its way only if there are more of them where they come from
            state = "coming" if ahead and source > home[-1] else "gone" if fading else "around"
        out.append({"sci": m["sci"] if m else sci, "com": m["com"] if m else com, "state": state, "toward": "south" if way < 0 else "north",
                    "shift": round(abs(shift)) if sure else None, "centre": round(centre[-1]), "belts": table, "home": home,
                    "last": m["last"] if m else None, "listed": bool(m), "due": d["usual"][due]["from"] if due >= 2 else None,
                    "weight": max(home[-1], peak)})
    order = {"coming": 0, "around": 1, "here": 2, "leaving": 3, "gone": 4}
    out.sort(key=lambda r: (order[r["state"]], -r["weight"]))
    return out


def close_by(d, mine, today, state):
    """Heard or seen within about 50 km lately, but not here for a month. The unusual and the new ones first."""
    rows = {}
    for sci, v in d["close"]["species"].items():
        if v["n"] >= 5:
            rows[taxa.key(sci, v["com"])] = dict(v, sci=sci, by=["BirdWeather"])
    for sci, v in ((d.get("ebird") or {}).get("recent") or {}).items():
        k = taxa.key(sci, v["com"])
        r = rows.get(k)
        if r:
            r["by"].append("eBird")
            r["seen"] = v
        else:
            rows[k] = {"sci": sci, "com": v["com"], "n": 0, "before": 1, "seen": v, "by": ["eBird"]}
    out = []
    for k, r in rows.items():
        m = mine.get(k)
        if m and (today - dt.date.fromisoformat(m["last"])).days <= 30:
            continue
        seen = r.pop("seen", None)
        if seen and seen["km"] <= r.get("km", 1e9):
            r.update(km=seen["km"], way=seen["way"], spot=seen["spot"])
        if seen:
            r["last_seen"] = seen["last"]
        scarce = taxa.state_scarcity(taxa.find(r["sci"], r["com"]), state) if state else None
        # None: how many stations heard it wasn't looked up
        sure = True if len(r["by"]) > 1 or seen is not None or (r.get("at") or 0) >= 2 else None if r.get("at") is None else False
        r.update(listed=bool(m), mine=m["last"] if m else None, fresh=r["n"] > 0 and r["before"] == 0, sure=sure)
        # sound alone at one station is as likely a mix-up there as here
        r["score"] = round((0 if m else 1) + (scarce or 0) + (.5 if r["fresh"] else 0) + (.8 if sure else 0) + min(1, math.log10(1 + r["n"]) / 3), 2)
        r.pop("id", None)
        out.append(r)
    out.sort(key=lambda r: -r["score"])
    return out


def around(s):
    """Everything the Nearby page and its widgets show."""
    from . import rarity
    store, d = s.store, _load(s.store)
    on = {"on": store.settings()["nearby"], "ebird": bool(store.settings()["ebird_key"]), "place": place(store)[0] is not None}
    if not d:
        return dict(on, saved=False)
    on["ebird"] = on["ebird"] or bool(d.get("ebird"))
    today, mine = s.now.date(), _mine(s)
    state = rarity.home_state(store)
    moving = movement(d, mine, today)
    notable = []
    for sci, v in ((d.get("ebird") or {}).get("notable") or {}).items():
        m = mine.get(taxa.key(sci, v["com"]))
        notable.append(dict(v, sci=sci, mine=m["last"] if m else None))
    notable.sort(key=lambda r: r["last"], reverse=True)
    return dict(on, saved=True, fetched=d["fetched"], day=d["day"], weeks=[{"from": w["from"], "to": w["to"]} for w in d["weeks"][::-1]],
                stations=d["weeks"][0]["stations"], near=d["close"]["stations"], thin=moving is None, moving=moving or [],
                close=close_by(d, mine, today, state)[:40], notable=notable, ebird_error=d.get("ebird_error", ""),
                belts=[[round(lo * KM), round(hi * KM)] for lo, hi in BELTS])


def lately(store):
    """Species reported within about 50 km in the last answer, if it is recent: backs up a detection here."""
    def make():
        d = _load(store)
        if not d or (dt.date.today() - dt.date.fromisoformat(d["day"])).days > 21:
            return {}
        out = {taxa.key(sci, v["com"]): "BirdWeather" for sci, v in d["close"]["species"].items() if v["n"] >= 10 and v.get("at", 2) >= 2}
        for part in ("recent", "notable"):
            for sci, v in ((d.get("ebird") or {}).get(part) or {}).items():
                out[taxa.key(sci, v["com"])] = "eBird"
        return out
    return store.memo("lately", make)


def keep_fresh(store, jobs):
    """Twice a day while Roost is running, once it was switched on."""
    wait = 0
    while True:
        time.sleep(30)
        try:
            if time.time() < wait or not store.settings()["nearby"]:
                continue
            r = store.one("SELECT fetched FROM area WHERE key='around'")
            if (not r or time.time() - r["fetched"] > STALE) and place(store)[0] is not None:
                wait = time.time() + 3600                    # if it fails, not again for an hour
                jobs.start("nearby", "Around you", refresh, store)
        except Problem:
            pass
        except Exception:                                   # one hiccup must not end this for good
            log.exception("around you")
