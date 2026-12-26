"""What is around the site: birds on the move, and birds others report. BirdWeather and eBird are stand-ins here."""
import datetime as dt
import json
import re
import time
import unittest
from unittest import mock

from roost import analysis, nearby, rarity, server
from roost.store import Problem
from tests.helpers import WREN, Case, ago, own

AUTUMN = dt.date(2026, 10, 1)


def picture(species, usual, stations=(200, 500, 600, 300, 150)):
    """species: {sci: five weeks (oldest first) of detections per station and day in the five belts}."""
    weeks = [{"from": "", "to": "", "stations": list(stations),
              "species": {s: [s, [round(r * n * 7) for r, n in zip(w[k], stations)]] for s, w in species.items()}} for k in range(5)][::-1]
    return {"weeks": weeks, "usual": [{"from": f"week {k}", "stations": 600, "species": {s: round(u[k] * 4200) for s, u in usual.items()}}
                                      for k in range(6)]}


class Movement(unittest.TestCase):
    def look(self, weeks, usual, mine=None, today=AUTUMN, **k):
        m = nearby.movement(picture({"Avis nova": weeks}, {"Avis nova": usual}, **k), mine or {}, today)
        return m[0] if m else None

    SOUTHWARD = [[5, 1, 0, 0, 0], [5, 2, 0, 0, 0], [4, 4, 0, 0, 0], [3, 5, .1, 0, 0], [1, 6, .3, 0, 0]]

    def test_on_its_way(self):
        r = self.look(self.SOUTHWARD, [0, .1, 1, 3, 5, 5])
        self.assertEqual((r["state"], r["toward"], r["due"]), ("coming", "south", "week 3"))
        self.assertGreater(r["centre"], 0)

    def test_resident_is_not_moving(self):
        self.assertIsNone(self.look([[3, 4, 5, 4, 3]] * 5, [5] * 6))

    def test_growing_at_the_far_end_is_not_a_shift_backwards(self):
        """Juncos in October: more and more in the far north, so their centre moves north, but they are on the way south."""
        r = self.look([[2, .5, .02, 0, 0], [3, .5, .02, 0, 0], [5, .6, .02, 0, 0], [8, .8, .02, 0, 0], [12, 1, .03, 0, 0]], [0, .03, .1, .5, 3, 6])
        self.assertEqual((r["state"], r["toward"]), ("coming", "south"))

    def test_against_the_season_is_ignored(self):
        self.assertIsNone(self.look([w[::-1] for w in self.SOUTHWARD], [0, 0, 0, 0, 0, 0]))
        self.assertEqual(self.look([w[::-1] for w in self.SOUTHWARD], [0, .1, 1, 3, 5, 5], today=dt.date(2026, 4, 20))["toward"], "north")

    def test_quiet_between_the_seasons(self):
        for day in ((2026, 12, 20), (2027, 1, 5), (2026, 6, 25)):
            self.assertIsNone(self.look(self.SOUTHWARD, [0, .1, 1, 3, 5, 5], today=dt.date(*day)))
        self.assertEqual([nearby.season(dt.date(2026, m, 20)) for m in (1, 5, 6, 7, 11, 12)], [1, 1, 0, -1, -1, 0])

    def test_already_past(self):
        """More to come by last year's calendar, but hardly any are left on the side they come from."""
        past = [[2, 2, 2, 1, 0], [1, 2, 2, 2, 0], [.5, 1, 2, 3, 1], [.2, .5, 2, 4, 2], [0, .3, 2, 5, 3]]
        self.assertNotEqual(self.look(past, [2, 2, 2, 2, 4, 5])["state"], "coming")

    def test_here_and_leaving(self):
        through = [[1, 5, 5, 0, 0], [0, 3, 6, 1, 0], [0, 1, 5, 3, 0], [0, 0, 2, 5, 1], [0, 0, .5, 4, 3]]
        heard = {"Avis nova": {"sci": "Avis nova", "com": "New bird", "last": "2026-09-28"}}
        self.assertEqual(self.look(through, [1, .4, .1, 0, 0, 0], heard)["state"], "leaving")
        self.assertEqual(self.look(through, [1, .4, .1, 0, 0, 0])["state"], "gone")
        self.assertEqual(self.look(self.SOUTHWARD, [0, .1, 1, 3, 5, 5], heard)["state"], "here")

    def test_too_few_stations(self):
        self.assertIsNone(nearby.movement(picture({"Avis nova": self.SOUTHWARD}, {"Avis nova": [1] * 6}, stations=(3, 2, 4, 0, 0)), {}, AUTUMN))


class Around(Case):
    def setUp(self):
        super().setUp()
        self.node, _ = self.file_node("Yard", [(ago(hours=2), WREN, .9), (ago(hours=3), ("Spizella pusilla", "Field Sparrow"), .72)])
        self.store.save_node({"lat": 40.123456, "lon": -83.654321}, self.node)
        self.sync()
        self.asked = []

    def birdweather(self, req, who):
        body = (req.data or b"").decode()
        self.asked.append(req.full_url + body)
        if who == "eBird":
            self.assertEqual(req.get_header("X-ebirdapitoken"), "abc123def456")
            return [{"speciesCode": "snoowl1", "comName": "Snowy Owl", "sciName": "Bubo scandiacus", "locId": "L1", "locName": "Old <b>airfield</b>",
                     "obsDt": "2026-12-20 08:14", "lat": 40.4, "lng": -83.6, "obsValid": True, "obsReviewed": True, "locationPrivate": False},
                    {"speciesCode": "x", "comName": "gull sp.", "sciName": "Larinae sp.", "locId": "L1", "obsDt": "2026-12-20 08:14", "lat": 40.4, "lng": -83.6},
                    {"speciesCode": "snoowl1", "comName": "Snowy Owl", "sciName": "Bubo scandiacus", "locId": "L2", "locName": "A home",
                     "obsDt": "2026-12-21 08:14", "lat": 40.2, "lng": -83.6, "locationPrivate": True}]
        q = json.loads(body)["query"]
        self.assertLessEqual(q.count("detections(first"), 3)            # BirdWeather's own limit
        out = {}
        for name, kind in re.findall(r"(\w+):(topSpecies|counts|detections)\(", q):
            sp = [{"count": 900, "species": {"id": "7", "scientificName": "Megaceryle alcyon", "commonName": "Belted Kingfisher"}},
                  {"count": 50, "species": {"id": "8", "scientificName": "Spizella pusilla", "commonName": "Field Sparrow"}}]
            out[name] = (sp if kind == "topSpecies" else {"stations": 40} if kind == "counts" else
                         {"nodes": [{"timestamp": "2026-12-20T08:00:00-05:00", "coords": {"lat": 40.1, "lon": -83.5}, "station": {"id": str(i)}} for i in range(3)]})
        return {"data": out}

    def refresh(self):
        with mock.patch.object(nearby, "_open", self.birdweather):
            return nearby.refresh({"done": 0, "total": 0, "text": ""}, self.store)

    def test_what_others_report(self):
        self.store.set({"ebird_key": "abc123def456"})
        before = {r["com"]: r["evidence"] for r in rarity.scores(analysis.Scope(self.store))["rows"]}
        self.refresh()
        a = nearby.around(analysis.Scope(self.store))
        self.assertEqual({r["com"] for r in a["close"]}, {"Belted Kingfisher", "Snowy Owl"})      # the sparrow was heard here as well
        fisher = next(r for r in a["close"] if r["com"] == "Belted Kingfisher")
        self.assertEqual(nearby.close_by({"close": {"species": {"Corvus brachyrhynchos": {"com": "American Crow", "n": 900, "before": 800}}}}, {}, AUTUMN, "")[0]["sure"], None)
        self.assertEqual((fisher["at"], fisher["way"], fisher["sure"]), (3, "east", True))
        owl = a["notable"][0]
        self.assertEqual((owl["places"], owl["spot"], owl["checked"], len(a["notable"])), (2, "", True, 1))    # a private place isn't named
        after = {r["com"]: r["evidence"] for r in rarity.scores(analysis.Scope(self.store))["rows"]}
        self.assertEqual(after["Field Sparrow"], before["Field Sparrow"] + 15)
        self.assertEqual(after["Carolina Wren"], before["Carolina Wren"])

    def test_only_a_rough_place_is_sent(self):
        self.store.set({"ebird_key": "abc123def456"})
        self.refresh()
        text = "".join(self.asked)
        self.assertNotRegex(text, r"40\.12|83\.65")
        for n in re.findall(r"(?:lat|lon|lng)[:=](-?[\d.]+)", text):
            self.assertRegex(n, r"^-?\d+(\.\d)?$")

    def test_without_a_key_ebird_is_not_asked(self):
        self.refresh()
        self.assertFalse(any("ebird" in x for x in self.asked))
        self.assertIsNone(nearby._load(self.store)["ebird"])

    def test_trouble_keeps_the_last_answer(self):
        self.refresh()
        with mock.patch.object(nearby, "_open", side_effect=Problem("BirdWeather is busy.")), self.assertRaises(Problem):
            nearby.refresh({"done": 0, "total": 0, "text": ""}, self.store)
        self.assertTrue(nearby.around(analysis.Scope(self.store))["close"])

    def test_background_check_survives_a_hiccup(self):
        self.store.set({"nearby": True})
        jobs, real, calls = mock.Mock(), self.store.settings, []

        def settings():
            calls.append(1)
            if len(calls) == 1:
                raise OSError("unable to open database file")
            return real()
        with mock.patch.object(nearby.time, "sleep", own(time.sleep, mock.Mock(side_effect=[None, None, SystemExit]))), mock.patch.object(self.store, "settings", settings), \
                self.assertLogs("roost", "ERROR"), self.assertRaises(SystemExit):
            nearby.keep_fresh(self.store, jobs)
        jobs.start.assert_called_once()

    def test_the_key_stays_here(self):
        app = server.App(self.store)
        self.assertTrue(app.post("settings", {"ebird_key": " abc123def456\n"})["settings"]["has_ebird_key"])
        self.assertEqual(self.store.settings()["ebird_key"], "abc123def456")
        self.assertNotIn("abc123def456", json.dumps([app.boot(), app.post("settings", {"clock24": True})]))
        with self.assertRaises(Problem):
            app.post("settings", {"ebird_key": "two\r\nlines"})

    def test_distance(self):
        km, way = nearby.distance(40, -83, 41, -83)
        self.assertEqual((round(km), way), (111, "north"))
        self.assertEqual(nearby.distance(40, -83, 40, -84)[1], "west")
