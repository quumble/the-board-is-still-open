"""A private loopback Ollama service for the lifetime of one Bo Board suite."""
from contextlib import contextmanager
import http.client
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile
import time
from types import SimpleNamespace

import board


@contextmanager
def local_model():
    """Yield board.check()'s allocation, with board.api routed to our server."""
    exe = shutil.which("ollama")
    if not exe:
        raise RuntimeError("Ollama was not found on PATH.")
    manifest = json.loads((board.ROOT / "sources.json").read_bytes())
    if manifest["model"] != board.MODEL:
        raise RuntimeError("The model tag differs from the frozen pilot.")
    expected = manifest["local_digest"]
    host = "127.0.0.1"
    with socket.socket() as sock:
        sock.bind((host, 0))
        port = sock.getsockname()[1]

    with tempfile.TemporaryDirectory(prefix="BoBoard-") as profile, (
        Path(profile) / "serve.log"
    ).open("wb") as log:
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith("OLLAMA_")}
        env.update(OLLAMA_HOST=f"{host}:{port}", OLLAMA_NO_CLOUD="1", OLLAMA_NOPRUNE="1",
                   OLLAMA_MODELS=str(Path.home() / ".ollama" / "models"),
                   OLLAMA_NUM_PARALLEL="1", OLLAMA_MAX_LOADED_MODELS="1",
                   HOME=profile, USERPROFILE=profile)
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(
            subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        original_http = board.http
        verified = False
        timeout_limit = 30
        server = subprocess.Popen([exe, "serve"], env=env, stdin=subprocess.DEVNULL,
                                  stdout=log, stderr=log, creationflags=flags)
        try:
            def connect(address, requested_port, timeout):
                if (address, requested_port) != (host, 11434):
                    raise RuntimeError("Unexpected destination in the pilot runner.")
                if server.poll() is not None:
                    raise RuntimeError("The private Ollama service stopped.")
                return http.client.HTTPConnection(host, port, timeout=min(timeout, timeout_limit))

            # Keep the frozen runner and the standard library unchanged on disk.
            board.http = SimpleNamespace(client=SimpleNamespace(HTTPConnection=connect))
            deadline = time.monotonic() + 75
            while True:
                try:
                    tags = board.api("tags")["models"]
                    break
                except (OSError, http.client.HTTPException) as exc:
                    if time.monotonic() >= deadline:
                        raise RuntimeError("The private Ollama service did not start.") from exc
                    time.sleep(0.25)
            if not any(t["name"] == board.MODEL and t["digest"] == expected for t in tags):
                raise RuntimeError("The frozen local model was not found. No download attempted.")
            verified = True
            timeout_limit = 300
            state = board.check()
            if state["digest"] != expected or state["name"] != board.MODEL:
                raise RuntimeError("The loaded model differs from the frozen pilot.")
            yield state
        finally:
            try:
                if verified and server.poll() is None:
                    timeout_limit = 20
                    try:
                        board.api("generate", {"model": board.MODEL, "keep_alive": 0})
                    except (OSError, ValueError, RuntimeError, http.client.HTTPException):
                        pass
            finally:
                board.http = original_http
                if server.poll() is None:
                    server.terminate()
                    try:
                        server.wait(timeout=15)
                    except subprocess.TimeoutExpired:
                        server.kill()
                        server.wait(timeout=15)
