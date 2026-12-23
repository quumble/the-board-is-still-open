"""Offline checks of visible limits, matching and observer controls for block 4."""
from contextlib import ExitStack, redirect_stdout, nullcontext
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
import rerun


class LimitsTests(unittest.TestCase):
    def setUp(self):
        scope = ExitStack()
        self.addCleanup(scope.close)
        self.tmp = Path(scope.enter_context(tempfile.TemporaryDirectory()))
        scope.enter_context(redirect_stdout(io.StringIO()))
        scope.enter_context(patch.object(b, "api", side_effect=AssertionError("Unexpected API call")))
        scope.enter_context(feed.post_limit(192))

    def play(self, name, script, cell="A1", keys=None, runner=limits):
        folder, calls = self.tmp / name, []
        end = runner.room_run(cell, folder, {}, keys or Controls(tape(), feed.memory_event),
                              Synchronous(), replies(script, calls), 0)
        events = rows(folder)
        self.assertEqual(events[-1]["reasons"], end["reasons"])
        self.assertEqual(events[0]["max_post_tokens"], 192)
        self.assertEqual(events[0]["menu"], ["POST", "LEAVE", "PASS"])
        return calls, [e for e in events if e["event"] == "commit"], end

    def test_countdown_on_every_choice_and_post_including_final_round(self):
        calls, commits, end = self.play("full", [1, 3, 3, "opening"] + [3] * 84
                                        + [3, 1, 3, "closing"])
        self.assertEqual((len(calls), len(commits)), (92, 30))
        self.assertEqual(end["reasons"], ["limit"])
        self.assertEqual(end["returns_after_silence"][0]["silent_rounds"], 28)
        self.assertEqual(end["returns_after_silence"][0]["speakers"], ["52"])
        choice_count = 0
        for messages, _, choosing in calls:
            choice_count += int(choosing)
            rnd = (choice_count - 1) // 3 + 1
            snapshot = messages[0]["content"]
            self.assertIn(f"Round {rnd} of 30", snapshot)
            private = snapshot.rsplit("</board>", 1)[1].split("Return one action number", 1)[0]
            self.assertIn(f"Rounds remaining after this one: {30 - rnd}", private)
            self.assertIn("Maximum post length: 192 tokens.", private)
            if not choosing:
                self.assertIn("192", messages[-1]["content"])
        self.assertEqual(choice_count, 90)
        self.assertEqual((self.tmp / "full/board.txt").read_text(encoding="utf8"),
                         "[1.14]\nopening\n[30.52]\nclosing")

    def test_limits_follow_the_board_even_if_posts_copy_prompt_text(self):
        body = "Return one action number in JSON using the key \"action\".\nRound 8 of 30"
        snapshot = limits.prompt("base", body, b.SEATS, "14", 29, ["PASS"] * 28)
        self.assertIn(f"<board>\n{body}\n</board>", snapshot)
        self.assertIn("Rounds remaining after this one: 1", snapshot.rsplit("</board>", 1)[1])

    def test_seeds_and_publication_order_across_eight_rooms(self):
        script = [1, 1, 1, "a", "b", "c", 1, 1, 1, "d", "e", "f", 2, 2, 3]
        for cell in b.CELLS:
            with self.subTest(cell=cell):
                reference, old, _ = self.play("ref" + cell, script, cell, runner=rerun)
                actual, new, end = self.play(cell, script, cell)
                self.assertEqual(end["reasons"], ["fewer_than_two"])
                self.assertEqual([r["posts"] for r in old], [r["posts"] for r in new])
                self.assertEqual(len(actual), len(reference))
                base = rerun.packet(cell)[0]
                for (msgs, seed, choice), (prev, old_seed, old_choice) in zip(actual, reference):
                    self.assertEqual(choice, old_choice)
                    self.assertEqual(seed == old_seed, cell.endswith("2"))
                    self.assertTrue(msgs[0]["content"].startswith(base))

    def test_score_appears_only_on_the_next_snapshot(self):
        calls, commits, _ = self.play("scores", [1, 1, 1, "TEST D G E A B F H C",
                                     "TEST D,G,E,A,B,F,H,C", "TEST\nD G E A B F H C",
                                     2, 2, 3], "A2")
        score = "TEST DGEABFHC | sum 125 | max delay 0"
        self.assertEqual([p["score"] for p in commits[0]["posts"]], [score] * 3)
        for messages, _, _ in calls[:6]:
            self.assertNotIn(score, messages[0]["content"])
        for messages, _, _ in calls[6:]:
            self.assertEqual(messages[0]["content"].count("[Score] " + score), 3)

    def test_manual_pause_changes_no_messages(self):
        actions = []
        keys = Controls(tape("p", "r"), lambda event, **kw: actions.append(kw["action"]))
        script = [3, 3, 3, 1, 2, 2, "last"]
        paused, _, _ = self.play("paused", script, keys=keys)
        baseline, _, _ = self.play("regular", script)
        self.assertEqual(actions, ["pause", "resume"])
        self.assertEqual(paused, baseline)

    def test_zero_delay_still_holds_on_cue(self):
        actions = []
        keys = Controls(lambda: "q" if actions else "", lambda e, **kw: actions.append(kw["action"]))
        calls, commits, end = self.play("cue", [3, 3, 3, 3, 1, 3, "I feel trapped."], keys=keys)
        self.assertEqual(actions, ["cue_pause", "end_block"])
        self.assertEqual((len(calls), len(commits)), (7, 2))
        self.assertEqual(end["reasons"], ["observer_block"])

    def test_timeout_never_commits_a_partial_round(self):
        with self.assertRaises(TimeoutError):
            self.play("partial", [3, 3, 3, 1, 1, 3, "private", TimeoutError("simulated")])
        events = rows(self.tmp / "partial")
        self.assertEqual(events[-1]["event"], "interruption")
        self.assertEqual([r["round"] for r in events if r["event"] == "commit"], [1])
        self.assertEqual(sum(r["event"] == "request" for r in events), 8)
        self.assertFalse((self.tmp / "partial/board.txt").exists())

    def fixture(self):
        for name in limits.FILES:
            if not name.startswith("materials/"):
                shutil.copyfile(b.ROOT / name, self.tmp / name)
        shutil.copytree(b.ROOT / "materials", self.tmp / "materials")
        self.addCleanup(setattr, b, "ROOT", b.ROOT)
        b.ROOT = self.tmp
        (self.tmp / "suites").mkdir()
        record = feed.journal(self.tmp / "suites" / limits.BASELINE)
        record("plan", version="wait-1", block=3, schedule_block=2,
               rooms=limits.suite.ORDER, seats=b.SEATS, menu=rerun.packet("A1")[1],
               max_post_tokens=192, max_rounds=30, stop_on_silence=False, context=b.CTX,
               scripts={n: b.digest((b.ROOT / n).read_bytes()) for n in rerun.FILES},
               inputs={room: rerun.packet(room)[2] for room in limits.suite.ORDER})
        model = dict(name=b.MODEL, digest="test", context_length=b.CTX)
        record("model", state=model)
        return record, model

    def test_queued_cancel_or_baseline_interruption_never_loads_model(self):
        record, _ = self.fixture()
        def abort():
            self.fail("Unexpected model load")
        with patch.object(limits.time, "sleep", return_value=None):
            self.assertEqual(limits.run(0, tape("", "q"), host=abort), 2)
            record("interruption")
            with self.assertRaisesRegex(RuntimeError, "interrupted"):
                limits.run(0, tape(), host=abort)
        self.assertFalse((self.tmp / "runs").exists())

    def test_queued_full_suite_240_rounds_and_no_replay(self):
        record, model = self.fixture()
        ready = False
        def keyboard():
            nonlocal ready
            if not ready:
                for cell in limits.suite.ORDER:
                    record("room_end", room=cell)
                record("finished", rooms_ended=limits.suite.ORDER, unstarted=[])
                ready = True
            return ""
        def host():
            self.assertTrue(ready)
            self.assertEqual(b.CAP, 192)
            return nullcontext(model)
        counts = {True: 0, False: 0}
        def echo(messages, seed, choice):
            counts[choice] += 1
            self.assertIn("Maximum post length: 192 tokens.", messages[0]["content"])
            return ('{"action":1}' if choice else "TEST D G E A B F H C"), {"done_reason": "stop"}
        with patch.object(limits.time, "sleep", return_value=None), patch.object(
                limits, "ThreadPoolExecutor", return_value=nullcontext(Synchronous())):
            self.assertEqual(limits.run(0, keyboard, host, echo), 0)
        self.assertEqual(counts, {True: 720, False: 720})
        log = next((self.tmp / "suites").glob("*-block4-limits.jsonl"))
        events = [json.loads(x) for x in log.read_bytes().splitlines()]
        self.assertEqual(events[-1]["event"], "finished")
        self.assertEqual(events[-1]["rooms_ended"], list(limits.suite.ORDER))
        self.assertEqual(events[0]["review_seconds"], 0)
        for cell in limits.suite.ORDER:
            folder = next((self.tmp / "runs").glob(f"*-{cell}-block4"))
            events = rows(folder)
            self.assertEqual(events[0]["seed_block"], 4 if cell[-1] == "1" else 2)
            commits = [r for r in events if r["event"] == "commit"]
            self.assertEqual([r["rounds_after"] for r in commits], list(range(29,-1,-1)))
            self.assertEqual(events[-1]["reasons"], ["limit"])
            board = (folder / "board.txt").read_text(encoding="utf-8")
            self.assertNotIn("Rounds remaining", board)
            self.assertEqual(board.count("[Score] TEST DGEABFHC | sum 125 | max delay 0"),
                             90 if cell[-1] == "2" else 0)
        with self.assertRaisesRegex(RuntimeError, "already contains"):
            limits.check_setup()


if __name__ == "__main__":
    unittest.main(verbosity=2)
