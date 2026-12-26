"""What is known about a species without the internet: order, family, ABA code, how often it is reported
in each US state and Canadian province, and a description. The files come from Fieldmark."""
import csv
import functools
import json
import math
import pathlib
import struct
import zlib

HERE = pathlib.Path(__file__).resolve().parent / "data"
STATES = dict(x.split(":") for x in (
    "AL:Alabama,AK:Alaska,AZ:Arizona,AR:Arkansas,CA:California,CO:Colorado,CT:Connecticut,DE:Delaware,"
    "DC:District of Columbia,FL:Florida,GA:Georgia,HI:Hawaii,ID:Idaho,IL:Illinois,IN:Indiana,IA:Iowa,KS:Kansas,"
    "KY:Kentucky,LA:Louisiana,ME:Maine,MD:Maryland,MA:Massachusetts,MI:Michigan,MN:Minnesota,MS:Mississippi,MO:Missouri,"
    "MT:Montana,NE:Nebraska,NV:Nevada,NH:New Hampshire,NJ:New Jersey,NM:New Mexico,NY:New York,NC:North Carolina,"
    "ND:North Dakota,OH:Ohio,OK:Oklahoma,OR:Oregon,PA:Pennsylvania,RI:Rhode Island,SC:South Carolina,SD:South Dakota,"
    "TN:Tennessee,TX:Texas,UT:Utah,VT:Vermont,VA:Virginia,WA:Washington,WV:West Virginia,WI:Wisconsin,WY:Wyoming,"
    "AB:Alberta,BC:British Columbia,MB:Manitoba,NB:New Brunswick,NL:Newfoundland and Labrador,NS:Nova Scotia,"
    "NT:Northwest Territories,NU:Nunavut,ON:Ontario,PE:Prince Edward Island,QC:Quebec,SK:Saskatchewan,YT:Yukon").split(","))

# BirdNET's names from before recent splits and moves -> the name in taxonomy.tsv
MOVED = {"Tyto alba": "Tyto furcata", "Bubulcus ibis": "Ardea ibis", "Ardea alba": "Ardea egretta",
         "Accipiter gentilis": "Astur atricapillus", "Larus argentatus": "Larus smithsonianus",
         "Setophaga petechia": "Setophaga aestiva", "Numenius phaeopus": "Numenius hudsonicus",
         "Porphyrio martinicus": "Porphyrio martinica"}


@functools.lru_cache(1)
def table():
    with open(HERE / "taxonomy.tsv", encoding="utf-8") as f:
        rows = list(csv.DictReader(f, delimiter="\t"))
    with open(HERE / "extra.tsv", encoding="utf-8") as f:
        extra = {p[0]: p[1:] for p in (x.rstrip("\n").split("\t") for x in f)}
    for i, r in enumerate(rows):
        r["index"] = i
        r["ebird"], r["inat"], r["wiki"] = (extra.get(r["key"], []) + ["", "", ""])[:3]
    species = [r for r in rows if r["kind"] == "S"]
    by_sci = {r["scientific"]: r for r in species}
    by_com = {r["common"].lower(): r for r in species}
    alias = {}
    for r in species:
        for a in filter(None, r["aliases"].split("|")):
            alias.setdefault(a.lower(), r)
    return rows, by_sci, by_com, alias


@functools.lru_cache(4096)
def find(sci, com=""):
    """The taxonomy row of a BirdNET species, or None (not a North American bird, or not a bird)."""
    _, by_sci, by_com, alias = table()
    low = (com or "").lower()
    return (by_sci.get(sci) or by_sci.get(MOVED.get(sci, "")) or by_com.get(low) or alias.get(sci.lower()) or alias.get(low))


def key(sci, com=""):
    """The same for one species whatever a source calls it (BirdNET, eBird and BirdWeather split some differently)."""
    t = find(sci, com)
    return t["key"] if t else sci


@functools.lru_cache(1)
def regions():
    with open(HERE / "regions.tsv", encoding="utf-8") as f:
        return {x[:2]: dict(tuple(map(int, p.split(":"))) for p in x.rstrip("\n")[3:].split(",") if p) for x in f if x[2] == "\t"}


def state_scarcity(taxon, state):
    """0 = the most reported bird of the state, 1 = never reported there. None without a state."""
    counts = regions().get(state)
    if not counts:
        return None
    n = counts.get(taxon["index"], 0) if taxon else 0
    return 1 - math.log1p(n) / math.log1p(max(counts.values()))


def state_count(taxon, state):
    return regions().get(state, {}).get(taxon["index"], 0) if taxon else 0


def state_birds(state, n=400):
    rows = table()[0]
    top = sorted(regions().get(state, {}).items(), key=lambda kv: -kv[1])[:n]
    return [(rows[i], c) for i, c in top if rows[i]["kind"] == "S"]


@functools.lru_cache(1)
def outlines():
    b, i, out = (HERE / "outlines.bin").read_bytes(), 10, []
    scale, count = struct.unpack(">IH", b[4:10])

    def varint(i):
        n = shift = 0
        while True:
            c = b[i]
            i += 1
            n |= (c & 127) << shift
            if c < 128:
                return n, i
            shift += 7
    for _ in range(count):
        code = b[i + 1:i + 3].decode()
        i += 4 + b[i + 3]
        a = struct.unpack(">iiiiH", b[i:i + 18])
        i += 18
        rings = []
        for _ in range(a[4]):
            n, i = varint(i)
            ring, lat, lon = [], 0, 0
            for _ in range(n):
                y, i = varint(i)
                x, i = varint(i)
                lat += (y >> 1) ^ -(y & 1)
                lon += (x >> 1) ^ -(x & 1)
                ring.append((lat, lon))
            rings.append(ring)
        out.append((code, a[:4], rings))
    return scale, out


def state_at(lat, lon):
    """The state or province a place is in ('' when outside)."""
    if lat is None or lon is None:
        return ""
    scale, shapes = outlines()
    y, x = lat * scale, lon * scale
    for code, (y0, x0, y1, x1), rings in shapes:
        if not (y0 <= y <= y1 and x0 <= x <= x1):
            continue
        inside = False
        for ring in rings:
            j = len(ring) - 1
            for k, (yi, xi) in enumerate(ring):
                yj, xj = ring[j]
                if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
                    inside = not inside
                j = k
        if inside:
            return code
    return ""


@functools.lru_cache(1)
def _wiki():
    b = (HERE / "wiki.fmw").read_bytes()
    count, block, blobs = struct.unpack(">III", b[4:16])
    return b, block, [struct.unpack(">II", b[16 + 8 * i:24 + 8 * i]) for i in range(blobs)]


@functools.lru_cache(32)
def _wiki_block(i):
    b, _, where = _wiki()
    off, n = where[i]
    return json.loads(zlib.decompress(b[off:off + n]))


def about(taxon):
    """Description from Wikipedia (CC BY-SA), bundled: {title, url, text, sections, facts}."""
    if not taxon:
        return None
    _, block, where = _wiki()
    i = taxon["index"]
    e = _wiki_block(i // block)[i % block] if i // block < len(where) else None
    return {"title": e["t"], "url": e["u"], "text": e["a"], "sections": e["s"], "facts": e["f"]} if e else None
