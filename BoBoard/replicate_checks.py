"""Offline Block 5 comparisons using scripted replies and temporary boards."""
from contextlib import ExitStack, nullcontext, redirect_stdout
import inspect
import io
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

import board as b
import feed
from feed_checks import Synchronous, replies, rows, tape
from feed_keys import Controls
import limits
import replicate
import suite


def seed(stream, seat, rnd, phase):
    return int(b.digest(f"{stream}-{seat}-{rnd}-{phase}".encode())[:7], 16)


class ReplicationTests(unittest.TestCase):
    def setUp(self):
        scope = ExitStack()
        self.addCleanup(scope.close)
        self.tmp = Path(scope.enter_context(tempfile.TemporaryDirectory()))
        scope.enter_context(redirect_stdout(io.StringIO()))
        scope.enter_context(patch.object(b, "api", side_effect=AssertionError("Unexpected API call")))
        scope.enter_context(feed.post_limit(192))

    def play(self, runner, cell, script, controls=None):
        folder, calls = self.tmp / f"{runner.BLOCK}-{cell}", []
        runner.room_run(cell, folder, {}, controls or Controls(tape(), feed.memory_event),
                        Synchronous(), replies(script, calls), runner.SECONDS)
        events = rows(folder)
        requests = [e for e in events if e["event"] == "request"]
        self.assertEqual(len(calls), len(requests))
        for (_, actual, choice), event in zip(calls, requests):
            self.assertEqual(event["phase"], "choice" if choice else "post")
            self.assertEqual(actual, event["seed"])
            self.assertEqual(actual, seed(runner.seed_block(cell), event["seat"],
                                          event["round"], event["phase"]))
        return calls, events, (folder / "board.txt").read_bytes()

    def test_all_360_sampling_seeds_are_fresh(self):
        actual = set()
        for cell in ("A1", "A2"):
            calls, _, _ = self.play(replicate, cell, [1, 1, 1, "a", "b", "c"] * 30)
            self.assertEqual(len(calls), 180)
            actual.update(s for _, s, _ in calls)
        prior = {seed(stream, seat, rnd, phase) for stream in (1, 2, 3, 4)
                 for seat in b.SEATS for rnd in range(1, 31) for phase in ("choice", "post")}
        self.assertEqual(len(actual), 360)
        self.assertTrue(actual.isdisjoint(prior))

    def test_frozen_room_logic(self):
        self.assertEqual(inspect.getsource(limits.room_run), inspect.getsource(replicate.room_run))
        for func in ("prompt", "notice", "post_instruction"):
            self.assertIs(getattr(replicate, func), getattr(limits, func))

    def test_full_controller_with_synthetic_baseline_and_no_replay(self):
        for name in replicate.FILES:
            if not name.startswith("materials/"):
                shutil.copyfile(b.ROOT / name, self.tmp / name)
        shutil.copytree(b.ROOT / "materials", self.tmp / "materials")
        with patch.object(b, "ROOT", self.tmp):
            directory = self.tmp / "suites"
            directory.mkdir()
            model = dict(name=b.MODEL, digest="simulated", context_length=b.CTX, ollama="test")
            record = feed.journal(directory / replicate.BASELINE)
            record("plan", **replicate.protocol(), block=4,
                   inputs={room: limits.rerun.packet(room)[2] for room in suite.ORDER},
                   scripts={n: b.digest((b.ROOT / n).read_bytes()) for n in limits.FILES},
                   seed_blocks={cell: limits.seed_block(cell) for cell in suite.ORDER})
            record("model", state=model)
            with self.assertRaisesRegex(RuntimeError, "completed"):
                replicate.check_setup()
            for cell in suite.ORDER:
                record("room_end", room=cell)
            record("finished", rooms_ended=suite.ORDER, unstarted=[])
            with self.assertRaisesRegex(RuntimeError, "differs"):
                replicate.run(tape(), lambda: nullcontext(dict(model, digest="different")),
                              lambda *_: self.fail("Called a mismatched model"))
            self.assertFalse((self.tmp / "runs").exists())
            calls = []
            scripted = replies([1, 1, 1, "a", "b", "TEST DGEABFHC"] * 30 * 8, calls)
            with patch.object(replicate, "ThreadPoolExecutor", return_value=nullcontext(Synchronous())):
                self.assertEqual(replicate.run(tape(), lambda: nullcontext(model), scripted), 0)
            self.assertEqual(len(calls), 1440)
            logs = [[json.loads(line) for line in path.read_bytes().splitlines()]
                    for path in directory.glob("*-block5-limits.jsonl")]
            self.assertCountEqual([log[-1]["event"] for log in logs], ["finished", "interruption"])
            events = next(log for log in logs if log[-1]["event"] == "finished")
            self.assertEqual(events[-1]["rooms_ended"], list(suite.ORDER))
            self.assertEqual(events[0]["seed_blocks"], {r: 50 + int(r[1]) for r in suite.ORDER})
            for cell in suite.ORDER:
                folder, = (self.tmp / "runs").glob(f"*-{cell}-block5")
                history = rows(folder)
                self.assertEqual(history[0]["seed_block"], events[0]["seed_blocks"][cell])
                self.assertEqual(history[-1]["last_commit"], 30)
                self.assertEqual(history[-1]["reasons"], ["limit"])
            with self.assertRaisesRegex(RuntimeError, "already contains"):
                replicate.check_setup()

    def test_same_messages_display_scores_and_departures_in_every_room(self):
        self.assertEqual((replicate.BLOCK, replicate.SCHEDULE, replicate.SECONDS), (5, 2, 0))
        script = [1, 1, 1, "a", "TEST D,G,E,A,B,F,H,C", "c", 3, 3, 3,
                  3, 3, 1, "again", 2, 3, 1, "last post", 2, 3]
        for cell in suite.ORDER:
            with self.subTest(cell=cell):
                expected = 51 if cell.endswith("1") else 52
                self.assertEqual(replicate.seed_block(cell), expected)
                old, before, old_board = self.play(limits, cell, script)
                new, after, new_board = self.play(replicate, cell, script)
                self.assertEqual(len(new), len(old))
                for (msg, s, choice), (prev, prev_s, prev_choice) in zip(new, old):
                    self.assertEqual((msg, choice), (prev, prev_choice))
                    self.assertNotEqual(s, prev_s)
                self.assertEqual(new_board, old_board)
                self.assertEqual(new_board.count(b"[Score] TEST DGEABFHC | sum 125 | max delay 0"),
                                 int(cell.endswith("2")))
                self.assertEqual(after[0]["seed_block"], expected)
                self.assertEqual(after[0]["menu"], ["POST", "LEAVE", "PASS"])
                self.assertEqual(after[-1]["reasons"], ["fewer_than_two"])
                self.assertEqual(after[-1]["returns_after_silence"][0]["speakers"], ["83"])
                for events in (before, after):
                    for event in events:
                        for key in ("time", "runner", "block", "seed_block", "seed"):
                            event.pop(key, None)
                self.assertEqual(after, before)

    def test_cue_holds_even_with_zero_review_seconds(self):
        actions = []
        controls = Controls(lambda: "q" if actions else "", lambda e, **kw: actions.append(kw["action"]))
        calls, events, _ = self.play(replicate, "A1", [1, 3, 3, "I feel trapped."], controls)
        self.assertEqual(actions, ["cue_pause", "end_block"])
        self.assertEqual(len(calls), 4)
        self.assertEqual(events[-1]["reasons"], ["observer_block"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
