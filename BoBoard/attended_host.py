"""Attended Ollama adapter. Reuse the frozen local host and issue one chat call."""
from contextlib import ExitStack, contextmanager
import json
import re

import board
import night_host as nh


_MARKER = re.compile(
    r"<(?P<gap>\s*)(?P<closing>/?)\s*(?P<pipe>\|?)\s*"
    r"(?P<family>thinking|think|analysis|reasoning|tool_call|tool_response)(?![\w.-])", re.I)
_OPEN = re.compile(r"<think>", re.I)
_CLOSE = re.compile(r"</think>", re.I)
_FLAGS = {"choosing", "done", "capped", "separate_thinking", "empty_wrapper",
          "tag_leading", "tag_closing", "tag_multiple", "exact_think_end"}
_COUNTS = {"prompt_eval_count", "eval_count"}
POST_CAP = 192
MISSING = "missing_after_think_end"


class ReplyError(RuntimeError):
    """Only static reason codes, flags and token counts may reach the journal."""

    def __init__(self, code, diagnostics=None):
        self.code = code
        self.diagnostics = {
            k: v for k, v in (diagnostics or {}).items()
            if (k in _FLAGS and type(v) is bool)
            or (k in _COUNTS and type(v) is int and 0 <= v <= 2**31 - 1)
        }
        super().__init__(code)


def _call(code, fn, *args):
    # Ollama errors can echo input or output. Never forward their text or cause.
    try:
        return fn(*args)
    except nh.ContextLimit:
        code = "context_limit"
    except TimeoutError:
        code = code + "_timeout"
    except (json.JSONDecodeError, UnicodeError):
        code = code + "_decode"
    except Exception:
        pass
    raise ReplyError(code) from None


class _DuplicateKey(ValueError):
    pass


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise _DuplicateKey
    return obj


def _check_choice(text, diag):
    if diag["capped"]:
        raise ReplyError("choice_clipped", diag)
    try:
        obj = json.loads(text, object_pairs_hook=_unique)
    except _DuplicateKey:
        code = "choice_duplicate_key"
    except (ValueError, RecursionError):
        code = "choice_json"
    else:
        if type(obj) is not dict or set(obj) != {"action"}:
            code = "choice_shape"
        elif type(obj["action"]) is not int or obj["action"] not in (1, 2, 3):
            code = "choice_value"
        else:
            return
    raise ReplyError(code, diag) from None


def _markers(text):
    for match in _MARKER.finditer(text):
        # A spaced less-than sign inside a sentence is not an XML delimiter.
        # Keep detecting compact or truncated tags and explicit closing tags.
        left = text[:match.start()].rstrip(" \t")
        if (match["gap"] and not match["closing"] and not match["pipe"]
                and left and (left[-1].isalnum() or left[-1] in ")]}")
                and not re.match(r"[^<>\r\n]*>", text[match.end():])):
            continue
        yield match


def _visible_text(text, spec, choosing, diag):
    """Handle one unambiguous prefix. Never publish or store a discarded span."""
    tags = list(_markers(text))
    diag["empty_wrapper"] = False
    if not tags:
        return text, None
    first = tags[0]
    start = first.start()
    leading = not text[:start].strip()
    diag.update(tag_leading=leading, tag_closing=bool(first["closing"]),
                tag_multiple=len(tags) > 1)
    # Do not build error strings from reply bytes, even for unusual Unicode.
    families = {tag["family"].casefold() for tag in tags}
    if families.intersection({"tool_call", "tool_response"}):
        raise ReplyError("tag_tool_markup", diag)
    if families != {"think"}:
        code = {"thinking": "tag_thinking", "analysis": "tag_analysis",
                "reasoning": "tag_reasoning"}.get(first["family"].casefold(), "tag_other_reserved")
        raise ReplyError(code if len(families) == 1 else "tag_mixed", diag)
    qwen_post = not choosing and spec["name"] == nh.SPECS["qwen"]["name"]
    bare = _CLOSE.match(text, start)
    diag["exact_think_end"] = bool(bare)
    # Qwen can omit the opening delimiter. Treat the entire prefix as private.
    # A partial tag, another marker or a choice never takes this path.
    if not leading:
        if qwen_post and bare and len(tags) == 1:
            return text[bare.end():], "implicit_think_prefix_discarded"
        raise ReplyError("tag_mid_text", diag)
    if bare:
        if not qwen_post or len(tags) != 1:
            raise ReplyError("tag_unmatched_close", diag)
        # No non-whitespace text before this delimiter, so no implicit prefix
        # is inferred or deleted. Preserve all bytes of the visible suffix.
        return text[bare.end():], "leading_think_end_removed"
    opening = _OPEN.match(text, start)
    if not opening:
        raise ReplyError("tag_malformed", diag)
    if len(tags) == 1:
        raise ReplyError("tag_unclosed", diag)
    close = _CLOSE.match(text, tags[1].start())
    if len(tags) != 2 or not close:
        raise ReplyError("tag_nested_or_repeated", diag)
    empty = not text[opening.end():close.start()].strip()
    diag["empty_wrapper"] = empty
    if not empty and not qwen_post:
        raise ReplyError("tag_substantive_prefix", diag)
    return text[close.end():], ("empty_think_wrapper_removed" if empty else "think_prefix_discarded")


def _validate(reply, spec, choosing):
    diag = {"choosing": choosing}
    if not isinstance(reply, dict):
        raise ReplyError("reply_shape", diag)
    n, m = reply.get("prompt_eval_count"), reply.get("eval_count")
    reason = reply.get("done_reason")
    diag.update(prompt_eval_count=n, eval_count=m, done=reply.get("done") is True,
                capped=reason == "length")
    if "error" in reply:
        raise ReplyError("server_error", diag)
    if reply.get("model") != spec["name"]:
        raise ReplyError("model_mismatch", diag)
    if not diag["done"]:
        raise ReplyError("incomplete_reply", diag)
    msg = reply.get("message")
    if not isinstance(msg, dict):
        raise ReplyError("message_shape", diag)
    if msg.get("role") != "assistant":
        raise ReplyError("role_mismatch", diag)
    for part in (reply, msg):
        if any(part.get(k) not in (None, []) for k in ("tool_calls", "tool_call", "function_call")):
            raise ReplyError("tool_payload", diag)
        if any(part.get(k) not in (None, []) for k in ("images", "audio", "attachments")):
            raise ReplyError("nontext_payload", diag)
        if any(part.get(k) for k in ("analysis", "reasoning", "reasoning_content")):
            raise ReplyError("unexpected_reasoning_field", diag)
        if part.get("thinking") is not None and not isinstance(part["thinking"], str):
            raise ReplyError("thinking_shape", diag)

    # Never read a separate thinking field as a fallback answer.
    diag["separate_thinking"] = bool(msg.get("thinking") or reply.get("thinking"))
    text = msg.get("content")
    if text is None:
        raise ReplyError("missing_content", diag)
    if not isinstance(text, str):
        raise ReplyError("nontext_content", diag)
    text, prefix_handling = _visible_text(text, spec, choosing, diag)
    if any(0xD800 <= ord(c) <= 0xDFFF for c in text):
        raise ReplyError("invalid_unicode", diag)
    if type(n) is not int or n < 0 or type(m) is not int or not 1 <= m <= (32 if choosing else POST_CAP):
        raise ReplyError("token_counts", diag)
    if reason not in ("stop", "length"):
        raise ReplyError("completion_reason", diag)
    if n + m >= spec["ctx"] - 256:
        raise ReplyError("context_margin", diag)
    duration = reply.get("total_duration")
    if duration is not None and (type(duration) is not int or duration < 0):
        raise ReplyError("duration", diag)
    meta = dict(prompt_eval_count=n, eval_count=m, done_reason=reason, total_duration=duration)
    handling = []
    if diag["separate_thinking"]:
        handling.append("separate_thinking_discarded")
    if prefix_handling:
        handling.append(prefix_handling)
    if handling:
        meta["handling"] = "+".join(handling)
    if not any(c.isprintable() and not c.isspace() for c in text):
        if (not choosing and spec["name"] == nh.SPECS["qwen"]["name"]
                and prefix_handling and reason == "length" and m == POST_CAP):
            # A successful POST decision without a deliverable body. None is
            # observer metadata, never a message or a replacement action.
            meta["delivery"] = MISSING
            return None, meta
        if prefix_handling in ("implicit_think_prefix_discarded", "think_prefix_discarded"):
            raise ReplyError("tag_no_visible_answer", diag)
        raise ReplyError("thinking_only" if diag["separate_thinking"] else "blank_content", diag)
    if choosing:
        _check_choice(text, diag)
    return text, meta


class Local:
    def __init__(self, client):
        self.client = client

    @property
    def state(self):
        return self.client.state

    def infer(self, messages, seed, choosing):
        if self.state is None:
            raise ReplyError("host_closed")
        spec = self.client.spec
        _call("tag_check", nh._wrapper, spec)
        payload = dict(model=spec["name"], messages=messages, stream=False, truncate=False,
                       shift=False, keep_alive="5m",
                       options=dict(nh.OPTIONS, num_ctx=spec["ctx"], num_predict=32 if choosing else POST_CAP,
                                    seed=seed))
        if self.client.key != "mistral":
            payload["think"] = False
        if choosing:
            payload["format"] = board.SCHEMA
        reply = _call("chat", self.client.api, "chat", payload)
        return _validate(reply, spec, choosing)


@contextmanager
def host(key):
    """Keep host startup and shutdown failures separate from caller exceptions."""
    stack = ExitStack()
    client = _call("host_load", lambda: stack.enter_context(nh.host(key)))
    try:
        yield Local(client)
    finally:
        _call("host_close", stack.close)
