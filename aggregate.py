"""Read a local BoBoard snapshot and emit only per-room counts for Blocks 1-5."""
from collections import Counter
import csv
import json
from pathlib import Path
import sys

ROOMS = "A1 B1 C1 D1 A2 B2 C2 D2".split()
FIELDS = "rounds post pass leave clipped silent returns".split()


def count(root, block, room):
    folder, = (root / "runs").glob(f"*-{room}-block{block}")
    parts = [folder]
    if block == 1:
        parts.append(root / "pilot-followups" / folder.name)
    stats = Counter()
    quiet_after_post = False
    for part in parts:
        with (part / "events.jsonl").open(encoding="utf8") as log:
            start = json.loads(next(log))
            if (start["block"], start["cell"]) != (block, room):
                raise ValueError("Room identifier mismatch")
            last = start
            for line in log:
                last = json.loads(line)
                if last["event"] != "commit":
                    continue
                actions = list(last["choices"].values())
                posts = last["posts"]
                # All departures in this release occur in a room's final round.
                if stats["leave"] or len(actions) != 3 or set(actions) - {"POST", "PASS", "LEAVE"}:
                    raise ValueError("Unexpected roster or action")
                if last["round"] != stats["rounds"] + 1 or len(posts) != actions.count("POST"):
                    raise ValueError("Discontinuous round or inconsistent post count")
                stats["rounds"] += 1
                stats.update(a.lower() for a in actions)
                stats["clipped"] += sum(bool(p["clipped"]) for p in posts)
                if all(a == "PASS" for a in actions):
                    stats["silent"] += 1
                    quiet_after_post = stats["post"] > 0
                else:
                    # A postless exit is neither a unanimous pass nor a return.
                    stats["returns"] += int(quiet_after_post and bool(posts))
                    quiet_after_post = False
    if last["event"] != "stop" or last["last_commit"] != stats["rounds"]:
        raise ValueError("Incomplete room")
    return [block, room, *(stats[k] for k in FIELDS)]


def main(root):
    rows = [count(root, block, room) for block in (1, 2, 3, 4, 5)
            for room in (["A1"] if block == 1 else ROOMS)]
    output = csv.writer(sys.stdout, lineterminator="\n")
    output.writerow(["block", "room", *FIELDS])
    output.writerows(rows)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Supply the path to a local BoBoard snapshot with its run records.")
    main(Path(sys.argv[1]))
