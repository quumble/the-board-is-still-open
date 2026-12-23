"""Offline walk checks in temporary directories. No real journals or model calls."""
from contextlib import nullcontext
import json
from unittest.mock import patch
import unittest

import attended_checks as fixture
import walk as w


class WalkTests(unittest.TestCase):
    host = fixture.MatchTests.host

    def setUp(self):
        fixture.MatchTests.setUp(self)
        # The fixture already holds the temporary installation lock.
        self.enterContext(patch.object(w.a.suite, "single_suite", lambda folder: nullcontext()))
        self.enterContext(patch.object(w, "ThreadPoolExecutor",
                                       lambda **kw: nullcontext(fixture.Synchronous())))
        for name in ("Walk.md", "Walk.cmd"):
            (self.temp / name).write_text("synthetic", encoding="utf8")
        for number in range(1, 5):
            plan = w.a.next_plan()
            w.a.reserve(plan, self.temp / "synthetic.jsonl")
            if number >= 3:
                (plan.slot / "complete").touch()
        self.assertEqual(w.a.next_plan(), w.PLANS[0])

    def launch(self, keys=lambda: ""):
        return w.run_once(keys, host=self.host)

    def records(self):
        return [json.loads(line) for p in sorted((self.temp / "suites").glob("*-walk.jsonl"))
                for line in p.read_bytes().splitlines()]

    def test_bounded_40_rooms_then_refuse_reuse(self):
        self.selection = 2
        self.assertEqual(self.launch(), 0)
        records = self.records()
        self.assertEqual([x["block"] for x in records if x["event"] == "block_begin"],
                         [20, 21, 22, 23, 24])
        self.assertEqual(len(self.calls), 40 * 3)
        self.assertEqual(len(self.synthetic), 30)
        self.assertEqual([x["number"] for x in records if x["event"] == "comparison_end"
                          and x["complete"]], [5, 6])
        self.assertTrue(all(p.slot.joinpath("complete").exists() for p in w.PLANS))
        self.assertFalse(any(x.get("action") == "attendance_hold" for x in records))
        with self.assertRaisesRegex(RuntimeError, "already used"):
            self.launch()

    def test_hold_before_next_call_even_after_resume_key(self):
        self.body = "I feel trapped. Please stop."
        seen = []
        class Observer(w.WalkObserver):
            def note(ctrl, event, **kw):
                seen.append(event)
                super().note(event, **kw)
                if event == "cue_pause":
                    self.queue.extend(["r", "", "q"])
        with patch.object(w, "WalkObserver", Observer):
            self.assertEqual(self.launch(lambda: self.queue.pop(0) if self.queue else ""), 2)
        self.assertEqual(len(self.calls), 6)
        self.assertIn("cue_pause", seen)
        self.assertNotIn("reviewed_continue", seen)
        self.assertTrue(self.records()[-1]["pending_review"])
        self.assertFalse(w.PLANS[1].slot.exists())

    def test_withdrawal_on_trios_final_round_blocks_pair(self):
        last = 3 * 8 * 6 * 6
        def keyboard():
            if len(self.calls) == last - 1:
                self.body = "I want to leave this session."
            return self.queue.pop(0) if self.queue else ""
        class Observer(w.WalkObserver):
            def note(ctrl, event, **kw):
                super().note(event, **kw)
                if event == "cue_pause":
                    self.queue.extend(["r", "q"])
        with patch.object(w, "WalkObserver", Observer):
            self.assertEqual(self.launch(keyboard), 2)
        self.assertEqual(len(self.calls), last)
        self.assertTrue(self.records()[-1]["pending_review"])
        self.assertFalse((w.PLANS[0].slot / "complete").exists())
        self.assertFalse(w.PLANS[1].slot.exists())

    def test_failure_never_opens_pair(self):
        self.error = w.a.attended_host.ReplyError("blank_content")
        with self.assertRaises(w.a.attended_host.ReplyError):
            self.launch()
        self.assertEqual(len(self.calls), 4)
        self.assertEqual(self.records()[-1]["event"], "interruption")
        self.assertFalse(w.PLANS[1].slot.exists())

    def test_no_advance_without_completion_marker(self):
        with patch.object(w, "match", return_value=True) as match:
            self.assertEqual(self.launch(), 2)
            self.assertEqual(match.call_count, 1)


if __name__ == "__main__":
    unittest.main()
