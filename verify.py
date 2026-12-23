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
BLOCKS = (1, 2, 3, 4, 5)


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
            # Three seats acted in every recorded round. A departure can make
            # the last round postless without making it a unanimous PASS.
            non_silent = n - silent
            # In the waiting protocol a room can end early only below two seats.
            if key[0] >= 3 and n < 30:
                check(leaves >= 2, f"Unexplained early ending {key}")
            check(min(values) >= 0 and 1 <= n <= 30 and posts + passes + leaves == 3*n
                  and leaves <= (3 if key[0] == 4 else 0) and clipped <= posts
                  and non_silent - int(leaves > 0) <= posts <= 3*non_silent - leaves
                  and returns <= min(silent, max(0, min(posts, non_silent)-1)),
                  f"Inconsistent counts {key}")
            data[key] = values
    check(data.keys() == expected, "Missing rooms")
    return data


def main():
    verify_files()
    data = read_rooms()
    print("block rooms " + " ".join(f"{k:>7}" for k in FIELDS))
    for b in BLOCKS:
        rows = [v for (block, _), v in data.items() if block == b]
        print(f"{b:5} {len(rows):5} " + " ".join(f"{sum(c):7}" for c in zip(*rows)))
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
