"""How rare is this bird here, and how sure are we that it was one?

Two separate numbers, because with sound recognition the rarest birds are also the likeliest mistakes:
  rarity   0-100  how unusual the species is, for the area and for this site
  evidence 0-100  how well the detections back it up
Rare with strong evidence is a find. Rare with weak evidence is something to listen to first.
"""
import datetime as dt
import math

from . import area, nearby as around, taxa
from .analysis import first_dates, iso

ABA = {"1": 0.0, "2": 0.35, "3": 0.7, "4": 0.9, "5": 1.0, "6": 1.0}
TIERS = ((80, "Exceptional"), (60, "Rare"), (40, "Scarce"), (20, "Uncommon"), (0, "Common"))


def tier(score):
    return next(name for floor, name in TIERS if score >= floor)


def home_state(store):
    """The state set in Settings, or the one the first node with a location is in."""
    chosen = store.settings()["state"]
    if chosen:
        return chosen
    n = store.one("SELECT lat, lon FROM nodes WHERE lat IS NOT NULL ORDER BY id LIMIT 1")
    return store.memo(("state", n["lat"], n["lon"]), lambda: taxa.state_at(n["lat"], n["lon"])) if n else ""


def scores(s):
    """Every species in the scope with its rarity, evidence and the reasons for both."""
    store = s.store
    state = home_state(store)
    listening = len(s.listening_days(period=False)) or 1
    nearby = area.nearby_counts(store)
    rows = s.q("sci, com, COUNT(*) AS n, COUNT(DISTINCT date) AS days, MAX(conf) AS best, AVG(conf) AS conf, MIN(date) AS first, "
               "MAX(date) AS last, SUM(tag IN ('confirmed','retagged')) AS checked", "GROUP BY sci", period=False)
    nodes = {r["sci"]: r["n"] for r in s.q("sci, COUNT(DISTINCT node_id) AS n", "GROUP BY sci", period=False, dedupe=False)}
    inside = {r["sci"]: r for r in s.q("sci, COUNT(*) AS n, MAX(date) AS last", "GROUP BY sci")} if s.kind != "all" else None
    month = s.now.month
    lately = around.lately(store)
    recent = iso(s.now.date() - dt.timedelta(days=21))
    out = []
    for r in rows:
        if inside is not None and r["sci"] not in inside:
            continue
        t = taxa.find(r["sci"], r["com"])
        parts, reasons, doubts = [], [], []
        # the area: reports near the nodes if they were fetched, else the state's
        if nearby and r["sci"] in nearby["species"]:
            c = nearby["species"][r["sci"]]
            x = 1 - math.log1p(c) / math.log1p(max(nearby["species"].values()) or 1)
            parts.append((45, x))
            reasons.append(f"{c:,} reports within about {nearby['km']} km" if c else "Never reported nearby")
            if not c:
                doubts.append("never reported near here")
        else:
            x = taxa.state_scarcity(t, state) if state else None
            if x is not None:
                parts.append((45, x))
                c = taxa.state_count(t, state)
                where = taxa.STATES[state]
                if not t:
                    reasons.append("Not on the North American bird list")
                    doubts.append("not a North American bird")
                elif not c:
                    reasons.append(f"No iNaturalist records in {where}")
                    doubts.append(f"no records in {where}")
                else:
                    reasons.append(f"{c:,} iNaturalist records in {where}")
        # this site: how many of the days it was heard
        local = 1 - math.log1p(r["days"]) / math.log1p(listening)
        parts.append((30 * min(1, listening / 60), local))
        reasons.append(f"Heard on {r['days']:,} of {listening:,} days here")
        if t and t["abaCode"]:
            parts.append((15, ABA.get(t["abaCode"], 0)))
            if t["abaCode"] > "2":
                reasons.append(f"ABA code {t['abaCode']}")
        season = area.month_share(store, r["sci"])
        if season:
            m = int(r["last"][5:7]) if inside is None else int(inside[r["sci"]]["last"][5:7])
            parts.append((15, 1 - season[m - 1] / (max(season) or 1)))
            if season[m - 1] < 0.05 * max(season):
                reasons.append("Hardly reported here in that month")
                doubts.append("out of season for the area")
        weight = sum(w for w, _ in parts)
        rare = round(100 * sum(w * v for w, v in parts) / weight) if weight else 0
        many = nodes.get(r["sci"], 1)
        proof = (50 * max(0, min(1, (r["best"] - 0.65) / 0.33)) + 25 * min(1, math.log2(1 + r["n"]) / 5)
                 + 15 * min(1, r["days"] / 5) + (10 if many > 1 else 0))
        witness = r["last"] >= recent and lately.get(taxa.key(r["sci"], r["com"]))
        if witness:
            proof += 15
            reasons.insert(0, f"Also reported within about 50 km lately ({witness})")
        if r["n"] == 1:
            doubts.append("a single detection")
        if r["best"] < 0.8:
            doubts.append(f"never above {r['best'] * 100:.0f}% confidence")
        if r["checked"]:
            proof, doubts = 100, []
        proof = round(min(proof, 100))
        verdict = ("Confirmed by you" if r["checked"] else "Everyday bird" if rare < 20 else "Uncommon" if rare < 40 else "Looks like a real find" if proof >= 60
                   else "Listen before you count it")
        out.append(dict(r, rarity=rare, tier=tier(rare), evidence=proof, reasons=reasons, doubts=doubts, verdict=verdict,
                        in_period=inside[r["sci"]]["n"] if inside is not None else r["n"], aba=t["abaCode"] if t else "",
                        suspicion=round(rare * (100 - proof) / 100)))
    out.sort(key=lambda r: (-r["rarity"], -r["evidence"]))
    basis = (f"reports within about {nearby['km']} km (GBIF)" if nearby else f"iNaturalist records in {taxa.STATES[state]}" if state
             else "this site only: set your state in Settings, or give a node its location, for a better score")
    return {"rows": out, "basis": basis, "state": state, "listening": listening, "month": month}


def review(s, n=40):
    """The detections most worth a listen: unusual species with little behind them, weakest first."""
    ranked = [r for r in scores(s)["rows"] if not r["checked"] and r["suspicion"] >= 15]
    ranked.sort(key=lambda r: -r["suspicion"])
    out = []
    for r in ranked[:n]:
        s.sci = r["sci"]
        best = s.q("id, node_id, date, time, conf, file_name, on_node", "AND tag='' ORDER BY conf DESC LIMIT 3", dedupe=False)
        if best:
            out.append(dict(r, clips=best))
    s.sci = None
    return out


def missing_birds(s, n=24):
    """Common birds of the state that this site hasn't recorded."""
    state = home_state(s.store)
    if not state:
        return {"state": "", "rows": []}
    have = {(t or {}).get("key") for t in (taxa.find(r["sci"], r["com"]) for r in first_dates(s))}
    rows = [{"sci": t["scientific"], "com": t["common"], "count": c, "family": t["familyCommon"]}
            for t, c in taxa.state_birds(state, 200) if t["key"] not in have]
    return {"state": taxa.STATES[state], "rows": rows[:n], "as_of": iso(s.now.date())}
