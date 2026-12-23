"""Read one local Bo Board log. No model, server, or runner connection."""
import argparse
from datetime import datetime
import json
from pathlib import Path
import sys
import time


RUNS = Path(__file__).resolve().parent / "runs"


def clean(value):
    return "".join(c if c.isprintable() else " " for c in str(value))


def show(line=""):
    print(clean(line), flush=True)


def select_log(room, block, path):
    if path is not None:
        return (path / "events.jsonl" if path.is_dir() else path).resolve()
    pattern = f"*-{room or '?[12]'}-block{block or '*'}/events.jsonl"
    # Folder names start with the launch timestamp. Pin once, even if another
    # room starts while this window is open.
    matches = sorted(RUNS.glob(pattern), key=lambda p: p.parent.name)
    if not matches:
        raise ValueError("No matching run yet. Open the viewer after the room starts.")
    return matches[-1]


def display(row):
    clock = datetime.fromisoformat(row["time"].replace("Z", "+00:00")).astimezone()
    stamp = clock.strftime("%H:%M:%S")
    event = row["event"]
    if event == "start":
        show(f"{clock:%Y-%m-%d %H:%M:%S} local  |  {row['cell']}  |  Block {row['block']}"
             f"  |  Up to {row['max_rounds']} rounds  |  {row['max_post_tokens']} tokens/post")
        show("Seats  " + ", ".join(row["seats"]))
    elif event == "request" and row["phase"] == "choice":
        show(f"{stamp}  Round {row['round']}  |  Requesting seat {row['seat']}'s choice")
    # Do not reveal responses or identify which seats were asked for post bodies.
    elif event == "commit":
        actions = "    ".join(f"{seat} {action}" for seat, action in row["choices"].items())
        show()
        show(f"{stamp}  Round {row['round']} committed  |  {actions}")
        if not row["posts"]:
            show("  No posts.")
        for post in row["posts"]:
            flag = "  [token cap reached]" if post["clipped"] else ""
            show(f"  [{row['round']}.{post['seat']}]{flag}")
            for line in post["body"].splitlines():
                show("    | " + line)
            if post["score"]:
                show(f"    Score  {post['score']}")
        show("  Remaining seats  " + (", ".join(row["remaining"]) or "none"))
        show()
    elif event == "stop":
        show(f"{stamp}  Room ended after round {row['round']}  |  {', '.join(row['reasons'])}")
        return True
    elif event == "interruption":
        show(f"{stamp}  Run interrupted  |  {row['error']}. Check the runner window.")
        return True
    return False


def watch(path, once):
    show(f"Read-only view  |  {path}")
    if not once:
        show("Following this room. Ctrl+C closes only this viewer.")
    offset = 0
    while True:
        # Read in binary to preserve byte offsets on Windows. Reopen briefly
        # for each poll and wait for a full line before decoding any new data.
        with path.open("rb") as log:
            log.seek(0, 2)
            if log.tell() < offset:
                raise ValueError("The file shrank. Viewer stopped to avoid mixing runs.")
            log.seek(offset)
            data = log.read()
        complete, _, tail = data.rpartition(b"\n")
        if complete:
            for line in complete.split(b"\n"):
                if display(json.loads(line)):
                    return
            offset += len(complete) + 1
        if once:
            if tail:
                show("Incomplete final line skipped.")
            return
        time.sleep(0.5)


def main():
    parser = argparse.ArgumentParser(description="Replay the latest matching room and follow it read-only.")
    parser.add_argument("--room", type=str.upper, choices=[c + n for c in "ABCD" for n in "12"])
    parser.add_argument("--block", type=int)
    parser.add_argument("--path", type=Path, help="Specific run folder or events.jsonl instead of filters")
    parser.add_argument("--once", action="store_true", help="Print the current log and exit")
    args = parser.parse_args()
    if args.path is not None and (args.room or args.block is not None):
        parser.error("Use --path alone or select with --room and --block.")
    if args.block is not None and args.block < 1:
        parser.error("Block numbers start at 1.")
    watch(select_log(args.room, args.block, args.path), args.once)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        show("Viewer closed.")
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        sys.exit(clean(f"Viewer stopped. {exc}"))
