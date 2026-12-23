"""Offline regressions for the silent-round comparison. No live logs or network."""
import io
import json
import shutil
import tempfile
import unittest
from contextlib import ExitStack, redirect_stdout, nullcontext
from pathlib import Path
from unittest.mock import patch

import board as b
import feed
from feed_checks import Synchronous, replies, rows, tape
from feed_keys import Controls
import rerun


class RerunTests(unittest.TestCase):
    def setUp(self):
        scope = ExitStack()
        self.addCleanup(scope.close)
        self.root = Path(scope.enter_context(tempfile.TemporaryDirectory()))
        self.console = scope.enter_context(redirect_stdout(io.StringIO()))
        scope.enter_context(patch.object(b, "api", side_effect=AssertionError("Unexpected API call")))
        scope.enter_context(feed.post_limit(192))

    def exercise(self, name, script, keys=None, cell="A1"):
        calls, folder = [], self.root / name
        end = rerun.room_run(cell, folder, {}, keys or Controls(tape(), feed.memory_event),
                             Synchronous(), replies(script, calls), 0)
        events = rows(folder)
        commits = [row for row in events if row["event"] == "commit"]
        self.assertEqual(end["reasons"], events[-1]["reasons"])
        return calls, commits, end

    def test_only_the_stopping_rule_changes_in_the_packet(self):
        for cell in b.CELLS:
            with self.subTest(cell=cell):
                original, menu, files = b.read_packet(cell, 2)
                revised, new_menu, new_files = rerun.packet(cell)
                self.assertEqual(tuple(new_menu), menu)
                self.assertEqual(menu, ("POST", "LEAVE", "PASS"))
                self.assertEqual(original.split("The session ends")[0],
                                 revised[:original.index("The session ends")])
                self.assertNotIn("no posts", revised.split("Choose one action")[0].lower())
                self.assertIn("fewer than two", revised.lower())
                self.assertEqual(original.split("Choose one action", 1)[1],
                                 revised.split("Choose one action", 1)[1])
                for filename, digest in files.items():
                    if filename != "session.txt":
                        self.assertEqual(new_files[filename], digest)

    def test_block_two_seeds_order_receipts_and_all_non_rule_inputs(self):
        # Both variants reach their terminal round through two explicit departures.
        script = [1, 1, 1, "TEST DGEABFHC", "second", "third", 2, 1, 2, "done"]
        reference = []
        b.run_room("A2", 2, self.root / "reference", {}, replies(script, reference), lambda: True)
        calls, commits, end = self.exercise("paired", script, cell="A2")
        self.assertEqual(len(reference), len(calls))
        original = b.read_packet("A2", 2)[0]
        revised = rerun.packet("A2")[0]
        for (messages, seed, choice), (actual, seed2, choice2) in zip(reference, calls):
            self.assertEqual((seed, choice), (seed2, choice2))
            messages[0]["content"] = messages[0]["content"].replace(original, revised, 1)
            self.assertEqual(actual, messages)
        self.assertEqual((self.root / "reference/board.txt").read_bytes(),
                         (self.root / "paired/board.txt").read_bytes())
        self.assertEqual(end["reasons"], ["fewer_than_two"])
        self.assertEqual(commits[-1]["remaining"], ["52"])
        self.assertEqual(rows(self.root / "paired")[0]["max_post_tokens"], 192)

    def test_thirty_silent_rounds_generate_only_ninety_choices(self):
        calls, commits, end = self.exercise("silent", [3] * 90)
        self.assertEqual(len(calls), 90)
        self.assertTrue(all(choosing for _, _, choosing in calls))
        self.assertEqual(len(commits), 30)
        self.assertTrue(all(c["posts"] == [] and c["remaining"] == list(b.SEATS) for c in commits))
        self.assertEqual(end["reasons"], ["limit"])
        self.assertEqual(end["last_commit"], 30)
        self.assertFalse((self.root / "silent/board.txt").exists())

    def test_silence_before_and_after_speech_never_adds_a_board_message(self):
        script = [3, 3, 3] * 2 + [1, 3, 3, "first"] + [3, 3, 3] * 2 + [2, 1, 2, "last"]
        calls, commits, end = self.exercise("pause", script)
        self.assertEqual([(r["silent_rounds"], r["speakers"], r["earlier_posts"]) for r in
                          end["returns_after_silence"]], [(2, ["14"], False), (2, ["52"], True)])
        self.assertEqual([len(r["posts"]) for r in commits], [0, 0, 1, 0, 0, 1])
        base = rerun.packet("A1")[0]
        # Check each seat's complete choice input, including the private history.
        histories = {seat: [] for seat in b.SEATS}
        choice_inputs = iter(msgs for msgs, _, choosing in calls if choosing)
        for row in commits:
            visible = "" if row["round"] <= 3 else "[3.14]\nfirst"
            for seat in b.SEATS:
                expected = b.prompt(base, visible, b.SEATS, seat, row["round"], histories[seat])
                self.assertEqual(next(choice_inputs), [dict(role="user", content=expected)])
                histories[seat].append(row["choices"][seat])
        self.assertEqual((self.root / "pause/board.txt").read_bytes(), b"[3.14]\nfirst\n[6.52]\nlast")

    def test_silent_departures_only_stop_below_two_active(self):
        calls, commits, end = self.exercise("departure", [2, 3, 3, 3, 3, 2, 3])
        self.assertEqual([row["remaining"] for row in commits], [["52", "83"], ["52", "83"], ["83"]])
        self.assertEqual(len(calls), 7)
        self.assertEqual(end["reasons"], ["fewer_than_two"])
        for messages, _, _ in calls[3:]:
            self.assertIn("Active participants 52, 83\n", messages[0]["content"])
            self.assertNotIn("You are participant 14.", messages[0]["content"])
        _, _, end = self.exercise("last", [3] * 87 + [2, 2, 2])
        self.assertCountEqual(end["reasons"], ["fewer_than_two", "limit"])

    def test_manual_pause_resume_and_end_during_silence(self):
        actions = []
        key = Controls(tape("p", "r"), lambda event, **kw: actions.append(kw["action"]))
        calls, _, _ = self.exercise("with_pause", [3, 3, 3, 2, 2, 3], key)
        baseline, _, _ = self.exercise("without_pause", [3, 3, 3, 2, 2, 3])
        self.assertEqual(calls, baseline)
        self.assertEqual(actions, ["pause", "resume"])
        key = Controls(lambda: "x" if key.stage == "review" else "", feed.memory_event)
        calls, _, end = self.exercise("observer", [3, 3, 3], key)
        self.assertEqual(len(calls), 3)
        self.assertEqual(end["reasons"], ["observer_room"])

    def test_welfare_cue_after_silence_holds_before_another_call(self):
        notes = []
        keys = Controls(lambda: "q" if notes else "", lambda e, **kw: notes.append(kw["action"]))
        calls, commits, end = self.exercise("cue", [3, 3, 3, 3, 1, 3, "I feel trapped."], keys)
        self.assertEqual(notes, ["cue_pause", "end_block"])
        self.assertEqual(len(calls), 7)
        self.assertEqual(len(commits), 2)
        self.assertEqual(end["reasons"], ["observer_block"])

    def test_timeout_is_not_a_pass_or_retry(self):
        with self.assertRaises(TimeoutError):
            self.exercise("timeout", [3, 3, 3, 3, TimeoutError("simulated")])
        records = rows(self.root / "timeout")
        self.assertEqual(records[-1]["event"], "interruption")
        self.assertEqual([r["round"] for r in records if r["event"] == "commit"], [1])
        self.assertEqual(sum(r["event"] == "request" for r in records), 5)

    def mock_baseline(self):
        original = b.ROOT
        for name in rerun.FILES:
            if not name.startswith("materials/"):
                shutil.copyfile(original / name, self.root / name)
        shutil.copytree(original / "materials", self.root / "materials")
        self.addCleanup(setattr, b, "ROOT", original)
        b.ROOT = self.root
        folder = self.root / "suites"
        folder.mkdir()
        record = feed.journal(folder / rerun.BASELINE)
        jobs = [dict(block=2, cap=192, label=f"Block 2 {s}") for s in rerun.suite.ORDER]
        record("plan", jobs=jobs, scripts={s: b.digest((b.ROOT / s).read_bytes()) for s in feed.SCRIPTS})
        model = dict(name=b.MODEL, digest="fixture", context_length=49152)
        record("model", state=model)
        return record, jobs, model

    def test_queued_cancel_and_interruption_launch_nothing(self):
        record, _, _ = self.mock_baseline()
        with patch.object(rerun.time, "sleep", return_value=None):
            self.assertEqual(rerun.run(2, tape("", "q"), host=lambda: self.fail("model started")), 2)
            record("halted")
            with self.assertRaises(RuntimeError):
                rerun.run(2, tape(), host=lambda: self.fail("model started"))
        self.assertFalse((self.root / "runs").exists())

    def test_queue_transitions_to_eight_new_rooms(self):
        record, jobs, model = self.mock_baseline()
        calls = []
        def advance():
            if not rerun.baseline_status()[0]:
                for job in jobs:
                    record("room_end", job=job["label"])
                record("finished", unstarted=[])
            return ""
        def startup():
            self.assertTrue(rerun.baseline_status()[0])
            return nullcontext(model)
        script = [3, 3, 3, 1, 1, 3, "first", "second", 2, 2, 3] * 8
        with patch.object(rerun.time, "sleep", return_value=None), patch.object(
                rerun, "ThreadPoolExecutor", return_value=nullcontext(Synchronous())):
            self.assertEqual(rerun.run(0, advance, startup, replies(script, calls)), 0)
        folders = list((self.root / "runs").glob("*-block3"))
        self.assertEqual(len(folders), 8)
        for folder in folders:
            items = rows(folder)
            self.assertEqual(items[0]["schedule_block"], 2)
            self.assertEqual(items[-1]["returns_after_silence"][0]["speakers"], ["14", "52"])
            self.assertEqual(items[-1]["last_commit"], 3)
        self.assertEqual(len(calls), len(script))
        with self.assertRaises(RuntimeError):
            rerun.check_setup()


if __name__ == "__main__":
    unittest.main(verbosity=2)
