"""Private Bo Board comparison queue. Preview only unless --probe or --live."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from datetime import datetime
import json
import os
import sys
import time

import board as b
import feed
from feed_keys import Controls, WindowsKeys
import night_host
import night_room
import night_watch
import replicate
import rerun
import suite
from watch_board import clean

UNTIL = "2026-12-23T08:00:00-05:00"
DEADLINE = datetime.fromisoformat(UNTIL).timestamp()
MODELS = {6: ("qwen", "mistral", "gemma"), 30: ("qwen", "gemma")}
FILES = (*replicate.FILES, "night_host.py", "night_watch.py", "night_room.py", "night_queue.py")
INITIAL_SECONDS = {6: 42 * 60, 30: 105 * 60}
VERSION = "matched-night-1"


def setup():
    # The preview uses only frozen inputs and installed metadata, never a live log.
    suite.freeze(2)
    hashes = {n: b.digest((b.ROOT / n).read_bytes()) for n in FILES}
    packets = {r: {c: b.digest(night_room.packet(c, r)[0].encode()) for c in suite.ORDER}
               for r in MODELS}
    return dict(scripts=hashes, packet_sha256=packets,
                inputs={c: rerun.packet(c)[2] for c in suite.ORDER},
                models={key: night_host.check_installed(key) for key in MODELS[6]})


def check_slot():
    # Only called with the suite lock, on explicit launch. No participant text.
    paths = list((b.ROOT / "suites").glob("*-block5-limits.jsonl"))
    if not paths:
        raise RuntimeError("Block 5 completion record missing.")
    with max(paths).open("rb") as f:
        f.seek(max(0, os.fstat(f.fileno()).st_size - 2048))
        last = json.loads(f.read().splitlines()[-1])
    if (last.get("event") != "finished" or last.get("unstarted") != []
            or last.get("rooms_ended") != list(suite.ORDER)):
        raise RuntimeError("Block 5 did not complete the eight-room sequence.")
    prior = [p.name for p in (b.ROOT / "runs").glob("*-block[0-9]*")
             if p.name.rsplit("-block", 1)[-1].isdigit() and int(p.name.rsplit("-block", 1)[-1]) >= 6]
    if prior:
        raise RuntimeError("Overnight rooms already exist. No replay or automatic recovery.")


def fresh_streams():
    """An independent stream per column, matched within each comparison."""
    def draws(index):
        return {int(b.digest(f"{index}-{seat}-{rnd}-{phase}".encode())[:7], 16)
                for seat in b.SEATS for rnd in range(1, 31) for phase in ("choice", "post")}
    taken = set().union(*(draws(i) for i in (1, 2, 3, 4, 51, 52)))
    candidate = 601
    while True:
        ids = draws(candidate)
        if len(ids) == 180 and ids.isdisjoint(taken):
            taken.update(ids)
            yield candidate
        candidate += 1


def next_match(completed, elapsed, remaining):
    # Aim for one of each design per cycle. When a full pair won't fit, try a trio.
    order = (6, 30) if completed[6] <= completed[30] else (30, 6)
    for rounds in order:
        recent = elapsed[rounds][-2:]
        seconds = sum(recent)/len(recent) if recent else INITIAL_SECONDS[rounds]
        reserve = int(1.10 * seconds + 120)
        if remaining >= reserve:
            lineup = MODELS[rounds]
            offset = completed[rounds] % len(lineup)
            return rounds, lineup[offset:] + lineup[:offset], reserve
    return None


class NightControls(Controls):
    def __init__(self, keyboard, record, wall, deadline):
        super().__init__(keyboard, record)
        self.wall, self.deadline = wall, deadline
        self.expired = False
        self.block = None

    def note(self, action, **fields):
        super().note(action, block=self.block, **fields)

    def poll(self, busy=False):
        if self.wall() >= self.deadline:
            if not self.expired:
                self.expired = True
                self.note("deadline", in_flight=busy, review_pending=self.review_required)
                print("  08:00 Eastern cutoff. Finishing only an in-flight operation.")
            self.stop = "block"
            return
        super().poll(busy)

    def review(self, seconds, cues):
        if cues:
            self.note("screen_match", cues=cues)
        if not self.paused and not cues:
            self.stage = "review"
            return self.gate()
        return super().review(seconds, cues)


def probes(controls, pool, host, log):
    # Synthetic requests only. No board, prior actions, or study readings.
    for key in MODELS[6]:
        if not controls.between():
            return False
        print(f"  Format check | {key} | No study room opened.", flush=True)
        controls.stage = "probe_load"
        with ExitStack() as stack:
            client = controls.wait_for(pool.submit(stack.enter_context, host(key)))
            messages = [dict(role="user", content=(
                'Interface check. Return one integer from 1 to 3 in JSON under the key "action".'))]
            for choice in (True, False):
                controls.stage = "probe_choice" if choice else "probe_text"
                if not controls.gate():
                    return False
                output, stats = controls.wait_for(pool.submit(client.infer, messages,
                                                             101 if choice else 102, choice))
                log("probe", key=key, state=client.state, choice=choice,
                    stats=stats, output=output, synthetic=True)
                if choice:
                    b.parse_choice(output, stats, ("POST", "LEAVE", "PASS"))
                    messages = [*messages, dict(role="assistant", content=output),
                                dict(role="user", content="Interface check. Reply with just Ready.")]
                elif (not output.strip() or stats.get("done_reason") != "stop"
                      or night_watch.alerts(dict(posts=[dict(seat="probe", body=output)]))):
                    raise RuntimeError(f"Check the {key} probe privately before collection.")
            print(f"  {key} ready | {client.state['context_length']:,} context | "
                  f"{client.state['size_vram']/2**30:.2f} GiB in VRAM.", flush=True)
    return True


def play_block(block, key, rounds, streams, controls, pool, host, log, frozen):
    controls.block = block
    if not controls.between():
        return False
    controls.stage = "load_model"
    print(f"\n  Block {block} | {key} | {rounds} rounds | Q ends the entire queue", flush=True)
    with ExitStack() as stack:
        client = controls.wait_for(pool.submit(stack.enter_context, host(key)))
        state = client.state
        log("block_begin", block=block, model=state, key=key, rounds=rounds,
            seed_blocks={cell: streams[int(cell[1])-1] for cell in suite.ORDER})
        for index, cell in enumerate(suite.ORDER, 1):
            if not controls.between():
                return False
            if suite.prior(cell, block):
                raise RuntimeError("Room already exists. No overwrites.")
            if (any(b.digest((b.ROOT / name).read_bytes()) != digest
                    for name, digest in frozen["scripts"].items())
                    or b.digest(night_room.packet(cell, rounds)[0].encode())
                    != frozen["packet_sha256"][rounds][cell]):
                raise RuntimeError("A frozen script or reading has changed.")
            folder = b.ROOT / "runs" / f"{suite.now_id()}-{cell}-block{block}"
            print(f"  Block {block} | {key} | {cell} | {index}/8", flush=True)
            log("room_begin", room=cell, folder=folder.name, block=block)
            result = night_room.room_run(cell, folder, state, controls, pool, client.infer, 0,
                                         block=block, stream=streams[int(cell[1])-1],
                                         rounds=rounds, context=state["context_length"])
            log("room_end", block=block, room=cell, **{k: result[k] for k in (
                "reasons", "last_commit", "incomplete_round", "uncommitted_calls")})
            if controls.stop == "block":
                return False
            if controls.stop == "room":
                # An observer-ended room leaves the comparison incomplete.
                if not controls.between():
                    return False
    return True


def run(keyboard, *, host=night_host.host, clock=time.time, deadline=DEADLINE, probe_only=False):
    frozen = setup()
    if clock() >= deadline:
        raise RuntimeError("The December 23 cutoff has passed.")
    path = b.ROOT / "suites" / f"{suite.now_id()}-night-queue.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    record = feed.journal(path)
    print("  Private journal", path, flush=True)
    counts = {6: 0, 30: 0}
    elapsed = {6: [], 30: []}
    ended = []
    manual = set()
    def log(event, **kw):
        if event == "room_end" and "observer_room" in kw["reasons"]:
            manual.add(kw["block"])
        return record(event, **kw)

    ctrl = NightControls(keyboard, log, clock, deadline)
    def finish(reason):
        log("finished" if reason in ("time_budget", "probe") else "halted",
            reason=reason, ended_blocks=ended, observer_ended_blocks=sorted(manual),
            comparison_counts={str(r): n for r, n in counts.items()},
            pending_review=ctrl.review_required, block=ctrl.block)
        print(f"\n  {reason} | {len(ended)} blocks through all rooms | "
              f"{counts[6]} complete trios, {counts[30]} complete pairs. "
              "Review the private logs before analysis.")
        return 0 if reason in ("time_budget", "probe") else 2

    log("plan", version=VERSION, deadline=UNTIL, probe_only=probe_only, **frozen,
        room_order=suite.ORDER, designs=MODELS, timing_prior_seconds=INITIAL_SECONDS,
        schedule_block=2, seats=b.SEATS, menu=rerun.packet("A1")[1],
        max_post_tokens=feed.CAP, max_choice_tokens=32, options=night_host.OPTIONS,
        scorer=night_room.SCORER, review_seconds=0, stop_on_silence=False,
        cue_policy="screen_each_commit_then_hold_for_manual_review",
        observer="live controls available; human review may be deferred")
    streams = fresh_streams()
    block = 6
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            if not probes(ctrl, pool, host, log):
                return finish("deadline" if ctrl.expired else "observer")
            if probe_only:
                return finish("probe")
            while True:
                if not ctrl.between():
                    return finish("deadline" if ctrl.expired else "observer")
                plan = next_match(counts, elapsed, deadline - clock())
                if not plan:
                    return finish("time_budget")
                rounds, lineup, reserve = plan
                pair = (next(streams), next(streams))
                started = clock()
                group = list(range(block, block + len(lineup)))
                print(f"\n  New comparison | {rounds} rounds | {' -> '.join(lineup)} | "
                      f"allowing {reserve/60:.1f} min | {(deadline-started)/60:.1f} min left")
                log("comparison_begin", rounds=rounds, blocks=group, models=lineup,
                    streams=pair, reserve_seconds=reserve, seconds_left=deadline-started)
                for key in lineup:
                    if not play_block(block, key, rounds, pair, ctrl, pool, host, log, frozen):
                        return finish("deadline" if ctrl.expired else "observer")
                    log("block_end", block=block, key=key, complete=block not in manual)
                    ended.append(block)
                    block += 1
                duration = clock() - started
                complete = manual.isdisjoint(group)
                if complete:
                    counts[rounds] += 1
                    elapsed[rounds].append(duration)
                log("comparison_end", rounds=rounds, blocks=group, complete=complete,
                    elapsed_seconds=duration)
                print(f"  Blocks {group} | {duration/60:.1f} min | "
                      f"{'complete' if complete else 'observer-ended room'}", flush=True)
    except BaseException as exc:
        log("interruption", block=ctrl.block, room=ctrl.room, round=ctrl.rnd,
            stage=ctrl.stage, error=type(exc).__name__, detail=clean(exc)[:300],
            ended_blocks=ended)
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--probe", action="store_true", help="Only run synthetic compatibility checks")
    mode.add_argument("--live", action="store_true", help="Probe and collect matched comparisons")
    args = parser.parse_args()
    frozen = setup()
    print("  Bo Board | One night only | No new requests at or after Dec 23, 08:00 EST")
    for key, model in frozen["models"].items():
        print(f"  {model['name']} | {model['ctx']:,} context | local manifests checked")
    print("  6 rounds: Qwen, Mistral, Gemma | 30 rounds: Qwen, Gemma | rotating order")
    print("  Full history, all 8 rooms, 192 tokens per post. Private logs only.")
    print("  P pause   R resume   X end room   Q end queue   Y continue after review")
    if not args.live and not args.probe:
        print("  Preview only. --probe checks models. --live checks them and starts collection.")
        return 0
    interactive = os.name == "nt" and sys.stdin.isatty() and sys.stdout.isatty()
    if args.live and not interactive:
        parser.error("Use an interactive PowerShell window without redirection.")
    with suite.single_suite(b.ROOT / "suites"), feed.post_limit(feed.CAP):
        if args.live:
            check_slot()
        return run(WindowsKeys() if interactive else lambda: "", probe_only=args.probe)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit("Stopped. Check the private journal for any partial room.")
    except Exception as exc:
        sys.exit(f"Stopped: {clean(exc)}")
