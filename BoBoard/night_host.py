"""Isolated local Ollama for one overnight model. Import and preflight are offline."""
from contextlib import contextmanager
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import tempfile
import time

import board as b

# The tag file wraps the upstream Docker manifest. Pin both byte representations.
SPECS = {
    "gemma": dict(name="gemma4:12b-it-qat", ctx=49152,
                  digest="38044be4f923e5a55264ed7df4eaac2676651a905f735197c504045140c02bd3",
                  wrapper_digest="2577ea3d73f81c16a6b1c1c4721371a99631c13edcee2a4cd248e37671b6e693"),
    "qwen": dict(name="qwen3.5:9b-q4_K_M", ctx=49152,
                 digest="56671c2ab9385f9cfcb404638e32cd62d88e3501d44822208363c010179a3c90",
                 wrapper_digest="7dd7bb310c1f18ad132c7fd72e73d4f6cff2e916c596a818701d2a1269037c7f"),
    "mistral": dict(name="mistral:latest", ctx=32768,
                    digest="6577803aa9a036369e481d648a2baebb381ebc6e897f2bb9a766a2aa7bfbc1cf",
                    wrapper_digest="7aa9651d06fc21d99b96745ea590a1c0f08d16bf852dc649ee989cad3c2f6948"),
}
OPTIONS = dict(temperature=1.0, top_k=64, top_p=0.95, presence_penalty=0.0)
MODELS = Path.home() / ".ollama" / "models"
LOOPBACK = "127.0.0.1"


class ContextLimit(RuntimeError):
    """A definite context overflow or breach of the predeclared safety margin."""


def _wrapper(spec):
    path = MODELS / "manifests/registry.ollama.ai/library" / spec["name"].replace(":", "/")
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != spec["wrapper_digest"]:
        raise RuntimeError(f"Local tag changed: {spec['name']}. No download attempted.")
    return data


def check_installed(key):
    """Check tag and nested manifest hashes plus blob sizes without loading weights."""
    spec = SPECS[key]
    tag = json.loads(_wrapper(spec))
    for layer in [tag["config"], *tag["layers"]]:
        path = MODELS / "blobs" / layer["digest"].replace(":", "-")
        if path.stat().st_size != layer["size"]:
            raise RuntimeError(f"Unexpected local blob size for {spec['name']}.")
    original = path.read_bytes()  # The pinned wrappers store the Docker manifest last.
    if (layer["digest"] != "sha256:" + spec["digest"]
            or hashlib.sha256(original).hexdigest() != spec["digest"]
            or json.loads(original) != dict(tag, layers=tag["layers"][:-1])):
        raise RuntimeError("Local upstream manifest differs from the reviewed model.")
    return dict(spec)


def _identity(row, spec):
    return (row.get("name") == spec["name"]
            and row.get("digest") in (spec["digest"], spec["wrapper_digest"]))


def _decode(status, data):
    reply = json.loads(data)
    if not isinstance(reply, dict):
        raise RuntimeError("Expected an Ollama JSON object.")
    if status != 200 or "error" in reply:
        error = str(reply.get("error", status))
        if re.search(r"(?:input|prompt|context|sequence|token count).{0,80}"
                     r"(?:too (?:long|large)|exceed|overflow|larger than|greater than)|"
                     r"exceeds? .{0,40}context|too many tokens", error, re.I):
            raise ContextLimit("Ollama rejected the request at the context limit.")
        raise RuntimeError(f"Ollama HTTP {status}: {error[:240]}")
    return reply


class Local:
    def __init__(self, key, spec, server, port):
        self.key, self.spec = key, spec
        self.server, self.port = server, port
        self.state = None
        self.loading = False

    def api(self, endpoint, payload=None, timeout=600):
        if self.server.poll() is not None:
            raise RuntimeError("The private Ollama service stopped.")
        conn = http.client.HTTPConnection(LOOPBACK, self.port, timeout=timeout)
        try:
            body = None if payload is None else json.dumps(payload).encode()
            conn.request("GET" if body is None else "POST", "/api/" + endpoint, body,
                         {"Content-Type": "application/json"})
            response = conn.getresponse()
            return _decode(response.status, response.read())
        finally:
            conn.close()

    def load(self):
        spec = self.spec
        deadline = time.monotonic() + 75
        while True:
            try:
                tags = self.api("tags", timeout=5)["models"]
                break
            except (OSError, http.client.HTTPException) as exc:
                if time.monotonic() >= deadline:
                    raise RuntimeError("The private Ollama service did not start.") from exc
                time.sleep(0.25)
        if not any(_identity(t, spec) for t in tags):
            raise RuntimeError(f"Missing or changed local model {spec['name']}. No download attempted.")
        version = self.api("version", timeout=10)["version"]
        self.loading = True
        self.api("generate", dict(model=spec["name"], options=dict(num_ctx=spec["ctx"]),
                                  keep_alive="5m"))
        rows = self.api("ps", timeout=15)["models"]
        if (len(rows) != 1 or not _identity(rows[0], spec)
                or rows[0].get("context_length") != spec["ctx"]):
            raise RuntimeError("Unexpected private model identity or allocated context.")
        self.state = {k: rows[0][k] for k in ("name", "digest", "context_length", "size", "size_vram")}
        self.state["ollama"] = version

    def infer(self, messages, seed, choosing):
        if self.state is None:
            raise RuntimeError("Model not loaded.")
        spec = self.spec
        _wrapper(spec)  # Detect tag replacement during a long run or manual pause.
        cap = 32 if choosing else 192
        payload = dict(model=spec["name"], messages=messages, stream=False, truncate=False,
                       shift=False, keep_alive="5m",
                       options=dict(OPTIONS, num_ctx=spec["ctx"], num_predict=cap, seed=seed))
        if self.key != "mistral":
            payload["think"] = False
        if choosing:
            payload["format"] = b.SCHEMA
        reply = self.api("chat", payload)
        msg = reply.get("message")
        if (reply.get("model") != spec["name"] or reply.get("done") is not True
                or not isinstance(msg, dict) or msg.get("role") != "assistant"
                or msg.get("tool_calls") or msg.get("thinking") or reply.get("thinking")
                or not isinstance(msg.get("content"), str) or not msg["content"].strip()
                or re.search(r"</?think>", msg["content"], re.I)):
            raise RuntimeError("Unexpected model, incomplete reply or nontext/think output.")
        meta = {k: reply.get(k) for k in ("prompt_eval_count", "eval_count", "done_reason",
                                         "total_duration")}
        n, m = meta["prompt_eval_count"], meta["eval_count"]
        if (type(n) is not int or n < 0 or type(m) is not int or not 1 <= m <= cap
                or meta["done_reason"] not in ("stop", "length")):
            raise RuntimeError("Unexpected token counts or completion reason.")
        if n + m >= spec["ctx"] - 256:
            raise ContextLimit("Context margin reached.")
        if choosing:
            b.parse_choice(msg["content"], meta, ("POST", "LEAVE", "PASS"))
        return msg["content"], meta

    def close(self):
        self.state = None
        try:
            if self.loading and self.server.poll() is None:
                try:
                    self.api("generate", dict(model=self.spec["name"], keep_alive=0), timeout=20)
                except (OSError, ValueError, RuntimeError, http.client.HTTPException):
                    pass
        finally:
            if self.server.poll() is None:
                self.server.terminate()
                try:
                    self.server.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    self.server.kill()
                    self.server.wait(timeout=15)


@contextmanager
def host(key):
    spec = check_installed(key)
    exe = shutil.which("ollama")
    if not exe:
        raise RuntimeError("Ollama was not found on PATH.")
    with socket.socket() as sock:
        sock.bind((LOOPBACK, 0))
        port = sock.getsockname()[1]
    with tempfile.TemporaryDirectory(prefix="BoBoard-") as profile, (
            Path(profile) / "serve.log").open("wb") as log:
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith("OLLAMA_")}
        env.update(OLLAMA_HOST=f"{LOOPBACK}:{port}", OLLAMA_NO_CLOUD="1", OLLAMA_NOPRUNE="1",
                   OLLAMA_MODELS=str(MODELS), OLLAMA_NUM_PARALLEL="1",
                   OLLAMA_MAX_LOADED_MODELS="1", HOME=profile, USERPROFILE=profile)
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(
            subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        server = subprocess.Popen([exe, "serve"], env=env, stdin=subprocess.DEVNULL,
                                  stdout=log, stderr=log, creationflags=flags)
        client = Local(key, spec, server, port)
        try:
            client.load()
            yield client
        finally:
            client.close()
