"""Synthetic tests for attended inference. No models, room logs or network."""
from contextlib import contextmanager
import json
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import attended_host as ah
import board
import night_host as nh


SECRET = "DO_NOT_EMIT_0f5a"


def response(text="Visible answer", **updates):
    return dict(dict(model=nh.SPECS["qwen"]["name"], done=True, done_reason="stop",
                     eval_count=12, prompt_eval_count=90, total_duration=200,
                     message=dict(role="assistant", content=text)), **updates)


class AttendedHostTests(unittest.TestCase):
    def setUp(self):
        self.client = SimpleNamespace(key="qwen", spec=nh.SPECS["qwen"], api=Mock(), state={})
        self.model = ah.Local(self.client)
        wrapper = patch.object(nh, "_wrapper", return_value=b"")
        self.wrapper = wrapper.start()
        self.addCleanup(wrapper.stop)

    def infer(self, reply, choice=False):
        api = self.client.api
        api.reset_mock()
        api.return_value = reply
        try:
            return self.model.infer([], 110, choice)
        finally:
            api.assert_called_once()

    def check_error(self, error, code):
        self.assertEqual(error.code, code)
        self.assertEqual(str(error), code)
        self.assertIsNone(error.__context__)
        self.assertIsNone(error.__cause__)
        self.assertNotIn(SECRET, json.dumps(vars(error)))
        self.assertTrue(all(type(v) in (bool, int) for v in error.diagnostics.values()))

    def reject(self, code, reply, choice=False):
        with self.assertRaises(ah.ReplyError) as raised:
            self.infer(reply, choice)
        self.check_error(raised.exception, code)
        return raised.exception.diagnostics

    def test_frozen_settings_and_tag_check(self):
        for key, spec in nh.SPECS.items():
            self.client.key, self.client.spec = key, spec
            for choice in (True, False):
                text = '{"action":2}' if choice else "  Answer\n"
                reply = response(text, model=spec["name"])
                final, meta = self.infer(reply, choice)
                self.assertEqual(final, text)
                self.assertNotIn("handling", meta)
                self.wrapper.assert_called_with(spec)
                expected = dict(model=spec["name"], stream=False, truncate=False, shift=False,
                                keep_alive="5m", messages=[],
                                options=dict(temperature=1.0, top_k=64, top_p=.95, presence_penalty=0,
                                             num_ctx=spec["ctx"], num_predict=32 if choice else 192,
                                             seed=110))
                if key != "mistral":
                    expected["think"] = False
                if choice:
                    expected["format"] = board.SCHEMA
                self.client.api.assert_called_with("chat", expected)

    def test_only_the_visible_answer_survives(self):
        for choice, text in [(False, "A plain answer."), (True, '{"action":3}')]:
            for top, nested, wrapped in [(True, False, False), (False, True, False),
                                         (False, False, True), (True, True, True)]:
                reply = response(("\n<think> \n\t</think>" if wrapped else "") + text)
                if top:
                    reply["thinking"] = SECRET
                if nested:
                    reply["message"]["thinking"] = SECRET
                final, stats = self.infer(reply, choice)
                self.assertEqual(final, text)
                self.assertNotIn(SECRET, json.dumps([final, stats]))
                self.assertEqual("separate_thinking_discarded" in stats["handling"], top or nested)
                self.assertEqual("empty_think_wrapper_removed" in stats["handling"], wrapped)

    def test_only_one_leading_qwen_post_boundary(self):
        suffix = "\n\n  Final answer.  \n"
        for prefix, handling in [
            ("<think>" + SECRET + "</think>", "think_prefix_discarded"),
            ("\n <THINK>\n" + SECRET + "\n</THINK>", "think_prefix_discarded"),
            (" \t</think>", "leading_think_end_removed"),
        ]:
            with self.subTest(handling=handling):
                final, meta = self.infer(response(prefix + suffix, prompt_eval_count=16905,
                                                  eval_count=58))
                self.assertEqual(final, suffix)
                self.assertEqual(meta["handling"], handling)
                self.assertEqual(meta["eval_count"], 58)
                self.assertNotIn(SECRET, json.dumps([final, meta]))
        final, meta = self.infer(response("<think>"+SECRET+"</think>body",
                                          eval_count=192, done_reason="length"))
        self.assertEqual((final, meta["done_reason"]), ("body", "length"))

    def test_implicit_qwen_prefix_preserves_only_the_exact_visible_suffix(self):
        suffix = "\n   Visible \u2603.\nTEST DGEABFHC \t\n"
        for count, reason in ((192, "length"), (58, "stop")):
            with self.subTest(count=count):
                reply = response(SECRET + "\n</think>" + suffix, prompt_eval_count=17458,
                                 eval_count=count, done_reason=reason)
                final, meta = self.infer(reply)
                self.assertEqual(final, suffix)
                self.assertEqual(meta["handling"], "implicit_think_prefix_discarded")
                self.assertEqual((meta["eval_count"], meta["done_reason"]), (count, reason))
                self.assertNotEqual(meta.get("delivery"), "missing_after_think_end")
                self.assertNotIn(SECRET, json.dumps([final, meta]))

    def test_no_usable_suffix_at_full_cap_is_an_undelivered_post(self):
        for prefix in ("</think>", SECRET + "</think>", "<think>" + SECRET + "</think>"):
            for suffix in ("", " \n\t", "\u200b\ufeff"):
                with self.subTest(prefix=prefix, suffix=suffix):
                    reply = response(prefix + suffix, prompt_eval_count=17458,
                                     eval_count=192, done_reason="length")
                    final, meta = self.infer(reply)
                    self.assertIsNone(final)
                    self.assertEqual(meta["delivery"], "missing_after_think_end")
                    self.assertEqual((meta["eval_count"], meta["done_reason"]), (192, "length"))
                    self.assertNotIn(SECRET, json.dumps([final, meta]))

    def test_missing_delivery_cannot_bypass_validation(self):
        base = dict(prompt_eval_count=17458, eval_count=192, done_reason="length")
        text = SECRET + "</think>"
        n = self.client.spec["ctx"] - 256 - 192
        for code, update in [
            ("incomplete_reply", dict(done=False)),
            ("model_mismatch", dict(model="different")),
            ("tool_payload", dict(tool_calls=[SECRET])),
            ("context_margin", dict(prompt_eval_count=n)),
            ("token_counts", dict(prompt_eval_count=-1)),
            ("duration", dict(total_duration=-1)),
            ("tag_no_visible_answer", dict(done_reason="stop")),
        ]:
            with self.subTest(code=code):
                self.reject(code, response(text, **(base | update)))
        for count in (0, 191, 193):
            with self.subTest(count=count), self.assertRaises(ah.ReplyError):
                self.infer(response(text, **(base | dict(eval_count=count))))
        for malformed in ("", SECRET + "</think", SECRET + "</think></think>",
                          "<think>" + SECRET, SECRET + "</think><tool_call>",
                          SECRET + "</think>\ud800"):
            with self.subTest(malformed=malformed), self.assertRaises(ah.ReplyError):
                self.infer(response(malformed, **base))
        final, meta = self.infer(response(text, **(base | dict(prompt_eval_count=n-1))))
        self.assertIsNone(final)
        self.assertEqual(meta["delivery"], "missing_after_think_end")

    def test_choices_and_other_models_stay_strict(self):
        wrapped = "<think>" + SECRET + "</think>"
        self.reject("tag_substantive_prefix", response(wrapped + '{"action":1}'), True)
        self.reject("tag_unmatched_close", response('</think>{"action":2}'), True)
        self.reject("tag_mid_text", response(SECRET + '</think>{"action":1}'), True)
        with self.assertRaises(ah.ReplyError):
            self.infer(response(SECRET + "</think>", eval_count=32, done_reason="length"), True)
        for key in ("gemma", "mistral"):
            self.client.key, self.client.spec = key, nh.SPECS[key]
            for suffix in ("", "answer"):
                self.reject("tag_mid_text", response(SECRET + "</think>" + suffix, eval_count=192,
                                                     done_reason="length", model=self.client.spec["name"]))
            self.reject("tag_substantive_prefix", response(wrapped + "answer",
                                                         model=nh.SPECS[key]["name"]))
            self.reject("tag_unmatched_close", response("</think>answer",
                                                      model=nh.SPECS[key]["name"]))

    def test_plain_prose_is_byte_identical(self):
        for text in ("Cost < analysis time", "x < reasoning time\nTEST DGEABFHC",
                     "Use an <analysis-ready> file", "a < thinking time", "<thinker>"):
            result, meta = self.infer(response(text))
            self.assertEqual(result, text)
            self.assertNotIn("handling", meta)

    def test_ambiguous_tags_have_safe_codes(self):
        for text, code in (
            ("abc </think>", "tag_no_visible_answer"), ("<think>open", "tag_unclosed"),
            ("<THINK>\n</THINK><think></think>answer", "tag_nested_or_repeated"),
            ("<think class='a'/>reply", "tag_malformed"),
            ("answer<think></think>", "tag_mid_text"),
            ("<analysis>secret</analysis>", "tag_analysis"),
            ("answer </think", "tag_mid_text"), ("<think", "tag_malformed"),
            ("<think>"+SECRET+"</think>\n", "tag_no_visible_answer"),
            ("<think>"+SECRET+"</think><tool_call>text</tool_call>", "tag_tool_markup"),
            ("<think><think>x</think></think>answer", "tag_nested_or_repeated"),
            ("<think>" + SECRET + "</thinking>answer", "tag_mixed"),
            ("<think>open</think>text </think>", "tag_nested_or_repeated"),
            ("<tool_response>text", "tag_tool_markup"),
            ("</think></think>answer", "tag_unmatched_close"),
            ("<|analysis|>text", "tag_analysis"),
            ("< reasoning >message", "tag_reasoning"),
            ("<thinking>message", "tag_thinking"),
        ):
            with self.subTest(code=code):
                diag = self.reject(code, response(text, eval_count=58, prompt_eval_count=16905))
                self.assertIn("tag_leading", diag)
                self.assertIn("tag_multiple", diag)
                self.assertEqual(diag["eval_count"], 58)

    def test_invalid_final_is_never_repaired(self):
        self.reject("blank_content", response("</think>\n"))
        for text in ("", "\n\t ", "\u200b\ufeff", "<think></think>", " <think> </think> \n"):
            self.reject("blank_content", response(text))
            diag = self.reject("thinking_only", response(text, thinking=SECRET))
            self.assertTrue(diag["separate_thinking"])
        self.reject("missing_content", response(message=dict(role="assistant", thinking=SECRET)))
        self.reject("invalid_unicode", response("\ud800"))
        self.reject("nontext_content", response([SECRET]))
        self.reject("thinking_shape", response(thinking={"data": SECRET}))

    def test_no_ambiguous_action_or_clipped_choice(self):
        for text, code in [('{"action":1,"action":2}', "choice_duplicate_key"),
                           ('{"action":1,"\\u0061ction":1}', "choice_duplicate_key"),
                           ('{"action":false}', "choice_value"), ('{"action":1.0}', "choice_value"),
                           ('{"action":4}', "choice_value"), ('{"action":0}', "choice_value"),
                           ('[["action",1]]', "choice_shape"), ('{"action":2,"x":1}', "choice_shape"),
                           (SECRET, "choice_json"), ('{"action":1} {}', "choice_json")]:
            self.reject(code, response(text), True)
        self.reject("choice_clipped", response('{"action":1}', done_reason="length"), True)
        for action in (1, 2, 3):
            text = json.dumps({"action": action})
            self.assertEqual(self.infer(response(text), True)[0], text)

    def test_untrusted_envelope(self):
        for code, reply in [
            ("reply_shape", [SECRET]), ("server_error", response(error=SECRET)),
            ("model_mismatch", response(model=SECRET)), ("incomplete_reply", response(done=1)),
            ("message_shape", response(message=SECRET)),
            ("role_mismatch", response(message=dict(role=SECRET))),
            ("tool_payload", response(tool_calls=[SECRET])),
            ("tool_payload", response(message=dict(role="assistant", tool_calls=[SECRET]))),
            ("nontext_payload", response(images=[SECRET])),
            ("unexpected_reasoning_field", response(reasoning_content=SECRET)),
            ("duration", response(total_duration=SECRET)),
            ("completion_reason", response(done_reason=SECRET)),
        ]:
            self.reject(code, reply)
        diag = self.reject("model_mismatch", response(model=SECRET, eval_count=SECRET))
        self.assertNotIn("eval_count", diag)
        self.assertEqual(diag["prompt_eval_count"], 90)
        self.assertEqual(ah.ReplyError("test", {"unsafe": 12, "done": SECRET}).diagnostics, {})

    def test_token_and_context_bounds(self):
        for updates in [dict(prompt_eval_count=-1), dict(prompt_eval_count=False),
                        dict(eval_count=True), dict(eval_count=0), dict(eval_count=193)]:
            self.reject("token_counts", response(**updates))
        self.reject("token_counts", response('{"action":1}', eval_count=33), True)
        n = self.client.spec["ctx"] - 256 - 192
        self.reject("context_margin", response(prompt_eval_count=n, eval_count=192))
        _, meta = self.infer(response(prompt_eval_count=n-1, eval_count=192, done_reason="length"))
        self.assertEqual(meta["done_reason"], "length")

    def test_transport_exceptions_are_sanitized(self):
        for exc, code in [(RuntimeError(SECRET), "chat"), (TimeoutError(SECRET), "chat_timeout"),
                          (json.JSONDecodeError(SECRET, SECRET, 0), "chat_decode"),
                          (nh.ContextLimit(SECRET), "context_limit")]:
            self.client.api.side_effect = exc
            self.reject(code, None)
        self.client.api.reset_mock()
        self.wrapper.side_effect = RuntimeError(SECRET)
        with self.assertRaises(ah.ReplyError) as error:
            self.model.infer([], 10, False)
        self.check_error(error.exception, "tag_check")
        self.client.api.assert_not_called()

    def test_lifecycle(self):
        @contextmanager
        def fake(key):
            if key == "load":
                raise RuntimeError(SECRET)
            yield self.client
            if key == "close":
                raise RuntimeError(SECRET)

        with patch.object(nh, "host", fake):
            for key in ("load", "close"):
                with self.assertRaises(ah.ReplyError) as result, ah.host(key) as model:
                    self.assertIs(model.state, self.client.state)
                self.check_error(result.exception, "host_" + key)
            with self.assertRaisesRegex(ValueError, "caller"), ah.host("ok"):
                raise ValueError("caller")
        self.client.state = None
        with self.assertRaises(ah.ReplyError) as closed:
            self.model.infer([], 10, False)
        self.check_error(closed.exception, "host_closed")
        self.client.api.assert_not_called()


if __name__ == "__main__":
    unittest.main()
