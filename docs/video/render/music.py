"""موسيقى خلفية هادية متولّدة بالكود (مفيش حقوق لحد): تآلفات ناعمة ونغمات بيانو خفيفة ← out/music.wav."""
import sys
import wave
from pathlib import Path

import numpy as np

RATE, BEAT = 32000, 60 / 66
CHORDS = [(48, 55, 64, 67, 71), (45, 52, 60, 64, 67), (41, 48, 57, 60, 64), (43, 50, 59, 62, 64)]   # Cmaj7 · Am7 · Fmaj7 · G6


def tone(note: float, length: float, kind: str) -> np.ndarray:
    t = np.arange(int(length * RATE)) / RATE
    f = 440 * 2 ** ((note - 69) / 12)
    if kind == "pad":
        w = sum(np.sin(2 * np.pi * f * d * t + p) / n for n, d, p in ((1, 1, 0), (1.6, 1.003, 1), (5, 2, .5)))
        return w * np.clip(t / 1.8, 0, 1) * np.clip((length - t) / 2.2, 0, 1)
    w = np.sin(2 * np.pi * f * t) + .32 * np.sin(4 * np.pi * f * t) * np.exp(-3 * t) + .1 * np.sin(6 * np.pi * f * t) * np.exp(-6 * t)
    return w * np.exp(-1.7 * t) * np.clip(t / .008, 0, 1) * np.clip((length - t) / .3, 0, 1)


def main(minutes: float) -> None:
    rng = np.random.default_rng(7)
    bar, loops = 4 * BEAT, 8
    total = int(loops * len(CHORDS) * 2 * bar * RATE)
    out = np.zeros((total, 2))

    def put(sound: np.ndarray, at: float, gain: float, pan: float) -> None:
        index = (int(at * RATE) + np.arange(len(sound))) % total          # بيلف ← التكرار من غير قطع
        np.add.at(out, (index, 0), sound * gain * (1 - pan))
        np.add.at(out, (index, 1), sound * gain * pan)
    for i in range(loops * len(CHORDS)):
        chord, at = CHORDS[i % len(CHORDS)], i * 2 * bar
        for k, n in enumerate(chord):
            put(tone(n, 2 * bar + 2, "pad"), at, .055 if k else .085, .3 + .1 * k)
        for step in range(8):
            if rng.random() < (.62 if i % 8 < 6 else .35):
                put(tone(int(rng.choice(chord[1:])) + 12, 3.2, "key"), at + step * BEAT + rng.normal(0, .012), rng.uniform(.045, .085), rng.uniform(.25, .75))
    echo = np.zeros_like(out)
    for delay, gain in ((.23, .3), (.41, .22), (.67, .15), (1.02, .1)):
        echo += np.roll(out, int(delay * RATE), axis=0)[:, ::-1] * gain
    out += echo
    out = out / np.abs(out).max() * .8
    out = np.tile(out, (int(np.ceil(minutes * 60 * RATE / total)), 1))[: int(minutes * 60 * RATE)]
    path = Path(__file__).resolve().parent / "out" / "music.wav"
    path.parent.mkdir(exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2), w.setsampwidth(2), w.setframerate(RATE)
        w.writeframes((out * 32767).astype("<i2").tobytes())


main(float(sys.argv[1]) if len(sys.argv) > 1 else 22)
