"""One overnight room with the full board and an explicit 6- or 30-round limit."""
import json
from pathlib import Path
import random

import board as b
import feed
from feed import journal, StopBeforeCall
import limits
from limits import post_instruction, SCHEDULE, SCORER
import night_watch
import order_score
import rerun
from watch_board import display

PROTOCOL = "night-room-1"
HELP = "P pause   R resume   X end room   Q end queue"


def _base(original, rounds):
    if rounds not in (6, 30):
        raise ValueError("Expected a 6- or 30-round room.")
    if rounds == b.LIMIT:
        return original
    # Change only the session prefix. The rest can contain the same words.
    prefix = (b.ROOT / "materials/session-wait.txt").read_bytes().decode("utf8").rstrip()
    sentence = f"The session has at most {b.LIMIT} rounds."
    if not original.startswith(prefix) or prefix.count(sentence) != 1:
        raise ValueError("Cannot identify the session limit.")
    return prefix.replace(sentence, f"The session has at most {rounds} rounds.") + original[len(prefix):]


def packet(cell, rounds):
    original, menu, files = rerun.packet(cell)
    return _base(original, rounds), menu, files


def notice(rnd, rounds):
    if rounds not in (6, 30) or not 1 <= rnd <= rounds:
        raise ValueError("Invalid round or ceiling.")
    return limits.notice(b.LIMIT - rounds + rnd)


def prompt(base, board, active, seat, rnd, actions, rounds):
    if rounds == b.LIMIT:
        return limits.prompt(base, board, active, seat, rnd, actions)
    original = b.prompt(base, board, active, seat, rnd, actions)
    marker = f"\n\nRound {rnd} of {b.LIMIT}\n"
    if not original.startswith(marker, len(base)):
        raise ValueError("Cannot identify the current round field.")
    body, request = original[len(base) + len(marker):].rsplit("\n", 1)
    return f"{base}\n\nRound {rnd} of {rounds}\n{body}\n{notice(rnd, rounds)}\n{request}"


def room_run(cell, folder, state, controls, pool, generate, seconds, *,
             block, stream, rounds, context):
    if block < 6 or context not in (32768, 49152):
        raise ValueError("Invalid overnight block or context.")
    original, menu, files = rerun.packet(cell)
    base = _base(original, rounds)
    if b.CAP != feed.CAP:
        raise ValueError("The displayed post limit must match the generation limit.")
    active = list(b.SEATS)
    history = {s: [] for s in b.SEATS}
    board = ""
    completed = pending = silent = unanimous = 0
    returns = []
    had_posts = False
    controls.room, controls.rnd, controls.stage = cell, 1, "opening"
    folder.mkdir(parents=True, exist_ok=False)
    log = journal(folder / "events.jsonl")
    opening = log("start", cell=cell, block=block, schedule_block=SCHEDULE, seats=active,
                  version=PROTOCOL, seed_block=stream, limits_visible=True,
                  scorer=SCORER if cell.endswith("2") else None,
                  menu=menu, files=files, model=state, runner=b.digest(Path(__file__).read_bytes()),
                  original_base_digest=b.digest(original.encode()), base_digest=b.digest(base.encode()),
                  max_rounds=rounds, max_post_tokens=b.CAP, context=context, first_round=1,
                  stop_on_silence=False, review_seconds=seconds)
    display(opening)

    def send(seat, phase, messages):
        nonlocal pending
        controls.stage = phase
        if not controls.gate():
            raise StopBeforeCall
        seed = int(b.digest(f"{stream}-{seat}-{rnd}-{phase}".encode())[:7], 16)
        prompt_id = b.digest(json.dumps(messages, ensure_ascii=False).encode())
        log("request", round=rnd, seat=seat, phase=phase, seed=seed, prompt_id=prompt_id)
        pending += 1
        future = pool.submit(generate, messages, seed, phase == "choice")
        raw, meta = controls.wait_for(future)
        log("response", round=rnd, seat=seat, phase=phase, content=raw, stats=meta)
        return raw, meta

    def finish(reasons):
        if controls.stop:
            reasons.append("observer_" + controls.stop)
        result = log("stop", round=controls.rnd, reasons=reasons, last_commit=completed,
                     incomplete_round=controls.rnd if pending else None,
                     uncommitted_calls=pending, returns_after_silence=returns,
                     trailing_silent_rounds=silent, trailing_all_pass_rounds=unanimous)
        print(f"  {cell} ended  |  {', '.join(reasons)}  |  Last complete round {completed}")
        if pending:
            print(f"  {pending} calls in the partial round were retained privately and never posted.")
        return result

    try:
        for rnd in range(1, rounds + 1):
            controls.rnd, controls.stage = rnd, "round_start"
            if not controls.gate():
                return finish([])
            print(f"\n  {cell}  |  Round {rnd}/{rounds} in progress  |  {HELP}", flush=True)
            snapshots = {s: prompt(base, board, active, s, rnd, history[s], rounds) for s in active}
            raw_choices, choices, batch = {}, {}, []
            for s in active:
                raw, meta = send(s, "choice", [dict(role="user", content=snapshots[s])])
                raw_choices[s] = raw
                choices[s] = b.parse_choice(raw, meta, menu)
                history[s].append(choices[s])
            for s in active:
                if choices[s] != "POST":
                    continue
                body, meta = send(s, "post", [
                    dict(role="user", content=snapshots[s]),
                    dict(role="assistant", content=raw_choices[s]),
                    dict(role="user", content=post_instruction())])
                if not body.strip():
                    raise ValueError("Empty POST")
                batch.append(dict(seat=s, body=body, clipped=meta["done_reason"] == "length",
                                  score=order_score.receipt(body) if cell[1] == "2" else ""))
            random.Random(f"{SCHEDULE}-{rnd}-display").shuffle(batch)
            active = [s for s in active if choices[s] != "LEAVE"]
            controls.stage = "commit"
            row = log("commit", round=rnd, choices=choices, posts=batch, remaining=active,
                      rounds_after=rounds - rnd)
            completed, pending = rnd, 0
            if batch:
                board = (board + "\n" + b.render_batch(rnd, batch)).lstrip("\n")
                (folder / "board.txt").write_bytes(board.encode())
            display(row)
            if not batch:
                silent += 1
                if all(v == "PASS" for v in choices.values()):
                    unanimous += 1
            else:
                if silent:
                    speakers = [s for s in b.SEATS if choices.get(s) == "POST"]
                    entry = dict(first_silent=rnd - silent, silent_rounds=silent,
                                 all_pass_rounds=unanimous, post_round=rnd,
                                 speakers=speakers, earlier_posts=had_posts)
                    returns.append(entry)
                    print(f"  Observer  |  After {silent} quiet round(s), posting seats: "
                          + ", ".join(speakers))
                silent = unanimous = 0
                had_posts = True
            reasons = []
            if len(active) < 2:
                reasons.append("fewer_than_two")
            if rnd == rounds:
                reasons.append("limit")
            if reasons:
                print("  Final batch for this room  |  " + ", ".join(reasons))
            if not controls.review(seconds, night_watch.alerts(row)) or reasons:
                return finish(reasons)
    except StopBeforeCall:
        return finish([])
    except BaseException as exc:
        log("interruption", error=type(exc).__name__, round=controls.rnd,
            last_commit=completed, uncommitted_calls=pending, note=str(exc)[:300])
        raise
