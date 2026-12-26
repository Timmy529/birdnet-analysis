"""What to expect in the next two weeks, worked out from this site's own history.

No black box: the chance of hearing a bird is a blend of how regularly it was heard lately and how
regularly it was heard at this time of year before; the activity forecast is a smoothed level moved
along last year's seasonal curve. Both are tested against the days already past, and the page shows
how they did next to a simple guess.
"""
import datetime as dt
import math
from collections import defaultdict

from . import area
from .analysis import day, iso, quantile, safe_date

HALF_LIFE = 10
WINDOW = 60


def _history(s):
    """(listening days up to yesterday, {sci: {date: count}}, names). Today isn't over, so it is left out."""
    today = iso(s.now.date())
    days = [d for d in s.listening_days(period=False) if d < today]
    counts, names = defaultdict(dict), {}
    for r in s.q("sci, com, date, COUNT(*) AS n", "AND date < ? GROUP BY sci, date", [today], period=False):
        counts[r["sci"]][r["date"]] = r["n"]
        names[r["sci"]] = r["com"]
    return days, counts, names


def _doys(days):
    """Day of the year -> listening days, to look up 'this time of year'."""
    out = defaultdict(list)
    for d in days:
        out[min(day(d).timetuple().tm_yday, 365)].append(d)
    return out


def _around(doys, target, before, half=7):
    """Listening days within a week of the target's date in earlier years."""
    mid = min(target.timetuple().tm_yday, 365)
    limit = iso(before - dt.timedelta(days=60))
    return [d for k in range(-half, half + 1) for d in doys.get((mid + k - 1) % 365 + 1, ()) if d < limit]


def chance(present, days, doys, target, ref, month=None):
    """Chance that a species is heard on `target`, knowing the days before `ref`."""
    recent = [d for d in days if iso(ref - dt.timedelta(days=WINDOW)) <= d < iso(ref)]
    w = p = 0.0
    for d in recent:
        k = 0.5 ** ((ref - day(d)).days / HALF_LIFE)
        w += k
        p += k * (d in present)
    lately = (p + 0.1) / (w + 1.0)
    h = (target - ref).days + 1
    same = _around(doys, target, ref)
    if same:
        season = (sum(d in present for d in same) + 0.2) / (len(same) + 1.0)
        trust = len(same) / (len(same) + 10) * (0.25 + 0.6 * h / (h + 10))
        lately = lately * (1 - trust) + season * trust
    elif month and max(month):                               # no earlier year here: lean on the area's calendar a little
        now, then = month[ref.month - 1], month[target.month - 1]
        if now > 0:
            lately *= min(1.5, max(0.4, (then / now) ** 0.5))
    return min(max(lately, 0.0), 0.995)


def birds(s, horizon=14, n=60):
    """Per species: the chance for each of the coming days, and for the week."""
    days, counts, names = _history(s)
    if len(days) < 7:
        return {"need": 7 - len(days), "rows": [], "dates": []}
    ref = s.now.date()
    doys = _doys(days)
    dates = [ref + dt.timedelta(days=i) for i in range(1, horizon + 1)]
    # a bird counts as a candidate when it was heard lately, or around these dates in earlier years
    near = {d for t in dates for d in _around(doys, t, ref)}
    fresh = iso(ref - dt.timedelta(days=WINDOW))
    rows = []
    for sci, c in counts.items():
        if not any(d >= fresh for d in c) and not near & c.keys():
            continue
        m = area.month_share(s.store, sci)
        p = [chance(c.keys(), days, doys, t, ref, m) for t in dates]
        week = p[:7]
        # days in a row aren't independent (a bird that stays away stays away), so this is held back a little
        any_week = 1 - math.prod(1 - x for x in week) ** 0.6
        last = max(c)
        gone = (ref - day(last)).days
        old = [d for d in c if d < iso(ref - dt.timedelta(days=60))]
        rows.append({"sci": sci, "com": names[sci], "p": [round(x, 3) for x in p], "week": round(any_week, 3), "last": last,
                     "away": gone, "returning": gone > 21 and bool(old) and bool(near & c.keys())})
    rows.sort(key=lambda r: -r["week"])
    return {"dates": [iso(d) for d in dates], "rows": rows[:n], "returning": [r for r in rows if r["returning"]][:12],
            "history": len(days), "years": len({d[:4] for d in days}), "check": check_birds(days, counts)}


def check_birds(days, counts, tests=21):
    """Forecast days that already happened. Brier score: 0 is perfect, lower is better."""
    if len(days) < 21:
        return None
    doys, ours, plain, n = _doys(days), 0.0, 0.0, 0
    tried = days[-tests:]
    bins = [[0, 0.0, 0] for _ in range(5)]
    for d in tried:
        t = day(d)
        ref = t - dt.timedelta(days=2)                       # as it would have been three days ahead
        past = [x for x in days if x < iso(ref)]
        if len(past) < 7:
            continue
        for c in counts.values():
            before = sum(x in c for x in past)
            if not before:
                continue
            hit = d in c
            p = chance(c.keys() & set(past), past, doys, t, ref)
            ours += (p - hit) ** 2
            plain += (before / len(past) - hit) ** 2
            n += 1
            b = bins[min(4, int(p * 5))]
            b[0] += 1
            b[1] += p
            b[2] += hit
    if not n:
        return None
    return {"brier": ours / n, "plain": plain / n, "days": len(tried), "n": n,
            "bins": [{"said": b[1] / b[0], "was": b[2] / b[0], "n": b[0]} for b in bins if b[0]]}


def _level(y, a=0.3):
    lv = y[0]
    for v in y[1:]:
        lv += a * (v - lv)
    return lv


def _season(logs, days, doys, target, ref):
    """How much more (log) this time of year brings than now, going by earlier years."""
    then, now = _around(doys, target, ref, 5), _around(doys, ref, ref, 5)
    if len(then) < 5 or len(now) < 5:
        return 0.0
    return 0.7 * (sum(logs[d] for d in then) / len(then) - sum(logs[d] for d in now) / len(now))


def activity(s, horizon=14):
    """Detections per day: the last eight weeks, and the next two with a range that held 80% of the time in tests."""
    days, counts, _ = _history(s)
    if len(days) < 14:
        return {"need": 14 - len(days)}
    total = defaultdict(int)
    for c in counts.values():
        for d, n in c.items():
            total[d] += n
    logs = {d: math.log1p(total[d]) for d in days}
    doys = _doys(days)

    def guess(past, ref, h):
        lv = _level([logs[d] for d in past[-60:]])
        return lv + _season(logs, days, doys, ref + dt.timedelta(days=h), ref)
    errors, ours, plain, n = defaultdict(list), 0.0, 0.0, 0
    known = set(days)
    for i in range(max(10, len(days) - 60), len(days)):      # every past day as if it were today
        ref, past = day(days[i - 1]), days[:i]
        for h in range(1, horizon + 1):
            t = iso(ref + dt.timedelta(days=h))
            if t in known:
                g = guess(past, ref, h)
                errors[(h - 1) // 5].append(logs[t] - g)
                week = past[-7:]
                ours += abs(math.expm1(g) - total[t])
                plain += abs(sum(total[d] for d in week) / len(week) - total[t])
                n += 1
    ref = day(days[-1])
    lead = (s.now.date() - ref).days                         # the last whole day may be a while ago
    out = []
    for h in range(1, horizon + 1):
        e = sorted(errors[min((h - 1) // 5, 2)] or [x for v in errors.values() for x in v]) or [-0.5, 0.5]
        g = guess(days, ref, h + lead)
        out.append({"date": iso(s.now.date() + dt.timedelta(days=h)), "mid": max(0, math.expm1(g + quantile(e, .5) * .5)),
                    "low": max(0, math.expm1(g + quantile(e, .1))), "high": math.expm1(g + quantile(e, .9))})
    return {"past": [{"date": d, "n": total[d]} for d in days[-56:]], "next": out, "seasonal": len({d[:4] for d in days}) > 1,
            "check": {"error": ours / n, "plain": plain / n, "n": n} if n else None}


def arrivals(s, ahead=45):
    """Birds that turned up around now in earlier years and aren't here yet, with their usual date."""
    days, counts, names = _history(s)
    ref = s.now.date()
    listened = {y: sorted(d for d in days if d[:4] == str(y)) for y in {int(d[:4]) for d in days}}
    out = []
    for sci, c in counts.items():
        if any(d >= iso(ref - dt.timedelta(days=21)) for d in c):
            continue
        dates = []
        for y in listened:
            if y >= ref.year:
                continue
            for start in sorted(d for d in c if d[:4] == str(y)):
                # an arrival: heard after at least 30 days of listening without it
                prior = iso(day(start) - dt.timedelta(days=45))
                quiet = [d for d in days if prior <= d < start]
                # that then stayed: a lone detection is a stray or a mix-up, not a season
                until = iso(day(start) + dt.timedelta(days=30))
                if len(quiet) >= 30 and not any(d in c for d in quiet) and sum(start <= d <= until for d in c) >= 4:
                    dates.append(start)
        for d in dates:
            when = safe_date(ref.year, int(d[5:7]), int(d[8:]))
            when = when if when >= ref - dt.timedelta(days=7) else safe_date(ref.year + 1, int(d[5:7]), int(d[8:]))
            if (when - ref).days <= ahead:
                out.append({"sci": sci, "com": names[sci], "expected": iso(when), "before": d, "in": (when - ref).days})
                break
    return sorted(out, key=lambda r: r["expected"])
