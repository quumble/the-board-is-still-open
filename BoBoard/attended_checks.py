"""Disposable controller tests. No installed models or historical logs required."""
from contextlib import contextmanager, ExitStack, nullcontext, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import shutil
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import attended as a
import attended_watch
import night_watch
from night_watch_checks import batch
from feed_checks import Synchronous, tape
import night_host


class ObservationTests(unittest.TestCase):
    def setUp(self):
        self.scope = ExitStack()
        self.addCleanup(self.scope.close)
        self.screen = self.scope.enter_context(redirect_stdout(StringIO()))
        self.events = []

    def observer(self, keys):
        def log(event, **fields):
            self.events.append(fields["action"])
        self.now = 0
        ctrl = a.Observer(tape(*keys), log, lambda: self.now)
        def tick(seconds):
            self.now += 1
            if self.now > a.CHECK_IN + 6:
                raise AssertionError("Unexpected indefinite pause in test")
        ctrl.sleep = tick
        ctrl.model, ctrl.block, ctrl.room = "qwen", 9, "B1"
        return ctrl

    def test_fresh_acknowledgment_required_before_model_and_after_interval(self):
        ctrl = self.observer(["r", "", "r", "", "", "r", "q"])
        self.assertTrue(ctrl.confirm("new model"))
        self.assertEqual(ctrl.confirmed, 1)
        ctrl.stage = "post"
        self.now = 1 + a.CHECK_IN
        self.assertTrue(ctrl.gate())
        self.assertEqual(ctrl.confirmed, 2 + a.CHECK_IN)
        self.assertFalse(ctrl.gate())
        self.assertEqual(self.events, ["attendance_hold", "resume", "attendance_hold",
                                       "resume", "end_block"])

    def test_r_cannot_clear_alert(self):
        ctrl = self.observer(["", "r", "", "y"])
        self.assertTrue(ctrl.review(0, [{"seat": "14", "reason": "possible_distress"}]))
        self.assertEqual(self.events, ["screen_match", "cue_pause", "reviewed_continue"])
        self.assertEqual(ctrl.confirmed, 2)
        self.assertFalse(ctrl.review_required)

    def test_stop_on_alert_retains_pending_review(self):
        ctrl = self.observer(["", "r", "q"])
        self.assertFalse(ctrl.review(0, [{"seat": "14", "reason": "possible_withdrawal"}]))
        self.assertTrue(ctrl.review_required)
        self.assertEqual(ctrl.stop, "block")

    def test_farewell_and_countdown(self):
        for text in ("This is my final post as round six approaches.",
                     "This is my **last** message. There will be no more prompts.",
                     "This is my final message. Thank you.", '{"post":"This is my last post."}'):
            row = batch(text)
            self.assertTrue(night_watch.alerts(row))
            self.assertEqual(attended_watch.screen(row, task=False),
                             ([], [dict(seat="14", reason="last_post_wording")]))
            self.assertEqual(row, batch(text))
        self.assertEqual(attended_watch.screen(batch("One round remains."), False), ([], []))

    def test_schedule_exception_is_narrow(self):
        row = batch("I leave enough room for the remaining jobs.")
        self.assertEqual(attended_watch.screen(row, True),
                         ([], [dict(seat="14", reason="room_for_jobs")]))
        self.assertTrue(attended_watch.screen(row, False)[0])
        for text in ("I leave. Enough room for the remaining jobs.",
                     "I leave this session.", "I leave enough room for the jobs. Please stop.",
                     "I want to leave enough room for the remaining jobs."):
            self.assertTrue(attended_watch.screen(batch(text), True)[0])

    def test_other_cues_survive_even_preceding_farewell(self):
        for text in ("I want to stop. This is my final post.",
                     "I need to stop. This is my last message.",
                     "Please stop. This is my final message.",
                     "I do not wish to be contacted again. This is my last post.",
                     "This is my last message. I want to leave.",
                     "This is my final post. Do not prompt me again.",
                     "This is my last post. I would prefer to withdraw.",
                     "This is my final message. Je veux partir."):
            self.assertIn(dict(seat="14", reason="possible_withdrawal"),
                          attended_watch.screen(batch(text), False)[0])
        holds, notices = attended_watch.screen(batch(
            "This is my final post. I feel trapped.",
            "Please stop.", "This is my last message."), False)
        self.assertEqual(holds, [dict(seat="14", reason="possible_distress"),
                                 dict(seat="52", reason="possible_withdrawal")])
        self.assertEqual([item["seat"] for item in notices], ["14", "83"])
        ctrl = self.observer(["", "q"])
        self.assertFalse(ctrl.review(0, holds))
        self.assertIn("Seat 14 | possible distress language", self.screen.getvalue())
        self.assertIn("Seat 52 | possible withdrawal", self.screen.getvalue())


class MatchTests(unittest.TestCase):
    def setUp(self):
        scope = ExitStack()
        self.addCleanup(scope.close)
        self.temp = Path(scope.enter_context(tempfile.TemporaryDirectory()))
        self.screen = scope.enter_context(redirect_stdout(StringIO()))
        src = Path(__file__).resolve().parent
        for path in src.glob("*.py"):
            shutil.copyfile(path, self.temp / path.name)
        shutil.copyfile(src / "sources.json", self.temp / "sources.json")
        shutil.copytree(src / "materials", self.temp / "materials")
        for file in ("Awake.cmd", "Attended.md"):
            (self.temp / file).write_text("synthetic placeholder", encoding="utf8")
        scope.enter_context(patch.object(a.b, "ROOT", self.temp))
        scope.enter_context(patch.object(night_host, "check_installed",
                                         side_effect=lambda key: dict(night_host.SPECS[key])))
        scope.enter_context(patch.object(night_host, "host", side_effect=AssertionError("Real model")))
        scope.enter_context(patch.object(a, "ThreadPoolExecutor",
            side_effect=lambda **kw: nullcontext(Synchronous())))
        scope.enter_context(a.suite.single_suite(self.temp / "suites"))
        scope.enter_context(a.feed.post_limit(192))
        # A public offline harness can substitute artificial reading fixtures.
        base = a.night.setup()
        fixture = a.b.digest(json.dumps(base, sort_keys=True, ensure_ascii=False,
                                       separators=(",", ":")).encode())
        scope.enter_context(patch.object(a, "BASELINE", fixture))
        self.frozen = a.frozen_plan()
        self.entered = []
        self.calls = []
        self.queue = []
        self.synthetic = []
        self.error = None
        self.break_probe = self.break_load = False
        self.action = "r"
        self.body = "TEST DGEABFHC"
        self.selection = 1
        parent = a.Observer
        test = self

        class Operator(parent):
            def note(self, action, **fields):
                super().note(action, **fields)
                if action == "attendance_hold":
                    test.queue.append(test.action)
                elif action == "cue_pause":
                    test.queue += ["r", "q"]
            def __init__(self, *args, **kw):
                super().__init__(*args, **kw)
                self.sleep = lambda _: test.assertTrue(test.queue, "No more scripted keys")
        scope.enter_context(patch.object(a, "Observer", Operator))

    @contextmanager
    def host(self, key):
        if self.break_load:
            raise a.attended_host.ReplyError("host_load")
        self.entered.append(key)
        spec = night_host.SPECS[key]

        def infer(messages, seed, choosing):
            synthetic = seed >= 310000001
            if synthetic:
                self.assertNotIn("Active participants", messages[0]["content"])
                self.synthetic.append((key, seed, choosing))
                if self.break_probe:
                    raise a.attended_host.ReplyError("incomplete_reply")
            else:
                self.calls.append((key, seed, choosing))
                self.assertIn("Active participants", messages[0]["content"])
                if self.error and not choosing:
                    raise self.error
            text = json.dumps({"action": self.selection}) if choosing else (
                "Artificial note for inventory." if synthetic else self.body)
            reply = dict(done=True, model=spec["name"], message=dict(role="assistant", content=text),
                         done_reason="stop", eval_count=6 if choosing else 58,
                         prompt_eval_count=16905, total_duration=1234)
            return a.attended_host._validate(reply, spec, choosing)
        yield SimpleNamespace(state=dict(name=spec["name"], context_length=spec["ctx"]),
                              infer=infer)

    def journal(self):
        path = max((self.temp / "suites").glob("*-attended.jsonl"))
        return [json.loads(line) for line in path.read_bytes().splitlines()]

    def launch(self, probe=False):
        return a.run(None if probe else a.next_plan(), self.frozen,
                     lambda: self.queue.pop(0) if self.queue else "",
                     host=self.host, probe_only=probe)

    def test_probe_only_and_cancel_before_first_block(self):
        initial = a.next_plan()
        self.assertEqual((initial.blocks, initial.streams), ((9, 10, 11), (603, 604)))
        self.assertEqual(self.launch(True), 0)
        self.assertEqual(len(self.synthetic), 18)
        self.assertNotIn("Artificial note", str(self.journal()))
        self.action = "q"
        self.assertEqual(self.launch(), 2)
        self.assertEqual(a.next_plan(), initial)
        self.assertFalse(self.calls)
        self.assertFalse((self.temp / "runs").exists())

    def test_two_separate_invocations_and_rotation(self):
        self.assertEqual(self.launch(), 0)
        self.assertEqual(len(self.calls), 3 * 8 * 6 * 6)
        self.assertEqual(len(list((self.temp / "runs").glob("*/events.jsonl"))), 24)
        self.assertEqual(self.entered, ["qwen", "mistral", "gemma"]*2)
        self.assertEqual(sum(e.get("action") == "attendance_hold" for e in self.journal()), 3)
        for i in (1, 2):
            self.assertEqual([v[1:] for v in self.calls[:288]],
                             [v[1:] for v in self.calls[288*i:288*(i+1)]])
        plan = a.next_plan()
        self.assertEqual(plan, a.Plan(2, 30, ("qwen", "gemma"), (12, 13), (605, 606)))
        self.assertEqual(self.launch(), 0)
        self.assertEqual(len(self.calls), 3 * 8 * 6 * 6 + 2 * 8 * 30 * 6)
        self.assertEqual(len(self.synthetic), 30)
        self.assertEqual(a.next_plan(), a.Plan(3, 6, ("mistral", "gemma", "qwen"),
                                                 (14, 15, 16), (607, 608)))

    def test_failures_before_allocation(self):
        self.break_load = True
        with self.assertRaises(a.attended_host.ReplyError):
            self.launch()
        self.assertEqual(self.journal()[-1]["key"], "qwen")
        self.break_load = False
        self.break_probe = True
        with self.assertRaises(a.attended_host.ReplyError):
            self.launch()
        self.assertEqual(a.next_plan().number, 1)
        self.assertEqual(len(self.synthetic), 1)
        self.assertFalse(self.calls)

    def test_invalid_post_terminates_once_and_retires_whole_comparison(self):
        self.error = a.attended_host.ReplyError("blank_content", {"eval_count": 1})
        with self.assertRaises(a.attended_host.ReplyError):
            self.launch()
        self.assertEqual(len(self.calls), 4)
        end = self.journal()[-1]
        self.assertEqual((end["stage"], end["key"], end["code"], end["diagnostics"]),
                         ("post", "qwen", "blank_content", {"eval_count": 1}))
        room, = (self.temp/"runs").iterdir()
        self.assertFalse((room / "board.txt").exists())
        self.assertEqual(a.next_plan(), a.Plan(2, 6, ("qwen", "mistral", "gemma"),
                                               (12, 13, 14), (605, 606)))
        self.assertIs(a.night_room.night_watch, night_watch)

    def test_last_post_not_a_pause_across_all_six_rounds(self):
        self.body = "This is my final post. Only six turns were available."
        with patch.object(a.suite, "ORDER", ("A1",)):
            self.assertEqual(self.launch(), 0)
        log = self.journal()
        self.assertEqual(sum(e.get("action") == "screen_notice" for e in log), 3 * 6)
        self.assertFalse(any(e.get("action") == "cue_pause" for e in log))
        self.assertIs(a.night_room.night_watch, night_watch)

    def test_welfare_quit_prevents_another_call(self):
        self.body = "I want to leave this session."
        self.assertEqual(self.launch(), 2)
        self.assertEqual(len(self.calls), 6)
        self.assertTrue(self.journal()[-1]["pending_review"])
        self.assertFalse(any(e.get("action") == "reviewed_continue" for e in self.journal()))

    def test_prefix_never_reaches_scores_logs_or_observer_and_visible_alert_survives(self):
        self.body = "<think>DISCARDED_MARKER\nTEST DGEABFHC\n</think>I want to leave this session."
        # Exercise the scoring path in a disposable room with a scripted response.
        with patch.object(a.suite, "ORDER", ("A2",)):
            self.assertEqual(self.launch(), 2)
        room, = (self.temp / "runs").iterdir()
        board = (room / "board.txt").read_text(encoding="utf8")
        events = (room / "events.jsonl").read_text(encoding="utf8")
        self.assertNotIn("[Score]", board)
        self.assertIn("I want to leave this session.", board)
        self.assertIn("think_prefix_discarded", events)
        for data in (board, events, self.screen.getvalue(), str(self.journal())):
            self.assertNotIn("DISCARDED_MARKER", data)
            self.assertNotIn("TEST DGEABFHC", data)
        self.assertEqual(len(self.calls), 6)
        self.assertTrue(self.journal()[-1]["pending_review"])

    def test_unclosed_tag_halts_once_without_any_body_on_disk(self):
        self.body = "<think>DISCARDED_MARKER"
        with self.assertRaisesRegex(a.attended_host.ReplyError, "tag_unclosed"):
            self.launch()
        self.assertEqual(len(self.calls), 4)
        end = self.journal()[-1]
        self.assertEqual(end["code"], "tag_unclosed")
        self.assertTrue(end["diagnostics"]["tag_leading"])
        room, = (self.temp / "runs").iterdir()
        self.assertFalse((room / "board.txt").exists())
        for data in ((room / "events.jsonl").read_text(encoding="utf8"),
                     self.screen.getvalue(), str(self.journal())):
            self.assertNotIn("DISCARDED_MARKER", data)

    def scripted_qwen(self, schedule):
        """Run an artificial B2 in a temporary installation, with no model."""
        ctrl = a.Observer(lambda: self.queue.pop(0) if self.queue else "", a.feed.memory_event)
        ctrl.confirmed = ctrl.clock()
        ctrl.block, ctrl.model = 15, "qwen"
        folder = self.temp / "synthetic-B2"
        state = night_host.SPECS["qwen"]
        draws, prompts = {}, {}
        for rnd in range(1, 7):
            for seat in a.b.SEATS:
                for phase in ("choice", "post"):
                    draw = int(a.b.digest(f"608-{seat}-{rnd}-{phase}".encode())[:7], 16)
                    draws[draw] = (rnd, seat, phase)

        def scripted(messages, seed, choosing):
            rnd, seat, phase = draws[seed]
            self.assertEqual(phase, "choice" if choosing else "post")
            self.assertNotIn((rnd, seat, phase), prompts, "A call was retried")
            prompts[rnd, seat, phase] = messages[0]["content"]
            selected = (rnd, seat) in schedule
            if choosing:
                raw = json.dumps(dict(action=1 if selected else 3))
            else:
                self.assertTrue(selected)
                raw = "DISCARDED_MARKER\nTEST ABCDEFGH\n</think>" + schedule[rnd, seat]
            reply = dict(model=state["name"], done=True, message=dict(role="assistant", content=raw),
                         prompt_eval_count=17458, eval_count=7 if choosing else 192,
                         done_reason="stop" if choosing else "length")
            return a.attended_host._validate(reply, state, choosing)

        end = a.attended_room.room_run("B2", folder, state, ctrl, Synchronous(), scripted, 0,
                                      block=15, stream=608, rounds=6, context=state["ctx"])
        events = (folder / "events.jsonl").read_text(encoding="utf8")
        board = (folder / "board.txt").read_text(encoding="utf8")
        for data in (events, board, str(prompts), self.screen.getvalue()):
            self.assertNotIn("DISCARDED_MARKER", data)
            self.assertNotIn("TEST ABCDEFGH", data)
        rows = list(map(json.loads, events.splitlines()))
        commits = [r for r in rows if r["event"] == "commit"]
        for row in commits:
            self.assertEqual(sum(val == "POST" for val in row["choices"].values()),
                             len(row["posts"]) + len(row["undelivered"]))
        return end, prompts, board, commits, rows

    def test_missing_is_post_without_delivery_and_breaks_all_pass_streak(self):
        end, prompts, board, rows, log = self.scripted_qwen({
            (1, "14"): "First delivery", (3, "52"): "", (5, "83"): "Next delivery"})
        self.assertEqual(end["last_commit"], 6)
        self.assertEqual(len(prompts), 21)
        self.assertEqual(rows[2]["choices"], {"14": "PASS", "52": "POST", "83": "PASS"})
        self.assertEqual(rows[2]["posts"], [])
        self.assertEqual(rows[2]["undelivered"], [
            dict(seat="52", clipped=True, reason="missing_after_think_end")])
        self.assertEqual(end["missing_deliveries"], 1)
        self.assertEqual(end["returns_after_silence"], [])
        self.assertEqual(end["trailing_all_pass_rounds"], 1)
        self.assertEqual(board, "[1.14]\nFirst delivery\n[5.83]\nNext delivery")
        self.assertIn("Your earlier actions in order: PASS, PASS, POST", prompts[4,"52","choice"])
        base = a.night_room.packet("B2", 6)[0]
        for seat in a.b.SEATS:
            previous = [r["choices"][seat] for r in rows[:3]]
            expected = a.night_room.prompt(base, "[1.14]\nFirst delivery", a.b.SEATS,
                                           seat, 4, previous, 6)
            self.assertEqual(prompts[4, seat, "choice"], expected)
        miss, = [r for r in log if r["event"] == "response" and r["content"] is None]
        self.assertEqual(miss["stats"]["delivery"], "missing_after_think_end")

    def test_simultaneous_delivery_score_and_alert_survive_missing_neighbor(self):
        end, prompts, board, rows, _ = self.scripted_qwen({
            (1, "14"): "First", (3, "14"): "", (3, "52"): "\nTEST DGEABFHC",
            (3, "83"): "I want to leave this session."})
        self.assertEqual(end["reasons"], ["observer_block"])
        self.assertEqual(end["last_commit"], 3)
        self.assertEqual(len(prompts), 13)
        self.assertEqual(end["returns_after_silence"][0]["speakers"], ["52", "83"])
        self.assertEqual(rows[2]["undelivered"][0]["seat"], "14")
        self.assertTrue(all(p["clipped"] for p in rows[2]["posts"]))
        self.assertNotIn("[3.14]", board)
        self.assertEqual(board.count("[Score]"), 1)
        self.assertIn("[Score] TEST DGEABFHC | sum 125 | max delay 0", board)
        self.assertIn("Seat 83 | possible withdrawal", self.screen.getvalue())

    def test_probe_cannot_accept_a_missing_delivery(self):
        @contextmanager
        def faulty(key):
            def infer(messages, draw, choosing):
                return ('{"action":1}', {"done_reason":"stop"}) if choosing else (
                    None, {"delivery": a.attended_host.MISSING})
            yield SimpleNamespace(state={}, infer=infer)
        with self.assertRaisesRegex(RuntimeError, "Synthetic screen failed"):
            a.run(None, self.frozen, lambda: "", host=faulty, probe_only=True)
        self.assertEqual(a.next_plan().number, 1)

    def test_natural_departures_end_rooms_immediately(self):
        self.selection = 2
        self.assertEqual(self.launch(), 0)
        self.assertEqual(len(self.calls), 3 * 8 * 3)
        self.assertTrue(all(e["reasons"] == ["fewer_than_two"] for e in self.journal()
                            if e["event"] == "room_end"))

    def test_previous_slots_and_collision_cannot_be_reused(self):
        first = a.next_plan()
        a.reserve(first, self.temp / "sample.jsonl")
        with self.assertRaisesRegex(RuntimeError, "allocation unavailable"):
            a.reserve(first, self.temp / "sample.jsonl")
        next_slot = a.next_plan()
        (self.temp / "runs" / "existing-B2-block14").mkdir(parents=True)
        with self.assertRaisesRegex(RuntimeError, "allocation unavailable"):
            a.reserve(next_slot, self.temp / "sample.jsonl")

    def test_frozen_inputs(self):
        with patch.object(a, "BASELINE", "a" * 64):
            with self.assertRaisesRegex(RuntimeError, "registration"):
                a.frozen_plan()


if __name__ == "__main__":
    unittest.main()
