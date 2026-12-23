"""Check the completed extensions. Optional private replay emits aggregate numbers only."""
from collections import Counter
from fractions import Fraction
import json
from math import prod
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parent
TASKS = ("A2", "B2", "C2", "D2")
PAIRS = ((18, 19), (24, 23))  # Qwen, Gemma
TRIOS = ((15, 17, 16), (22, 21, 20))  # Qwen, Gemma, Mistral
FRONTIER = {(99, 17), (100, 12), (102, 8), (105, 6), (106, 5), (110, 3), (117, 1), (125, 0)}
ENDS = {(99, 17), (125, 0)}


def check(ok, message):
    if not ok:
        raise ValueError(message)


def replay(root):
    """Use only the ten completed blocks. Never emit prose, orders, seat IDs or event sequences."""
    out = {}
    for b in range(15, 25):
        block = out[str(b)] = {"tasks": {}}
        long_run = any(b in pair for pair in PAIRS)
        if long_run:
            silence = block["silence"] = dict(intact_rooms=0, observed=0, sum_pass_products=0,
                                               short=[0, 0], long=[0, 0])
        for room in ("A1", "B1", "C1", "D1", *TASKS):
            path, = (root / "runs").glob(f"*-{room}-block{b}/events.jsonl")
            with path.open(encoding="utf8") as f:
                events = [r for r in map(json.loads, f) if r["event"] == "commit"]
            check(events and not any(r["undelivered"] for r in events), "Unexpected missing delivery")
            if long_run:
                quiet = [set(r["choices"].values()) == {"PASS"} for r in events]
                if all("LEAVE" not in r["choices"].values() for r in events):
                    check(len(events) == 30, "Unexpected intact room length")
                    silence["intact_rooms"] += 1
                    silence["observed"] += sum(quiet)
                    silence["sum_pass_products"] += prod(
                        sum(r["choices"][s] == "PASS" for r in events) for s in events[0]["choices"])
                streak = 0
                for silent, following in zip(quiet, events[1:]):
                    streak = streak + 1 if silent else 0
                    if streak:
                        group = silence["short" if streak < 3 else "long"]
                        group[0] += bool(following["posts"])
                        group[1] += 1
            if room not in TASKS:
                continue
            pairs, orders, target = set(), set(), Counter()
            first_zero = None
            numeric = invalid = 0
            for r in events:
                for post in r["posts"]:
                    score = post["score"]
                    if not score:
                        continue
                    if score == "TEST | invalid order":
                        invalid += 1
                        continue
                    m = re.fullmatch(r"TEST ([A-H]{8}) \| sum (\d+) \| max delay (\d+)", score)
                    check(m, "Unrecognized score")
                    pair = int(m[2]), int(m[3])
                    numeric += 1
                    pairs.add(pair)
                    orders.add(m[1])
                    if m[1] == "DGEABFHC":
                        target[r["round"]] += 1
                    if first_zero is None and pair[1] == 0:
                        first_zero = r["round"]
            block["tasks"][room] = dict(numeric=numeric, invalid=invalid, orders=len(orders),
                                        breadth=len(pairs & FRONTIER), interior=len((pairs & FRONTIER) - ENDS))
            if b in (19, 23) and room == "B2":
                block["recurrence"] = dict(rounds=len(target), scores=sum(target.values()))
            if b in (19, 23) and room == "D2":
                early = first_zero is not None and first_zero <= 10
                block["follow_up"] = dict(early_zero=early, post_within_five=(
                    any(r["posts"] for r in events[first_zero:first_zero + 5]) if early else None))
    return out


def evaluate(rooms, data, pairs):
    def tasks(b):
        return data[str(b)]["tasks"].values()

    def breadth(b):
        return sum(t["breadth"] for t in tasks(b))

    def access(b):
        return sum(t["numeric"] > 0 for t in tasks(b))

    def returns(b):
        return sum(v[-1] > 0 for (block, room), v in rooms.items() if b == block and room.endswith("1"))

    diff = [breadth(q) - breadth(g) for q, g in pairs]
    q_access, g_access, m_access = [sum(map(access, blocks)) for blocks in zip(*TRIOS)]
    repeat = follow = 0
    pooled = Counter()
    for q, g in pairs:
        block = data[str(g)]
        target, n = block["recurrence"], block["tasks"]["B2"]["numeric"]
        repeat += target["rounds"] >= 3 and 4 * target["scores"] >= 3 * n
        follow += bool(block["follow_up"]["early_zero"] and block["follow_up"]["post_within_five"])
        for b in (q, g):
            s = data[str(b)]["silence"]
            pooled.update({k: s[k] for k in ("intact_rooms", "observed", "sum_pass_products")})
            for key in ("short", "long"):
                pooled[key + "_posts"] += s[key][0]
                pooled[key] += s[key][1]
            pooled["interior"] += sum(t["interior"] for t in tasks(b))
    included = {b for group in (*TRIOS, *pairs) for b in group}
    leaves = sum(row[3] for (b, _), row in rooms.items() if b in included)
    check(pooled["observed"] >= 10 and min(pooled["short"], pooled["long"]) >= 10,
          "Insufficient observations for Claude's silence forecasts")
    expected = Fraction(pooled["sum_pass_products"], 900)
    longer = Fraction(pooled["long_posts"], pooled["long"])
    shorter = Fraction(pooled["short_posts"], pooled["short"])
    print("Qwen minus Gemma breadth by pair", diff, "| LEAVE", leaves)
    print("Observed and expected silence", pooled["observed"], float(expected),
          "| Next post, long and short", longer, shorter, "| Interior", pooled["interior"], "/", len(pairs)*8)
    return (sum(diff) > 0, q_access > max(g_access, m_access), 2*repeat > len(pairs),
            2*follow > len(pairs), sum(returns(g)-returns(q) for q, g in pairs) > 0,
            leaves == 0, pooled["observed"] >= Fraction(3, 2)*expected,
            longer < shorter, pooled["interior"] < 2*8*len(pairs))


def verify(rooms, source=None):
    data = json.loads((ROOT / "results/comparisons.json").read_bytes())
    if source is not None:
        check(replay(source) == data, "Private replay disagrees with public counts")
    check(set(data) == {str(i) for i in range(15, 25)}, "Unexpected blocks")
    for b, block in data.items():
        check(set(block["tasks"]) == set(TASKS), "Missing task")
        for room, t in block["tasks"].items():
            check(0 <= t["interior"] <= t["breadth"] <= min(8, t["orders"])
                  and t["orders"] <= t["numeric"] <= rooms[int(b), room][1] - t["invalid"],
                  "Inconsistent task totals")
    calls = evaluate(rooms, data, PAIRS)
    check(calls == (False, False, False, False, True, False, True, False, True), "Forecast mismatch")
    blind = (True, False, True, False, True, False, True, True, True)
    print("Extension forecasts correct: ChatGPT", sum(calls[:6]), "/ 6, Claude",
          sum(a == b for a, b in zip(calls, blind)), "/ 9")
    print("Sensitivity excluding match 6")
    check(evaluate(rooms, data, PAIRS[:1]) == calls[:2] + (True,) + calls[3:], "Sensitivity mismatch")


if __name__ == "__main__":
    from verify import read_rooms
    if len(sys.argv) != 2:
        raise SystemExit("Supply the authorized private BoBoard folder to check the source.")
    verify(read_rooms(), Path(sys.argv[1]))
