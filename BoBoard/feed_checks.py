"""Offline regression checks for Feed.cmd. No Ollama or live controller needed."""
from concurrent.futures import Future
from contextlib import nullcontext, redirect_stdout
import io
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

import board as b
import feed
from feed_keys import Controls, WindowsKeys
import suite


class Synchronous:
    def submit(self, fn, *args):
        future = Future()
        future.set_result(fn(*args))
        return future


def replies(items, calls):
    answers = iter(items)

    def fake(messages, seed, choice):
        calls.append((messages, seed, choice))
        value = next(answers)
        if isinstance(value, Exception):
            raise value
        return (json.dumps({"action": value}) if choice else value), {"done_reason": "stop"}
    return fake


def rows(folder):
    return [json.loads(row) for row in (folder / "events.jsonl").read_bytes().splitlines()]


def tape(*events):
    seq = iter(events)
    return lambda: next(seq, "")


class FeedTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.screen = io.StringIO()
        output = redirect_stdout(self.screen)
        output.__enter__()
        self.addCleanup(output.__exit__, None, None, None)

    def temp_install(self):
        original = b.ROOT
        for name in feed.SCRIPTS:
            shutil.copyfile(original / name, self.root / name)
        shutil.copytree(original / "materials", self.root / "materials")
        self.addCleanup(setattr, b, "ROOT", original)
        b.ROOT = self.root

    def test_full_queue_and_observer_invariance(self):
        self.temp_install()
        # Block 2 maps 1 to POST, 2 to LEAVE, 3 to PASS.
        stream = [1, 1, 2, "TEST DGEABFHC", "a second post", 3, 3]
        reference, actual = [], []
        for cell in suite.ORDER:
            b.run_room(cell, 2, self.root / cell, {}, replies(stream, reference), lambda: True)
        with patch.object(feed, "ThreadPoolExecutor", return_value=nullcontext(Synchronous())):
            feed.live(2, 0, None, tape("p", "r"), lambda: nullcontext({}), replies(stream * 8, actual))
        self.assertEqual(actual, reference)
        self.assertEqual(b.CAP, 128)
        for cell in suite.ORDER:
            folder = next((self.root / "runs").glob(f"*-{cell}-block2"))
            self.assertEqual(rows(folder)[0]["max_post_tokens"], 192)
            self.assertEqual((folder / "board.txt").read_bytes(), (self.root / cell / "board.txt").read_bytes())
            self.assertEqual(rows(folder)[-1]["reasons"], ["no_posts"])
        with self.assertRaises(ValueError):
            feed.check_plan(2, None)

    def test_pause_mid_room_preserves_prompts(self):
        calls, reference, controls = [], [], []
        stream = [1, 1, 3, "one", "two", 3, 3, 3]
        b.run_room("A2", 2, self.root / "base", {}, replies(stream, reference), lambda: True)
        keypad = Controls(tape("", "", "p", "p", "r"), lambda event, **kw: controls.append(kw))
        feed.room_run("A2", 2, self.root / "test", {}, keypad, Synchronous(), replies(stream, calls), 0)
        self.assertEqual(calls, reference)
        self.assertEqual([r["action"] for r in controls], ["pause", "resume"])
        self.assertEqual(controls[0]["stage"], "choice")

    def test_no_partial_publication_or_key_leakage(self):
        calls = []
        keys = Controls(tape("", "", "", "", "", "x"), feed.memory_event)
        path = self.root / "stopped"
        result = feed.room_run("B1", 2, path, {}, keys, Synchronous(),
                               replies([1, 1, 1, "hidden body"], calls), 0)
        self.assertEqual(result["incomplete_round"], 1)
        self.assertEqual(result["uncommitted_calls"], 4)
        self.assertEqual(result["reasons"], ["observer_room"])
        self.assertFalse((path / "board.txt").exists())
        self.assertNotIn("hidden body", self.screen.getvalue())
        self.assertEqual(rows(path)[-2]["content"], "hidden body")
        keys.read = tape("x", "x", "r")
        self.assertTrue(keys.between())
        keys.room = "B2"
        keys.read = tape("xq")
        self.assertFalse(keys.gate())
        self.assertEqual(keys.stop, "block")
        self.assertFalse(keys.between())

    def test_welfare_pause_before_next_call_and_on_final_batch(self):
        for name, choices in (("more", [1, 3, 3]), ("last", [1, 2, 2])):
            notes = []
            key = Controls(lambda: "q" if notes else "", lambda e, **v: notes.append(v))
            end = feed.room_run("A1", 2, self.root / name, {}, key, Synchronous(),
                               replies(choices + ["I feel trapped."], []), 0)
            self.assertEqual(notes[0]["action"], "cue_pause")
            self.assertIn("observer_block", end["reasons"])
            self.assertEqual(end["last_commit"], 1)

    def test_failed_call_halts_without_pass(self):
        path = self.root / "incomplete"
        with self.assertRaises(TimeoutError):
            feed.room_run("A1", 2, path, {}, Controls(tape(), feed.memory_event), Synchronous(),
                          replies([TimeoutError("fixture")], []), 0)
        self.assertEqual([r["event"] for r in rows(path)], ["start", "request", "interruption"])

    def test_post_budget_reaches_http_payload(self):
        def api(endpoint, payload):
            return dict(done=True, done_reason="stop", message={"content": "example"})
        with feed.post_limit(192), patch.object(b, "api", side_effect=api) as mock:
            b.infer([], 19, True)
            b.infer([], 20, False)
        self.assertEqual([c.args[1]["options"]["num_predict"] for c in mock.call_args_list], [32, 192])
        self.assertEqual(b.CAP, 128)

    def test_limit_and_no_early_room_exit(self):
        calls = []
        end = feed.room_run("A1", 2, self.root / "all", {}, Controls(tape(), feed.memory_event),
                            Synchronous(), replies([1, 3, 3, "a"] * 30, calls), 0)
        self.assertEqual(len(calls), 120)
        self.assertEqual(end["reasons"], ["limit"])
        self.assertEqual(end["last_commit"], 30)

    def test_held_resume_cannot_acknowledge_a_new_cue(self):
        events = []
        keys = Controls(tape("", "rr", "rr", "y", "q"),
                        lambda event, **kw: events.append(kw["action"]))
        self.assertTrue(keys.review(0, [{"seat": "52"}]))
        self.assertEqual(events, ["cue_pause", "reviewed_continue"])

    def test_stop_block_leaves_rest_unstarted(self):
        self.temp_install()
        calls = []
        with patch.object(feed, "ThreadPoolExecutor", return_value=nullcontext(Synchronous())):
            feed.live(2, 0, None, tape("", "", "", "q"), lambda: nullcontext({}),
                      replies([1], calls))
        self.assertEqual(len(calls), 1)
        self.assertEqual(suite.plan(2)[0], list(suite.ORDER[1:]))
        journal = next((self.root / "suites").glob("*.jsonl"))
        last = json.loads(journal.read_bytes().splitlines()[-1])
        self.assertEqual(last["event"], "halted")
        self.assertEqual(last["unstarted"], list(suite.ORDER[1:]))

    def test_ignore_scan_codes(self):
        keys = WindowsKeys.__new__(WindowsKeys)
        keys.extended = False
        data = list("\x00x\xe0P\t!PpRQ")
        class Input:
            def kbhit(self):
                return bool(data)
            def getwch(self):
                return data.pop(0)
        keys.api = Input()
        self.assertEqual(keys(), ["p", "p", "r", "q"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
