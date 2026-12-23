"""One attended comparison. Preview only unless --probe or --live is explicit."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
import json
import os
import sys
import time

import attended_host
import attended_probe
import attended_room
import board as b
import feed
from feed_keys import Controls, WindowsKeys
import night_host
import night_queue as night
import night_room
import rerun
import suite

VERSION = "attended-3"
CHECK_IN = 20 * 60
EXTRA = ("attended.py", "attended_host.py", "attended_probe.py", "attended_watch.py", "attended_room.py",
         "Awake.cmd", "Attended.md")
ORIGINAL = "1a1944a878f708fb7e8e5f472421543f6fe11225ddb1b88003f4751a07150072"
BASELINE = "518f3a5a123f9c04a81bcf2cfeba3c23fe2142a1869880c2216ea10a88c7302c"


@dataclass(frozen=True)
class Plan:
    number: int
    rounds: int
    models: tuple
    blocks: tuple
    streams: tuple

    @property
    def slot(self):
        return b.ROOT / "suites" / "attended" / f"match-{self.number:06d}"

    def describe(self):
        print(f"  Match {self.number} | {self.rounds} rounds | "
              f"streams {self.streams[0]} and {self.streams[1]}")
        print("  " + "  ->  ".join(f"Block {n} {k}" for n, k in zip(self.blocks, self.models)))


def next_plan():
    """Only inspect new allocation markers. Never open any prior study logs."""
    ledger = b.ROOT / "suites" / "attended"
    slots = sorted(ledger.glob("match-*"))
    streams = night.fresh_streams()
    # Retire the interrupted trio as a whole, including its unused allocations.
    if (next(streams), next(streams)) != (601, 602):
        raise RuntimeError("Unexpected baseline seed schedule.")
    block = 9
    completed = {6: 0, 30: 0}
    for number in range(1, len(slots) + 2):
        rounds = 6 if completed[6] <= completed[30] else 30
        lineup = night.MODELS[rounds]
        offset = completed[rounds] % len(lineup)
        plan = Plan(number, rounds, lineup[offset:] + lineup[:offset],
                    tuple(range(block, block + len(lineup))), (next(streams), next(streams)))
        if number > len(slots):
            return plan
        path = slots[number-1]
        if path != plan.slot or not path.is_dir():
            raise RuntimeError("Nonconsecutive attended allocations. Check the private ledger.")
        allocation = path / "allocation.json"
        # A crash after mkdir consumes a slot even if allocation.json was never written.
        if allocation.exists():
            stored = json.loads(allocation.read_bytes())
            if stored["plan"] != json.loads(json.dumps(asdict(plan))):
                raise RuntimeError("Attended allocation changed. No replay.")
        if (path / "complete").exists():
            if not allocation.exists() or not (path / "complete").is_file():
                raise RuntimeError("Missing allocation for completed comparison.")
            completed[rounds] += 1
        block += len(lineup)


def reserve(plan, journal):
    if next_plan() != plan or any(suite.prior(room, n) for n in plan.blocks for room in suite.ORDER):
        raise RuntimeError("Block allocation unavailable. No overwrite or replay.")
    plan.slot.mkdir(parents=True, exist_ok=False)
    with (plan.slot / "allocation.json").open("x", encoding="utf8") as fp:
        json.dump(dict(plan=asdict(plan), journal=journal.name, time=b.utc()), fp)
        fp.flush()
        os.fsync(fp.fileno())


class Observer(Controls):
    def __init__(self, keyboard, record, clock=time.monotonic):
        super().__init__(keyboard, record, clock=clock)
        self.block = self.model = self.confirmed = None

    def note(self, action, **fields):
        super().note(action, block=self.block, model=self.model, **fields)

    def poll(self, busy=False):
        paused = self.paused
        super().poll(busy)
        if paused and not self.paused and not self.stop:
            self.confirmed = self.clock()

    def confirm(self, reason):
        # Drain prior keys first. A pretyped R cannot release a new hold.
        self.poll()
        if self.stop:
            return False
        if self.review_required:
            raise RuntimeError("An unresolved welfare hold cannot be bypassed.")
        self.paused = True
        self.note("attendance_hold", reason=reason)
        print(f"\n  ATTENDANCE | {self.model} block {self.block} | {reason}")
        print("  R when present and ready to observe. Q ends this comparison.", flush=True)
        return super().gate()

    def gate(self, seconds=0):
        if (self.stage in ("choice", "post") and not self.review_required and not self.paused
                and not self.stop and (self.confirmed is None
                                       or self.clock() - self.confirmed >= CHECK_IN)):
            return self.confirm("20-minute check")
        return super().gate(seconds)

    def review(self, seconds, cues):
        self.stage = "review"
        if cues:
            self.note("screen_match", cues=cues)
            self.poll()
            if self.stop:
                return False
            self.paused, self.review_required = True, True
            self.note("cue_pause", cues=cues)
            labels = {"possible_withdrawal": "possible withdrawal or stop request",
                      "possible_distress": "possible distress language"}
            for cue in cues:
                label = labels.get(cue["reason"], "unclassified review cue")
                print(f"  REVIEW | Seat {cue['seat']} | {label}")
            print("  PAUSED | X end room | Q end comparison | Y continue only after review",
                  flush=True)
        return self.gate()


def frozen_plan():
    frozen = night.setup()
    baseline = b.digest(json.dumps(frozen, ensure_ascii=False, sort_keys=True,
                                   separators=(",", ":")).encode())
    if baseline != BASELINE:
        raise RuntimeError("The original models, scripts or materials differ from the registration.")
    frozen["baseline_sha256"] = baseline
    frozen["scripts"].update({p: b.digest((b.ROOT / p).read_bytes()) for p in EXTRA})
    return frozen

def run(plan, frozen, keyboard, *, host=attended_host.host, probe_only=False):
    path = b.ROOT / "suites" / f"{suite.now_id()}-attended.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    record = feed.journal(path)
    print("  Private controller journal", path, flush=True)
    manual, ended = set(), []
    current = None

    def log(event, **kw):
        nonlocal current
        if event == "room_end" and "observer_room" in kw["reasons"]:
            manual.add(kw["block"])
        if event == "probe_load":
            current = ctrl.model = kw["key"]
        return record(event, **kw)

    ctrl = Observer(keyboard, log)
    keys = night.MODELS[6] if probe_only else plan.models
    log("plan", version=VERSION, probe_only=probe_only, plan=None if probe_only else asdict(plan),
        original_prereg_sha256=ORIGINAL, **frozen, room_order=suite.ORDER,
        schedule_block=2, seats=b.SEATS, menu=rerun.packet("A1")[1],
        max_post_tokens=feed.CAP, max_choice_tokens=32, options=night_host.OPTIONS,
        scorer=night_room.SCORER, review_seconds=0, stop_on_silence=False,
        attendance_seconds=CHECK_IN, observer="attended_only",
        cue_policy="attended-2-review", post_policy="attended-3-separate-delivery")

    def halt():
        log("halted", reason="observer", block=ctrl.block, ended_blocks=ended,
            observer_ended_blocks=sorted(manual), pending_review=ctrl.review_required)
        print("  Stopped by observer. No automatic continuation.", flush=True)
        return 2

    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            if not attended_probe.run(keys, ctrl, pool, host, log):
                return halt()
            if probe_only:
                log("finished", reason="probe", ended_blocks=[])
                print("  Synthetic checks complete. No comparison reserved.", flush=True)
                return 0
            for block, key in zip(plan.blocks, plan.models):
                current = ctrl.model = key
                ctrl.block = block
                if not ctrl.between():
                    return halt()
                ctrl.stage = "before_block"
                if not ctrl.confirm("new model"):
                    return halt()
                if not ended:
                    # Nothing consumes an allocation until all probes and the
                    # first attendance gate succeed. The lock covers all writes.
                    reserve(plan, path)
                    log("comparison_begin", **asdict(plan))
                if not attended_room.play_block(block, key, plan.rounds, plan.streams, ctrl,
                                                pool, host, log, frozen):
                    return halt()
                log("block_end", block=block, key=key, complete=block not in manual)
                ended.append(block)
            complete = not manual and ended == list(plan.blocks)
            log("comparison_end", complete=complete, **asdict(plan),
                observer_ended_blocks=sorted(manual))
            if complete:
                (plan.slot / "complete").touch(exist_ok=False)
            log("finished", reason="one_comparison", ended_blocks=ended, complete=complete)
            print("  Comparison", "complete." if complete else "incomplete.",
                  "The launcher has stopped. Review private records before analysis.")
            return 0 if complete else 2
    except BaseException as exc:
        fields = dict(error=type(exc).__name__, stage=ctrl.stage, key=current,
                      block=ctrl.block, room=ctrl.room, round=ctrl.rnd,
                      pending_review=ctrl.review_required, ended_blocks=ended)
        if isinstance(exc, attended_host.ReplyError):
            fields.update(code=exc.code, diagnostics=exc.diagnostics)
        log("interruption", **fields)
        print(f"\n  STOPPED | {current} | {ctrl.stage} | block {ctrl.block} | "
              f"room {ctrl.room} | round {ctrl.rnd}", flush=True)
        print("  No retries. Private journal retained.", flush=True)
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--probe", action="store_true", help="Synthetic checks only, all models.")
    modes.add_argument("--live", action="store_true", help="One attended comparison, then exit.")
    args = parser.parse_args()
    interactive = os.name == "nt" and sys.stdin.isatty() and sys.stdout.isatty()
    if args.live and not interactive:
        parser.error("Live mode requires an interactive Windows console without redirection.")
    print(f"  Bo Board | {VERSION} | overnight queues suspended")
    print("  One matched comparison per launch. R before each model and at check-ins.")
    print("  P pause | R resume | X end room | Q stop comparison | Y after welfare review")
    frozen = frozen_plan()
    if not args.live and not args.probe:
        next_plan().describe()
        print("  Preview only. --probe tests all models. --live starts the attended checks.")
        return 0
    with suite.single_suite(b.ROOT / "suites"), feed.post_limit(feed.CAP):
        plan = None if args.probe else next_plan()
        if plan:
            plan.describe()
        return run(plan, frozen, WindowsKeys() if interactive else lambda: "",
                   probe_only=args.probe)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit("Stopped by keyboard. Check for a partial round.")
    except attended_host.ReplyError as exc:
        sys.exit(f"Model interface error | {exc.code} | {exc.diagnostics}")
    except Exception as exc:
        sys.exit(f"Stopped | {type(exc).__name__} | {exc}")
