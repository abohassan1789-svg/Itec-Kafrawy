"""يربط جمل السكريبت بتوقيت الصوت: cues/<فصل>.json = جمل الفصل (سطور ف/ع)، وكل جملة كلماتها [كلمة، بداية، نهاية].

py -3.11 docs/video/render/align.py [d2 …]   (بعد asr.py، والأسماء = ريلز الداشبورد بدل الفصول) وبيطبع أي كلام في الصوت مش في السكريبت أو ناقص منه.
"""
import difflib
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from build_script import dashboard, load  # noqa: E402


def norm(word: str) -> str:
    word = re.sub(r"[\u064b-\u0652\u0670\u0640\W]", "", word)
    for a, b in ("أا", "إا", "آا", "ىي", "ةه", "ؤو", "ئي"):
        word = word.replace(a, b)
    return word


def main(names: list[str]) -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    (HERE / "cues").mkdir(exist_ok=True)
    reels = dashboard()
    for name, chapter in [(n, reels[n]) for n in names] or [(f"{n:02d}", c) for n, c in enumerate(load(), 1)]:
        lines = [line["text"].split() for scene in chapter["scenes"] for line in scene["lines"]]
        words = [w for line in lines for w in line]
        heard = [h for h in json.loads((HERE / "asr" / f"{name}.json").read_text(encoding="utf-8")) if norm(h[0])]
        times: list[list[float] | None] = [None] * len(words)
        match = difflib.SequenceMatcher(None, [norm(w) for w in words], [norm(h[0]) for h in heard], autojunk=False)
        for op, i, j, k, m in match.get_opcodes():
            if op == "equal":
                times[i:j] = [list(h[1:]) for h in heard[k:m]]
            elif op == "replace":                          # نفس المدى متوزّع على كلمات السكريبت
                a, b = heard[k][1], heard[m - 1][2]
                times[i:j] = [[a + (b - a) * n / (j - i), a + (b - a) * (n + 1) / (j - i)] for n in range(j - i)]
            if op == "insert" and m - k > 1 or op == "delete" and j - i > 2 or op == "replace" and abs((j - i) - (m - k)) > 3:
                print(f"  ⚠ {name} {heard[min(k, len(heard) - 1)][1]:.1f}ث: السكريبت «{' '.join(words[i:j])}» ← الصوت "
                      f"«{' '.join(h[0] for h in heard[k:m])}»")
        for n, t in enumerate(times):
            if t is None:
                times[n] = [times[n - 1][1]] * 2 if n else [0.0, 0.0]
        out, n = [], 0
        for line in lines:
            out.append([[w, round(times[n + i][0], 2), round(times[n + i][1], 2)] for i, w in enumerate(line)])
            n += len(line)
        (HERE / "cues" / f"{name}.json").write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
        print(name, len(words), "كلمة ·", " ".join(str(line[0][1]) for line in out))


if __name__ == "__main__":
    main(sys.argv[1:])
