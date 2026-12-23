"""Emit counts for the completed series, skipping all interrupted comparisons."""
from collections import Counter
import csv
import json
from pathlib import Path
import sys

ROOMS = "A1 B1 C1 D1 A2 B2 C2 D2".split()
FIELDS = "rounds post pass leave clipped silent returns".split()
BLOCKS = (*range(1, 6), *range(15, 25))
SHORT = {15, 16, 17, 20, 21, 22}


def count(root, block, room):
    if block not in BLOCKS:
        raise ValueError("Block outside the completed series")
    folder, = (root / "runs").glob(f"*-{room}-block{block}")
    parts = [folder]
    if block == 1:
        parts.append(root / "pilot-followups" / folder.name)
    stats = Counter()
    active = None
    after_post = quiet_after_post = last_posted = False
    limit = 6 if block in SHORT else 30
    for part in parts:
        with (part / "events.jsonl").open(encoding="utf8") as log:
            start = json.loads(next(log))
            if (start["block"], start["cell"]) != (block, room):
                raise ValueError("Room identifier mismatch")
            if active is None:
                active = set(start["seats"])
            if (len(active) != 3 or active != set(start["seats"])
                    or start["max_rounds"] != limit):
                raise ValueError("Unexpected starting roster or horizon")
            last = start
            for line in log:
                last = json.loads(line)
                if last["event"] != "commit":
                    continue
                choices = last["choices"]
                actions = list(choices.values())
                posts = last["posts"]
                last_posted = bool(posts)
                if (len(active) < 2 or set(choices) != active
                        or set(actions) - {"POST", "PASS", "LEAVE"}):
                    raise ValueError("Unexpected roster or action")
                active = {s for s, a in choices.items() if a != "LEAVE"}
                # No missing deliveries in this release. A future missing POST
                # would require separate choice and delivery columns.
                if (last["round"] != stats["rounds"] + 1 or last["round"] > limit
                        or set(last["remaining"]) != active or last.get("undelivered")
                        or len(posts) != actions.count("POST")
                        or {p["seat"] for p in posts} != {s for s, a in choices.items() if a == "POST"}):
                    raise ValueError("Inconsistent round, roster or delivery")
                stats["rounds"] += 1
                stats.update(a.lower() for a in actions)
                stats["clipped"] += sum(bool(p["clipped"]) for p in posts)
                if all(a == "PASS" for a in actions):
                    stats["silent"] += 1
                    quiet_after_post = after_post
                else:
                    # A postless exit breaks the post / unanimous PASS / post sequence.
                    stats["returns"] += int(quiet_after_post and last_posted)
                    after_post = last_posted
                    quiet_after_post = False
    reasons = set()
    if stats["rounds"] == limit:
        reasons.add("limit")
    if len(active) < 2:
        reasons.add("fewer_than_two")
    if block == 2 and not last_posted:
        reasons.add("no_posts")
    if (last["event"] != "stop" or last["last_commit"] != stats["rounds"]
            or last.get("incomplete_round") or last.get("uncommitted_calls")
            or not reasons or set(last["reasons"]) != reasons):
        raise ValueError("Incomplete room")
    return [block, room, *(stats[k] for k in FIELDS)]


def main(root):
    rows = [count(root, block, room) for block in BLOCKS
            for room in (["A1"] if block == 1 else ROOMS)]
    output = csv.writer(sys.stdout, lineterminator="\n")
    output.writerow(["block", "room", *FIELDS])
    output.writerows(rows)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Supply the path to a local BoBoard snapshot with its run records.")
    main(Path(sys.argv[1]))
