"""The site's past and the area's past.

twins():   days in this site's own history whose birds were most like a given day's.
history(): a species' reports in the area through the decades, from GBIF (which includes eBird).
           Only asked for when you press the button, kept for later without internet, and only
           a rough box (snapped to a tenth of a degree, about 11 km) is sent, never the exact spot.
"""
import datetime as dt
import json
import math
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict

from .analysis import day, iso, place
from .store import Problem

GBIF = "https://api.gbif.org/v1"
AVES = 212
UA = {"User-Agent": "Roost/1.0 (personal bird dashboard)"}


# ------------------------------------------------------------------ twin days
def twins(s, date=None, n=8, same_season=False):
    """The days most like this one. Cosine similarity of log counts: which birds, and roughly how much of each."""
    today = iso(s.now.date())
    vec, names = defaultdict(dict), {}
    for r in s.q("date, sci, com, COUNT(*) AS n", "GROUP BY date, sci", period=False):
        vec[r["date"]][r["sci"]] = math.log1p(r["n"])
        names[r["sci"]] = r["com"]
    whole = sorted(d for d in vec if d < today)
    if not date:
        date = whole[-1] if whole else None
    if not date or date not in vec:
        raise Problem("Nothing was heard on that day.")
    me = vec[date]
    size = {d: math.sqrt(sum(x * x for x in v.values())) for d, v in vec.items()}
    doy = day(date).timetuple().tm_yday
    out = []
    for d in whole:
        if abs((day(d) - day(date)).days) < 7:               # its neighbours are always alike, which says nothing
            continue
        gap = abs(day(d).timetuple().tm_yday - doy)
        gap = min(gap, 365 - gap)
        if same_season and gap > 30:
            continue
        v = vec[d]
        dot = sum(x * v[k] for k, x in me.items() if k in v)
        out.append((dot / (size[d] * size[date]), d, gap))
    out.sort(reverse=True)
    rows = []
    for score, d, gap in out[:n]:
        v = vec[d]
        after = defaultdict(int)
        before = set(v).union(*(vec.get(iso(day(d) - dt.timedelta(days=i)), ()) for i in range(1, 15)))   # already around
        for i in range(1, 8):
            for k in vec.get(iso(day(d) + dt.timedelta(days=i)), ()):
                if k not in before:
                    after[k] += 1
        rows.append({"date": d, "score": score, "season_gap": gap, "species": len(v),
                     "both": len(me.keys() & v.keys()),
                     "only_then": [names[k] for k in sorted(v.keys() - me.keys(), key=lambda k: -v[k])[:6]],
                     "only_now": [names[k] for k in sorted(me.keys() - v.keys(), key=lambda k: -me[k])[:6]],
                     "next": [{"sci": k, "com": names[k], "days": c} for k, c in sorted(after.items(), key=lambda kv: -kv[1])[:5]]})
    best = {}
    for score, d, _ in out:                                  # the closest day of every month: the shape of the likeness
        m = d[:7]
        best[m] = max(best.get(m, 0), score)
    return {"date": date, "species": [{"sci": k, "com": names[k], "n": round(math.expm1(x))} for k, x in
                                      sorted(me.items(), key=lambda kv: -kv[1])], "twins": rows,
            "months": sorted(best.items()), "first": whole[0] if whole else None, "last": max(vec)}


# ------------------------------------------------------------------ the area, from GBIF
def _get(path, **q):
    url = f"{GBIF}{path}?{urllib.parse.urlencode(q, doseq=True)}"
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=40) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        raise Problem(f"GBIF answered with an error ({e.code}). Try again later.") from e
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise Problem("Couldn't reach GBIF. This needs the internet once; after that the answer is kept.") from e


def box(store, km):
    lat, lon = place(store)
    if lat is None:
        raise Problem("No node has a location yet. Set it under Nodes.")
    y, x = km / 111.0, km / (111.0 * max(0.2, math.cos(math.radians(lat))))
    lat, lon = round(lat, 1), round(lon, 1)
    return f"{max(-90, lat - y):.1f},{min(90, lat + y):.1f}", f"{max(-180, lon - x):.1f},{min(180, lon + x):.1f}"


def saved(store, key):
    r = store.one("SELECT value, fetched FROM area WHERE key=?", (key,))
    return dict(json.loads(r["value"]), fetched=r["fetched"]) if r else None


def save(store, key, value):
    store.run("INSERT OR REPLACE INTO area VALUES (?,?,?)", (key, json.dumps(value), time.time()))
    store.bump()


def _facets(answer):
    return {f["field"].upper(): {c["name"]: c["count"] for c in f["counts"]} for f in answer.get("facets", [])}


def species_key(store, sci):
    k = saved(store, f"key:{sci}")
    if not k:
        m = _get("/species/match", name=sci, **{"class": "Aves"})
        fine = m.get("matchType") not in (None, "NONE", "HIGHERRANK")
        k = {"key": (m.get("acceptedUsageKey") or m.get("usageKey")) if fine else None}
        store.run("INSERT OR REPLACE INTO area VALUES (?,?,?)", (f"key:{sci}", json.dumps(k), time.time()))
    return k["key"]


def _ask(store, km, taxon):
    lat, lon = box(store, km)
    a = _get("/occurrence/search", taxonKey=taxon, decimalLatitude=lat, decimalLongitude=lon, limit=0,
             facet=["year", "month"], facetLimit=400, hasGeospatialIssue="false", occurrenceStatus="PRESENT")
    f = _facets(a)
    return {"count": a["count"], "years": {k: v for k, v in f.get("YEAR", {}).items()},
            "months": [f.get("MONTH", {}).get(str(m), 0) for m in range(1, 13)]}


def history(store, sci, km=25, fetch=False):
    """A species' reports in the area by year and month, as a share of all bird reports, so that more
    birders don't look like more birds."""
    key, total_key = f"hist:{km}:{sci}", f"hist:{km}:all"
    mine, everything = saved(store, key), saved(store, total_key)
    if fetch and (not mine or time.time() - mine["fetched"] > 86400):
        if not everything or time.time() - everything["fetched"] > 30 * 86400:
            save(store, total_key, _ask(store, km, AVES))
            everything = saved(store, total_key)
        k = species_key(store, sci)
        if not k:
            raise Problem("GBIF doesn't know this species by that name.")
        save(store, key, _ask(store, km, k))
        mine = saved(store, key)
    if not mine or not everything:
        return {"saved": False, "km": km}
    years = []
    if mine["years"]:
        first = max(1950, min(int(y) for y in mine["years"]))
        for y in range(first, max(int(v) for v in everything["years"]) + 1):
            t = everything["years"].get(str(y), 0)
            n = mine["years"].get(str(y), 0)
            years.append({"year": y, "n": n, "all": t, "per10k": 10000 * n / t if t >= 200 else None})
    months = [10000 * n / t if t else 0 for n, t in zip(mine["months"], everything["months"])]
    return {"saved": True, "km": km, "count": mine["count"], "years": years, "months": months, "fetched": mine["fetched"],
            "trend": trend([(y["year"], y["per10k"]) for y in years if y["per10k"] is not None][-20:])}


def trend(points):
    """Average change per year in percent (Theil-Sen slope of the logs), and whether it is clear (Mann-Kendall)."""
    pts = [(x, math.log(y)) for x, y in points if y and y > 0]
    if len(pts) < 8:
        return None
    slopes, up = [], 0
    for i, (x1, y1) in enumerate(pts):
        for x2, y2 in pts[i + 1:]:
            slopes.append((y2 - y1) / (x2 - x1))
            up += (y2 > y1) - (y2 < y1)
    slopes.sort()
    n = len(pts)
    z = (abs(up) - 1) / math.sqrt(n * (n - 1) * (2 * n + 5) / 18) if up else 0
    return {"percent": 100 * (math.exp(slopes[len(slopes) // 2]) - 1), "clear": z > 1.96, "from": pts[0][0], "to": pts[-1][0]}


def month_share(store, sci):
    """The area's calendar for a species (12 numbers), if it was fetched."""
    def make():
        out = {}
        for r in store.q("SELECT key FROM area WHERE key LIKE 'hist:%'"):
            _, km, name = r["key"].split(":", 2)
            if name != "all":
                h = history(store, name, int(km))
                if h["saved"] and h["count"] >= 30:
                    out[name] = h["months"]
        return out
    return store.memo("months", make).get(sci)


def nearby_counts(store):
    return store.memo("nearby", lambda: saved(store, "nearby") or {}) or None


def fetch_all(job, store, km=25):
    """Area history for every species of the site. A few hundred small requests at most, once a season."""
    birds = [r for r in store.q("SELECT sci, com, COUNT(*) AS n FROM detections WHERE status='ok' GROUP BY sci ORDER BY n DESC")
             if r["com"] not in store.settings()["ignore"]]
    job.update(total=len(birds), text="Asking GBIF about the area")
    counts, failed = {}, 0
    for r in birds:
        try:
            counts[r["sci"]] = history(store, r["sci"], km, fetch=True).get("count", 0)
        except Problem as e:
            if "doesn't know" not in str(e):
                failed += 1
                if failed > 3:
                    raise
        job["done"] += 1
        job["text"] = f"Asking GBIF about {r['com']}"
        time.sleep(0.2)
    save(store, "nearby", {"km": km, "species": counts})
    job["text"] = f"Area history saved for {len(counts)} species"
    return len(counts)
