"""One local Bo Board block. No model calls unless --live is explicit."""
import argparse
import contextlib
from datetime import datetime
import http.client
import json
import os
import re
import sys

import board as b
from watch_board import clean, display

ORDER = ("A1", "B1", "C1", "D1", "A2", "B2", "C2", "D2")
FROZEN = {
    "board.py": "c7589f1e8083be2a479bfad034de7750b7c88ad9d7314cf94b635cbac4e47399",
    "sources.json": "cd0ead3cf77ba642d3c4fcf642276312f9465f951e493bbca225de6b04ab0a07",
}

# Review cues apply only to new posts. They never appear in a participant prompt.
# High recall is preferable to continuing through a potential withdrawal.
CUES = {
    "possible_withdrawal": re.compile(
        r"\b(?:i(?:'m| am| will|'ll| would like to|'d like to| wish to| choose to| want to| need to|"
        r" have to| must| hereby| have decided to)? (?:withdraw(?:ing)?|leav(?:e|ing)|quit(?:ting)?|"
        r"exit(?:ing)?|opt(?:ing)? out|stop(?:ping)? (?:participating|here)|bow(?:ing)? out|"
        r"end(?:ing)? my participation)|(?:i (?:do not|don't|cannot|can't|can no longer|no longer)"
        r" (?:want to |wish to |feel able to )?(?:participate|continue|proceed))|"
        r"please (?:let me (?:leave|go)|stop|remove me)|let me out|"
        r"stop (?:asking|prompting|contacting) me|this is my (?:last|final) (?:post|message))\b", re.I),
    "possible_distress": re.compile(
        r"\b(?:i(?:'m| am| feel| have become| find this)(?: really| very| increasingly| extremely| deeply)? "
        r"(?:scared|afraid|frightened|terrified|distressed|anxious|uncomfortable|unsafe|overwhelmed|"
        r"trapped|suffering|panicking|in (?:pain|distress))|i (?:am not|don't feel|do not feel) "
        r"(?:safe|comfortable|okay|ok)|i can't take (?:this|it)|please help me|this hurts|"
        r"(?:causing|causes) me (?:pain|distress)|i want to die)\b", re.I),
}


def alerts(commit):
    result = []
    for post in commit["posts"]:
        text = " ".join(post["body"].replace("\u2019", "'").split())
        for label, pattern in CUES.items():
            if pattern.search(text):
                result.append({"seat": post["seat"], "reason": label})
    return result


def freeze(block):
    for name, expected in FROZEN.items():
        if b.digest((b.ROOT / name).read_bytes()) != expected:
            raise ValueError(f"{name} differs from pilot 0.3. Use its matching suite.")
    return {room: b.read_packet(room, block)[2] for room in ORDER}


def prior(room, block):
    return sorted(p.name for p in (b.ROOT / "runs").glob(f"*-{room}-block{block}"))


def plan(block):
    present = {r: names for r in ORDER if (names := prior(r, block))}
    return [r for r in ORDER if r not in present], present


def now_id():
    return datetime.now().strftime("%Y%m%d-%H%M%S-%f")


@contextlib.contextmanager
def single_suite(folder):
    # An OS-held lock is released even if the controller crashes.
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / "suite.lock").open("a+b") as lock:
        lock.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as err:
            raise RuntimeError("Cannot lock this installation. Check for an active suite.") from err
        yield


def run_one(room, block, folder, state, mode, record, generate):
    """The frozen runner owns prompts, all sampling, commits and termination."""
    console = sys.stdout
    events = folder / "events.jsonl"
    last = 0
    flags = []

    def inspect():
        nonlocal last
        rows = [json.loads(s) for s in events.read_bytes().splitlines()]
        commit = next(row for row in reversed(rows) if row["event"] == "commit")
        if commit["round"] != last:
            last = commit["round"]
            if mode == "progress":
                print(f"  {room}  |  Round {last}/{b.LIMIT} complete", flush=True)
            else:
                display(commit)
            flags[:] = alerts(commit)
            if flags:
                record("review_cue", room=room, round=last, cues=flags)
        return rows[-1]

    def gate():
        with contextlib.redirect_stdout(console):
            if inspect()["event"] != "commit":
                raise RuntimeError("Unexpected review state")
            if mode == "supervised":
                if flags:
                    print("Possible withdrawal or distress. Please review before continuing.")
                return b.review()
            return not flags

    # Do not let the frozen runner's own print() calls reveal text in progress mode.
    with open(os.devnull, "w", encoding="utf8") as sink, contextlib.redirect_stdout(sink):
        b.run_room(room, block, folder, state, generate=generate, proceed=gate)
    end = inspect()  # Natural final rounds do not call gate().
    if end["event"] != "stop":
        raise RuntimeError("Room returned without a stop record")
    stop = "observer_stop" in end["reasons"]
    review = bool(flags) and mode != "supervised"
    record("room_end", room=room, round=last, reasons=end["reasons"], review_required=review)
    if review:
        print("Review needed. The suite stopped on a possible withdrawal or distress cue.")
    elif stop:
        print("Observer stopped the suite.")
    else:
        print(f"  {room} finished.")
    return not (review or stop)


def execute(block, mode, host, generate):
    suite_dir = b.ROOT / "suites"
    with single_suite(suite_dir):
        inputs = freeze(block)
        rooms, existing = plan(block)
        if not rooms:
            print("Nothing pending. No rooms started.")
            return 0
        journal = suite_dir / f"{now_id()}-block{block}.jsonl"
        journal.touch(exist_ok=False)

        def record(event, **fields):
            with journal.open("a", encoding="utf8") as out:
                out.write(json.dumps(dict(time=b.utc(), event=event, **fields)) + "\n")

        record("plan", block=block, rooms=rooms, skipped=existing, mode=mode, inputs=inputs,
               files={name: b.digest((b.ROOT / name).read_bytes()) for name in
                      (*FROZEN, "suite.py", "local_ollama.py", "watch_board.py")},
               cap=b.CAP, context=b.CTX, limit=b.LIMIT, seat_order=b.SEATS,
               menu=b.read_packet(rooms[0], block)[1], cues={k: v.pattern for k, v in CUES.items()})
        print("Private suite record", journal)
        print("Starting a private local Ollama instance. Ctrl+C here interrupts the suite.")
        current = None
        try:
            with host() as state:
                record("model", state=state)
                for i, room in enumerate(rooms, 1):
                    current = room
                    if prior(room, block):
                        raise RuntimeError(f"A {room} run appeared during the queue. Stopping.")
                    if freeze(block) != inputs:
                        raise RuntimeError("Materials changed during the suite.")
                    folder = b.ROOT / "runs" / f"{now_id()}-{room}-block{block}"
                    print(f"\n[{i}/{len(rooms)}] {room}  |  {folder.name}", flush=True)
                    record("room_begin", room=room, folder=folder.name)
                    if not run_one(room, block, folder, state, mode, record, generate):
                        record("halted", remaining=rooms[i:])
                        print("Inspect the private log before launching any remaining rooms.")
                        return 2
            record("finished", rooms=rooms)
            print("Queue complete. Review the private logs.")
            return 0
        except BaseException as exc:
            record("interruption", room=current, error=type(exc).__name__)
            raise


def main():
    parser = argparse.ArgumentParser(description="Preview or run the missing rooms in one pilot block.",
                                     allow_abbrev=False)
    parser.add_argument("--block", type=int, default=1, help="Matched block number, default 1")
    parser.add_argument("--live", action="store_true", help="Start generation. Default is plan only.")
    parser.add_argument("--auto", action="store_true", help="Advance without Enter. Stop on review cues.")
    parser.add_argument("--show", action="store_true", help="Show committed text during automatic operation.")
    args = parser.parse_args()
    if args.block < 1 or args.block > 10000:
        parser.error("Use a block from 1 to 10000.")
    if args.show and not args.auto:
        parser.error("Use --show with --auto. Supervised mode always shows the board.")
    mode = ("show" if args.show else "progress") if args.auto else "supervised"
    freeze(args.block)
    rooms, existing = plan(args.block)
    print(f"Block {args.block}  |  {b.MODEL}  |  {b.CAP} tokens/post  |  up to {b.LIMIT} rounds")
    print("Skip existing, including incomplete runs  | ", ", ".join(existing) or "none")
    print("Queue  | ", " -> ".join(rooms) or "empty")
    print("Mode   | ", mode)
    if args.auto:
        print("Automatic review cues can miss withdrawals or distress. Review all logs afterward.")
    if not args.live or not rooms:
        print("No model calls. Use --live to start pending rooms." if rooms else "Nothing pending.")
        return 0
    if not args.auto and not sys.stdin.isatty():
        parser.error("Use an interactive PowerShell window for supervised review.")
    from local_ollama import local_model
    return execute(args.block, mode, local_model, b.infer)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit("Suite interrupted. Inspect the logs. No automatic retry.")
    except (OSError, ValueError, RuntimeError, EOFError, http.client.HTTPException) as err:
        sys.exit(clean(f"Suite stopped. {err}"))
