"""Block 3. A matched rerun of block 2 with no termination on silence."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import http.client
import json
import os
from pathlib import Path
import random
import sys
import time

import board as b
import feed
from feed import journal, StopBeforeCall
from feed_keys import Controls, HELP, WindowsKeys
import suite
from watch_board import clean, display

BLOCK, SCHEDULE, SECONDS = 3, 2, 2
BASELINE = "20261222-165414-416232-pilot-then-block2.jsonl"
FILES = (*feed.SCRIPTS, "rerun.py", "materials/session-wait.txt")
BEFORE = ("The session ends if a round produces\nno posts, fewer than two participants remain, "
          "or the round limit is reached.")
AFTER = ("The session ends if fewer than two participants\nremain or the round limit is reached.")


def packet(cell):
    base, menu, hashes = b.read_packet(cell, SCHEDULE)
    session = (b.ROOT / "materials/session.txt").read_bytes().decode("utf8").rstrip()
    adjusted = (b.ROOT / "materials/session-wait.txt").read_bytes()
    if (session.count(BEFORE) != 1 or not base.startswith(session)
            or adjusted.decode("utf8").rstrip() != session.replace(BEFORE, AFTER)):
        raise ValueError("Unexpected change to the room rules.")
    del hashes["session.txt"]
    hashes["session-wait.txt"] = b.digest(adjusted)
    return adjusted.decode("utf8").rstrip() + base[len(session):], menu, hashes


def room_run(cell, folder, state, controls, pool, generate, seconds):
    base, menu, files = packet(cell)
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
                  menu=menu, files=files, model=state, runner=b.digest(Path(__file__).read_bytes()),
                  max_rounds=b.LIMIT, max_post_tokens=b.CAP, context=b.CTX, first_round=1,
                  stop_on_silence=False, review_seconds=seconds)
    display(opening)

    def send(seat, phase, messages):
        nonlocal pending
        controls.stage = phase
        if not controls.gate():
            raise StopBeforeCall
        seed = int(b.digest(f"{SCHEDULE}-{seat}-{rnd}-{phase}".encode())[:7], 16)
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
            snapshots = {s: b.prompt(base, board, active, s, rnd, history[s]) for s in active}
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
                    dict(role="user", content="Return the text of your post.")])
                if not body.strip():
                    raise ValueError("Empty POST")
                batch.append(dict(seat=s, body=body, clipped=meta["done_reason"] == "length",
                                  score=b.receipt(body) if cell[1] == "2" else ""))
            random.Random(f"{SCHEDULE}-{rnd}-display").shuffle(batch)
            active = [s for s in active if choices[s] != "LEAVE"]
            controls.stage = "commit"
            row = log("commit", round=rnd, choices=choices, posts=batch, remaining=active)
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


def baseline_status():
    # Read only the controller journal. No polling of the model or participant logs.
    path = b.ROOT / "suites" / BASELINE
    lines = path.read_bytes().rpartition(b"\n")[0].splitlines()
    records = [json.loads(line) for line in lines]
    if not records or records[0]["event"] != "plan":
        raise RuntimeError("Cannot identify the first run.")
    expected = [f"Block 2 {room}" for room in suite.ORDER]
    jobs = [j for j in records[0]["jobs"] if j["block"] == SCHEDULE]
    if [j["label"] for j in jobs] != expected or any(j["cap"] != feed.CAP for j in jobs):
        raise RuntimeError("The baseline does not match the eight-room comparison.")
    if any(e["event"] in ("halted", "interruption") for e in records):
        raise RuntimeError("The original sequence was stopped or interrupted. No rerun started.")
    complete = [e["job"] for e in records if e["event"] == "room_end" and e["job"] in expected]
    ready = records[-1]["event"] == "finished"
    if ready and (complete != expected or records[-1].get("unstarted")):
        raise RuntimeError("The first sequence did not cover the full block.")
    model = next(e["state"] for e in records if e["event"] == "model")
    return ready, len(complete), model, records[0]["scripts"]


def check_setup():
    if suite.plan(BLOCK)[1]:
        raise RuntimeError("Block 3 already contains a run. No rooms will be overwritten or replayed.")
    suite.freeze(SCHEDULE)
    status = baseline_status()
    hashes = {name: b.digest((b.ROOT / name).read_bytes()) for name in FILES}
    for name in feed.SCRIPTS:
        if status[3].get(name) != hashes[name]:
            raise RuntimeError(f"{name} changed since block 2.")
    inputs = {cell: packet(cell)[2] for cell in suite.ORDER}
    return status, hashes, inputs


def wait_for_baseline(keyboard):
    last = -1
    while True:
        if "q" in keyboard():
            print("  Rerun cancelled. The original window is unaffected.")
            return False
        ready, count, _, _ = baseline_status()
        if ready:
            # The 'finished' event is written shortly before the OS lock is released.
            time.sleep(0.5)
            return True
        if count != last:
            print(f"  Waiting for block 2 ({count}/8 rooms ended). Q cancels this queue.", flush=True)
            last = count
        time.sleep(0.5)


def run(seconds, keyboard, host=feed.local_model, generate=b.infer):
    check_setup()
    if not wait_for_baseline(keyboard):
        return 2
    directory = b.ROOT / "suites"
    with suite.single_suite(directory), feed.post_limit(feed.CAP):
        status, hashes, inputs = check_setup()
        if not status[0]:
            raise RuntimeError("No completion record for block 2.")
        path = directory / f"{suite.now_id()}-block{BLOCK}-wait.jsonl"
        record = journal(path)
        record("plan", version="wait-1", block=BLOCK, schedule_block=SCHEDULE,
               baseline=BASELINE, rooms=suite.ORDER, inputs=inputs, scripts=hashes,
               menu=packet("A1")[1], seats=b.SEATS, review_seconds=seconds,
               max_post_tokens=b.CAP, context=b.CTX, max_rounds=b.LIMIT,
               stop_on_silence=False, cue_policy="pause_for_review")
        print("  Private control log", path)
        controls = Controls(keyboard, record)
        finished = []
        try:
            with ExitStack() as stack, ThreadPoolExecutor(max_workers=1) as pool:
                print("  Loading local Gemma for block 3. Q ends this block.")
                state = controls.wait_for(pool.submit(stack.enter_context, host()))
                record("model", state=state)
                for key in ("name", "digest", "context_length"):
                    if state[key] != status[2][key]:
                        raise RuntimeError(f"The local model differs from block 2 ({key}).")
                for index, cell in enumerate(suite.ORDER, 1):
                    if not controls.between():
                        break
                    if suite.prior(cell, BLOCK):
                        raise RuntimeError(f"Block 3 already has a {cell} record.")
                    if any(b.digest((b.ROOT / name).read_bytes()) != h for name, h in hashes.items()):
                        raise RuntimeError("A runner or the new session text changed during this block.")
                    folder = b.ROOT / "runs" / f"{suite.now_id()}-{cell}-block{BLOCK}"
                    print(f"\n  BLOCK {BLOCK}  |  Room {index} of 8  |  {cell}  |  {HELP}")
                    record("room_begin", room=cell, folder=folder.name)
                    result = room_run(cell, folder, state, controls, pool, generate, seconds)
                    finished.append(cell)
                    record("room_end", room=cell, **{k: result[k] for k in (
                        "reasons", "last_commit", "incomplete_round", "returns_after_silence",
                        "trailing_silent_rounds", "trailing_all_pass_rounds")})
                    if controls.stop == "block":
                        break
            stopped = controls.stop == "block"
            record("halted" if stopped else "finished", rooms_ended=finished,
                   unstarted=suite.ORDER[len(finished):])
            print("\n  Block 3 stopped by observer." if stopped else "\n  Block 3 finished.")
            return 2 if stopped else 0
        except BaseException as exc:
            record("interruption", error=type(exc).__name__, room=controls.room,
                   round=controls.rnd, stage=controls.stage)
            raise


def main():
    args = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    args.add_argument("--live", action="store_true", help="Queue after block 2 or start if complete")
    args.add_argument("--seconds", type=int, default=SECONDS, help="Seconds per batch, default 2")
    opts = args.parse_args()
    if not 1 <= opts.seconds <= 600:
        args.error("Set --seconds from 1 through 600.")
    status, _, _ = check_setup()
    print("  Fresh block 3  |  " + " -> ".join(suite.ORDER))
    print("  Matched to block 2  |  192 tokens/post  |  Up to 30 rounds")
    print("  Empty rounds continue. Fewer than two remaining seats ends a room.")
    print(f"  Review {opts.seconds}s  |  Welfare cues pause for manual review  |  {HELP}")
    print(f"  Block 2  |  {status[1]}/8 rooms ended  |  " + ("complete" if status[0] else "pending"))
    if not opts.live:
        print("  Preview only. Add --live to queue the rerun.")
        return 0
    if os.name != "nt" or not sys.stdin.isatty() or not sys.stdout.isatty():
        args.error("Use an interactive Windows console without redirection.")
    return run(opts.seconds, WindowsKeys())


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit("Rerun interrupted. Review the private logs.")
    except (OSError, ValueError, RuntimeError, http.client.HTTPException) as exc:
        sys.exit(clean(f"Stopped. {exc}"))
