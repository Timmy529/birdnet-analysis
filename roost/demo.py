"""Made-up birds, so Roost can be tried (and tested) without a Pi: two nodes with a year and a half of detections."""
import datetime as dt
import math
import random
import sqlite3
import struct
import wave

from . import area, nearby, pi_helper, taxa

# scientific, common, birds per day in season, hours it is active, season (first, last day of the year), usual confidence
BIRDS = [
    ("Cardinalis cardinalis", "Northern Cardinal", 60, (6, 9, 18), None, .88), ("Cyanocitta cristata", "Blue Jay", 38, (8, 13, 17), None, .87),
    ("Poecile carolinensis", "Carolina Chickadee", 34, (8, 12, 16), None, .85), ("Baeolophus bicolor", "Tufted Titmouse", 28, (7, 10, 15), None, .86),
    ("Thryothorus ludovicianus", "Carolina Wren", 44, (6, 8, 17), None, .9), ("Corvus brachyrhynchos", "American Crow", 24, (8, 12, 17), None, .84),
    ("Melanerpes carolinus", "Red-bellied Woodpecker", 15, (8, 11, 16), None, .85), ("Dryobates pubescens", "Downy Woodpecker", 9, (9, 12, 16), None, .8),
    ("Sitta carolinensis", "White-breasted Nuthatch", 14, (8, 11, 15), None, .84), ("Haemorhous mexicanus", "House Finch", 18, (7, 10, 18), None, .8),
    ("Spinus tristis", "American Goldfinch", 16, (9, 12, 17), None, .82), ("Zenaida macroura", "Mourning Dove", 20, (6, 8, 18), None, .83),
    ("Turdus migratorius", "American Robin", 52, (5, 7, 20), (48, 310), .88), ("Passer domesticus", "House Sparrow", 26, (7, 12, 17), None, .79),
    ("Sturnus vulgaris", "European Starling", 12, (8, 13, 18), None, .78), ("Sialia sialis", "Eastern Bluebird", 7, (7, 10, 17), None, .82),
    ("Junco hyemalis", "Dark-eyed Junco", 16, (8, 11, 16), (290, 100), .83), ("Zonotrichia albicollis", "White-throated Sparrow", 14, (7, 10, 17), (280, 125), .86),
    ("Troglodytes aedon", "House Wren", 36, (6, 9, 18), (112, 265), .89), ("Dumetella carolinensis", "Gray Catbird", 20, (6, 10, 19), (120, 275), .84),
    ("Icterus galbula", "Baltimore Oriole", 11, (7, 10, 17), (119, 225), .84), ("Vireo olivaceus", "Red-eyed Vireo", 18, (8, 12, 16), (125, 262), .86),
    ("Passerina cyanea", "Indigo Bunting", 14, (7, 11, 18), (124, 255), .83), ("Contopus virens", "Eastern Wood-Pewee", 13, (6, 11, 19), (130, 260), .87),
    ("Archilochus colubris", "Ruby-throated Hummingbird", 3, (9, 13, 18), (118, 270), .76), ("Chaetura pelagica", "Chimney Swift", 9, (9, 14, 20), (108, 285), .82),
    ("Setophaga coronata", "Yellow-rumped Warbler", 5, (8, 11, 16), (270, 128), .77), ("Regulus satrapa", "Golden-crowned Kinglet", 4, (9, 12, 15), (285, 105), .76),
    ("Strix varia", "Barred Owl", 3, (22, 2, 5), None, .86), ("Megascops asio", "Eastern Screech-Owl", 2, (21, 0, 4), None, .8),
    ("Agelaius phoeniceus", "Red-winged Blackbird", 12, (7, 10, 18), (55, 300), .84), ("Quiscalus quiscula", "Common Grackle", 16, (7, 12, 18), (52, 310), .81),
    ("Branta canadensis", "Canada Goose", 9, (7, 10, 18), None, .85), ("Buteo jamaicensis", "Red-tailed Hawk", 3, (9, 12, 15), None, .79),
    ("Accipiter cooperii", "Cooper's Hawk", .6, (8, 11, 16), None, .75), ("Dryocopus pileatus", "Pileated Woodpecker", 2, (8, 11, 16), None, .84),
    ("Catharus guttatus", "Hermit Thrush", 1.2, (7, 9, 17), (283, 118), .76), ("Setophaga ruticilla", "American Redstart", 2.5, (7, 10, 15), (126, 150), .8),
    ("Catharus ustulatus", "Swainson's Thrush", 1.5, (5, 8, 19), (128, 152), .8), ("Bombycilla cedrorum", "Cedar Waxwing", 5, (9, 12, 16), None, .78),
]
# rare and mostly wrong: BirdNET's kind of mistakes
ODD = [("Asio otus", "Long-eared Owl", 14), ("Coccothraustes vespertinus", "Evening Grosbeak", 5), ("Falco columbarius", "Merlin", 4),
       ("Passerella iliaca", "Fox Sparrow", 6), ("Loxia leucoptera", "White-winged Crossbill", 2), ("Caprimulgus europaeus", "Eurasian Nightjar", 1),
       ("Piranga olivacea", "Scarlet Tanager", 9), ("Cistothorus stellaris", "Sedge Wren", 2)]
NOISE = [("Engine", "Engine", 2), ("Dog", "Dog", 3), ("Siren", "Siren", .4)]


def in_season(season, doy):
    if not season:
        return 1.0
    a, b = season
    x = (doy - a) % 365
    length = (b - a) % 365
    if x > length:
        return 0.0
    return min(1.0, .25 + x / 14, .25 + (length - x) / 18)


def detections(days, now, rnd):
    """(true time in seconds, scientific, common, confidence) for every call, whichever node hears it."""
    start = now.date() - dt.timedelta(days=days)
    for i in range(days + 1):
        date = start + dt.timedelta(days=i)
        doy = date.timetuple().tm_yday
        weather = rnd.choice([.35, .7, 1, 1, 1.1, 1.3])
        spring = 1 + .9 * math.exp(-((doy - 135) / 45) ** 2) - .35 * math.exp(-((min(doy, 365 - doy)) / 40) ** 2)
        base = dt.datetime.combine(date, dt.time())
        for sci, com, rate, peaks, season, sure in BIRDS:
            lam = rate * in_season(season, doy) * weather * spring * .55
            n = max(0, int(rnd.gauss(lam, math.sqrt(lam) + lam * .15) + .5)) if lam > .05 else 0
            for _ in range(n):
                h = rnd.gauss(rnd.choice([peaks[0], peaks[0], peaks[1], peaks[2]]), 1.1) % 24
                yield base + dt.timedelta(hours=h), sci, com, min(.995, max(.65, rnd.gauss(sure, .09)))
        for sci, com, n in NOISE:
            for _ in range(int(rnd.random() * n * 2)):
                yield base + dt.timedelta(hours=rnd.uniform(0, 24)), sci, com, rnd.uniform(.65, .95)
    for sci, com, n in ODD:
        for _ in range(max(1, int(n * days / 500))):
            hours = (0, 24) if sci == "Asio otus" else (7, 18)
            yield (dt.datetime.combine(start + dt.timedelta(days=rnd.randrange(days)), dt.time()) + dt.timedelta(hours=rnd.uniform(*hours)),
                   sci, com, rnd.uniform(.65, .82))


def chirp(path, seed):
    """Two seconds of something birdlike."""
    r, rate = random.Random(seed), 16000
    f0, sweep, beat = r.uniform(2200, 4800), r.uniform(-1500, 1500), r.uniform(2.5, 6)
    phase, out = 0.0, bytearray()
    for i in range(rate * 2):
        t = i / rate
        x = (t * beat) % 1
        phase += 2 * math.pi * (f0 + sweep * x + 200 * math.sin(40 * t)) / rate
        out += struct.pack("<h", int(9000 * math.sin(phase) * max(0, math.sin(math.pi * min(1, x * 1.6))) + r.uniform(-250, 250)))
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setparams((1, 2, rate, 0, "NONE", ""))
        w.writeframes(bytes(out))


def make_node(folder, rows):
    """A folder like a BirdNET-Pi's: birds.db and Extracted/By_Date."""
    folder.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(folder / "birds.db")
    con.executescript("""CREATE TABLE detections (Date DATE, Time TIME, Sci_Name VARCHAR(100) NOT NULL, Com_Name VARCHAR(100) NOT NULL,
        Confidence FLOAT, Lat FLOAT, Lon FLOAT, Cutoff FLOAT, Week INT, Sens FLOAT, Overlap FLOAT, File_Name VARCHAR(100) NOT NULL);
        CREATE INDEX "detections_Date_Time" ON "detections" ("Date" DESC, "Time" DESC);""")
    con.executemany(f"INSERT INTO detections VALUES ({','.join('?' * 12)})", rows)
    con.commit()
    con.close()
    names = {b[0]: (b[0], b[1]) for b in BIRDS + ODD + NOISE}
    names = [*names.values(), *((t["scientific"], t["common"]) for t in taxa.table()[1].values() if t["scientific"] not in names)]
    (folder / "labels.txt").write_text("\n".join(f"{b[0]}_{b[1]}" for b in names) + "\n", encoding="utf-8")


# scientific, common, where its crowd is now (km north of the site; the season decides which side), km it moves a week
MOVERS = [("Sphyrapicus varius", "Yellow-bellied Sapsucker", 380, 130), ("Setophaga palmarum", "Palm Warbler", 250, 170), ("Regulus calendula", "Ruby-crowned Kinglet", 420, 110),
          ("Sayornis phoebe", "Eastern Phoebe", 60, 120), ("Zonotrichia leucophrys", "White-crowned Sparrow", 30, 140), ("Junco hyemalis", "Dark-eyed Junco", 40, 90),
          ("Geothlypis trichas", "Common Yellowthroat", -420, 150)]


def surroundings(store, now, rnd):
    """What BirdWeather and eBird might have said about the neighbourhood."""
    today = now.date()
    side = 1 if today.month >= 7 or today.month == 1 else -1
    mid = [(lo + hi) / 2 * nearby.KM for lo, hi in nearby.BELTS]
    stations = [160, 540, 620, 290, 120]

    def crowd(centre):
        return [int(9 * n * math.exp(-((m - centre) / 260) ** 2) * rnd.uniform(.9, 1.1)) for m, n in zip(mid, stations)]
    weeks, usual = [], []
    for k in range(nearby.WEEKS):
        last = today - dt.timedelta(days=7 * k + 1)
        weeks.append({"from": str(last - dt.timedelta(days=6)), "to": str(last), "stations": stations,
                      "species": {s: [c, crowd(side * (at + k * speed))] for s, c, at, speed in MOVERS}})
    for k in range(-1, nearby.WEEKS):
        usual.append({"from": str(today + dt.timedelta(days=7 * k)), "stations": stations[2],
                      "species": {s: crowd(side * (at - k * speed))[2] for s, c, at, speed in MOVERS}})

    def near(i, n, before, km, way, at):
        return {"id": str(i), "com": "", "n": n, "before": before, "km": km, "way": way, "at": at, "last": str(now - dt.timedelta(hours=5 * i + 3))[:16]}
    close = {"Spizella pusilla": ("Field Sparrow", near(1, 64, 0, 12, "west", 3)), "Asio flammeus": ("Short-eared Owl", near(2, 9, 0, 31, "north", 1)),
             "Falco sparverius": ("American Kestrel", near(3, 41, 38, 8, "southeast", 4)), "Zonotrichia leucophrys": ("White-crowned Sparrow", near(4, 118, 70, 17, "north", 6))}

    def seen(com, days, km, way, spot, places, checked):
        return {"com": com, "last": str(now - dt.timedelta(days=days))[:16], "km": km, "way": way, "spot": spot, "places": places, "checked": checked}
    area.save(store, "around", {"lat": 40.0, "lon": -83.0, "day": str(today), "weeks": weeks, "usual": usual,
              "close": {"stations": 21, "where": "", "from": "", "to": "", "species": {k: dict(v, com=c) for k, (c, v) in close.items()}},
              "ebird": {"notable": {"Bubo scandiacus": seen("Snowy Owl", 2, 38, "north", "Old airfield", 1, True), "Asio flammeus": seen("Short-eared Owl", 1, 29, "north", "Prairie reserve", 3, False)},
                        "recent": {"Falco sparverius": seen("American Kestrel", 1, 6, "southeast", "Mill Road", 9, True), "Megaceryle alcyon": seen("Belted Kingfisher", 3, 4, "east", "Mill Pond", 5, True)}}})
    store.set({"nearby": True})


def fill(store, days=560, light=False, seed=7):
    from . import work
    rnd, now = random.Random(seed), dt.datetime.now().replace(microsecond=0)
    spots = [("Front yard", 1.0, 39.99, -82.98), ("Creek", .62, 39.991, -82.979)]
    rows = [[], []]
    for t, sci, com, conf in detections(days, now, rnd):
        if t > now:
            continue
        owl = "Owl" in com
        for i, (_, ears, lat, lon) in enumerate(spots):
            if i == 1 and (now - t).days > days * .55:       # the second node was added later
                continue
            if i == 0 and 61 < (now - t).days < 66:          # and the first was off for a few days
                continue
            if rnd.random() > (ears if not owl else 1.2 - ears) * (.62 if i == 0 else .5):
                continue
            c = round(min(.9999, max(.65, conf + rnd.gauss(0, .04))), 4)
            u = t + dt.timedelta(seconds=rnd.randint(0, 6))
            d = u.strftime("%Y-%m-%d")
            clock = u.strftime("%H:%M:%S")
            rows[i].append((d, clock, sci, com, c, lat, lon, .65, u.isocalendar()[1], 1.25, 0.0,
                            f"{pi_helper.safe(com)}-{round(c * 100)}-{d}-birdnet-{clock.replace(':', '-')}.wav"))   # Windows
    for i, (name, _, lat, lon) in enumerate(spots):
        folder = store.dir / "demo-nodes" / name.lower().replace(" ", "-")
        mine = sorted(rows[i])
        make_node(folder, mine)
        clips = [] if light else mine[-50:] + [r for r in mine if any(r[2] == o[0] for o in ODD)][-25:]
        for r in clips:
            chirp(folder / "Extracted" / "By_Date" / r[0] / pi_helper.safe(r[3]) / r[11],
                  r[2])
        node = store.save_node({"name": name, "kind": "file", "db_path": str(folder / "birds.db"), "lat": lat, "lon": lon})
        a, b = work.period(store, store.node(node), "all")
        work.sync_node(store, store.node(node), a, b)
    surroundings(store, now, rnd)
