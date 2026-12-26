"""ريلز طولية 1080×1920 من فصول الفيديو (بعد play): نفس الشاشات والصوت، بتقريب أكبر وترجمة مكتوبة.

NO_LOGO=1 py -3.11 docs/video/render/reels.py stills cost          ← out/reel_cost.jpg للمراجعة
NO_LOGO=1 py -3.11 docs/video/render/reels.py video cost [<فولدر>]  ← <فولدر>/<اسم>.mp4 (من غير أسماء = الـ 8 بتوع الفيديو · dash = ريلز الداشبورد)
"""
from __future__ import annotations

import asyncio
import sys
import tempfile
from pathlib import Path

import render
from playwright.async_api import async_playwright

FPS = render.FPS
HOOK, LAST = 2.0, 2.4                       # جملة الشدّ قبل الكلام · الختام بعده
#        id: (اسم الملف، الفصل، من جملة، لحد جملة، جملة الشدّ)
REELS = {
    "cost": ("سعرين للتكلفة", "06", 4, 6, "نفس الصنف <em>بسعرين</em><br>تبيع من أنهي؟"),
    "draft": ("مسودة ولا ترحيل", "04", 7, 8, "مسودة ولا <em>ترحيل</em>؟<br>إيه الفرق؟"),
    "posted": ("3 حاجات لحظة الترحيل", "06", 11, 11, "<em>3 حاجات</em> بتحصل<br>لحظة الترحيل"),
    "find": ("فاتورة من شهرين", "06", 13, 13, "عميل بيسأل عن<br>فاتورة <em>من شهرين</em>؟"),
    "count": ("الجرد لقى عجز", "07", 3, 5, "الجرد لقى <em>عجز</em><br>تعمل إيه؟"),
    "fix": ("غلطت بعد الترحيل", "08", 8, 10, "<em>غلطت</em><br>بعد الترحيل؟"),
    "endorse": ("سدد المورد بشيك العميل", "08", 5, 5, "سدّد المورد<br><em>بشيك العميل</em>"),
    "today": ("ملخص اليوم", "10", 3, 3, "شركتك واقفة فين؟<br><em>في نظرة واحدة</em>"),
}


# ريلز الداشبورد: كلام جديد في ../dashboard.txt، وكل ريل ملفه لوحده (d1–d5) من أول جملة لآخر جملة
DASH = {
    "board": ("الداشبورد فيه إيه", "d1", 1, 0, "شركتك كلها<br>في <em>4 شاشات</em>"),
    "card": ("الكارت وتفاصيله", "d2", 1, 0, "الرقم ده<br><em>جاي منين؟</em>"),
    "filter": ("فلتر واحد يغيّر كل الأرقام", "d3", 1, 0, "<em>فلتر واحد</em><br>يغيّر كل الأرقام"),
    "map": ("خريطة البضاعة والنقدية", "d4", 1, 0, "البضاعة رايحة فين؟<br><em>والفلوس فين؟</em>"),
    "orders": ("أنهي أمر توريد كسب", "d5", 1, 0, "أنهي أمر توريد كسب؟<br><em>وأنهي خسر؟</em>"),
}
ALL = {**REELS, **DASH}


def reel(key: str) -> dict:
    name, no, first, last, hook = ALL[key]
    ch = render.chapters("d*" if no[0] == "d" else "[0-9]*")[no]
    last = last or len(ch["cues"])
    begin, finish = ch["cues"][first - 1][0][1], ch["cues"][last - 1][-1][2]
    return {**ch, "key": key, "name": name, "page": "reel.html", "size": (1080, 1920), "begin": begin, "finish": finish, "lead": HOOK - begin,
            "data": {"REEL": {"id": key, "from": first, "to": last, "hook": hook, **({"line": 1} if key in DASH else {})}, "WIDTH": 1080}}


def sound(r: dict, out: Path) -> None:
    """مقطع الصوت من تسجيل الفصل + الموسيقى (نفس مستوى الفيديو)."""
    a, b = max(0, r["begin"] - .06), r["finish"] + .22
    clip = out.with_name("voice.wav")
    render.run("ffmpeg", "-y", "-v", "error", "-ss", f"{a:.3f}", "-to", f"{b:.3f}", "-i", str(r["audio"]),
               "-af", f"afade=t=in:d=0.03,afade=t=out:st={b - a - .12:.3f}:d=0.12", str(clip))
    args = [x.replace("[A:a]", "[0:a]").replace("[B:a]", "[1:a]") for x in render.sound({"audio": clip, "lead": HOOK - (r["begin"] - a)}, 0)]
    length = frames(r) / FPS
    render.run("ffmpeg", "-y", "-v", "error", *args, "-map", "[out]", "-t", f"{length:.3f}", "-ac", "2", "-ar", "48000", str(out))


def frames(r: dict) -> int:
    return round((HOOK + r["finish"] - r["begin"] + LAST) * FPS)


async def video(chromium, r: dict, folder: Path) -> None:
    total, workers = frames(r), 10
    with tempfile.TemporaryDirectory() as tmp:
        t, size = Path(tmp), -(-total // workers)
        parts = [(t / f"{i}.mp4", list(range(i * size, min(total, (i + 1) * size)))) for i in range(workers)]
        await asyncio.gather(*(render.shoot(chromium, r, f, o) for o, f in parts))
        (t / "list.txt").write_text("".join(f"file '{o.as_posix()}'\n" for o, _ in parts), encoding="utf-8")
        sound(r, t / "sound.wav")
        out = folder / f"{list(DASH if r['key'] in DASH else REELS).index(r['key']) + 1:02d}_{r['name'].replace(' ', '_')}.mp4"
        length = total / FPS
        render.run("ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(t / "list.txt"), "-i", str(t / "sound.wav"), "-map", "0:v",
                   "-map", "1:a", "-c:v", "copy", "-af", f"afade=t=in:d=0.4,afade=t=out:st={length - 1.2:.2f}:d=1.2", "-c:a", "aac", "-b:a", "192k",
                   "-movflags", "+faststart", str(out))
    print(f"✔ {out.name}: {length:.1f} ث · {out.stat().st_size / 1e6:.1f} ميجا", flush=True)


async def stills(browser, r: dict) -> None:
    page, _ = await render.open_page(browser, r)
    folder = render.OUT / "stills"
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob(f"reel_{r['key']}_*"):
        old.unlink()
    length, n = frames(r) / FPS, 14
    for i in range(n):
        await page.evaluate("t => seek(t)", .3 - r["lead"] + (length - .6) * i / (n - 1))
        await page.screenshot(type="jpeg", quality=88, path=folder / f"reel_{r['key']}_{i:02d}.jpg")
    render.run("ffmpeg", "-y", "-v", "error", "-i", str(folder / f"reel_{r['key']}_%02d.jpg"), "-vf", "scale=432:-1,tile=7x2:padding=8:color=white",
               "-frames:v", "1", "-q:v", "3", str(render.OUT / f"reel_{r['key']}.jpg"))
    print(r["key"], f"{length:.1f} ث")


async def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    mode, *args = sys.argv[1:]
    folder = Path(args.pop()) if args and args[-1] not in (*ALL, "dash") else render.OUT
    folder.mkdir(parents=True, exist_ok=True)
    async with async_playwright() as p:
        browser = await p.chromium.launch(channel="chrome")
        for key in DASH if args == ["dash"] else args or REELS:
            await (stills(browser, reel(key)) if mode == "stills" else video(p.chromium, reel(key), folder))
        await browser.close()


if __name__ == "__main__":
    asyncio.run(main())
