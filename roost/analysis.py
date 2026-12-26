"""Every number behind the charts. All of it reads the unified table; nothing asks a node."""
import datetime as dt
import math
from collections import Counter, defaultdict

from . import taxa
from .store import EPOCH, Problem


def iso(d):
    return d.isoformat()


def day(s):
    return dt.date.fromisoformat(s)


class Scope:
    """Which detections a question is about: period, nodes, confidence, species."""

    def __init__(self, store, p=None, whole=False):
        p = p or {}
        self.store, s = store, store.settings()
        self.now = dt.datetime.now().replace(microsecond=0)
        self.nodes = sorted({int(x) for x in str(p.get("nodes") or "").split(",") if x.strip().isdigit()})
        self.known = [n["id"] for n in store.nodes()]
        self.min_conf = float(p.get("min_conf") or s["min_conf"] or 0)
        self.sci = p.get("sci") or None
        self.ignore = [x for x in s["ignore"] if x]
        kind = "all" if whole else p.get("period") or "all"
        today = self.now.date()
        first = store.one("SELECT MIN(date) AS a, MAX(date) AS b FROM detections WHERE status='ok'")
        self.first, self.last = day(first["a"] or iso(today)), day(first["b"] or iso(today))
        self.ts0 = None
        days = {"day": 1, "week": 7, "month": 30, "quarter": 91, "year": 365}.get(kind)
        if kind == "custom":
            try:
                a, b = day(p.get("from") or ""), day(p.get("to") or "")
            except ValueError as e:
                raise Problem("Choose the first and the last day.") from e
            self.start, self.end = min(a, b), max(a, b)
        elif kind == "ytd":
            self.start, self.end = dt.date(today.year, 1, 1), today
        elif days:
            if kind == "day":
                self.ts0 = int((self.now - EPOCH).total_seconds()) - 86400
                self.start, self.end = today - dt.timedelta(days=1), today
            else:
                self.start, self.end = today - dt.timedelta(days=days - 1), today
        else:
            self.start, self.end = self.first, max(self.last, self.first)
        self.kind = kind

    @property
    def days(self):
        return (self.end - self.start).days + 1

    def where(self, period=True, species=True, shift=0, dedupe=True):
        """SQL for this scope. shift: whole days back, to compare with the period before."""
        sql, a = ["status='ok'"], []
        if self.min_conf:
            sql.append("(conf >= ? OR tag<>'')")             # what a person confirmed always counts
            a.append(self.min_conf)
        if self.ignore:
            sql.append(f"com NOT IN ({','.join('?' * len(self.ignore))})")
            a += self.ignore
        if period:
            back = dt.timedelta(days=shift)
            sql.append("date BETWEEN ? AND ?")
            a += [iso(self.start - back), iso(self.end - back)]
            if self.ts0:
                sql.append("ts >= ? AND ts < ?")
                a += [self.ts0 - shift * 86400, self.ts0 - shift * 86400 + 90000 if not shift else self.ts0 - (shift - 1) * 86400]
        if species and self.sci:
            sql.append("sci = ?")
            a.append(self.sci)
        chosen = [n for n in self.nodes if n in self.known]
        if self.nodes and len(chosen) < len(self.known):
            marks = ",".join(str(n) for n in chosen) or "0"
            sql.append(f"node_id IN ({marks})")
            if len(chosen) > 1 and dedupe:                   # the best detection among the chosen nodes stands for the event
                sql.append(f"NOT EXISTS (SELECT 1 FROM detections o WHERE o.event_id=d.event_id AND o.event_rank<d.event_rank "
                           f"AND o.status='ok' AND o.node_id IN ({marks}))")
        elif dedupe:
            sql.append("event_rank=0")
        return " AND ".join(sql), a

    def q(self, select, tail="", extra=(), **kw):
        w, a = self.where(**kw)
        return self.store.q(f"SELECT {select} FROM detections d WHERE {w} {tail}", [*a, *extra])

    def one(self, select, tail="", extra=(), **kw):
        return self.q(select, tail, extra, **kw)[0]

    def listening_days(self, period=True):
        """Days on which any chosen node heard anything: the days there was someone listening."""
        chosen = f"AND node_id IN ({','.join(map(str, self.nodes))})" if self.nodes else ""
        sql, a = f"SELECT DISTINCT date FROM detections WHERE date IS NOT NULL {chosen}", []
        if period:
            sql += " AND date BETWEEN ? AND ?"
            a = [iso(self.start), iso(self.end)]
        return sorted(r["date"] for r in self.store.q(sql, a))


# ------------------------------------------------------------------ dashboard
def overview(s):
    a = s.one("COUNT(*) AS n, COUNT(DISTINCT sci) AS species, COUNT(DISTINCT date) AS days, AVG(conf) AS conf, "
              "MAX(date || ' ' || time) AS last")
    before = None
    if s.kind != "all" and s.start - dt.timedelta(days=s.days) >= s.first - dt.timedelta(days=1):
        shift = 1 if s.kind == "day" else s.days
        before = s.one("COUNT(*) AS n, COUNT(DISTINCT sci) AS species", shift=shift)
    firsts = first_dates(s)
    new = [f for f in firsts if iso(s.start) <= f["first"] <= iso(s.end)]
    latest = s.q("sci, com, date, time, conf, node_id, id", "ORDER BY ts DESC LIMIT 1")
    life = s.one("COUNT(DISTINCT sci) AS n", period=False)["n"]
    merged = s.store.one("SELECT COUNT(*) AS n FROM detections WHERE event_rank>0 AND status='ok' AND date BETWEEN ? AND ?",
                         (iso(s.start), iso(s.end)))["n"]
    return dict(a, before=before, new=len(new), latest=latest[0] if latest else None, life=life, merged=merged,
                listening=len(s.listening_days()), start=iso(s.start), end=iso(s.end), rows_total=s.store.one(
                    "SELECT COUNT(*) AS n FROM detections")["n"])


def first_dates(s):
    return s.q("sci, com, MIN(date) AS first, MAX(date) AS last, COUNT(*) AS n", "GROUP BY sci ORDER BY first DESC, n DESC",
               period=False, species=False)


BUCKET = {"hour": "date || ' ' || substr(time,1,2)", "day": "date", "month": "substr(date,1,7)", "year": "substr(date,1,4)",
          "week": "date(date, '-' || ((CAST(strftime('%w', date) AS INTEGER) + 6) % 7) || ' days')",
          "moy": "substr(date,6,2)", "hod": "substr(time,1,2)", "doy": "doy", "woy": "((doy-1)/7)"}


def pick_bucket(s, wanted=None):
    if wanted in BUCKET:
        return wanted
    return "hour" if s.kind == "day" else "day" if s.days <= 120 else "week" if s.days <= 900 else "month"


def buckets(s, kind):
    """Every bucket of the period, so that quiet days show as zero and not as a jump."""
    if kind == "hour":
        t = (dt.datetime.combine(s.start, dt.time()) if not s.ts0 else EPOCH + dt.timedelta(seconds=s.ts0)).replace(minute=0, second=0)
        end = min(dt.datetime.combine(s.end, dt.time(23)), s.now)
        out = []
        while t <= end and len(out) < 2000:
            out.append(t.strftime("%Y-%m-%d %H"))
            t += dt.timedelta(hours=1)
        return out
    if kind == "day":
        return [iso(s.start + dt.timedelta(days=i)) for i in range(s.days)]
    if kind == "week":
        a = s.start - dt.timedelta(days=s.start.weekday())
        return [iso(a + dt.timedelta(days=i)) for i in range(0, (s.end - a).days + 1, 7)]
    if kind == "month":
        n = (s.end.year - s.start.year) * 12 + s.end.month - s.start.month + 1
        return [f"{s.start.year + (s.start.month - 1 + i) // 12}-{(s.start.month - 1 + i) % 12 + 1:02}" for i in range(n)]
    if kind == "year":
        return [str(y) for y in range(s.start.year, s.end.year + 1)]
    return {"moy": [f"{m:02}" for m in range(1, 13)], "hod": [f"{h:02}" for h in range(24)],
            "woy": list(range(53)), "doy": list(range(1, 367))}[kind]


def bucket_of(d, kind):
    """The bucket a date falls in, the same as BUCKET does it in SQL. None for hours."""
    if kind == "week":
        x = day(d)
        return iso(x - dt.timedelta(days=x.weekday()))
    if kind in ("doy", "woy"):
        n = day(d).timetuple().tm_yday
        return n if kind == "doy" else (n - 1) // 7
    return {"day": d, "month": d[:7], "year": d[:4], "moy": d[5:7]}.get(kind)


def timeline(s, by="", bucket=None):
    """Detections and species over time; by='node' splits it (without merging, so each node shows what it heard)."""
    kind = pick_bucket(s, bucket)
    xs, b = buckets(s, kind), BUCKET[kind]
    if by == "node":
        got = s.q(f"{b} AS x, node_id AS k, COUNT(*) AS n", "GROUP BY 1, 2", dedupe=False)
        ids = [n for n in s.known if not s.nodes or n in s.nodes]
        table = {(r["x"], r["k"]): r["n"] for r in got}
        return {"bucket": kind, "x": xs, "series": [{"node": i, "y": [table.get((x, i), 0) for x in xs]} for i in ids]}
    got = {r["x"]: r for r in s.q(f"{b} AS x, COUNT(*) AS n, COUNT(DISTINCT sci) AS sp", "GROUP BY 1")}
    return {"bucket": kind, "x": xs, "n": [got[x]["n"] if x in got else 0 for x in xs],
            "species": [got[x]["sp"] if x in got else 0 for x in xs]}


def top(s, n=12):
    return s.q("sci, com, COUNT(*) AS n, COUNT(DISTINCT date) AS days, MAX(conf) AS best", "GROUP BY sci ORDER BY n DESC LIMIT ?", [n])


def hours(s):
    got = {r["hour"]: r for r in s.q("hour, COUNT(*) AS n, COUNT(DISTINCT sci) AS sp", "GROUP BY hour")}
    return {"n": [got[h]["n"] if h in got else 0 for h in range(24)], "species": [got[h]["sp"] if h in got else 0 for h in range(24)]}


def activity(s, n=15):
    """Species by hour of the day."""
    birds = top(s, n)
    grid = defaultdict(lambda: [0] * 24)
    for r in s.q("sci, hour, COUNT(*) AS n", "GROUP BY sci, hour"):
        grid[r["sci"]][r["hour"]] = r["n"]
    return [dict(b, hours=grid[b["sci"]]) for b in birds]


def calendar(s, year=None):
    year = int(year or s.last.year)
    w, a = s.where(period=False)
    got = {r["date"]: [r["n"], r["sp"]] for r in s.store.q(
        f"SELECT date, COUNT(*) AS n, COUNT(DISTINCT sci) AS sp FROM detections d WHERE {w} AND year=? GROUP BY date", [*a, year])}
    return {"year": year, "days": got, "years": list(range(s.first.year, s.last.year + 1))}


def recent(s, n=12):
    return s.q("id, sci, com, conf, date, time, node_id, tag", "ORDER BY ts DESC LIMIT ?", [n])


def new_species(s, n=12):
    """The latest species to be heard for the first time ever."""
    return first_dates(s)[:n]


def movers(s, span=14):
    """What is heard more, or less, than in the stretch before. Per listening day, so an outage isn't a decline."""
    listening = s.listening_days(period=False)
    if len(listening) < 8:
        return {"rows": [], "need": 8 - len(listening)}
    span = min(span, len(listening) // 2)
    a, b = listening[-span:], listening[-2 * span:-span]
    count = defaultdict(lambda: [0, 0, ""])
    for r in s.q("sci, com, date, COUNT(*) AS n", "AND date >= ? GROUP BY sci, date", [b[0]], period=False):
        c = count[r["sci"]]
        c[0 if r["date"] >= a[0] else 1] += r["n"]
        c[2] = r["com"]
    rows = [{"sci": k, "com": v[2], "now": v[0] / span, "before": v[1] / span,
             "change": math.log2((v[0] + 2) / (v[1] + 2))} for k, v in count.items() if v[0] + v[1] >= 6]
    rows.sort(key=lambda r: -abs(r["change"]))
    return {"rows": rows, "span": span, "now": [a[0], a[-1]], "before": [b[0], b[-1]]}


def on_this_day(s, date=None):
    """The same day (give or take three) in earlier years."""
    d = day(date) if date else s.now.date()
    out = []
    for y in range(d.year - 1, s.first.year - 1, -1):
        mid = safe_date(y, d.month, d.day)
        rows = s.q("sci, com, COUNT(*) AS n", "AND date BETWEEN ? AND ? GROUP BY sci ORDER BY n DESC",
                   [iso(mid - dt.timedelta(days=3)), iso(mid + dt.timedelta(days=3))], period=False)
        if rows:
            out.append({"year": y, "species": len(rows), "n": sum(r["n"] for r in rows), "top": rows[:6]})
    return out


def safe_date(y, m, d):
    try:
        return dt.date(y, m, d)
    except ValueError:
        return dt.date(y, 2, 28)


# ------------------------------------------------------------------ species
def species(s):
    rows = s.q("sci, com, COUNT(*) AS n, COUNT(DISTINCT date) AS days, MIN(date) AS first, MAX(date) AS last, "
               "AVG(conf) AS conf, MAX(conf) AS best, SUM(tag='confirmed') AS confirmed", "GROUP BY sci ORDER BY n DESC")
    ever = {r["sci"]: r["first"] for r in first_dates(s)}
    nodes = defaultdict(set)
    for r in s.q("DISTINCT sci, node_id", dedupe=False):
        nodes[r["sci"]].add(r["node_id"])
    kind = pick_bucket(s)
    xs = buckets(s, kind)[-60:]
    where = {x: i for i, x in enumerate(xs)}
    spark = defaultdict(lambda: [0] * len(xs))
    for r in s.q(f"sci, {BUCKET[kind]} AS x, COUNT(*) AS n", "GROUP BY 1, 2"):
        if r["x"] in where:
            spark[r["sci"]][where[r["x"]]] = r["n"]
    for r in rows:
        t = taxa.find(r["sci"], r["com"])
        r.update(ever=ever.get(r["sci"]), nodes=sorted(nodes[r["sci"]]), spark=spark[r["sci"]],
                 family=t["familyCommon"] if t else "", order=int(t["order"]) if t else 10 ** 9)
    return rows


def species_detail(s, sci):
    s.sci = sci
    ever = s.one("com, COUNT(*) AS n, COUNT(DISTINCT date) AS days, MIN(date || ' ' || time) AS first, "
                 "MAX(date || ' ' || time) AS last, AVG(conf) AS conf, MAX(conf) AS best", period=False)
    now = s.one("COUNT(*) AS n, COUNT(DISTINCT date) AS days, AVG(conf) AS conf, MAX(conf) AS best")
    t = taxa.find(sci, ever["com"] or "")
    conf = [0] * 20
    for r in s.q("MIN(19, CAST(conf*20 AS INTEGER)) AS b, COUNT(*) AS n", "GROUP BY 1"):
        conf[r["b"] or 0] = r["n"]
    weeks = defaultdict(lambda: [0] * 53)
    for r in s.q("year, (doy-1)/7 AS w, COUNT(*) AS n", "GROUP BY 1, 2", period=False):
        weeks[r["year"]][r["w"]] = r["n"]
    by_node = s.q("node_id, COUNT(*) AS n, MAX(conf) AS best, AVG(conf) AS conf, MAX(date || ' ' || time) AS last",
                  "GROUP BY node_id ORDER BY n DESC", dedupe=False)
    busiest = s.q("date, COUNT(*) AS n", "GROUP BY date ORDER BY n DESC LIMIT 1", period=False)
    clips = s.q("id, conf, date, time, node_id, tag", "ORDER BY conf DESC, ts DESC LIMIT 6", period=False)
    return {"sci": sci, "com": ever["com"], "ever": ever, "now": now, "hours": hours(s), "timeline": timeline(s), "conf": conf,
            "weeks": {str(k): v for k, v in sorted(weeks.items())}, "nodes": by_node, "busiest": busiest[0] if busiest else None,
            "best": clips, "with": companions(s, sci), "seasons": season_dates(s, sci),
            "taxon": {k: t[k] for k in ("common", "familyCommon", "abaCode", "alpha", "ebird", "inat")} if t else None,
            "about": taxa.about(t)}


def companions(s, sci, n=8):
    """Which birds are heard in the same hours. Jaccard: hours with both / hours with either."""
    s.sci = None
    slots = defaultdict(set)
    names = {}
    since = iso(max(s.first, s.last - dt.timedelta(days=365)))
    for r in s.q("DISTINCT sci, com, date, hour", "AND date >= ?", [since], period=False):
        slots[r["sci"]].add((r["date"], r["hour"]))
        names[r["sci"]] = r["com"]
    mine = slots.pop(sci, set())
    s.sci = sci
    out = [{"sci": k, "com": names[k], "score": len(mine & v) / len(mine | v), "hours": len(mine & v)}
           for k, v in slots.items() if len(mine & v) >= 3]
    return sorted(out, key=lambda r: -r["score"])[:n]


def season_dates(s, sci):
    """First and last date of each year."""
    return s.store.q("SELECT year, MIN(date) AS first, MAX(date) AS last, COUNT(DISTINCT date) AS days FROM detections "
                     "WHERE sci=? AND status='ok' GROUP BY year ORDER BY year", (sci,))


# ------------------------------------------------------------------ trends
def accumulation(s):
    """The site's list, growing."""
    firsts = sorted(first_dates(s), key=lambda r: r["first"])
    return [{"date": r["first"], "sci": r["sci"], "com": r["com"], "count": i + 1} for i, r in enumerate(firsts)]


def diversity(s):
    """Shannon diversity per week: high when many species share the hour, low when one bird does all the singing."""
    weeks = defaultdict(list)
    for r in s.q(f"{BUCKET['week']} AS w, sci, COUNT(*) AS n", "GROUP BY 1, 2"):
        weeks[r["w"]].append(r["n"])
    out = []
    for w in buckets(s, "week"):
        c = weeks.get(w)
        if c:
            total = sum(c)
            out.append({"x": w, "shannon": -sum(n / total * math.log(n / total) for n in c), "species": len(c), "n": total})
        else:
            out.append({"x": w, "shannon": None, "species": 0, "n": 0})
    return out


def day_hour(s):
    """Month by hour: how the active hours move with the seasons. Per listening day."""
    grid = [[0] * 24 for _ in range(12)]
    for r in s.q("CAST(substr(date,6,2) AS INTEGER) AS m, hour, COUNT(*) AS n", "GROUP BY 1, 2"):
        grid[r["m"] - 1][r["hour"]] = r["n"]
    per = Counter(int(d[5:7]) for d in s.listening_days())
    return {"grid": [[v / per[m + 1] if per[m + 1] else None for v in row] for m, row in enumerate(grid)],
            "days": [per[m] for m in range(1, 13)]}


def seasonality(s, n=30):
    """Share of listening days each species was heard, by week of the year (all years together)."""
    listened = defaultdict(set)
    for d in s.listening_days():
        listened[(day(d).timetuple().tm_yday - 1) // 7].add(d)
    heard, count, names = defaultdict(lambda: defaultdict(set)), Counter(), {}
    for r in s.q("DISTINCT sci, com, date, doy"):
        heard[r["sci"]][(r["doy"] - 1) // 7].add(r["date"])
        count[r["sci"]] += 1
        names[r["sci"]] = r["com"]
    rows = [{"sci": k, "com": names[k], "weeks": [len(heard[k][w]) / len(listened[w]) if listened[w] else None for w in range(53)]}
            for k, _ in count.most_common(n)]
    for r in rows:                                           # order by the middle of its season, so migration reads as a slope
        t = sum(v or 0 for v in r["weeks"]) or 1
        x = sum((v or 0) * math.cos(w / 53 * 2 * math.pi) for w, v in enumerate(r["weeks"])) / t
        y = sum((v or 0) * math.sin(w / 53 * 2 * math.pi) for w, v in enumerate(r["weeks"])) / t
        r["mid"], r["focus"] = (math.atan2(y, x) / 2 / math.pi * 53) % 53, math.hypot(x, y)
    rows.sort(key=lambda r: (r["focus"] < 0.15, r["mid"]))
    return {"rows": rows, "listened": [len(listened[w]) for w in range(53)]}


def phenology(s, n=36, silence=30):
    """The stays of birds that come and go: stretches of days with no silence longer than a month of listening.
    Birds that never fall silent that long live here and are left out, as are strays that never settled in."""
    heard, names = defaultdict(list), {}
    for r in s.q("DISTINCT sci, com, date", "ORDER BY date", period=False):
        if not heard[r["sci"]] or heard[r["sci"]][-1] != r["date"]:
            heard[r["sci"]].append(r["date"])
        names[r["sci"]] = r["com"]
    days = sorted(s.listening_days(period=False))
    at = {d: i for i, d in enumerate(days)}
    rows = []
    for sci, ds in heard.items():
        stays = [[ds[0]]]
        for d in ds[1:]:
            stays.append([d]) if at[d] - at[stays[-1][-1]] > silence else stays[-1].append(d)
        stays = [x for x in stays if len(x) >= 5 and at[x[-1]] - at[x[0]] >= 10]
        if not stays:
            continue
        arrived, left = at[stays[0][0]] > silence, at[stays[-1][-1]] < len(days) - silence - 1
        if len(stays) == 1 and not arrived and not left:
            continue
        spans = []
        for x in stays:
            for y in sorted({d[:4] for d in x}):
                part = [d for d in x if d[:4] == y]
                a, b = part[0], part[-1]
                spans.append({"year": int(y), "a": day(a).timetuple().tm_yday, "b": day(b).timetuple().tm_yday, "first": a, "last": b,
                              "cut_a": at[a] <= 7, "cut_b": at[b] >= len(days) - 8})
        begins = [day(x[0]).timetuple().tm_yday for x in stays if at[x[0]] > silence]
        rows.append({"sci": sci, "com": names[sci], "stays": spans, "days": len(ds), "from": min(begins) if begins else 366})
    rows = sorted(rows, key=lambda r: -r["days"])[:n]
    rows.sort(key=lambda r: (r["from"], r["com"]))
    return {"rows": rows, "years": sorted({x["year"] for r in rows for x in r["stays"]})}


def years(s):
    """Cumulative species by day of the year, one line per year."""
    seen, out = defaultdict(set), defaultdict(dict)
    for r in s.q("year, doy, sci", "GROUP BY year, sci HAVING MIN(doy) ORDER BY year, MIN(doy)", period=False):
        seen[r["year"]].add(r["sci"])
        out[r["year"]][r["doy"]] = len(seen[r["year"]])
    return {str(y): sorted(v.items()) for y, v in out.items()}


def sun_minutes(date, lat, lon):
    """Local clock time of sunrise and sunset in minutes, on this computer's time zone (NOAA's formula)."""
    n = date.timetuple().tm_yday
    g = 2 * math.pi / 365 * (n - 1)
    eq = 229.18 * (0.000075 + 0.001868 * math.cos(g) - 0.032077 * math.sin(g) - 0.014615 * math.cos(2 * g) - 0.040849 * math.sin(2 * g))
    decl = (0.006918 - 0.399912 * math.cos(g) + 0.070257 * math.sin(g) - 0.006758 * math.cos(2 * g) + 0.000907 * math.sin(2 * g)
            - 0.002697 * math.cos(3 * g) + 0.00148 * math.sin(3 * g))
    c = math.cos(math.radians(90.833)) / (math.cos(math.radians(lat)) * math.cos(decl)) - math.tan(math.radians(lat)) * math.tan(decl)
    if not -1 < c < 1:
        return None
    ha = math.degrees(math.acos(c))
    zone = dt.datetime(date.year, date.month, date.day, 12).astimezone().utcoffset().total_seconds() / 60
    if abs(zone / 60 - lon / 15) > 3.5:                      # this computer is set to some other part of the world
        zone = round(lon / 15) * 60
    return 720 - 4 * (lon + ha) - eq + zone, 720 - 4 * (lon - ha) - eq + zone


def place(store):
    r = store.one("SELECT lat, lon FROM nodes WHERE lat IS NOT NULL ORDER BY id LIMIT 1")
    return (r["lat"], r["lon"]) if r else (None, None)


def dawn(s, n=20):
    """Who sings first: each bird's first detection of the day, in minutes from sunrise."""
    lat, lon = place(s.store)
    if lat is None:
        return {"need": "location", "rows": []}
    first, names = defaultdict(list), {}
    sun = {}
    for r in s.q("sci, com, date, MIN(time) AS t", "AND hour BETWEEN 3 AND 12 GROUP BY sci, date"):
        d = r["date"]
        if d not in sun:
            sun[d] = sun_minutes(day(d), lat, lon)
        if sun[d]:
            m = int(r["t"][:2]) * 60 + int(r["t"][3:5])
            first[r["sci"]].append(m - sun[d][0])
            names[r["sci"]] = r["com"]
    rows = []
    for k, v in first.items():
        if len(v) >= 4:
            v.sort()
            rows.append({"sci": k, "com": names[k], "median": quantile(v, .5), "early": quantile(v, .25), "late": quantile(v, .75),
                         "mornings": len(v)})
    rows.sort(key=lambda r: -r["mornings"])
    return {"rows": sorted(rows[:n], key=lambda r: r["median"])}


def quantile(v, q):
    """v is sorted."""
    if not v:
        return None
    x = q * (len(v) - 1)
    i = int(x)
    return v[i] + (v[min(i + 1, len(v) - 1)] - v[i]) * (x - i)


def records(s):
    w = {"species": False}
    days = s.q("date, COUNT(*) AS n, COUNT(DISTINCT sci) AS sp", "GROUP BY date", period=False, **w)
    if not days:
        return []
    out = []
    most, wide = max(days, key=lambda r: r["n"]), max(days, key=lambda r: r["sp"])
    out.append({"what": "Busiest day", "value": f"{most['n']:,} detections", "date": most["date"]})
    out.append({"what": "Most species in a day", "value": f"{wide['sp']} species", "date": wide["date"]})
    one = s.q("sci, com, date, COUNT(*) AS n", "GROUP BY sci, date ORDER BY n DESC LIMIT 1", period=False, **w)[0]
    out.append({"what": "Most of one bird in a day", "value": f"{one['com']}, {one['n']:,}", "date": one["date"], "sci": one["sci"]})
    hour = s.q("date, hour, COUNT(DISTINCT sci) AS n", "GROUP BY date, hour ORDER BY n DESC LIMIT 1", period=False, **w)[0]
    out.append({"what": "Most species in an hour", "value": f"{hour['n']} species", "date": hour["date"], "hour": hour["hour"]})
    best = (0, "", "", "")
    listened = {d: i for i, d in enumerate(s.listening_days(period=False))}
    heard, names = defaultdict(list), {}
    for r in s.q("DISTINCT sci, com, date", "ORDER BY date", period=False, **w):
        heard[r["sci"]].append(r["date"])
        names[r["sci"]] = r["com"]
    for k, ds in heard.items():
        run = 0
        for i, d in enumerate(ds):
            run = run + 1 if i and listened[d] == listened[ds[i - 1]] + 1 else 1
            if run > best[0]:
                best = (run, k, d, names[k])
    out.append({"what": "Longest streak", "value": f"{best[3]}, {best[0]} listening days", "date": best[2], "sci": best[1]})
    return out


# ------------------------------------------------------------------ nodes
def compare_nodes(s):
    ids = [n for n in s.known if not s.nodes or n in s.nodes]
    out, sets = [], defaultdict(set)
    names = {}
    for r in s.q("DISTINCT node_id, sci, com", dedupe=False):
        sets[r["node_id"]].add(r["sci"])
        names[r["sci"]] = r["com"]
    for i in ids:
        a = s.store.q(f"SELECT COUNT(*) AS n, AVG(conf) AS conf, MAX(date || ' ' || time) AS last, COUNT(DISTINCT date) AS days "
                      f"FROM detections d WHERE {s.where(dedupe=False)[0]} AND node_id=?", [*s.where(dedupe=False)[1], i])[0]
        hrs = [0] * 24
        w, args = s.where(dedupe=False)
        for r in s.store.q(f"SELECT hour, COUNT(*) AS n FROM detections d WHERE {w} AND node_id=? GROUP BY hour", [*args, i]):
            hrs[r["hour"]] = r["n"]
        others = set().union(*(sets[j] for j in ids if j != i)) if len(ids) > 1 else set()
        only = sorted(sets[i] - others, key=lambda k: names[k])
        out.append(dict(a, node=i, species=len(sets[i]), hours=hrs, only=[{"sci": k, "com": names[k]} for k in only]))
    w, args = s.where(dedupe=False)
    shared = s.store.one(f"SELECT COUNT(*) AS n FROM (SELECT event_id FROM detections d WHERE {w} GROUP BY event_id HAVING COUNT(*)>1)", args)["n"]
    return {"nodes": out, "shared": shared}


def health(s):
    """Per node: days without a single detection, which usually means the node was off or the microphone had trouble."""
    out = []
    for n in s.store.nodes():
        got = {r["date"]: r["n"] for r in s.store.q("SELECT date, COUNT(*) AS n FROM detections WHERE node_id=? GROUP BY date", (n["id"],))}
        if not got:
            out.append({"node": n["id"], "days": [], "gaps": []})
            continue
        a, b = day(min(got)), max(day(max(got)), min(s.now.date(), day(max(got))))
        a = max(a, b - dt.timedelta(days=364))
        days = [[iso(a + dt.timedelta(days=i)), got.get(iso(a + dt.timedelta(days=i)), 0)] for i in range((b - a).days + 1)]
        gaps, run = [], []
        for d, c in days:
            if c == 0:
                run.append(d)
            elif run:
                gaps.append([run[0], run[-1], len(run)])
                run = []
        out.append({"node": n["id"], "days": days, "gaps": gaps[::-1], "coverage": s.store.coverage(n["id"])})
    return out


# ------------------------------------------------------------------ explore
def explore(s, birds, metric="n", bucket="week", split=""):
    """Your own question: some birds, one measure, any grouping, optionally one line per year or per node."""
    if bucket not in BUCKET:
        raise Problem("Unknown grouping.")
    xs, b = buckets(s, bucket), BUCKET[bucket]
    listened = Counter()
    for d in s.listening_days():
        r = bucket_of(d, bucket)
        listened[r] += 1
        if split == "year":
            listened[(r, d[:4])] += 1
    n_days = sum(v for k, v in listened.items() if not isinstance(k, tuple))
    out = []
    for sci in birds or [None]:
        s.sci = sci
        by = {"year": "year", "node": "node_id"}.get(split, "0")
        rows = s.q(f"{b} AS x, {by} AS k, COUNT(*) AS n, COUNT(DISTINCT date) AS days, COUNT(DISTINCT sci) AS species, AVG(conf) AS conf",
                   "GROUP BY 1, 2", dedupe=split != "node")
        com = s.q("com", "LIMIT 1", period=False)
        for k in sorted({r["k"] for r in rows}):
            got = {r["x"]: r for r in rows if r["k"] == k}

            def value(x):
                r = got.get(x)
                days = (n_days if bucket in ("hod", "hour") else listened[(x, str(k))] if split == "year" else listened[x])
                if not days:
                    return None                              # nobody was listening: a gap, not a zero
                if metric == "days":
                    return 100 * r["days"] / days if r else 0
                if metric == "rate":
                    return r["n"] / days if r else 0
                if metric == "conf":
                    return 100 * r["conf"] if r else None
                return r[metric] if r else 0
            out.append({"sci": sci, "com": com[0]["com"] if sci and com else "All birds", "split": k if split else None,
                        "y": [value(x) for x in xs]})
    return {"x": xs, "bucket": bucket, "metric": metric, "series": out}


# ------------------------------------------------------------------ the list of detections
SORTS = {"new": "ts DESC", "old": "ts", "conf": "conf DESC", "low": "conf", "com": "com, ts DESC"}


def matching(s, p):
    """SQL for the detections a filter on the review page matches."""
    status = p.get("status") or "ok"
    merged = p.get("merged") == "1"
    w, a = s.where(dedupe=merged)
    if status == "removed":
        w = w.replace("status='ok'", "status='removed'")
    elif status in ("confirmed", "retagged"):
        w += " AND tag=?"
        a.append(status)
    elif status == "untouched":
        w += " AND tag=''"
    if p.get("text"):
        w += " AND (com LIKE ? OR sci LIKE ?)"
        a += [f"%{p['text']}%"] * 2
    if p.get("max_conf"):
        w += " AND conf <= ?"
        a.append(float(p["max_conf"]))
    if p.get("hours"):
        lo, hi = (int(x) for x in p["hours"].split("-"))
        w += " AND hour BETWEEN ? AND ?" if lo <= hi else " AND (hour >= ? OR hour <= ?)"
        a += [lo, hi]
    return w, a


def matching_ids(s, p):
    w, a = matching(s, p)
    return [r["id"] for r in s.store.q(f"SELECT id FROM detections d WHERE {w}", a)]


def detections(s, p):
    """One page of detections."""
    w, a = matching(s, p)
    size, page = min(int(p.get("size") or 50), 200), max(int(p.get("page") or 0), 0)
    total = s.store.one(f"SELECT COUNT(*) AS n FROM detections d WHERE {w}", a)["n"]
    rows = s.store.q(f"SELECT id, node_id, date, time, sci, com, conf, raw_sci, raw_com, status, tag, on_node, archived, file_name, "
                     f"event_id, (SELECT COUNT(*) FROM detections e WHERE e.event_id=d.event_id AND e.status='ok') AS heard_by "
                     f"FROM detections d WHERE {w} ORDER BY {SORTS.get(p.get('sort'), 'ts DESC')} LIMIT ? OFFSET ?", [*a, size, page * size])
    fixes = {}
    if rows:
        for c in s.store.q(f"SELECT * FROM corrections WHERE det_id IN ({','.join(str(r['id']) for r in rows)}) "
                           "AND state NOT IN ('undone','replaced') ORDER BY id"):
            c.pop("orig")
            fixes[c["det_id"]] = c
    for r in rows:
        r["fix"] = fixes.get(r["id"])
    return {"total": total, "page": page, "size": size, "rows": rows}


def suggest(store, det_id, n=6):
    """What this detection might really be: what else was calling at that moment, and look-alikes that are common here."""
    d = store.one("SELECT * FROM detections WHERE id=?", (det_id,))
    if not d:
        raise Problem("That detection isn't there any more.")
    mine, score, names, why = taxa.find(d["sci"], d["com"]), Counter(), {}, {}
    for r in store.q("SELECT sci, com, COUNT(*) AS n, MIN(ABS(ts-?)) AS gap FROM detections WHERE ts BETWEEN ? AND ? AND status='ok' "
                     "AND sci<>? GROUP BY sci", (d["ts"], d["ts"] - 300, d["ts"] + 300, d["sci"])):
        score[r["sci"]] += 3 - r["gap"] / 150 + math.log1p(r["n"]) / 3
        names[r["sci"]], why[r["sci"]] = r["com"], f"heard {r['gap']} s apart" if r["gap"] else "heard at the same moment"
    total = store.one("SELECT COUNT(*) AS n FROM detections WHERE status='ok'")["n"] or 1
    for r in store.q("SELECT sci, com, COUNT(*) AS n FROM detections WHERE status='ok' AND sci<>? GROUP BY sci", (d["sci"],)):
        t = taxa.find(r["sci"], r["com"])
        if mine and t and t["familyScientific"] == mine["familyScientific"]:
            close = d["sci"].split()[0] == r["sci"].split()[0]
            score[r["sci"]] += (2.5 if close else 1.5) + 8 * min(r["n"] / total, .1)
            names[r["sci"]] = r["com"]
            why[r["sci"]] = (why[r["sci"]] + ", " if r["sci"] in why else "") + "same " + ("genus" if close else "family") + f", heard here {r['n']:,}×"
    for r in store.q("SELECT to_sci AS sci, to_com AS com, COUNT(*) AS n FROM corrections WHERE from_sci=? AND action='retag' "
                     "AND state NOT IN ('undone','replaced','undo') GROUP BY to_sci", (d["sci"],)):
        score[r["sci"]] += 4 + math.log1p(r["n"])
        names[r["sci"]], why[r["sci"]] = r["com"], f"you changed {d['com']} to this {r['n']}× before"
    return [{"sci": k, "com": names[k], "why": why[k]} for k, _ in score.most_common(n)]
