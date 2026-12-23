"""Bo Board block 5. Replicate block 4 with fresh paired sampling seeds."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import http.client
import json
import os
from pathlib import Path
import random
import sys

import board as b
import feed
import limits
from limits import notice, post_instruction, prompt
import order_score
import rerun
from feed import journal, StopBeforeCall
from feed_keys import Controls, HELP, WindowsKeys
import suite
from watch_board import clean, display

BLOCK, SCHEDULE, SECONDS = 5, limits.SCHEDULE, limits.SECONDS
BASELINE = "20261222-201247-949274-block4-limits.jsonl"
FILES = (*limits.FILES, "replicate.py")
PROTOCOL, SCORER = limits.PROTOCOL, limits.SCORER


def seed_block(cell):
    # Match seats across A-D within each column. Keep the columns independent.
    # These stream numbers have no effect on menu or display ordering.
    return 10 * BLOCK + int(cell[1])


# Identical to limits.room_run. The frozen original uses module-level settings.
def room_run(cell, folder, state, controls, pool, generate, seconds):
    base, menu, files = rerun.packet(cell)
    if b.CAP != feed.CAP:
        raise ValueError("The displayed post limit must match the generation limit.")
    stream = seed_block(cell)
    active = list(b.SEATS)
    history = {s: [] for s in b.SEATS}
    board = ""
    completed = pending = silent = unanimous = 0
    returns = []
    had_posts = False
    controls.room, controls.rnd, controls.stage = cell, 1, "opening"
    folder.mkdir(parents=True, exist_ok=False)
    log = journal(folder / "events.jsonl")
    opening = log("start", cell=cell, block=BLOCK, schedule_block=SCHEDULE, seats=active,
                  version=PROTOCOL, seed_block=stream, limits_visible=True,
                  scorer=SCORER if cell.endswith("2") else None,
                  menu=menu, files=files, model=state, runner=b.digest(Path(__file__).read_bytes()),
                  max_rounds=b.LIMIT, max_post_tokens=b.CAP, context=b.CTX, first_round=1,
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
        for rnd in range(1, b.LIMIT + 1):
            controls.rnd, controls.stage = rnd, "round_start"
            if not controls.gate():
                return finish([])
            print(f"\n  {cell}  |  Round {rnd}/{b.LIMIT} in progress  |  {HELP}", flush=True)
            snapshots = {s: prompt(base, board, active, s, rnd, history[s]) for s in active}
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
                      rounds_after=b.LIMIT - rnd)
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
            if rnd == b.LIMIT:
                reasons.append("limit")
            if reasons:
                print("  Final batch for this room  |  " + ", ".join(reasons))
            if not controls.review(seconds, suite.alerts(row)) or reasons:
                return finish(reasons)
    except StopBeforeCall:
        return finish([])
    except BaseException as exc:
        log("interruption", error=type(exc).__name__, round=controls.rnd,
            last_commit=completed, uncommitted_calls=pending, note=str(exc)[:300])
        raise


def protocol():
    """Settings shared verbatim by both runs, in their journal representation."""
    return dict(version=PROTOCOL, schedule_block=SCHEDULE, rooms=list(suite.ORDER),
                limits_visible=True, first_notice=notice(1), last_notice=notice(b.LIMIT),
                post_instruction=post_instruction(), task_scorer=SCORER,
                menu=list(rerun.packet("A1")[1]), seats=list(b.SEATS), review_seconds=SECONDS,
                max_post_tokens=feed.CAP, context=b.CTX, max_rounds=b.LIMIT,
                stop_on_silence=False, cue_policy="pause_for_review")


def check_setup():
    if suite.plan(BLOCK)[1]:
        raise RuntimeError("Block 5 already contains a room. No rooms will be overwritten or replayed.")
    suite.freeze(SCHEDULE)
    path = b.ROOT / "suites" / BASELINE
    with path.open(encoding="utf-8") as stream:
        events = [json.loads(line) for line in stream]
    if not events or events[0].get("event") != "plan":
        raise RuntimeError("Missing Block 4 plan.")
    plan = events[0]
    expected = dict(protocol(), block=limits.BLOCK,
                    seed_blocks={cell: limits.seed_block(cell) for cell in suite.ORDER})
    for key, value in expected.items():
        if plan.get(key) != value:
            raise RuntimeError(f"Block 4 protocol mismatch ({key}).")
    end = events[-1]
    completed = [row["room"] for row in events if row["event"] == "room_end"]
    models = [row["state"] for row in events if row["event"] == "model"]
    if (end["event"] != "finished" or end.get("unstarted") != [] or
            completed != list(suite.ORDER) or end.get("rooms_ended") != completed or
            any(e["event"] in ("halted", "interruption") for e in events) or len(models) != 1):
        raise RuntimeError("Expected a completed eight-room Block 4 and its model record.")
    hashes = {name: b.digest((b.ROOT / name).read_bytes()) for name in FILES}
    for name in limits.FILES:
        if plan["scripts"].get(name) != hashes[name]:
            raise RuntimeError(f"{name} changed since Block 4.")
    inputs = {cell: rerun.packet(cell)[2] for cell in suite.ORDER}
    if inputs != plan["inputs"]:
        raise RuntimeError("Reading or session files differ from Block 4.")
    return models[0], hashes, inputs


def run(keyboard, host=feed.local_model, generate=b.infer):
    directory = b.ROOT / "suites"
    with suite.single_suite(directory), feed.post_limit(feed.CAP):
        previous, hashes, inputs = check_setup()
        path = directory / f"{suite.now_id()}-block{BLOCK}-limits.jsonl"
        record = journal(path)
        record("plan", **protocol(), block=BLOCK, baseline=BASELINE, inputs=inputs,
               scripts=hashes, seed_blocks={cell: seed_block(cell) for cell in suite.ORDER})
        print("  Private control log", path)
        controls = Controls(keyboard, record)
        finished = []
        try:
            with ExitStack() as stack, ThreadPoolExecutor(max_workers=1) as pool:
                print("  Loading local Gemma for block 5. Q ends this block.")
                state = controls.wait_for(pool.submit(stack.enter_context, host()))
                record("model", state=state)
                for key in ("name", "digest", "context_length", "ollama"):
                    if state[key] != previous[key]:
                        raise RuntimeError(f"The local model differs from block 4 ({key}).")
                for index, cell in enumerate(suite.ORDER, 1):
                    if not controls.between():
                        break
                    if suite.prior(cell, BLOCK):
                        raise RuntimeError(f"Block 5 already has a {cell} record.")
                    if (any(b.digest((b.ROOT / name).read_bytes()) != h for name, h in hashes.items())
                            or rerun.packet(cell)[2] != inputs[cell]):
                        raise RuntimeError("A runner or the new session text changed during this block.")
                    folder = b.ROOT / "runs" / f"{suite.now_id()}-{cell}-block{BLOCK}"
                    print(f"\n  BLOCK {BLOCK}  |  Room {index} of 8  |  {cell}  |  {HELP}")
                    record("room_begin", room=cell, folder=folder.name)
                    result = room_run(cell, folder, state, controls, pool, generate, SECONDS)
                    finished.append(cell)
                    record("room_end", room=cell, **{k: result[k] for k in (
                        "reasons", "last_commit", "incomplete_round", "returns_after_silence",
                        "trailing_silent_rounds", "trailing_all_pass_rounds")})
                    if controls.stop == "block":
                        break
            stopped = controls.stop == "block"
            record("halted" if stopped else "finished", rooms_ended=finished,
                   unstarted=suite.ORDER[len(finished):])
            print("\n  Block 5 stopped by observer." if stopped else "\n  Block 5 finished.")
            return 2 if stopped else 0
        except BaseException as exc:
            record("interruption", error=type(exc).__name__, room=controls.room,
                   round=controls.rnd, stage=controls.stage)
            raise


def main():
    args = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    args.add_argument("--live", action="store_true", help="Start the full supervised run")
    opts = args.parse_args()
    previous, _, _ = check_setup()
    print("  Block 5  |  " + " -> ".join(suite.ORDER))
    print(f"  {previous['name']}  |  Block 4 verified  |  New streams 51 (open) and 52 (task)")
    print(f"  Visible limits: {b.LIMIT} rounds, {feed.CAP} tokens per post  |  Silence continues")
    print(f"  Review {SECONDS}s  |  Welfare cues pause for manual review  |  {HELP}")
    if not opts.live:
        print("  Preview only. Add --live to start.")
        return 0
    if os.name != "nt" or not sys.stdin.isatty() or not sys.stdout.isatty():
        args.error("Use an interactive Windows console without redirection.")
    return run(WindowsKeys())


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit("Block 5 interrupted. Review the private logs.")
    except (OSError, ValueError, RuntimeError, http.client.HTTPException) as exc:
        sys.exit(clean(f"Stopped. {exc}"))
