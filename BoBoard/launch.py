"""One observer window for the verified A1 follow-up and a fresh block 2."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import http.client
import os
import sys

import board as b
import feed
import suite
from feed_keys import Controls, WindowsKeys
from pilot_state import load_pilot
from watch_board import clean


def prepare():
    pilot = load_pilot()
    _, first = feed.check_plan(1, pilot)
    rooms, fresh = feed.check_plan(2, None)
    jobs = [dict(label="Pilot A1", block=1, room="A1", cap=feed.PILOT_CAP,
                 first_round=pilot["start_round"], inputs=first["A1"], checkpoint=pilot["sha256"])]
    jobs += [dict(label=f"Block 2 {room}", block=2, room=room, cap=feed.CAP,
                  first_round=1, inputs=fresh[room], checkpoint=None) for room in rooms]
    return pilot, jobs


def run(seconds, keyboard, host=feed.local_model, generate=b.infer):
    directory = b.ROOT / "suites"
    with suite.single_suite(directory):
        pilot, jobs = prepare()
        path = directory / f"{suite.now_id()}-pilot-then-block2.jsonl"
        write = feed.journal(path)
        scripts = {s: b.digest((b.ROOT / s).read_bytes()) for s in (*feed.SCRIPTS, "launch.py")}
        write("plan", version="pilot-then-block2-1", jobs=jobs, scripts=scripts,
              review_seconds=seconds, context=b.CTX, seats=b.SEATS, rounds=b.LIMIT,
              menus={n: b.read_packet("A1", n)[1] for n in (1, 2)},
              cue_policy="pause_for_review")
        print("  Private control log", path)
        current = None

        def record(event, **fields):
            return write(event, job=current, **fields)

        controls = Controls(keyboard, record)
        ended = []
        try:
            with ExitStack() as stack, ThreadPoolExecutor(max_workers=1) as pool:
                print("  Loading local Gemma. P pauses before generation. Q ends the whole sequence.")
                state = controls.wait_for(pool.submit(stack.enter_context, host()))
                write("model", state=state)
                for key in ("name", "digest", "context_length", "ollama"):
                    if state[key] != pilot["model"][key]:
                        raise RuntimeError(f"Pilot environment changed ({key}).")
                for index, job in enumerate(jobs):
                    if not controls.between():
                        break
                    current = job["label"]
                    if any(b.digest((b.ROOT / name).read_bytes()) != digest
                           for name, digest in scripts.items()):
                        raise RuntimeError("Runner changed during the sequence.")
                    cell, block = job["room"], job["block"]
                    if index == 0:
                        checkpoint = load_pilot()
                        feed.check_plan(1, checkpoint)
                        folder = feed.followup_path()
                        print("\n  PILOT  |  A1 from round 4  |  128 tokens per post")
                    else:
                        checkpoint = None
                        if index == 1:
                            feed.check_plan(2, None)
                            print("\n  NEW BLOCK 2  |  All boards and seat histories start empty.")
                        if suite.prior(cell, block):
                            raise RuntimeError(f"Block 2 {cell} already exists. No rerun.")
                        folder = b.ROOT / "runs" / f"{suite.now_id()}-{cell}-block{block}"
                        print(f"\n  BLOCK 2  |  Room {index} of 8  |  {cell}  |  192 tokens per post")
                    record("room_begin", folder=str(folder.relative_to(b.ROOT)))
                    with feed.post_limit(job["cap"]):
                        result = feed.room_run(cell, block, folder, state, controls, pool,
                                               generate, seconds, checkpoint)
                    ended.append(current)
                    record("room_end", reasons=result["reasons"], last_commit=result["last_commit"],
                           incomplete_round=result["incomplete_round"])
                    if controls.stop == "block":
                        break
            stopped = controls.stop == "block"
            write("halted" if stopped else "finished", rooms_ended=ended,
                  unstarted=[j["label"] for j in jobs[len(ended):]])
            print("\n  Sequence stopped by observer." if stopped else "\n  Sequence finished.")
            return 2 if stopped else 0
        except BaseException as exc:
            record("interruption", error=type(exc).__name__, stage=controls.stage, round=controls.rnd)
            raise


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--live", action="store_true", help="Start generation. Default is preview only.")
    parser.add_argument("--seconds", type=int, default=12, help="Review time per batch, default 12")
    args = parser.parse_args()
    if not 1 <= args.seconds <= 600:
        parser.error("Choose 1 to 600 seconds.")
    prepare()
    print("  1. Original pilot A1 from round 4  |  128 tokens/post")
    print("  2. Fresh block 2 from round 1      |  192 tokens/post")
    print("     " + " -> ".join(suite.ORDER))
    print(f"  Review {args.seconds}s after each batch. Welfare flags pause until reviewed.")
    print("  P pause   R resume   X end room   Q end entire sequence")
    if not args.live:
        print("  Preview only. No model calls. Add --live to start.")
        return 0
    if os.name != "nt" or not sys.stdin.isatty() or not sys.stdout.isatty():
        parser.error("Use an interactive Windows console without redirection.")
    return run(args.seconds, WindowsKeys())


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit("Sequence interrupted. Check the private logs.")
    except (OSError, ValueError, RuntimeError, http.client.HTTPException) as err:
        sys.exit(clean(f"Stopped. {err}"))
