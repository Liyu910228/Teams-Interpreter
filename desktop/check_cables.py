"""Offline cable isolation test. Run only outside meetings."""
import math
import threading
import time
from array import array
from contextlib import ExitStack
from engine import pa, devices, stream, playback, audioop


def test():
    a = pa.PyAudio()
    try:
        listed = devices(a)
        def find(prefix):
            return next(d for d in listed if d["name"].startswith(prefix) and not d["isLoopbackDevice"])
        with ExitStack() as stack:
            readers = [stack.enter_context(stream(a, find(p), True)) for p in ("Hi-Fi Cable Output", "CABLE Output")]
            writers = [stack.enter_context(stream(a, find(p), False)) for p in ("Hi-Fi Cable Input", "CABLE Input")]
            levels = [[], []]
            def record(i):
                s, rate, _ = readers[i]
                for _ in range(50):
                    levels[i].append(audioop.rms(s.read(rate // 20, exception_on_overflow=False), 2))
            jobs = [threading.Thread(target=record, args=(i,)) for i in range(2)]
            for t in jobs:
                t.start()
            tone = array("h", [int(1200*math.sin(i*math.pi/24)) for i in range(12000)]).tobytes()
            for out in writers:
                time.sleep(.4)
                playback(out, tone, 24000, threading.Event())
            for t in jobs:
                t.join()
            for i, row in enumerate(levels):
                print(i, row)
                assert len(row) == 50 and max(row) > 100
            assert not any(x > 100 and y > 100 for x,y in zip(*levels))
            assert levels[0].index(max(levels[0])) < levels[1].index(max(levels[1]))
    finally:
        a.terminate()


if __name__ == "__main__":
    test()
