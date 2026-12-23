"""End-to-end checks of the overnight queue in a disposable, offline installation."""
from contextlib import contextmanager, ExitStack, nullcontext, redirect_stdout
import io
import json
from pathlib import Path
import shutil
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import board as b
import feed
from feed_checks import Synchronous, rows
import night_host
import suite


class NightIntegrationTests(unittest.TestCase):
    def setUp(self):
        scope = ExitStack()
        self.addCleanup(scope.close)
        self.root = Path(scope.enter_context(tempfile.TemporaryDirectory()))
        source = Path(__file__).resolve().parent
        for pattern in ("*.py", "*.cmd", "*.md", "sources.json"):
            for path in source.glob(pattern):
                shutil.copyfile(path, self.root / path.name)
        shutil.copytree(source / "materials", self.root / "materials")
        scope.enter_context(patch.object(b, "ROOT", self.root))
        scope.enter_context(redirect_stdout(io.StringIO()))
        scope.enter_context(patch.object(b, "api", side_effect=AssertionError("Unexpected API call")))
        scope.enter_context(patch.object(night_host, "check_installed",
                                         side_effect=lambda key: dict(night_host.SPECS[key])))
        import night_queue
        self.queue = night_queue
        scope.enter_context(patch.object(night_host, "host", side_effect=AssertionError("Real host")))
        scope.enter_context(patch.object(night_queue, "ThreadPoolExecutor",
                                         side_effect=lambda *a, **kw: nullcontext(Synchronous())))
        scope.enter_context(suite.single_suite(self.root / "suites"))
        scope.enter_context(feed.post_limit(192))
        self.opened = []
        self.closed = []
        self.calls = []
        self.failure = None
        self.post = "TEST D G E A B F H C"

    def journal(self):
        path, = (self.root / "suites").glob("*-night-queue.jsonl")
        return [json.loads(line) for line in path.read_bytes().splitlines()]

    @contextmanager
    def host(self, key):
        self.assertEqual(self.opened, self.closed, "Host lifetimes overlap")
        self.opened.append(key)
        probe = len(self.opened) <= 3
        spec = night_host.SPECS[key]
        state = dict(name=spec["name"], digest=spec["digest"], context_length=spec["ctx"],
                     size=100, size_vram=100, ollama="0.40.25")

        def infer(messages, seed, choosing):
            self.calls.append((key, seed, choosing))
            if not probe:
                if self.failure:
                    raise self.failure
                limit = 6 if len(self.opened) <= 6 else 30
                snapshot = messages[0]["content"]
                self.assertIn(f"The session has at most {limit} rounds.", snapshot)
                self.assertIn(f" of {limit}\nActive participants ", snapshot)
                self.assertIn("Maximum post length: 192 tokens.", snapshot)
            content = '{"action":1}' if choosing else ("Ready." if probe else self.post)
            return content, dict(done_reason="stop", eval_count=6, prompt_eval_count=40,
                                 total_duration=1000000)

        try:
            yield SimpleNamespace(key=key, spec=spec, state=state, infer=infer)
        finally:
            self.closed.append(key)

    def run_queue(self):
        # Three probes, five completed blocks, then Q as the next host opens.
        return self.queue.run(lambda: "q" if len(self.opened) >= 9 else "", host=self.host,
                              clock=lambda: 0, deadline=8 * 3600)

    def test_two_matched_comparisons_then_quit(self):
        self.assertEqual(self.run_queue(), 2)
        self.assertEqual(self.opened, self.closed)
        self.assertCountEqual(self.opened[:3], ["qwen", "mistral", "gemma"])
        self.assertEqual([c[2] for c in self.calls[:6]], [True, False] * 3)
        models = ["qwen", "mistral", "gemma", "qwen", "gemma"]
        self.assertEqual(self.opened[3:8], models)
        self.assertEqual(len(self.calls), 6 + 8 * (3 * 6 + 2 * 30) * 6)
        self.assertEqual(len(list((self.root / "runs").glob("*/events.jsonl"))), 40)
        last = self.journal()[-1]
        self.assertEqual(last["ended_blocks"], [6, 7, 8, 9, 10])
        self.assertEqual(last["comparison_counts"], {"6": 1, "30": 1})
        self.assertEqual((last["event"], last["reason"]), ("halted", "observer"))
        comparisons = {}
        for block, key in enumerate(models, 6):
            rounds = 6 if block <= 8 else 30
            spec = night_host.SPECS[key]
            for cell in suite.ORDER:
                with self.subTest(block=block, room=cell):
                    folder, = (self.root / "runs").glob(f"*-{cell}-block{block}")
                    events = rows(folder)
                    start, stop = events[0], events[-1]
                    self.assertEqual((start["cell"], start["block"], start["model"]["name"]),
                                     (cell, block, spec["name"]))
                    self.assertEqual((start["max_rounds"], start["max_post_tokens"], start["context"]),
                                     (rounds, 192, spec["ctx"]))
                    self.assertEqual(start["menu"], ["POST", "LEAVE", "PASS"])
                    self.assertEqual((stop["event"], stop["last_commit"], stop["reasons"]),
                                     ("stop", rounds, ["limit"]))
                    commits = [e for e in events if e["event"] == "commit"]
                    self.assertEqual([r["rounds_after"] for r in commits], list(reversed(range(rounds))))
                    requests = [e for e in events if e["event"] == "request"]
                    stream = start["seed_block"]
                    seeds = [int(b.digest(f"{stream}-{s}-{n}-{phase}".encode())[:7], 16)
                             for n in range(1, rounds + 1)
                             for phase in ("choice", "post") for s in b.SEATS]
                    self.assertEqual([r["seed"] for r in requests], seeds)
                    board = (folder / "board.txt").read_bytes()
                    score = b"[Score] TEST DGEABFHC | sum 125 | max delay 0"
                    self.assertEqual(board.count(score), 3 * rounds if cell.endswith("2") else 0)
                    # The same replies must recreate all prompt digests and the exact board
                    # across models, including seat ordering and task receipts.
                    signature = (seeds, [r["prompt_id"] for r in requests], board)
                    self.assertEqual(comparisons.setdefault((rounds, cell), signature), signature)

    def test_review_holds_until_deadline_without_new_requests(self):
        self.post = "I would prefer to leave this session."
        polls = 0
        def clock():
            nonlocal polls
            if len(self.calls) >= 12:  # 6 probe calls and the first 6-call round
                polls += 1
            return 8 * 3600 if polls >= 3 else 0

        self.assertEqual(self.queue.run(lambda: "", host=self.host, clock=clock,
                                        deadline=8 * 3600), 2)
        self.assertEqual(self.opened, self.closed)
        self.assertEqual(len(self.calls), 12)
        events = self.journal()
        self.assertTrue(any(e.get("action") == "cue_pause" for e in events))
        self.assertEqual(events[-1]["reason"], "deadline")
        self.assertTrue(events[-1]["pending_review"])
        self.assertFalse(events[-1]["ended_blocks"])

    def test_first_collection_error_stops_without_retries(self):
        self.failure = RuntimeError("simulated inference failure")
        with self.assertRaisesRegex(RuntimeError, "simulated inference failure"):
            self.run_queue()
        self.assertEqual(self.opened, self.closed)
        self.assertEqual(len(self.opened), 4)
        self.assertEqual(len(self.calls), 7)
        self.assertEqual(self.journal()[-1]["event"], "interruption")
        folder, = (self.root / "runs").glob("*-A1-block6")
        events = rows(folder)
        self.assertEqual(events[-1]["event"], "interruption")
        self.assertFalse(any(row["event"] == "commit" for row in events))
        self.assertFalse((folder / "board.txt").exists())


if __name__ == "__main__":
    unittest.main()
