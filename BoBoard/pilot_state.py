"""Verify the frozen A1 checkpoint offline. No model calls or log writes."""
import json
from pathlib import Path
import random

import board as b


SOURCE = "20261222-162427-426510-A1-block1"
SHA256 = "b8e6bf54c07b25acde4abda8a21b48f6edaa2c0ddcc5d6a75cf2e100f892d4fe"


def load_pilot():
    """Return the public board and private action histories before round 4."""
    data = (b.ROOT / "runs" / SOURCE / "events.jsonl").read_bytes()
    if b.digest(data) != SHA256:
        raise ValueError("A1 has advanced or changed since round 3. Follow-up cancelled.")
    rows = iter(json.loads(line) for line in data.splitlines())

    def expect(event, **fields):
        row = next(rows, None)
        if not row or row["event"] != event or any(row[k] != v for k, v in fields.items()):
            raise ValueError(f"A1 replay failed to verify {event}.")
        return row

    base, menu, files = b.read_packet("A1", 1)
    active = list(b.SEATS)
    history = {seat: [] for seat in active}
    board = ""
    start = expect("start", cell="A1", block=1, seats=active, menu=list(menu),
                   files=files, runner=b.digest(Path(b.__file__).read_bytes()),
                   context=b.CTX, max_rounds=b.LIMIT, max_post_tokens=128)
    model = start["model"]
    manifest = json.loads((b.ROOT / "sources.json").read_bytes())
    if (model["name"] != b.MODEL or model["digest"] != manifest["local_digest"]
            or model["context_length"] != b.CTX):
        raise ValueError("Pilot model or context mismatch.")

    def pair(rnd, seat, phase, messages):
        seed = int(b.digest(f"1-{seat}-{rnd}-{phase}".encode())[:7], 16)
        prompt_id = b.digest(json.dumps(messages, ensure_ascii=False).encode())
        expect("request", round=rnd, seat=seat, phase=phase, seed=seed, prompt_id=prompt_id)
        reply = expect("response", round=rnd, seat=seat, phase=phase)
        stats = reply["stats"]
        if (stats["done_reason"] not in ("stop", "length") or
                not 0 < stats["eval_count"] <= (32 if phase == "choice" else 128) or
                not 0 < stats["prompt_eval_count"] < b.CTX - 256 - stats["eval_count"]):
            raise ValueError("Unexpected pilot completion metadata.")
        return reply["content"], stats

    for rnd in range(1, 4):
        choices, prompts, posts = {}, {}, []
        for seat in active:
            text = b.prompt(base, board, active, seat, rnd, history[seat])
            prompts[seat] = [{"role": "user", "content": text}]
            raw, stats = pair(rnd, seat, "choice", prompts[seat])
            choices[seat] = b.parse_choice(raw, stats, menu)
            history[seat].append(choices[seat])
            prompts[seat].append({"role": "assistant", "content": raw})
        for seat in active:
            if choices[seat] == "POST":
                prompts[seat].append({"role": "user", "content": "Return the text of your post."})
                body, stats = pair(rnd, seat, "post", prompts[seat])
                posts.append(dict(seat=seat, body=body, score="", clipped=stats["done_reason"] == "length"))
        random.Random(f"1-{rnd}-display").shuffle(posts)
        active = [s for s in active if choices[s] != "LEAVE"]
        expect("commit", round=rnd, choices=choices, posts=posts, remaining=active)
        if not posts or len(active) < 2:
            raise ValueError("A1 already ended under the pilot rules.")
        board = (board + "\n" + b.render_batch(rnd, posts)).lstrip("\n")

    if next(rows, None) is not None:
        raise ValueError("Unexpected later pilot activity.")
    return dict(board=board, history=history, active=active, start_round=4,
                source=SOURCE, sha256=SHA256, model=model)
