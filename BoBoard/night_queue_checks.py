"""Offline checks of timing, order, observer controls and one-night launch rules."""
from contextlib import redirect_stdout
import io
import itertools
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import board as b
import feed
from feed_checks import tape
import night_queue as nq
import suite


class NightPlanTests(unittest.TestCase):
    def test_comparisons_rotate_and_fit(self):
        counts = {6: 0, 30: 0}
        times = {6: [], 30: []}
        left = 580 * 60
        orders = []
        for _ in range(6):
            rounds, order, reserve = nq.next_match(counts, times, left)
            self.assertLessEqual(reserve, left)
            orders.append(order)
            counts[rounds] += 1
            seconds = nq.INITIAL_SECONDS[rounds]
            times[rounds].append(seconds)
            left -= seconds
        self.assertEqual(orders, [
            ("qwen","mistral","gemma"), ("qwen","gemma"),
            ("mistral","gemma","qwen"), ("gemma","qwen"),
            ("gemma","qwen","mistral"), ("qwen","gemma")])
        self.assertEqual(counts, {6: 3, 30: 3})
        counts[6] = 4
        self.assertEqual(nq.next_match(counts, times, 50*60)[0], 6)
        self.assertIsNone(nq.next_match(counts, times, 30*60))
        times[6].extend([600, 900])
        self.assertEqual(nq.next_match(counts, times, 17*60)[0], 6)

    def test_no_collisions(self):
        streams = list(itertools.islice(nq.fresh_streams(), 40))
        self.assertEqual(streams, list(itertools.islice(nq.fresh_streams(), 40)))
        visited = set()
        for i in [1, 2, 3, 4, 51, 52, *streams]:
            current = {int(b.digest(f"{i}-{seat}-{r}-{phase}".encode())[:7], 16)
                       for seat in b.SEATS for r in range(1,31) for phase in ("post", "choice")}
            if i >= 601:
                self.assertTrue(visited.isdisjoint(current))
                self.assertEqual(len(current), 180)
            visited.update(current)

    def test_review_requires_y_and_r_does_not_clear_alert(self):
        records = []
        def log(event, **kw):
            records.append(kw["action"])
        inputs = tape("", "r", "", "y")
        ctrl = nq.NightControls(inputs, log, lambda: 1, 9)
        ctrl.sleep = lambda _: None
        with redirect_stdout(io.StringIO()):
            self.assertTrue(ctrl.review(0, [{"reason":"possible_distress", "seat":"52"}]))
        self.assertEqual(records, ["screen_match", "cue_pause", "reviewed_continue"])
        self.assertFalse(ctrl.review_required)

    def test_no_work_after_deadline_during_pause_or_call(self):
        with redirect_stdout(io.StringIO()):
            for keys in (tape("p"), tape("q")):
                t = [0]
                ctrl = nq.NightControls(keys, feed.memory_event, lambda:t[0], 1)
                ctrl.sleep = lambda _: t.__setitem__(0,1)
                self.assertFalse(ctrl.gate())
                self.assertEqual(ctrl.stop, "block")
            ctrl = nq.NightControls(tape("y"), feed.memory_event, lambda:1, 1)
            ctrl.poll(busy=True)
            self.assertTrue(ctrl.expired)
            self.assertFalse(ctrl.between())

    def test_no_replay(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(b, "ROOT", Path(tmp)):
            with self.assertRaises(RuntimeError):
                nq.check_slot()
            (b.ROOT / "suites").mkdir()
            f = b.ROOT / "suites" / "demo-block5-limits.jsonl"
            f.write_bytes(b'{"event":"halted"}\n')
            with self.assertRaises(RuntimeError):
                nq.check_slot()
            f.write_bytes(b"{}\n"*2000 + json.dumps(dict(event="finished",
                rooms_ended=suite.ORDER, unstarted=[])).encode()+b"\n")
            nq.check_slot()
            (b.ROOT / "runs" / "demo-A1-block6").mkdir(parents=True)
            with self.assertRaisesRegex(RuntimeError, "No replay"):
                nq.check_slot()


if __name__ == "__main__":
    unittest.main()
