"""Bo Board, live observer feed. Dry plan by default. Windows, Python 3.10+."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
import http.client
import json
import os
from pathlib import Path
import random
import sys
import time

import board as b
import suite
from feed_keys import Controls, HELP, WindowsKeys
from local_ollama import local_model
from pilot_state import load_pilot, SOURCE
from watch_board import clean, display

CAP = 192
PILOT_CAP = 128
SCRIPTS = ("feed.py", "feed_keys.py", "pilot_state.py", "board.py", "sources.json",
           "suite.py", "local_ollama.py", "watch_board.py")


def journal(path):
    path.touch(exist_ok=False)

    def record(event, **fields):
        row = dict(time=b.utc(), event=event, **fields)
        with path.open("a", encoding="utf8") as out:
            out.write(json.dumps(row, ensure_ascii=False) + "\n")
        return row
    return record


def memory_event(event, **fields):
    return dict(time=b.utc(), event=event, **fields)


@contextmanager
def post_limit(limit):
    # board.infer reads this module global for POST only. No change on disk.
    before = b.CAP
    b.CAP = limit
    try:
        yield
    finally:
        b.CAP = before


class StopBeforeCall(Exception):
    pass


def room_run(cell, block, folder, state, controls, pool, generate, seconds, pilot=None):
    base, menu, files = b.read_packet(cell, block)
    active = list(pilot["active"]) if pilot else list(b.SEATS)
    history = {s: list(pilot["history"][s]) if pilot else [] for s in b.SEATS}
    board = pilot["board"] if pilot else ""
    first = pilot["start_round"] if pilot else 1
    completed, pending = first - 1, 0
    controls.room, controls.rnd, controls.stage = cell, first, "opening"
    log = memory_event
    if folder is not None:
        folder.mkdir(parents=True, exist_ok=False)
        log = journal(folder / "events.jsonl")
    opening = log("start", cell=cell, block=block, seats=active, menu=menu, files=files,
                  model=state, runner=b.digest(Path(__file__).read_bytes()),
                  max_rounds=b.LIMIT, max_post_tokens=b.CAP, context=b.CTX, first_round=first,
                  checkpoint={k: pilot[k] for k in ("source", "sha256")} if pilot else None)
    display(opening)
    if pilot:
        print("  Pilot follow-up from the verified round 3 board. Earlier turns were not regenerated.")

    def send(seat, phase, messages):
        nonlocal pending
        controls.stage = phase
        if not controls.gate():
            raise StopBeforeCall
        seed = int(b.digest(f"{block}-{seat}-{rnd}-{phase}".encode())[:7], 16)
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
                     uncommitted_calls=pending)
        print(f"  {cell} ended  |  {', '.join(reasons)}  |  Last complete round {completed}")
        if pending and folder is not None:
            print(f"  {pending} calls in the partial round were retained privately and never posted.")
        elif pending:
            print("  Partial demonstration round discarded.")
        return result

    try:
        for rnd in range(first, b.LIMIT + 1):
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
            random.Random(f"{block}-{rnd}-display").shuffle(batch)
            active = [s for s in active if choices[s] != "LEAVE"]
            controls.stage = "commit"
            row = log("commit", round=rnd, choices=choices, posts=batch, remaining=active)
            completed, pending = rnd, 0
            if batch:
                board = (board + "\n" + b.render_batch(rnd, batch)).lstrip("\n")
                if folder is not None:
                    (folder / "board.txt").write_bytes(board.encode())
            display(row)
            reasons = []
            if not batch:
                reasons.append("no_posts")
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


def followup_path():
    return b.ROOT / "pilot-followups" / SOURCE


def check_plan(block, pilot):
    inputs = suite.freeze(block)
    cells = ("A1",) if pilot else suite.ORDER
    if pilot:
        if followup_path().exists():
            raise ValueError("A follow-up already exists. The pilot will not be duplicated.")
    else:
        existing = suite.plan(block)[1]
        if existing:
            raise ValueError(f"Block {block} already contains {', '.join(existing)}. "
                             "Use a fresh block number to keep all eight rooms together.")
    return cells, {c: inputs[c] for c in cells}


def live(block, seconds, pilot, keyboard, host=local_model, generate=b.infer):
    directory = b.ROOT / "suites"
    with suite.single_suite(directory), post_limit(PILOT_CAP if pilot else CAP):
        cells, inputs = check_plan(block, pilot)
        identifier = "pilot-followup" if pilot else f"block{block}"
        plan = directory / f"{suite.now_id()}-feed-{identifier}.jsonl"
        record = journal(plan)
        controls = Controls(keyboard, record)
        hashes = {f: b.digest((b.ROOT / f).read_bytes()) for f in SCRIPTS}
        record("plan", version="feed-1", block=block, mode=identifier, rooms=cells, inputs=inputs,
               scripts=hashes, menu=b.read_packet(cells[0], block)[1], seats=b.SEATS,
               cap=b.CAP, context=b.CTX, rounds=b.LIMIT, review_seconds=seconds,
               checkpoint=pilot["sha256"] if pilot else None, cue_policy="pause_for_review")
        print("  Private control log", plan)
        completed = []
        try:
            with ExitStack() as stack, ThreadPoolExecutor(max_workers=1) as pool:
                print("  Loading the local model. P pauses before generation. Q ends the block.")
                state = controls.wait_for(pool.submit(stack.enter_context, host()))
                record("model", state=state)
                if pilot:
                    for key in ("digest", "name", "context_length", "ollama"):
                        if state[key] != pilot["model"][key]:
                            raise RuntimeError(f"Pilot environment changed ({key}).")
                for index, cell in enumerate(cells, 1):
                    if not controls.between():
                        break
                    if any(b.digest((b.ROOT / f).read_bytes()) != expected for f, expected in hashes.items()):
                        raise RuntimeError("Runner changed while the block was active.")
                    if pilot:
                        pilot = load_pilot()
                        folder = followup_path()
                    else:
                        if suite.prior(cell, block):
                            raise RuntimeError(f"A {cell} run appeared while waiting.")
                        folder = b.ROOT / "runs" / f"{suite.now_id()}-{cell}-block{block}"
                    print(f"\n  ROOM {index} OF {len(cells)}  |  {cell}  |  {folder.name}")
                    record("room_begin", room=cell, folder=str(folder.relative_to(b.ROOT)))
                    result = room_run(cell, block, folder, state, controls, pool, generate, seconds, pilot)
                    completed.append(cell)
                    record("room_end", room=cell, reasons=result["reasons"],
                           last_commit=result["last_commit"], incomplete_round=result["incomplete_round"])
                    if controls.stop == "block":
                        break
            stopped = controls.stop == "block"
            record("halted" if stopped else "finished", rooms_ended=completed,
                   unstarted=cells[len(completed):])
            print("\n  Block stopped by observer." if stopped else "\n  Queue finished.")
            return 0
        except BaseException as exc:
            record("interruption", room=controls.room, round=controls.rnd,
                   stage=controls.stage, error=type(exc).__name__)
            raise


def demo(seconds, keyboard):
    """Local key rehearsal. No requests, durable records or experimental text."""
    controls = Controls(keyboard, memory_event)
    print("  DEMO ONLY  |  Two scripted rooms. No model or logs. Try P and R, then X or Q.")
    with post_limit(CAP), ThreadPoolExecutor(max_workers=1) as pool:
        for cell in ("A1", "B1"):
            if not controls.between():
                break
            script = iter([1, 3, 1, "This is a scripted example of a post from seat 14.",
                           "This post from seat 83 appears in the same batch.",
                           3, 3, 3])

            def canned(messages, seed, choosing):
                time.sleep(0.22)
                value = next(script)
                return (json.dumps({"action": value}) if choosing else value), {"done_reason": "stop"}
            room_run(cell, 2, None, {}, controls, pool, canned, seconds)
    print("  Demo ended. No experiments started.")
    return 0


def main():
    parser = argparse.ArgumentParser(description="Observe one complete Bo Board block in PowerShell.",
                                     allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--demo", action="store_true", help="Practice controls on scripted posts")
    mode.add_argument("--live", action="store_true", help="Run locally. Omit for preview only.")
    parser.add_argument("--pilot", action="store_true", help="Only follow A1 from its pilot checkpoint")
    parser.add_argument("--block", type=int, help="Fresh block number, default 2")
    parser.add_argument("--seconds", type=int, default=12, help="Seconds to read after each batch, default 12")
    args = parser.parse_args()
    if not 1 <= args.seconds <= 600:
        parser.error("Set --seconds from 1 to 600.")
    if (args.pilot or args.demo) and args.block is not None or args.demo and args.pilot:
        parser.error("Use a fresh block, --pilot, or --demo separately.")
    if args.block is not None and not 2 <= args.block <= 10000:
        parser.error("Block 1 is reserved for the pilot. Use 2 through 10000.")
    if args.live or args.demo:
        if os.name != "nt" or not sys.stdin.isatty() or not sys.stdout.isatty():
            parser.error("Open a Windows PowerShell or Terminal console without redirection.")
        keyboard = WindowsKeys()
        if args.demo:
            return demo(args.seconds, keyboard)
    pilot = load_pilot() if args.pilot else None
    block = 1 if pilot else (args.block or 2)
    cells, _ = check_plan(block, pilot)
    print("  A1 pilot follow-up from round 4" if pilot else f"  Fresh block {block} from round 1")
    print("  " + " -> ".join(cells))
    print(f"  {PILOT_CAP if pilot else CAP} tokens/post  |  {b.CTX:,} context  |  "
          f"{b.LIMIT} rounds max  |  {args.seconds}s review")
    print("  " + HELP)
    if not args.live:
        print("  Plan only. No model calls. Use --demo to rehearse, or --live to start.")
        return 0
    return live(block, args.seconds, pilot, keyboard)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit("Interrupted. Check the logs before any further runs.")
    except (OSError, ValueError, RuntimeError, http.client.HTTPException) as exc:
        sys.exit(clean(f"Stopped. {exc}"))
