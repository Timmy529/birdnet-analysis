"""Reading nodes, unifying them, and writing corrections back."""
import datetime as dt
import sqlite3

from roost import analysis, nodes, work
from tests.helpers import CARDINAL, HAWK, WREN, Case, ago, make_db, pi_rows


class Sync(Case):
    def test_periods_add_up_and_repeat_changes_nothing(self):
        self.web_node("Yard", [(ago(hours=2), WREN, .9), (ago(days=3), WREN, .8), (ago(days=400), HAWK, .75)])
        self.assertEqual(self.sync("day")[0]["added"], 1)
        self.assertEqual(self.sync("week")[0]["added"], 1)
        self.assertEqual(self.sync("all")[0]["added"], 1)
        again = self.sync("all")[0]
        self.assertEqual((again["added"], again["gone"], again["changed"]), (0, 0, 0))

    def test_password(self):
        good, _ = self.web_node("Good", [(ago(hours=2), WREN, .9)], "secret")
        bad, _ = self.web_node("Bad", [(ago(hours=2), WREN, .9)], "secret", given="wrong")
        r = {x["node"]: x for x in self.sync()}
        self.assertTrue(r["Good"]["ok"])
        self.assertFalse(r["Bad"]["ok"])
        self.assertIn("password", str(r["Bad"]).lower())
        self.assertEqual(len(self.ids("Carolina Wren")), 1)

    def test_unreachable_node_does_not_stop_the_others(self):
        self.store.save_node({"name": "Off", "kind": "pi", "url": "http://127.0.0.1:1"})
        self.web_node("On", [(ago(hours=2), WREN, .9)])
        self.assertEqual([x["ok"] for x in self.sync()], [False, True])

    def test_deleted_on_the_node(self):
        _, db = self.web_node("Yard", [(ago(hours=h), WREN, .9) for h in range(1, 8)])
        self.sync()
        con = sqlite3.connect(db)
        con.execute("DELETE FROM detections WHERE rowid=1")
        con.commit()
        con.close()
        self.assertEqual(self.sync()[0]["gone"], 1)
        self.assertEqual(len(self.ids("Carolina Wren")), 6)

    def test_wiped_node_deletes_nothing_here(self):
        _, db = self.web_node("Yard", [(ago(hours=h), WREN, .9) for h in range(1, 30)])
        self.sync()
        make_db(db, [])
        r = self.sync()[0]
        self.assertEqual(r["gone"], 0)
        self.assertTrue(r["note"])
        self.assertEqual(len(self.ids("Carolina Wren")), 29)


class Dedupe(Case):
    def count(self, **p):
        return analysis.overview(analysis.Scope(self.store, {"period": "all", **p}))["n"]

    def test_threshold(self):
        t = ago(hours=5)
        a, _ = self.file_node("A", [(t, WREN, .8), (t, CARDINAL, .9), (t + dt.timedelta(minutes=5), WREN, .8)])
        b, _ = self.file_node("B", [(t + dt.timedelta(seconds=9), WREN, .95), (t + dt.timedelta(minutes=6), WREN, .8)])
        self.sync()
        self.assertEqual(self.count(), 4)                    # the first wren was one bird, 9 seconds apart
        self.assertEqual((self.count(nodes=str(a)), self.count(nodes=str(b))), (3, 2))
        lead = self.store.one("SELECT node_id FROM detections WHERE com='Carolina Wren' AND conf=.95")
        self.assertEqual(lead["node_id"], b)
        for seconds, n in ((0, 5), (5, 5), (60, 3), (15, 4)):
            self.store.set({"dedupe_seconds": seconds})
            self.store.dedupe()
            self.assertEqual(self.count(), n, seconds)

    def test_one_node_is_never_merged_with_itself(self):
        t = ago(hours=5)
        self.file_node("A", [(t + dt.timedelta(seconds=3 * i), WREN, .8) for i in range(5)])
        self.sync()
        self.assertEqual(self.count(), 5)

    def test_clock_correction(self):
        t = ago(hours=5)
        self.file_node("A", [(t, WREN, .8)])
        b, _ = self.file_node("B", [(t - dt.timedelta(seconds=90), WREN, .8)])
        self.sync()
        self.assertEqual(self.count(), 2)
        self.store.save_node({"clock_offset": 90}, b)
        self.store.dedupe()
        self.assertEqual(self.count(), 1)


class Fixing(Case):
    def setUp(self):
        super().setUp()
        self.node, self.db = self.file_node("Yard", [(ago(hours=h), b, .8) for h, b in ((1, WREN), (2, CARDINAL), (3, WREN), (4, CARDINAL))])
        self.before = pi_rows(self.db)
        self.sync()

    def names(self):
        return sorted(r[2] for r in pi_rows(self.db))

    def test_change_write_undo(self):
        r = self.store.correct(self.ids("Carolina Wren")[:1], "retag", *HAWK)
        self.assertEqual(pi_rows(self.db), self.before)      # nothing is written before you say so
        self.sync()
        self.assertEqual(len(self.ids("Cooper's Hawk")), 1)  # and a sync in between doesn't lose it
        self.push()
        self.assertEqual(self.names(), ["Carolina Wren", "Cooper's Hawk", "Northern Cardinal", "Northern Cardinal"])
        clip = nodes.Link(self.store, self.store.node(self.node)).fetch_clip(
            self.store.one("SELECT * FROM detections WHERE com=?", (HAWK[1],)))
        self.assertTrue(clip.stat().st_size)
        self.store.undo(batch=r["batch"])
        self.push()
        self.assertEqual([x[:3] for x in pi_rows(self.db)], [x[:3] for x in self.before])

    def test_declassify_write_undo(self):
        r = self.store.correct(self.ids("Carolina Wren"), "remove", reason="noise")
        self.push()
        self.assertEqual(self.names(), ["Northern Cardinal"] * 2)
        self.assertEqual(self.sync()[0]["added"], 0)
        self.store.undo(batch=r["batch"])
        self.push()
        self.assertEqual(pi_rows(self.db), self.before)

    def test_undo_before_writing_leaves_no_trace(self):
        r = self.store.correct(self.ids("Carolina Wren"), "remove", reason="noise")
        self.store.undo(batch=r["batch"])
        self.assertEqual(work.waiting(self.store), [])
        self.assertEqual(len(self.ids("Carolina Wren")), 2)

    def test_offload(self):
        job = {"text": "", "done": 0, "total": 0}
        self.file_node("Old", [(ago(days=60 + d), WREN, .8) for d in range(6)])
        node = self.store.one("SELECT id FROM nodes WHERE name='Old'")["id"]
        a = work.archive(job, self.store, node, ago(days=70).strftime("%Y-%m-%d"), ago(days=50).strftime("%Y-%m-%d"))
        self.assertEqual((a["rows"], a["clips"]), (6, 6))
        saved = self.store.one("SELECT path FROM archives WHERE id=?", (a["archive"],))["path"]
        self.assertEqual(len(pi_rows(saved)), 6)
        # one clip here is damaged: the node's own copy has to stay
        d = self.store.one("SELECT * FROM detections WHERE node_id=? ORDER BY ts LIMIT 1", (node,))
        nodes.Link(self.store, self.store.node(node)).clip_here(d).write_bytes(b"x")
        work.clear(job, self.store, a["archive"], True)
        left = list((self.dir / "Old" / "By_Date").rglob("*.mp3"))
        self.assertEqual([f.name for f in left], [d["file_name"]])
        self.sync()                                          # what was offloaded stays here
        self.assertEqual(len(self.store.q("SELECT id FROM detections WHERE node_id=?", (node,))), 6)
