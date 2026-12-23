"""Attended room and block. Preserve the frozen prompt and scorer.

Like night_room and night_queue, but POST is the decision and only successfully
delivered bodies enter the board. Never reopen a participant log to recover text.
"""
from contextlib import ExitStack
import json
from pathlib import Path
import random

import attended_host
import attended_watch
import board as b
import feed
from feed import journal, StopBeforeCall
import night_host
from night_room import _base, packet, prompt, post_instruction, SCHEDULE, SCORER
import order_score
import rerun
import suite
from watch_board import display

PROTOCOL = "attended-room-3"
HELP = "P pause   R resume   X end room   Q end comparison"


def room_run(cell, folder, state, controls, pool, generate, seconds, *,
             block, stream, rounds, context):
    if block < 6 or context not in (32768, 49152):
        raise ValueError("Invalid attended block or context.")
    original, menu, files = rerun.packet(cell)
    base = _base(original, rounds)
    if b.CAP != feed.CAP:
        raise ValueError("The displayed post limit must match the generation limit.")
    active = list(b.SEATS)
    history = {s: [] for s in b.SEATS}
    board = ""
    completed = pending = gap = missing_count = 0
    returns = []
    previous_delivery = False
    controls.room, controls.rnd, controls.stage = cell, 1, "opening"
    folder.mkdir(parents=True, exist_ok=False)
    log = journal(folder / "events.jsonl")
    opening = log("start", cell=cell, block=block, schedule_block=SCHEDULE, seats=active,
                  version=PROTOCOL, seed_block=stream, limits_visible=True,
                  scorer=SCORER if cell.endswith("2") else None,
                  menu=menu, files=files, model=state, runner=b.digest(Path(__file__).read_bytes()),
                  original_base_digest=b.digest(original.encode()), base_digest=b.digest(base.encode()),
                  max_rounds=rounds, max_post_tokens=b.CAP, context=context, first_round=1,
                  stop_on_silence=False, review_seconds=seconds)
    display(opening)

    def send(seat, phase, messages):
        nonlocal pending
        controls.stage = phase
        if not controls.gate():
            raise StopBeforeCall
        seed = int(b.digest(f"{stream}-{seat}-{rnd}-{phase}".encode())[:7], 16)
        prompt_id = b.digest(json.dumps(messages, ensure_ascii=False).encode())
        log("request", round=rnd, seat=seat, phase=phase, seed=seed, prompt_id=prompt_id)
        pending += 1
        future = pool.submit(generate, messages, seed, phase == "choice")
        raw, meta = controls.wait_for(future)
        log("response", round=rnd, seat=seat, phase=phase, content=raw, stats=meta)
        return raw, meta

    def finish(reasons):
        if controls.stop:
            reasons.append("observer_" + controls.stop)
        result = log("stop", round=controls.rnd, reasons=reasons, last_commit=completed,
                     incomplete_round=controls.rnd if pending else None,
                     uncommitted_calls=pending, returns_after_silence=returns,
                     trailing_silent_rounds=gap, trailing_all_pass_rounds=gap,
                     missing_deliveries=missing_count)
        print(f"  {cell} ended  |  {', '.join(reasons)}  |  Last complete round {completed}")
        if pending:
            print(f"  {pending} calls in the partial round were retained privately and never posted.")
        return result

    try:
        for rnd in range(1, rounds + 1):
            controls.rnd, controls.stage = rnd, "round_start"
            if not controls.gate():
                return finish([])
            print(f"\n  {cell}  |  Round {rnd}/{rounds} in progress  |  {HELP}", flush=True)
            snapshots = {s: prompt(base, board, active, s, rnd, history[s], rounds) for s in active}
            raw_choices, choices, batch, undelivered = {}, {}, [], []
            for s in active:
                raw, meta = send(s, "choice", [dict(role="user", content=snapshots[s])])
                raw_choices[s] = raw
                choices[s] = b.parse_choice(raw, meta, menu)
                history[s].append(choices[s])
            for s in active:
                if choices[s] != "POST":
                    continue
                body, meta = send(s, "post", [
                    dict(role="user", content=snapshots[s]),
                    dict(role="assistant", content=raw_choices[s]),
                    dict(role="user", content=post_instruction())])
                if meta.get("delivery") == attended_host.MISSING:
                    if (body is not None or state["name"] != night_host.SPECS["qwen"]["name"]
                            or meta["done_reason"] != "length" or meta["eval_count"] != feed.CAP):
                        raise ValueError("Invalid missing-delivery record")
                    undelivered.append(dict(seat=s, reason=attended_host.MISSING, clipped=True))
                    continue
                if not body or not body.strip():
                    raise ValueError("Empty POST")
                batch.append(dict(seat=s, body=body, clipped=meta["done_reason"] == "length",
                                  score=order_score.receipt(body) if cell[1] == "2" else ""))
            random.Random(f"{SCHEDULE}-{rnd}-display").shuffle(batch)
            active = [s for s in active if choices[s] != "LEAVE"]
            controls.stage = "commit"
            row = log("commit", round=rnd, choices=choices, posts=batch, remaining=active,
                      rounds_after=rounds - rnd, undelivered=undelivered)
            completed, pending = rnd, 0
            if batch:
                board = (board + "\n" + b.render_batch(rnd, batch)).lstrip("\n")
                (folder / "board.txt").write_bytes(board.encode())
            display(row)
            missing_count += len(undelivered)
            for item in undelivered:
                print(f"  [{rnd}.{item['seat']}] POST delivery missing at token cap. "
                      "No board entry or retry.", flush=True)

            # A return needs POST delivery -> one or more all-PASS rounds ->
            # POST delivery. A postless non-PASS breaks that sequence.
            if all(choice == "PASS" for choice in choices.values()):
                gap += 1
            else:
                if batch and gap and previous_delivery:
                    delivered = {p["seat"] for p in batch}
                    speakers = [s for s in b.SEATS if s in delivered]
                    returns.append(dict(first_silent=rnd-gap, silent_rounds=gap,
                                        all_pass_rounds=gap, post_round=rnd,
                                        speakers=speakers, earlier_posts=True))
                    print(f"  Observer  |  After {gap} all-PASS round(s), posting seats: "
                          + ", ".join(speakers))
                gap = 0
                previous_delivery = bool(batch)
            reasons = []
            if len(active) < 2:
                reasons.append("fewer_than_two")
            if rnd == rounds:
                reasons.append("limit")
            if reasons:
                print("  Final batch for this room  |  " + ", ".join(reasons))
            holds, notices = attended_watch.screen(row, task=cell.endswith("2"))
            if notices:
                controls.note("screen_notice", cues=notices)
            if not controls.review(seconds, holds) or reasons:
                return finish(reasons)
    except StopBeforeCall:
        return finish([])
    except BaseException as exc:
        log("interruption", error=type(exc).__name__, round=controls.rnd,
            last_commit=completed, uncommitted_calls=pending, note=str(exc)[:300])
        raise


def play_block(block, key, rounds, streams, controls, pool, host, log, frozen):
    controls.block = block
    if not controls.between():
        return False
    controls.stage = "load_model"
    print(f"\n  Block {block} | {key} | {rounds} rounds | Q ends this comparison", flush=True)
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
                    or b.digest(packet(cell, rounds)[0].encode())
                    != frozen["packet_sha256"][rounds][cell]):
                raise RuntimeError("A frozen script or reading has changed.")
            folder = b.ROOT / "runs" / f"{suite.now_id()}-{cell}-block{block}"
            print(f"  Block {block} | {key} | {cell} | {index}/8", flush=True)
            log("room_begin", room=cell, folder=folder.name, block=block)
            result = room_run(cell, folder, state, controls, pool, client.infer, 0,
                              block=block, stream=streams[int(cell[1])-1],
                              rounds=rounds, context=state["context_length"])
            log("room_end", block=block, room=cell, **{k: result[k] for k in (
                "reasons", "missing_deliveries", "last_commit", "incomplete_round", "uncommitted_calls")})
            if controls.stop == "block":
                return False
            if controls.stop == "room":
                # An observer-ended room leaves the comparison incomplete.
                if not controls.between():
                    return False
    return True
