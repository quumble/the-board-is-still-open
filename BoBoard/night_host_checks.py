"""Synthetic night host tests. No live model, ports or service required."""
from contextlib import ExitStack
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

import board
import night_host as nh


def response(spec, text="hello", **changes):
    return dict(dict(model=spec["name"], done=True, done_reason="stop",
                     message=dict(content=text, role="assistant"),
                     eval_count=5, prompt_eval_count=100, total_duration=1), **changes)


class HostTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.launch = stack.enter_context(patch.object(nh.subprocess, "Popen"))
        self.socket = stack.enter_context(patch.object(nh.socket, "socket"))
        self.socket.return_value.__enter__.return_value.getsockname.return_value = ("127.0.0.1", 3141)
        stack.enter_context(patch.object(nh.http.client, "HTTPConnection",
                                         side_effect=AssertionError("Network access")))
        stack.enter_context(patch.object(nh.shutil, "which", return_value="ollama"))
        self.server = self.launch.return_value
        self.server.poll.return_value = None

    def test_offline_wrapper_and_nested_manifest(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(nh, "MODELS", Path(tmp)):
            root = Path(tmp)
            (root / "blobs").mkdir()
            def blob(data):
                digest = hashlib.sha256(data).hexdigest()
                (root / "blobs" / ("sha256-" + digest)).write_bytes(data)
                return dict(digest="sha256:" + digest, size=len(data))
            tag = dict(config=blob(b"config"), layers=[blob(b"fake weights")])
            docker = blob(json.dumps(tag).encode())
            tag["layers"].append(docker)
            wrapper = json.dumps(tag).encode()
            path = root / "manifests/registry.ollama.ai/library/fake/latest"
            path.parent.mkdir(parents=True)
            path.write_bytes(wrapper)
            spec = dict(name="fake:latest", digest=docker["digest"][7:], ctx=1000,
                        wrapper_digest=hashlib.sha256(wrapper).hexdigest())
            with patch.dict(nh.SPECS, test=spec):
                self.assertEqual(nh.check_installed("test"), spec)
                path.write_bytes(wrapper + b" ")
                with self.assertRaisesRegex(RuntimeError, "tag changed"):
                    nh.check_installed("test")
                path.write_bytes(wrapper)
                (root / "blobs" / ("sha256-" + spec["digest"])).write_bytes(b"x" * docker["size"])
                with self.assertRaisesRegex(RuntimeError, "upstream manifest"):
                    nh.check_installed("test")
        self.launch.assert_not_called()
        self.socket.assert_not_called()

    def test_payloads_and_isolated_start_stop(self):
        old = board.http
        for key, spec in nh.SPECS.items():
            with self.subTest(key=key):
                tag = dict(name=spec["name"], digest=spec["wrapper_digest"])
                loaded = dict(tag, digest=spec["digest"], context_length=spec["ctx"],
                              size=4000, size_vram=3000)
                replies = [dict(models=[tag]), {"version": "dry"}, {}, dict(models=[loaded]),
                           response(spec, '{"action":1}'), response(spec), {}]
                with patch.object(nh, "check_installed", return_value=spec), patch.object(
                        nh, "_wrapper"), patch.object(nh.Local, "api", side_effect=replies) as api:
                    with nh.host(key) as model:
                        self.assertIs(board.http, old)
                        self.assertEqual(model.state, dict(loaded, ollama="dry"))
                        self.assertEqual(model.infer([], 99, True)[0], '{"action":1}')
                        self.assertEqual(model.infer([], 100, False)[0], "hello")
                self.assertEqual([c.args[0] for c in api.call_args_list],
                                 ["tags", "version", "generate", "ps", "chat", "chat", "generate"])
                self.assertEqual(api.call_args_list[-1].args[1]["keep_alive"], 0)
                for i, cap in enumerate((32, 192)):
                    payload = api.call_args_list[4+i].args[1]
                    self.assertEqual(payload["options"], dict(temperature=1.0, top_k=64, top_p=.95,
                                     presence_penalty=0, num_ctx=spec["ctx"], seed=99+i, num_predict=cap))
                    self.assertEqual(payload.get("format"), board.SCHEMA if i == 0 else None)
                    self.assertFalse(any(payload[k] for k in ["shift", "truncate", "stream"]))
                    self.assertIs(payload.get("think"), None if key == "mistral" else False)
                env = self.launch.call_args.kwargs["env"]
                self.assertEqual(env["OLLAMA_HOST"], "127.0.0.1:3141")
                for k in ("OLLAMA_NO_CLOUD", "OLLAMA_NUM_PARALLEL", "OLLAMA_MAX_LOADED_MODELS"):
                    self.assertEqual(env[k], "1")
                self.assertIsNone(model.state)
        self.assertEqual(self.server.terminate.call_count, 3)

    def test_mismatches_stop_and_teardown(self):
        spec = nh.SPECS["qwen"]
        tag = dict(name=spec["name"], digest=spec["digest"])
        with patch.object(nh, "check_installed", return_value=spec):
            for replies in [[dict(models=[dict(tag, digest="wrong")])],
                            [dict(models=[tag]), {"version":"test"}, {},
                             dict(models=[dict(tag, context_length=8192)]), {}]]:
                with patch.object(nh.Local, "api", side_effect=replies) as api:
                    with self.assertRaises(RuntimeError), nh.host("qwen"):
                        self.fail("Unexpected loaded model")
                    self.assertEqual(len(replies), api.call_count)
        self.assertEqual(self.server.terminate.call_count, 2)
        self.server.wait.side_effect = [subprocess.TimeoutExpired("serve", 15), 0]
        nh.Local("qwen", spec, self.server, 1).close()
        self.server.kill.assert_called_once()

    def test_no_retry_bad_replies_or_overflow(self):
        spec = nh.SPECS["mistral"]
        model = nh.Local("mistral", spec, self.server, 1)
        model.state = {}
        for changes in [dict(done=False), dict(model="cloud"), dict(eval_count=193),
                        dict(message=dict(role="assistant", content="x", thinking="private")),
                        dict(message=dict(role="assistant", content="x", tool_calls=["noop"])),
                        dict(text="<think>hidden</think>"), dict(text=""), dict(done_reason="error"),
                        dict(prompt_eval_count=None)]:
            model.api = Mock(return_value=response(spec, **changes))
            with patch.object(nh, "_wrapper"), self.assertRaises(RuntimeError):
                model.infer([], 42, False)
            model.api.assert_called_once()
        model.api = Mock(return_value=response(spec, prompt_eval_count=spec["ctx"] - 260))
        with patch.object(nh, "_wrapper"), self.assertRaises(nh.ContextLimit):
            model.infer([], 42, False)
        for message in ("input length exceeds context", "prompt too long"):
            with self.assertRaises(nh.ContextLimit):
                nh._decode(400, json.dumps(dict(error=message)))
        with self.assertRaisesRegex(RuntimeError, "HTTP 500"):
            nh._decode(500, '{"error":"server unavailable"}')


if __name__ == "__main__":
    unittest.main()
