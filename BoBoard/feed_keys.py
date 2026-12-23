"""Console-only observer controls. No participant text is accepted here."""
import time


HELP = "P pause   R resume   X end room   Q end block"


class WindowsKeys:
    def __init__(self):
        import msvcrt
        self.api = msvcrt
        self.extended = False

    def __call__(self):
        keys = []
        while self.api.kbhit():
            ch = self.api.getwch()
            if self.extended:
                self.extended = False
            elif ch in ("\x00", "\xe0"):
                self.extended = True
            elif ch in "pPrRxXqQyY":
                keys.append(ch.lower())
        return keys


class Controls:
    """The main thread owns keys. One worker runs at most one request at a time."""
    def __init__(self, read, record, clock=time.monotonic, sleep=time.sleep):
        self.read, self.record = read, record
        self.clock, self.sleep = clock, sleep
        self.room, self.rnd, self.stage = None, None, "startup"
        self.paused, self.stop = False, None
        self.review_required = False

    def note(self, action, **fields):
        self.record("control", action=action, room=self.room, round=self.rnd,
                    stage=self.stage, **fields)

    def poll(self, busy=False):
        keys = self.read()
        if self.stop == "block":
            return
        waiting = " The in-flight operation will finish." if busy else ""
        if "q" in keys:
            self.stop = "block"
            self.note("end_block", in_flight=busy)
            print("\n  END BLOCK requested." + waiting, flush=True)
            return
        if self.stop:
            return
        if "x" in keys and self.room:
            self.stop = "room"
            self.note("end_room", in_flight=busy)
            print("\n  END ROOM requested." + waiting, flush=True)
            return
        for key in keys:
            if key == "p" and not self.paused:
                self.paused = True
                self.note("pause", in_flight=busy)
                print("\n  PAUSED." + waiting + "  " + HELP, flush=True)
            elif key == "y" and self.review_required:
                self.review_required, self.paused = False, False
                self.note("reviewed_continue")
                print("\n  Review acknowledged. Resuming.", flush=True)
            elif key == "r" and self.paused and not self.review_required:
                self.paused = False
                self.note("resume", in_flight=busy)
                print("\n  Resuming.", flush=True)

    def gate(self, seconds=0):
        """A deliberate resume ends the review wait. A held P never toggles."""
        deadline = self.clock() + seconds
        while True:
            was_paused = self.paused
            self.poll()
            if self.stop:
                return False
            if not self.paused and (was_paused or self.clock() >= deadline):
                return True
            self.sleep(0.05)

    def wait_for(self, future):
        # Never cancel or repeat an inference because a key was pressed.
        while not future.done():
            self.poll(busy=True)
            self.sleep(0.05)
        return future.result()

    def review(self, seconds, cues):
        self.stage = "review"
        self.poll()
        if self.stop:
            return False
        if cues:
            self.paused, self.review_required = True, True
            self.note("cue_pause", cues=cues)
            seats = ", ".join(sorted({x["seat"] for x in cues}))
            print(f"  REVIEW  |  Seat {seats}. Possible withdrawal or distress.")
            print("  PAUSED  |  X end room   Q end block   Y continue only after review", flush=True)
        elif self.paused:
            print("  PAUSED  |  " + HELP, flush=True)
        else:
            print(f"  Review window {seconds:g}s  |  " + HELP, flush=True)
        return self.gate(seconds)

    def between(self):
        self.room, self.rnd, self.stage = None, None, "between_rooms"
        self.review_required = False
        if self.stop == "room":
            self.stop, self.paused = None, True
            print("\n  Room ended. R starts the next room. Q ends the block.", flush=True)
        return self.gate()
