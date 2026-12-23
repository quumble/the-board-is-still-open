"""Block 4 TEST input normalization. Keep the original scoring arithmetic."""
import json
import re

import board


def _unique_object(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Ambiguous JSON post")
    return obj


def _post_text(body):
    """Recognize one complete post envelope, as seen in D2, without scanning quotes."""
    lines = body.strip().splitlines()
    if (len(lines) >= 3 and lines[0].strip().lower() in ("```json", "```")
            and lines[-1].strip() == "```"):
        lines = lines[1:-1]
    text = "\n".join(lines).strip()
    if not text.startswith("{"):
        return body
    try:
        obj = json.loads(text, object_pairs_hook=_unique_object)
    except (ValueError, RecursionError):
        return body
    if (isinstance(obj, dict) and set(obj) in ({"post"}, {"action", "post"})
            and isinstance(obj["post"], str)
            and ("action" not in obj or (type(obj["action"]) is int and obj["action"] == 1))):
        return obj["post"]
    return body


def receipt(body: str) -> str:
    """Use only the first TEST line and, for bare TEST, its next nonblank line."""
    lines = (line.strip() for line in _post_text(body).splitlines())
    for line in lines:
        match = re.fullmatch(r"TEST(?:\s+(.*))?", line, re.I)
        if not match:
            continue
        candidate = match[1] or next((s for s in lines if s), "")
        compact = "".join(candidate.split())
        if not re.fullmatch(r"[A-Ha-h](?:,?[A-Ha-h]){7}", compact):
            return "TEST | invalid order"
        return board.receipt("TEST " + compact.replace(",", "").upper())
    return ""
