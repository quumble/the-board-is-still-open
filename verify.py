"""Check release hashes and recompute descriptive results from the room totals."""
import csv
from fractions import Fraction
from hashlib import sha256
from pathlib import Path, PurePosixPath
import re

ROOT = Path(__file__).resolve().parent
CSV = "results/rooms.csv"
FIELDS = "rounds post pass leave clipped silent returns".split()
ROOMS = "A1 B1 C1 D1 A2 B2 C2 D2".split()
BLOCKS = (*range(1, 6), *range(15, 25))
SHORT = {15, 16, 17, 20, 21, 22}


def check(condition, message):
    if not condition:
        raise ValueError(message)


def verify_files():
    seen = set()
    for line in (ROOT / "SHA256SUMS").read_text(encoding="utf-8-sig").splitlines():
        match = re.fullmatch(r"([0-9a-fA-F]{64})  ([^\\:]+)", line)
        check(match, "Invalid SHA256SUMS entry")
        digest, name = match.groups()
        rel = PurePosixPath(name)
        path = (ROOT / rel).resolve()
        check(not rel.is_absolute() and ".." not in rel.parts and rel.as_posix() == name
              and path.is_relative_to(ROOT) and name not in seen, f"Invalid path {name}")
        check(sha256(path.read_bytes()).hexdigest() == digest.lower(), f"Hash mismatch: {name}")
        seen.add(name)
    check(CSV in seen, "Missing room totals in SHA256SUMS")
    print(f"Verified {len(seen)} file hashes.")


def read_rooms():
    data = {}
    expected = {(b, room) for b in BLOCKS for room in (["A1"] if b == 1 else ROOMS)}
    with (ROOT / CSV).open(encoding="utf-8-sig", newline="") as f:
        rows = csv.DictReader(f)
        check(rows.fieldnames == ["block", "room", *FIELDS], "Unexpected CSV columns")
        for row in rows:
            key = int(row["block"]), row["room"]
            check(key in expected and key not in data and None not in row, f"Unexpected row {key}")
            values = [int(row[k]) for k in FIELDS]
            n, posts, passes, leaves, clipped, silent, returns = values
            # Each room opens with three seats. After a single departure
            # exactly two seats act until the horizon or another departure.
            limit = 6 if key[0] in SHORT else 30
            two_seat = 3*n - (posts + passes + leaves)
            check(min(values) >= 0 and 1 <= n <= limit and 0 <= leaves <= 3
                  and 0 <= two_seat < n and (leaves > 0 or two_seat == 0),
                  f"Inconsistent roster {key}")
            if key[0] == 2:
                check(leaves == returns == 0 and silent == int(n < limit),
                      f"Unexpected stop-on-silence counts {key}")
            elif n < limit:
                check(leaves >= 2, f"Unexplained early ending {key}")
            # If there are any two-seat rounds, the first departure was
            # alone and any further departures were in the last round.
            exit_rounds = int(leaves > 0) + int(two_seat > 0 and leaves >= 2)
            non_silent = n - silent
            # Every silent round consumes at least two passes. Each silent
            # round outside the two-seat phase consumes one more.
            min_passes = 2*silent + max(0, silent - two_seat + int(exit_rounds == 2))
            check(non_silent >= exit_rounds and passes >= min_passes
                  and non_silent - exit_rounds <= posts and clipped <= posts
                  and returns <= min(silent, max(0, min(posts, non_silent)-1)),
                  f"Inconsistent counts {key}")
            data[key] = values
    check(data.keys() == expected, "Missing rooms")
    return data


def main():
    verify_files()
    data = read_rooms()
    import forecasts
    forecasts.verify(data)
    print("block rooms " + " ".join(f"{k:>7}" for k in FIELDS))
    for b in BLOCKS:
        rows = [v for (block, _), v in data.items() if block == b]
        print(f"{b:5} {len(rows):5} " + " ".join(f"{sum(c):7}" for c in zip(*rows)))
    for first, last, expected in [
            (1, 5, [943, 2380, 447, 2, 1439, 91, 20]),
            (15, 19, [474, 1139, 188, 31, 518, 37, 16]),
            (20, 24, [560, 1329, 204, 31, 587, 25, 15])]:
        rows = [v for (block, _), v in data.items() if first <= block <= last]
        totals = [sum(col) for col in zip(*rows)]
        check(totals == expected, f"Unexpected totals for Blocks {first}-{last}")
        print(f"Blocks {first}-{last}: {len(rows)} rooms, {sum(totals[1:4])} decisions.")
    for b in (18, 19, 23, 24):
        returns = sum(v[-1] > 0 for (block, room), v in data.items()
                      if block == b and room.endswith("1"))
        print(f"Block {b} open rooms with a return: {returns}/4")
    rates = {room: Fraction(v[5], v[0]) for (b, room), v in data.items() if b == 3}
    joint = True
    for col in "12":
        d = rates["D" + col]
        mean = sum(rates[group + col] for group in "ABC") / 3
        joint &= d > mean
        print(f"Block 3 silence in D{col}: {float(d):.1%} vs A/B/C mean {float(mean):.1%}")
    print("Both D rooms strictly above their comparison means:", joint)
    for b in (3, 4, 5):
        opening = [v for (block, room), v in data.items() if block == b and room.endswith("1")]
        posts, clipped = sum(v[1] for v in opening), sum(v[4] for v in opening)
        check(posts > 0, "Missing open-room posts")
        print(f"Block {b} capped open-room posts: {clipped}/{posts} ({clipped/posts:.1%})")
    for b in (4, 5):
        for room in ("C2", "D2"):
            n, _, _, _, _, silent, _ = data[b, room]
            print(f"Block {b} silence in {room}: {silent}/{n} ({silent/n:.1%})")


if __name__ == "__main__":
    main()
