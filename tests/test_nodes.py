"""Reading nodes, unifying them, and writing corrections back."""
import datetime as dt
import sqlite3
import time
from unittest import mock

from roost import analysis, nodes, work
from roost.store import Problem
from tests.helpers import CARDINAL, HAWK, WREN, Case, ago, make_db, own, pi_rows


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

    def test_undoing_a_rename_of_an_archived_bird_leaves_the_node_alone(self):
        r = self.store.correct(self.ids("Carolina Wren")[:1], "retag", *HAWK)
        self.push()
        self.store.run("UPDATE detections SET on_node=0, archived=1")
        before = pi_rows(self.db)
        self.store.undo(batch=r["batch"])
        self.push()
        self.assertEqual((pi_rows(self.db), work.waiting(self.store)), (before, []))

    def test_small_corrections_share_a_backup(self):
        for i in self.ids("Carolina Wren") + self.ids("Northern Cardinal"):
            self.store.correct([i], "remove", reason="noise")
            self.push()
        saved = list((self.dir / "Yard" / "birds.db-backups").glob("*.db"))
        self.assertEqual(len(saved), 1)
        self.assertEqual(pi_rows(saved[0]), self.before)     # from before the first one


class Background(Case):
    """Corrections go to the node by themselves."""

    def run_for(self, jobs, turns):
        clock = [1000.0]

        def sleep(s):
            clock[0] += s
            turns.pop(0)() if turns else self.fail("too long")
        with mock.patch.object(work.time, "sleep", own(time.sleep, sleep)), mock.patch.object(work.time, "time", own(time.time, lambda: clock[0])), \
                self.assertRaises(SystemExit):
            work.auto_push(self.store, jobs)

    @staticmethod
    def stop():
        raise SystemExit

    def test_after_a_pause_and_again_when_the_node_is_away(self):
        self.file_node("Yard", [(ago(hours=h), WREN, .8) for h in range(1, 4)])
        self.sync()
        jobs, nothing = mock.Mock(), lambda: None
        jobs.start.return_value = {}
        fix = lambda k: lambda: self.store.correct(self.ids("Carolina Wren")[:1], "remove", reason="noise")  # noqa: E731
        self.run_for(jobs, [fix(0), nothing, fix(1), nothing, nothing, self.stop])
        jobs.start.assert_not_called()                       # still busy correcting
        self.run_for(jobs, [nothing] * 5 + [self.stop])
        self.assertEqual(jobs.start.call_count, 1)
        self.run_for(jobs, [nothing] * 60 + [self.stop])     # three minutes without an answer: once more, not every time
        self.assertEqual(jobs.start.call_count, 3)

    def test_only_where_it_can_be_undone(self):
        n, _ = self.web_node("Web", [(ago(hours=1), WREN, .8)])
        node = self.store.node(n)
        self.assertFalse(work.writes_itself(self.store, node))
        self.assertTrue(work.writes_itself(self.store, dict(node, ssh_user="pi")))
        self.store.set({"push_mode": "auto"})
        self.assertTrue(work.writes_itself(self.store, node))
        self.store.set({"push_mode": "ask"})
        self.assertFalse(work.writes_itself(self.store, dict(node, ssh_user="pi")))


class Archiving(Case):
    def setUp(self):
        super().setUp()
        self.node, self.db = self.file_node("Old", [(ago(days=60 + d), WREN, .8) for d in range(6)] + [(ago(minutes=1), CARDINAL, .9)])
        self.sync()
        self.span = (ago(days=70).strftime("%Y-%m-%d"), ago(days=50).strftime("%Y-%m-%d"))
        self.job = {"text": "", "done": 0, "total": 0}

    def offload(self, *span, **k):
        return work.offload(self.job, self.store, self.node, *(span or self.span), **k)

    def clips(self):
        return sorted(f.name for f in (self.dir / "Old" / "By_Date").rglob("*.mp3"))

    def saved(self):
        return pi_rows(self.store.one("SELECT path FROM archives")["path"])

    def test_copy_check_clear(self):
        before = pi_rows(self.db)
        r = self.offload()
        self.assertEqual((r["clips"], r["rows"], r["checked"]), (6, 6, 6))
        self.assertEqual(len(pi_rows(self.db)), 1)
        self.assertEqual(len(self.clips()), 1)               # today's
        self.assertEqual(self.saved(), before[:6])
        self.sync()                                          # and it stays here
        rows = self.store.q("SELECT * FROM detections WHERE node_id=? ORDER BY ts", (self.node,))
        self.assertEqual([d["on_node"] for d in rows], [0] * 6 + [1])
        link = nodes.Link(self.store, self.store.node(self.node))
        self.assertTrue(all(link.clip_here(d).is_file() for d in rows[:6]))
        self.assertEqual(pi_rows(next((self.dir / "Old" / "birds.db-backups").glob("before-archive-*.db"))), before)

    def test_a_damaged_copy_is_fetched_again(self):
        work.archive(self.job, self.store, self.node, *self.span)
        d = self.store.one("SELECT * FROM detections WHERE node_id=? ORDER BY ts LIMIT 1", (self.node,))
        here = nodes.Link(self.store, self.store.node(self.node)).clip_here(d)
        good = here.read_bytes()
        here.write_bytes(b"X" + good[1:])                    # the same size, one byte different
        self.assertEqual(self.offload()["clips"], 6)
        self.assertEqual(here.read_bytes(), good)

    def test_nothing_goes_when_one_clip_differs(self):
        real = nodes.Link.fetch_clip

        def broken(link, d, png=False, again=False):
            here = real(link, d, png, again)
            if d["date"] == ago(days=62).strftime("%Y-%m-%d"):
                here.write_bytes(b"X" + here.read_bytes()[1:])
            return here
        rows, clips = pi_rows(self.db), self.clips()
        with mock.patch.object(nodes.Link, "fetch_clip", broken), self.assertRaisesRegex(Problem, "1 clip .*Nothing was cleared"):
            self.offload()
        self.assertEqual((pi_rows(self.db), self.clips()), (rows, clips))

    def test_nothing_goes_when_a_record_differs(self):
        real, rows = work.write_db, pi_rows(self.db)
        with mock.patch.object(work, "write_db", lambda p, r: real(p, [[*x[:5], 12.5, *x[6:]] for x in r])), \
                self.assertRaisesRegex(Problem, "nothing was cleared"):
            self.offload()
        self.assertEqual((pi_rows(self.db), len(self.clips())), (rows, 7))

    def test_nothing_goes_when_a_clip_changes_in_between(self):
        real = nodes.Link.helper

        def helper(link, op, params=None):
            if op == "clear" and not params["rows"]:
                f = next((self.dir / "Old" / "By_Date").rglob("*Wren*.mp3"))
                f.write_bytes(f.read_bytes() + b"more")
            return real(link, op, params)
        with mock.patch.object(nodes.Link, "helper", helper):
            r = self.offload()
        self.assertEqual((r["skipped"]["different"], len(self.clips()), len(pi_rows(self.db))), (1, 2, 2))

    def test_what_stays(self):
        first = self.store.one("SELECT * FROM detections WHERE com='Carolina Wren' ORDER BY ts LIMIT 1")
        (self.dir / "Old" / "disk_check_exclude.txt").write_text("/".join(nodes.Link(self.store, self.store.node(self.node)).clip_parts(first)) + "\n")
        self.store.set({"push_mode": "ask"})
        self.store.correct(self.ids("Carolina Wren")[1:2], "retag", *HAWK)
        moved = next((self.dir / "Old" / "By_Date" / ago(days=60).strftime("%Y-%m-%d")).rglob("*.mp3"))
        (moved.parents[1] / "Elsewhere").mkdir()
        moved.rename(moved.parents[1] / "Elsewhere" / moved.name)
        (self.dir / "Old" / "By_Date" / ago(days=61).strftime("%Y-%m-%d") / "Carolina_Wren").rename(self.dir / "gone")
        r = self.offload()
        self.assertEqual((r["skipped"]["locked"], r["left"]), (1, {"waiting": 1, "odd": 1}))
        self.assertEqual((r["clips"], r["rows"]), (2, 3))    # one had no clip any more, its record goes too
        self.assertEqual(len(pi_rows(self.db)), 4)

    def test_corrections_go_first(self):
        self.store.correct(self.ids("Carolina Wren")[:1], "retag", *HAWK)
        self.assertEqual(self.offload()["rows"], 6)
        self.assertEqual(sorted({r[2] for r in self.saved()}), ["Carolina Wren", HAWK[1]])

    def test_again_adds_to_the_file(self):
        first = pi_rows(self.db)[:6]
        self.offload()
        con = sqlite3.connect(self.db)
        con.execute("INSERT INTO detections SELECT Date, Time, 'Accipiter cooperii', 'Coopers', Confidence, Lat, Lon, Cutoff, Week, Sens, Overlap, "
                    "'Coopers-90-' || Date || '-birdnet-01-02-03.mp3' FROM (SELECT * FROM detections)")
        con.execute("UPDATE detections SET Date=? WHERE Com_Name='Coopers'", (ago(days=60).strftime("%Y-%m-%d"),))
        con.commit()
        con.close()
        self.offload()
        self.assertEqual(len(self.saved()), 7)
        self.assertTrue(set(first) <= set(self.saved()))
        self.assertEqual(self.store.one("SELECT COUNT(*) AS n FROM archives")["n"], 1)

    def test_only_the_clips(self):
        r = self.offload(records=False)
        self.assertEqual((r["clips"], r["rows"], len(pi_rows(self.db)), len(self.clips())), (6, 0, 7, 1))
        self.assertEqual(self.offload()["rows"], 6)          # and the records later

    def test_today_stays_and_the_web_alone_cannot(self):
        with self.assertRaisesRegex(Problem, "Today stays"):
            today = dt.date.today().isoformat()
            self.offload(today, today)
        self.offload(self.span[0], "2099-01-01")
        self.assertEqual(len([r for r in pi_rows(self.db) if r[0] == dt.date.today().isoformat()]),
                         int(ago(minutes=1).date() == dt.date.today()))
        n, _ = self.web_node("Web", [(ago(days=60), WREN, .8)])
        with self.assertRaisesRegex(Problem, "SSH"):
            work.offload(self.job, self.store, n, *self.span)

    def test_since_the_last_sync_skips_nothing(self):
        self.store.run("UPDATE sync_log SET stop=?", (ago(hours=30).strftime(work.STAMP),))
        work.archive(self.job, self.store, self.node, *self.span)
        start, _ = work.period(self.store, self.store.node(self.node), "last")
        self.assertEqual(start, ago(hours=31).strftime(work.STAMP))
