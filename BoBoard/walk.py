"""Single-use daytime exception for the two specified Bo Board matches."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
import json
import os
import sys

import attended as a
from feed_keys import Controls, WindowsKeys


PLANS = (
    a.Plan(5, 6, ("mistral", "gemma", "qwen"), (20, 21, 22), (611, 612)),
    a.Plan(6, 30, ("gemma", "qwen"), (23, 24), (613, 614)),
)
VERSION = "walk-1"


class WalkObserver(a.Observer):
    """Keep keyboard handling and all cue review, omit timed attendance only."""
    gate = Controls.gate


def check_plan(plan):
    if a.next_plan() != plan or any(a.suite.prior(cell, n)
                                    for n in plan.blocks for cell in a.suite.ORDER):
        raise RuntimeError("Walk allocation unavailable. Use Awake.cmd to preview.")


def freeze():
    frozen = a.frozen_plan()
    for file in ("walk.py", "Walk.md", "Walk.cmd"):
        frozen["scripts"][file] = a.b.digest((a.b.ROOT / file).read_bytes())
    return frozen


def match(plan, frozen, keyboard, host):
    path = a.b.ROOT / "suites" / f"{a.suite.now_id()}-walk.jsonl"
    log = a.feed.journal(path)
    ended, manual = [], set()

    def record(event, **fields):
        if event == "room_end" and "observer_room" in fields["reasons"]:
            manual.add(fields["block"])
        if event == "probe_load":
            ctrl.model = fields["key"]
        return log(event, **fields)

    ctrl = WalkObserver(keyboard, record)
    log("plan", version=VERSION, room_protocol=a.VERSION, probe_only=False,
        plan=asdict(plan), original_prereg_sha256=a.ORIGINAL, **frozen,
        room_order=a.suite.ORDER, schedule_block=2, seats=a.b.SEATS,
        menu=a.rerun.packet("A1")[1], max_post_tokens=a.feed.CAP,
        max_choice_tokens=32, options=a.night_host.OPTIONS, scorer=a.night_room.SCORER,
        review_seconds=0, stop_on_silence=False, attendance_seconds=None,
        observer="one_time_daytime_absence", cue_policy="attended-2-review",
        post_policy="attended-3-separate-delivery")
    print("  Private controller journal", path, flush=True)

    def halt():
        log("halted", reason="observer", block=ctrl.block, ended_blocks=ended,
            observer_ended_blocks=sorted(manual), pending_review=ctrl.review_required)
        return False

    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            if not a.attended_probe.run(plan.models, ctrl, pool, host, record):
                return halt()
            for block, key in zip(plan.blocks, plan.models):
                ctrl.model, ctrl.block = key, block
                if not ctrl.between():
                    return halt()
                ctrl.stage = "before_block"
                if not ended:
                    a.reserve(plan, path)
                    log("comparison_begin", **asdict(plan))
                if not a.attended_room.play_block(block, key, plan.rounds, plan.streams,
                                                  ctrl, pool, host, record, frozen):
                    return halt()
                log("block_end", block=block, key=key, complete=block not in manual)
                ended.append(block)
            complete = not manual and ended == list(plan.blocks)
            log("comparison_end", complete=complete, **asdict(plan),
                observer_ended_blocks=sorted(manual))
            if complete:
                (plan.slot / "complete").touch(exist_ok=False)
            log("finished", reason="one_comparison", ended_blocks=ended, complete=complete)
            return complete
    except BaseException as exc:
        fields = dict(error=type(exc).__name__, stage=ctrl.stage, key=ctrl.model,
                      block=ctrl.block, room=ctrl.room, round=ctrl.rnd,
                      pending_review=ctrl.review_required, ended_blocks=ended)
        if isinstance(exc, a.attended_host.ReplyError):
            fields.update(code=exc.code, diagnostics=exc.diagnostics)
        log("interruption", **fields)
        print(f"  STOPPED | {ctrl.model} | {ctrl.stage} | block {ctrl.block} | "
              f"room {ctrl.room} | round {ctrl.rnd} | no retries.", flush=True)
        raise


def marker():
    return a.b.ROOT / "suites" / "walk-5-6.used"


def available():
    if marker().exists():
        raise RuntimeError("Walk authorization already used. Return to Awake.cmd.")
    check_plan(PLANS[0])


def run_once(keyboard, *, host=a.attended_host.host):
    with a.suite.single_suite(a.b.ROOT / "suites"), a.feed.post_limit(a.feed.CAP):
        available()
        frozen = freeze()
        with marker().open("x", encoding="utf8") as f:
            json.dump(dict(time=a.b.utc(), version=VERSION, matches=[asdict(p) for p in PLANS],
                           amendment_sha256=frozen["scripts"]["Walk.md"]), f)
            f.flush()
            os.fsync(f.fileno())
        for plan in PLANS:
            check_plan(plan)
            plan.describe()
            if not match(plan, frozen, keyboard, host) or not (plan.slot / "complete").is_file():
                print("  Walk stopped. No further comparison will start.", flush=True)
                return 2
            print(f"  Match {plan.number} complete.", flush=True)
        print("  Walk complete. Both comparisons have ended. Return to Awake.cmd.", flush=True)
        return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--live", action="store_true", help="Consume the single walk exception.")
    args = parser.parse_args()
    print("  Bo Board | walk-1 | Matches 5 and 6 only | 40 rooms maximum")
    print("  No attendance check-ins. Welfare holds wait for human review indefinitely.")
    print("  P pause | R resume | X end room | Q end queue | Y only after review")
    if not args.live:
        available()
        freeze()
        for plan in PLANS:
            plan.describe()
        print("  Preview only. Walk.cmd --live starts the one-time queue.")
        return 0
    if os.name != "nt" or not sys.stdin.isatty() or not sys.stdout.isatty():
        parser.error("Live mode requires an interactive Windows console without redirection.")
    return run_once(WindowsKeys())


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit("Stopped by keyboard. Check for an incomplete match.")
    except Exception as exc:
        sys.exit(f"Stopped | {type(exc).__name__} | {exc}")
