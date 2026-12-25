"""سلك شبكة وهمي لجهاز واحد: وسيط TCP بين الجهاز والسيرفر التجريبي (بيشغّله ``trial_server.py``).

    py -3.11 perf_tests/trial_wire.py <منفذ السيرفر> <عنوان الجهاز 127.0.0.x> <زمن الاتجاه الواحد بالمللي>

بيطبع المنفذ اللي الجهاز يتصل بيه، وبعدها بياخد أوامر من stdin (سطر لكل أمر) ويرد بسطر:
* ``mute`` السلك اتشال: ولا حرف بيعدّي في أي اتجاه ومحدش بياخد خبر. ``unmute`` رجع واللي كان مستني بيعدّي.
* ``drop`` الاتصالات المفتوحة تتقفل في الاتجاهين (والجديد بيشتغل).
* ``arm mute|drop before|after <نص>`` أول أمر فيه النص ده: السلك يتشال أو الاتصال يتقفل، قبل ما الأمر يوصل السيرفر أو بعده
  (``after`` = السيرفر نفّذه والرد ماوصلش للجهاز). ``fired`` بيرد بوقت التنفيذ أو 0.
"""
from __future__ import annotations

import socket
import sys
import threading
import time


class Wire:
    def __init__(self, port: int, source: str, delay_ms: float) -> None:
        self.target, self.source, self.delay = ("127.0.0.1", port), source, delay_ms / 1000
        self.open = threading.Event()
        self.open.set()
        self.pairs: list[tuple[socket.socket, socket.socket]] = []
        self.arm: tuple[str, str, bytes] | None = None
        self.fired = 0.0
        self.server = socket.create_server(("127.0.0.1", 0))
        threading.Thread(target=self.accept, daemon=True).start()

    def accept(self) -> None:
        while True:
            try:
                device, _ = self.server.accept()
            except OSError:
                return                                # السلك اتقفل
            threading.Thread(target=self.join, args=(device,), daemon=True).start()

    def join(self, device: socket.socket) -> None:
        self.open.wait()
        try:
            db = socket.create_connection(self.target, 5, (self.source, 0))
        except OSError:
            return device.close()                     # السيرفر واقف
        db.settimeout(None)
        for s in (device, db):
            s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        pair = (device, db)
        self.pairs.append(pair)
        threading.Thread(target=self.pump, args=(device, db, True, pair), daemon=True).start()
        self.pump(db, device, False, pair)

    def pump(self, src: socket.socket, dst: socket.socket, up: bool, pair) -> None:       # noqa: ANN001
        try:
            while data := src.recv(65536):
                if self.delay:
                    time.sleep(self.delay)
                if up and self.arm and self.arm[2] in data:
                    (action, when, _), self.arm = self.arm, None
                    if when == "after":
                        # رد السيرفر مايعدّيش: السلك بيتقفل قبل ما الأمر يتبعت
                        self.open.clear()
                        dst.sendall(data)
                        time.sleep(0.3)               # وقت كفاية إن السيرفر ينفّذ
                    elif action == "mute":
                        self.open.clear()
                    self.fired = time.time()
                    if action == "drop":
                        self.drop()
                        self.open.set()
                        return
                    if when == "after":
                        continue
                self.open.wait()
                dst.sendall(data)
        except OSError:
            pass
        self.close(pair)

    def close(self, pair) -> None:                    # noqa: ANN001
        for s in pair:
            try:
                s.close()
            except OSError:
                pass
        if pair in self.pairs:
            self.pairs.remove(pair)

    def drop(self) -> None:
        for pair in list(self.pairs):
            for s in pair:
                try:
                    s.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
            self.close(pair)


def main() -> None:
    wire = Wire(int(sys.argv[1]), sys.argv[2], float(sys.argv[3]))
    print(wire.server.getsockname()[1], flush=True)
    for line in sys.stdin:
        name, *rest = line.rstrip("\n").split(" ", 3)
        answer = "ok"
        if name == "mute":
            wire.open.clear()
        elif name == "unmute":
            wire.open.set()
        elif name == "drop":
            wire.drop()
        elif name == "arm":
            wire.fired, wire.arm = 0.0, (rest[0], rest[1], rest[2].encode())
        elif name == "fired":
            answer = str(wire.fired)
        else:
            answer = "?"
        print(answer, flush=True)


if __name__ == "__main__":
    main()
