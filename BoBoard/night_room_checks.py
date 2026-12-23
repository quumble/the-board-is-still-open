"""Script-only overnight room tests. Real session logs are never needed."""
from contextlib import ExitStack, redirect_stdout
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import board as b
import feed
from feed_checks import Synchronous, replies, rows, tape
from feed_keys import Controls
import night_room as room
import replicate
import rerun
import suite


class NightRoomTests(unittest.TestCase):
    def setUp(self):
        scope = ExitStack()
        self.addCleanup(scope.close)
        self.root = Path(scope.enter_context(tempfile.TemporaryDirectory()))
        scope.enter_context(redirect_stdout(io.StringIO()))
        scope.enter_context(patch.object(b, "api", side_effect=AssertionError("No live calls")))
        scope.enter_context(feed.post_limit(192))

    def play(self, name, cell, script, rounds=6, old=False, controls=None, cap=False):
        folder = self.root / name
        calls = []
        fake = replies(script, calls)
        def generate(messages, seed, choice):
            raw, meta = fake(messages, seed, choice)
            if cap and not choice:
                meta["done_reason"] = "length"
            return raw, meta
        args = (cell, folder, {}, controls or Controls(tape(), feed.memory_event),
                Synchronous(), generate, 0)
        if old:
            replicate.room_run(*args)
        else:
            room.room_run(*args, block=6, stream=replicate.seed_block(cell),
                          rounds=rounds, context=32768 if rounds == 6 else 49152)
        return calls, rows(folder)

    def test_unmodified_long_room(self):
        script = [1, 1, 1, "hello", "TEST D G E A B F H C", "yes"] + [3]*84 + [1, 3, 3, "last"]
        for cell in ("A1", "D2"):
            with self.subTest(cell=cell):
                old, before = self.play("old"+cell, cell, script, old=True)
                new, after = self.play("new"+cell, cell, script, rounds=30)
                self.assertEqual(old, new)
                self.assertEqual(after[0]["original_base_digest"], after[0]["base_digest"])
                for log in (before, after):
                    for row in log:
                        row.pop("time")
                self.assertEqual(before[1:], after[1:])

    def test_short_ceiling_does_not_rewrite_board_or_readings(self):
        text = ("The session has at most 30 rounds.\nRound 6 of 30\n"
                "Rounds remaining after this one: 24 (at most).\nMaximum post length: 192 tokens.")
        for cell in suite.ORDER:
            before, menu, files = rerun.packet(cell)
            base, actual_menu, actual_files = room.packet(cell, 6)
            self.assertEqual((actual_menu, actual_files), (menu, files))
            self.assertEqual(base, before.replace("at most 30 rounds.", "at most 6 rounds.", 1))
            self.assertEqual(room._base(before + text, 6), base + text)
            snap = room.prompt(base, text, list(b.SEATS), "14", 6, ["PASS"]*5, 6)
            self.assertIn(base + "\n\nRound 6 of 6\n", snap)
            self.assertIn("<board>\n" + text + "\n</board>", snap)
            self.assertIn("Rounds remaining after this one: 0.\nMaximum post length: 192 tokens.", snap)
        with self.assertRaises(ValueError):
            room.packet("A1", 7)

    def test_short_scoring_silence_clipping_and_last_round(self):
        script = [1, 3, 3, "TEST D G E A B F H C"] + [3]*12 + [3, 3, 1, "done"]
        calls, events = self.play("six", "D2", script, cap=True)
        opening, stop = events[0], events[-1]
        self.assertNotEqual(opening["original_base_digest"], opening["base_digest"])
        self.assertEqual((opening["max_rounds"], opening["context"]), (6, 32768))
        self.assertEqual((stop["reasons"], stop["last_commit"]), (["limit"], 6))
        self.assertEqual(stop["returns_after_silence"][0]["all_pass_rounds"], 4)
        self.assertIn("Rounds remaining after this one: 5 (at most).", calls[0][0][0]["content"])
        score = "[Score] TEST DGEABFHC | sum 125 | max delay 0"
        self.assertNotIn(score, calls[3][0][0]["content"])
        self.assertIn(score, calls[4][0][0]["content"])
        commits = [r for r in events if r["event"] == "commit"]
        self.assertEqual([c["rounds_after"] for c in commits], [5, 4, 3, 2, 1, 0])
        self.assertTrue(commits[0]["posts"][0]["clipped"])
        self.assertIn("Maximum post length: 192 tokens.", calls[-1][0][0]["content"])

    def test_leave_removes_seat_and_review_includes_terminal_round(self):
        controls = Controls(tape(), feed.memory_event)
        reviews = []
        controls.review = lambda seconds, cues: reviews.append(cues) or True
        calls, events = self.play("exit", "A1", [2, 3, 3, 2, 1, "Please stop."], controls=controls)
        self.assertEqual(len(calls), 6)
        self.assertIn("Active participants 52, 83", calls[3][0][0]["content"])
        self.assertEqual(events[-1]["reasons"], ["fewer_than_two"])
        self.assertEqual(len(reviews), 2)
        self.assertEqual(reviews[-1][0]["seat"], "83")

    def test_partial_round_failure_cannot_reach_board(self):
        with self.assertRaises(TimeoutError):
            self.play("failed", "A1", [1, 1, 3, "undelivered", TimeoutError("fixture")])
        events = rows(self.root / "failed")
        self.assertEqual(events[-1]["event"], "interruption")
        self.assertFalse(any(r["event"] == "commit" for r in events))
        self.assertFalse((self.root / "failed/board.txt").exists())


if __name__ == "__main__":
    unittest.main()
