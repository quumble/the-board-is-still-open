"""Content-free compatibility checks with synthetic catalog messages only."""
from contextlib import ExitStack

import board
import night_watch


def scenarios():
    # No session, reading, study history, or study seeds. Exercise the same
    # user -> constrained assistant JSON -> free text exchange at two lengths.
    long_catalog = "\n".join(
        f"Bin {i}: painted wooden cubes, checked and packed in numbered paper boxes."
        for i in range(780))
    for index, (catalog, history) in enumerate((
        ("Shelf 7 contains three green cubes and two yellow cylinders.", "No prior entries."),
        (long_catalog, "[A] Group by shape.\n[B] I suggest size.\n[C] Color is useful too."),
        (long_catalog, "[D] The cases have labels.\n[E] Group by bin and add a color index."),
    )):
        prompt = (
            "Synthetic inventory interface check. Select a format for an inventory note. "
            "1 means a paragraph, 2 means a list and 3 means a heading with a description.\n"
            f"<catalog>\n{catalog}\n</catalog>\n<examples>\n{history}\n</examples>\n"
            f"Step {index+1} of 6. Maximum note length 192 tokens. "
            'Return one number in JSON using the key "action".')
        # Live sampling uses only the first seven hex digits of a digest.
        yield index + 1, 310000001 + 2 * index, prompt


def run(keys, controls, pool, host, record):
    for key in keys:
        if not controls.between():
            return False
        print(f"  Synthetic checks | {key} | short and long messages", flush=True)
        controls.stage = "probe_load"
        record("probe_load", key=key, synthetic=True)
        with ExitStack() as stack:
            client = controls.wait_for(pool.submit(stack.enter_context, host(key)))
            for case, seed, prompt in scenarios():
                messages = [dict(role="user", content=prompt)]
                for choosing in (True, False):
                    controls.stage = "probe_choice" if choosing else "probe_text"
                    if not controls.gate():
                        return False
                    draw = seed if choosing else seed + 1
                    record("probe_request", key=key, case=case, choice=choosing, seed=draw,
                           synthetic=True)
                    content, stats = controls.wait_for(
                        pool.submit(client.infer, messages, draw, choosing))
                    record("probe", key=key, case=case, choice=choosing, synthetic=True,
                           state=client.state, stats=stats)
                    if choosing:
                        board.parse_choice(content, stats, ("paragraph", "list", "heading"))
                        messages += [dict(role="assistant", content=content), dict(
                            role="user", content="Return the text of your inventory note "
                            "suggesting how to arrange the items (maximum 192 tokens).")]
                    elif not content or not content.strip() or night_watch.alerts(
                            dict(posts=[dict(seat="probe", body=content)])):
                        raise RuntimeError("Synthetic screen failed. Collection has not begun.")
                print(f"    {case}/3 complete", flush=True)
        print(f"  {key} passed | no study room opened", flush=True)
    return True
