"""Off-call test only. Send synthetic speech to VB-CABLE, inspect local levels only."""
import threading
import time
import tkinter as tk

from engine import Leg, audioop, stream, translate
from teams import App


def main():
    root = tk.Tk()
    root.withdraw()
    app = App(root)
    print("Routing", app.mode.get(), app.channel.get(), app.outvoice.get(), flush=True)
    def device(prefix):
        return next(d for d in app.listed if d["name"].startswith(prefix) and not d["isLoopbackDevice"])

    key = app.key.get()
    text = translate(key, "你好，今天下午三点我们一起开会。", "yue")
    print("Cantonese", text, flush=True)
    stop = threading.Event()
    result = []
    def emit(kind, side, value):
        result.append(kind)
        if kind == "delivered":
            stop.set()
    leg = Leg(app.audio, key, None, device("CABLE Input"), "yue", "Rocky", stop, emit)
    pcm, rate = leg.render(text, None)
    with stream(app.audio, device("CABLE Output"), True) as (reader, hz, channels):
        def level():
            return audioop.rms(reader.read(hz // 20, exception_on_overflow=False), 2)
        baseline = max(level() for _ in range(12))
        if baseline > 50:
            raise RuntimeError("Cable busy")
        leg.play_queue.put((time.monotonic(), pcm, rate))
        thread = threading.Thread(target=leg.worker, args=(leg.play,), daemon=True)
        thread.start()
        levels = []
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline and not stop.is_set():
            levels.append(level())
        stop.set()
        thread.join(2)
        levels.extend(level() for _ in range(8))
        print("RMS", baseline, max(levels), "events", result, flush=True)
        assert max(levels) > 100 and "delivered" in result
    app.close()


if __name__ == "__main__":
    main()
