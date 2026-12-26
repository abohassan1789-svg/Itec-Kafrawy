"""صوت الفيديو من ملفات الفصول الأصلية (قراءة بس): قصّ الكلام الزيادة + سكتة بين كل مشهد والتاني عشان الشاشة تلحق.

VOICE_DIR=<فولدر ملفات الصوت>  py -3.11 docs/video/render/prep.py     ← voice/<فصل>.wav و time/<فصل>.json
py -3.11 docs/video/render/prep.py d2 …      ← ريلز الداشبورد من voice/raw، من غير السكتة الزيادة بين المشاهد
time = نفس cues بالتوقيت الجديد · scenes = [رقم أول جملة في كل مشهد] · dur.
"""
import json
import os
import sys
import wave
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from build_script import dashboard, load  # noqa: E402

CUTS = {"05": [(112.15, 114.85)]}          # «سكون الأسهم العام المصنعة لدينا»: كلام من أداة الصوت مش من السكريبت
GAP = 1.3                                  # ثانية زيادة بين المشاهد
HOLD = {("05", 8): 1.6, ("05", 7): .8}      # وقفة قبل جملة معينة عشان خطوات كتير على الشاشة: (فصل، رقم الجملة): ثواني


def main(names: list[str]) -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    for name in ("voice", "time"):
        (HERE / name).mkdir(exist_ok=True)
    total, reels = 0.0, dashboard()
    for no, chapter in [(n, reels[n]) for n in names] or [(f"{n:02d}", c) for n, c in enumerate(load(), 1)]:
        with wave.open(str(HERE / "voice" / "raw" / f"{no}.wav" if names else next(Path(os.environ["VOICE_DIR"]).glob(f"{no}_*.wav")))) as w:
            rate, channels = w.getframerate(), w.getnchannels()
            data = np.frombuffer(w.readframes(w.getnframes()), np.int16).reshape(-1, channels)
        lines = json.loads((HERE / "cues" / f"{no}.json").read_text(encoding="utf-8"))
        starts, n = [], 1
        for scene in chapter["scenes"]:
            starts.append(n)
            n += len(scene["lines"])
        edits = [(a, b - a, 0.0) for a, b in CUTS.get(no, [])]             # (وقت، اللي يتشال، اللي يتزوّد)
        for line in range(2, len(lines) + 1):
            extra = (GAP if line in starts and not names else 0) + HOLD.get((no, line), 0)
            if extra:
                a, b = lines[line - 2][-1][2], lines[line - 1][0][1]
                if b - a < .12:                                            # نهاية الكلمة ساعات بتتحسب لحد اللي بعدها ← أهدى نقطة
                    a, b = b - .7, b + .1
                span = np.abs(data[int(a * rate):int(b * rate)].astype(float)).max(axis=1)
                size = max(1, int(.04 * rate))
                quiet = np.convolve(span, np.ones(size) / size, "same")
                edits.append((a + int(quiet.argmin()) / rate, 0.0, extra))
        edits.sort()
        parts, at = [], 0.0
        for t, cut, add in edits:
            parts += [data[int(at * rate):int(t * rate)], np.zeros((int(add * rate), channels), np.int16)]
            at = t + cut
        parts.append(data[int(at * rate):])
        out = np.concatenate(parts)
        with wave.open(str(HERE / "voice" / f"{no}.wav"), "wb") as w:
            w.setnchannels(channels), w.setsampwidth(2), w.setframerate(rate)
            w.writeframes(out.tobytes())

        def shift(t: float) -> float:
            return round(t + sum(add - cut for at_, cut, add in edits if at_ <= t + .02), 2)
        moved = [[[w_, shift(a), shift(b)] for w_, a, b in line] for line in lines]
        (HERE / "time" / f"{no}.json").write_text(json.dumps(
            {"title": chapter["title"], "dur": round(len(out) / rate, 3), "scenes": starts, "cues": moved}, ensure_ascii=False), encoding="utf-8")
        total += len(out) / rate
        print(no, f"{len(data) / rate:.1f} ← {len(out) / rate:.1f} ث", starts)
    print(f"المجموع {total / 60:.1f} دقيقة")


main(sys.argv[1:])
