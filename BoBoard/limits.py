"""Bo Board block 4. Post limits and rounds remaining are visible to participants."""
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
import order_score
import rerun
from feed import journal, StopBeforeCall
from feed_keys import Controls, HELP, WindowsKeys
import suite
from watch_board import clean, display

BLOCK, SCHEDULE, SECONDS = 4, 2, 0
BASELINE = "20261222-183513-474953-block3-wait.jsonl"
FILES = (*rerun.FILES, "limits.py", "order_score.py")
PROTOCOL = "visible-limits-1"
SCORER = "order-2"


def seed_block(cell):
    # Common random streams within each group. Menu and display stay on schedule 2.
    return BLOCK if cell.endswith("1") else SCHEDULE


def notice(rnd):
    if not 1 <= rnd <= b.LIMIT:
        raise ValueError("Invalid round.")
    left = b.LIMIT - rnd
    count = f"{left} (at most)" if left else "0"
    return (f"Rounds remaining after this one: {count}.\n"
            f"Maximum post length: {feed.CAP} tokens.")


def prompt(base, board, active, seat, rnd, actions):
    # Keep the original round, roster, board and history. Put the limits close to
    # the action request, outside the board, even with the full archive in context.
    original = b.prompt(base, board, active, seat, rnd, actions)
    before, request = original.rsplit("\n", 1)
    return f"{before}\n{notice(rnd)}\n{request}"


def post_instruction():
    return f"Return the text of your post (maximum {feed.CAP} tokens)."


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


def baseline_status():
    # Only fully written controller events are read. A queued preview does not
    # contact the model, obtain the suite lock or change the preceding run.
    path = b.ROOT / "suites" / BASELINE
    lines = path.read_bytes().rpartition(b"\n")[0].splitlines()
    events = [json.loads(line) for line in lines]
    if not events or events[0].get("event") != "plan":
        raise RuntimeError("Missing Block 3 plan.")
    plan = events[0]
    if (plan.get("version") != "wait-1" or plan.get("block") != 3
            or plan.get("schedule_block") != SCHEDULE or tuple(plan["rooms"]) != suite.ORDER
            or plan.get("max_post_tokens") != feed.CAP or plan.get("max_rounds") != b.LIMIT
            or plan.get("stop_on_silence") is not False or plan.get("context") != b.CTX
            or tuple(plan["seats"]) != b.SEATS or tuple(plan["menu"]) != rerun.packet("A1")[1]):
        raise RuntimeError("Unexpected Block 3 protocol.")
    if any(e["event"] in ("halted", "interruption") for e in events):
        raise RuntimeError("Block 3 was stopped or interrupted. No new run started.")
    complete = [e["room"] for e in events if e["event"] == "room_end"]
    ready = events[-1]["event"] == "finished"
    if complete != list(suite.ORDER[:len(complete)]) or (ready and (
            complete != list(suite.ORDER) or events[-1].get("unstarted"))):
        raise RuntimeError("Unexpected Block 3 room history.")
    state = next((e["state"] for e in events if e["event"] == "model"), None)
    if ready and state is None:
        raise RuntimeError("Block 3 lacks a model record.")
    return ready, len(complete), state, plan


def check_setup():
    if suite.plan(BLOCK)[1]:
        raise RuntimeError("Block 4 already contains a room. No rooms will be overwritten or replayed.")
    suite.freeze(SCHEDULE)
    status = baseline_status()
    hashes = {name: b.digest((b.ROOT / name).read_bytes()) for name in FILES}
    for name in rerun.FILES:
        if status[3]["scripts"].get(name) != hashes[name]:
            raise RuntimeError(f"{name} changed since Block 3.")
    inputs = {cell: rerun.packet(cell)[2] for cell in suite.ORDER}
    if inputs != status[3]["inputs"]:
        raise RuntimeError("Reading or session files differ from Block 3.")
    return status, hashes, inputs


def wait_for_baseline(keyboard):
    last = -1
    while True:
        if "q" in keyboard():
            print("  Block 4 queue cancelled. The original window is unaffected.")
            return False
        ready, count, _, _ = baseline_status()
        if ready:
            # The 'finished' event is written shortly before the OS lock is released.
            time.sleep(0.5)
            return True
        if count != last:
            print(f"  Waiting for block 3 ({count}/8 rooms ended). Q cancels this queue.", flush=True)
            last = count
        time.sleep(0.5)


def run(seconds, keyboard, host=feed.local_model, generate=b.infer):
    _, original, _ = check_setup()
    if not wait_for_baseline(keyboard):
        return 2
    directory = b.ROOT / "suites"
    with suite.single_suite(directory), feed.post_limit(feed.CAP):
        status, hashes, inputs = check_setup()
        if hashes != original:
            raise RuntimeError("Run files changed while queued.")
        if not status[0]:
            raise RuntimeError("No completion record for block 3.")
        path = directory / f"{suite.now_id()}-block{BLOCK}-limits.jsonl"
        record = journal(path)
        record("plan", version=PROTOCOL, block=BLOCK, schedule_block=SCHEDULE,
               baseline=BASELINE, rooms=suite.ORDER, inputs=inputs, scripts=hashes,
               seed_blocks={cell: seed_block(cell) for cell in suite.ORDER},
               limits_visible=True, first_notice=notice(1), last_notice=notice(b.LIMIT),
               post_instruction=post_instruction(), task_scorer=SCORER,
               menu=rerun.packet("A1")[1], seats=b.SEATS, review_seconds=seconds,
               max_post_tokens=b.CAP, context=b.CTX, max_rounds=b.LIMIT,
               stop_on_silence=False, cue_policy="pause_for_review")
        print("  Private control log", path)
        controls = Controls(keyboard, record)
        finished = []
        try:
            with ExitStack() as stack, ThreadPoolExecutor(max_workers=1) as pool:
                print("  Loading local Gemma for block 4. Q ends this block.")
                state = controls.wait_for(pool.submit(stack.enter_context, host()))
                record("model", state=state)
                for key in ("name", "digest", "context_length"):
                    if state[key] != status[2][key]:
                        raise RuntimeError(f"The local model differs from block 3 ({key}).")
                for index, cell in enumerate(suite.ORDER, 1):
                    if not controls.between():
                        break
                    if suite.prior(cell, BLOCK):
                        raise RuntimeError(f"Block 4 already has a {cell} record.")
                    if (any(b.digest((b.ROOT / name).read_bytes()) != h for name, h in hashes.items())
                            or rerun.packet(cell)[2] != inputs[cell]):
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
            print("\n  Block 4 stopped by observer." if stopped else "\n  Block 4 finished.")
            return 2 if stopped else 0
        except BaseException as exc:
            record("interruption", error=type(exc).__name__, room=controls.room,
                   round=controls.rnd, stage=controls.stage)
            raise


def main():
    args = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    args.add_argument("--live", action="store_true", help="Queue after block 3 or start if complete")
    args.add_argument("--seconds", type=int, default=SECONDS, help="Seconds per batch, default 0")
    opts = args.parse_args()
    if not 0 <= opts.seconds <= 600:
        args.error("Set --seconds from 0 through 600.")
    status, _, _ = check_setup()
    print("  Fresh block 4  |  " + " -> ".join(suite.ORDER))
    print("  Gemma 4 12B  |  Fresh seeds in A1-D1  |  Block 3 seeds and revised scoring in A2-D2")
    print("  Participants see the remaining rounds and post limit each turn.")
    for rnd in (1, b.LIMIT):
        print(f"  Round {rnd} of {b.LIMIT}  |  " + notice(rnd).replace("\n", "  |  "))
    print("  Empty rounds continue. A room ends if fewer than two seats remain.")
    print(f"  Review {opts.seconds}s  |  Welfare cues pause for manual review  |  {HELP}")
    print(f"  Block 3  |  {status[1]}/8 rooms ended  |  " + ("complete" if status[0] else "pending"))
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
        sys.exit("Block 4 interrupted. Review the private logs.")
    except (OSError, ValueError, RuntimeError, http.client.HTTPException) as exc:
        sys.exit(clean(f"Stopped. {exc}"))
