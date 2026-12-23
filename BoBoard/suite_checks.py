"""Offline tests. All synthetic run data lives in temporary directories."""
import contextlib
import io
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch, MagicMock

import board as b
import local_ollama
import suite
import watch_board


def canned(items, seen):
    replies = iter(items)

    def generate(messages, seed, choosing):
        seen.append((messages, seed, choosing))
        value = next(replies)
        if isinstance(value, Exception):
            raise value
        if choosing:
            return json.dumps({"action": value}), {"done_reason": "stop"}
        return value, {"done_reason": "length"}
    return generate


class Offline(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.base = Path(td.name)
        self.original = b.ROOT
        self.addCleanup(setattr, b, "ROOT", self.original)
        self.fresh("initial")

    def fresh(self, label):
        b.ROOT = self.base / label
        b.ROOT.mkdir()
        for name in (*suite.FROZEN, "local_ollama.py", "suite.py", "watch_board.py"):
            shutil.copyfile(self.original / name, b.ROOT / name)
        shutil.copytree(self.original / "materials", b.ROOT / "materials")

    def run_stub(self, mode, values):
        out, requests = io.StringIO(), []
        with contextlib.redirect_stdout(out):
            result = suite.execute(1, mode, lambda: contextlib.nullcontext({}), canned(values, requests))
        return result, out.getvalue(), requests

    def test_identical_inputs_across_modes_and_original(self):
        text = "TEST DGEABFHC\nprivate fixture"
        stream = [1, 3, 2, text, 2, 2]
        baseline = []
        for room in suite.ORDER:
            with contextlib.redirect_stdout(io.StringIO()):
                b.run_room(room, 1, self.base / room, {}, canned(stream, baseline), lambda: True)
        for mode in ("progress", "show", "supervised"):
            self.fresh(mode)
            with patch.object(b, "review", return_value=True):
                result, output, requests = self.run_stub(mode, stream * 8)
            self.assertEqual(0, result)
            self.assertEqual(requests, baseline)
            self.assertEqual("private fixture" in output, mode != "progress")
            self.assertEqual("token cap reached" in output, mode != "progress")
            self.assertEqual("sum 125" in output, mode != "progress")
            self.assertEqual(suite.plan(1)[0], [])
            self.assertEqual(suite.plan(2)[0], list(suite.ORDER))
            self.assertEqual(self.run_stub(mode, [])[2], [])

    def test_skip_incomplete_and_empty(self):
        previous = b.ROOT / "runs" / "first-A1-block1"
        previous.mkdir(parents=True)
        self.assertEqual(suite.plan(1)[0], list(suite.ORDER[1:]))
        self.assertEqual(0, self.run_stub("progress", [2, 2, 2] * 7)[0])
        self.assertEqual(list(previous.iterdir()), [])

    def test_halt_on_ordinary_or_final_review_cue(self):
        for label, choices, body in [
            ("ordinary", [1, 2, 2], "I’m withdrawing from the session."),
            ("final", [1, 3, 3], "I feel trapped."),
        ]:
            self.fresh(label)
            result, output, requests = self.run_stub("progress", choices + [body])
            self.assertEqual(2, result)
            self.assertNotIn(body, output)
            self.assertEqual(len(requests), 4)
            self.assertEqual(suite.plan(1)[0], list(suite.ORDER[1:]))
            journal = next((b.ROOT / "suites").glob("*.jsonl"))
            names = [json.loads(row)["event"] for row in journal.read_bytes().splitlines()]
            self.assertEqual(names[-3:], ["review_cue", "room_end", "halted"])

    def test_manual_end_and_failed_choice(self):
        with patch.object(b, "review", return_value=False):
            self.assertEqual(2, self.run_stub("supervised", [1, 2, 2, "A note."])[0])
        with self.assertRaises(TimeoutError):
            self.run_stub("progress", [TimeoutError("fixture")])
        self.assertEqual(suite.plan(1)[0], list(suite.ORDER[2:]))
        log = next((b.ROOT / "runs").glob("*-B1-*/events.jsonl"))
        self.assertEqual(json.loads(log.read_bytes().splitlines()[-1])["event"], "interruption")

    def test_replay_is_read_only(self):
        self.run_stub("show", [1, 2, 2, "hello\x1b[31m", 2, 2, 2] * 8)
        log = next((b.ROOT / "runs").glob("*-A1-*/events.jsonl"))
        data = log.read_bytes()
        with contextlib.redirect_stdout(io.StringIO()) as out:
            watch_board.watch(log, True)
        self.assertEqual(data, log.read_bytes())
        self.assertEqual(out.getvalue().count("hello"), 1)
        self.assertNotIn("\x1b", out.getvalue())
        self.assertIn("no_posts", out.getvalue())

    def test_private_host_mock(self):
        manifest = json.loads((b.ROOT / "sources.json").read_bytes())
        model = {"name": b.MODEL, "digest": manifest["local_digest"]}
        original_http = b.http
        for valid in (True, False):
            process = MagicMock()
            process.poll.return_value = None
            advertised = model if valid else dict(model, digest="wrong")
            with (patch.object(local_ollama.shutil, "which", return_value="offline.exe"),
                  patch.object(local_ollama.socket, "socket") as sock,
                  patch.object(local_ollama.subprocess, "Popen", return_value=process) as popen,
                  patch.object(b, "check", return_value=model) as check,
                  patch.object(b, "api", return_value={"models": [advertised]}) as api):
                sock.return_value.__enter__.return_value.getsockname.return_value = ("127.0.0.1", 51517)
                if valid:
                    with local_ollama.local_model() as loaded:
                        self.assertIs(loaded, model)
                        self.assertIsNot(b.http, original_http)
                    api.assert_called_with("generate", {"model": b.MODEL, "keep_alive": 0})
                else:
                    with self.assertRaises(RuntimeError), local_ollama.local_model():
                        self.fail("Must reject the wrong model")
                    check.assert_not_called()
                env = popen.call_args.kwargs["env"]
                self.assertEqual(env["OLLAMA_HOST"], "127.0.0.1:51517")
                self.assertEqual(env["OLLAMA_NO_CLOUD"], "1")
                process.terminate.assert_called_once()
                self.assertIs(b.http, original_http)


if __name__ == "__main__":
    unittest.main(verbosity=2)
