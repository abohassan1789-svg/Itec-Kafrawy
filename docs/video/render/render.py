"""يصوّر فصول الفيديو: صفحة HTML (كل لقطة = seek) + صوت الفصل ← MP4 لكل فصل، و``join`` بيجمّعهم.

py -3.11 docs/video/render/render.py stills 05 [ثواني,…]     صور مراجعة في out/stills (من غير ثواني = نص كل فقرة وآخرها)
py -3.11 docs/video/render/render.py video 05 06              فصل أو أكتر
py -3.11 docs/video/render/render.py join "ملف.mp4" [05 06]   الفيديو كامل من out/*.mp4 (أو فصول معينة)
الترتيب: asr ← align ← prep (الصوت والتوقيت) ← play (خطوات الشاشات) ← music ← render.
"""
from __future__ import annotations

import asyncio
import base64
import json
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from paths import HERE, WORK
from playwright.async_api import Error, async_playwright

OUT = WORK / "out"
FPS, WORKERS = 30, 14
LEAD, TAIL = 2.4, 0.8                      # كارت اسم الفصل والموسيقى قبل الكلام · هدوء في الآخر
MUSIC = 0.30                               # مستوى الموسيقى قبل ما تنزل تحت الصوت


def run(*args: str) -> str:
    return subprocess.run(args, check=True, capture_output=True, text=True, encoding="utf-8").stdout


def seconds(path: Path) -> float:
    return float(run("ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)))


def chapters(names: str = "[0-9]*") -> dict[str, dict]:
    info = {f.stem: json.loads(f.read_text(encoding="utf-8")) for f in sorted((HERE / "time").glob(f"{names}.json"))}          # الفصول بس · «d*» = ريلز الداشبورد
    total, done, out = sum(c["dur"] for c in info.values()), 0.0, {}
    for no, c in info.items():
        out[no] = {"no": no, "title": c["title"], "dur": c["dur"], "from": done / total, "part": c["dur"] / total, "lead": LEAD,
                   "cues": c["cues"], "audio": HERE / "voice" / f"{no}.wav"}
        done += c["dur"]
    return out


async def open_page(browser, ch: dict):
    width, height = ch.get("size", (1920, 1080))
    page = await browser.new_page(viewport={"width": width, "height": height})
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    steps = WORK / "steps" / f"{ch['no']}.json"
    data = {"CUES": ch["cues"], "STEPS": json.loads(steps.read_text(encoding="utf-8")) if steps.exists() else [],
            "SHOTS": (WORK / "shots").relative_to(HERE).as_posix(),
            "CH": {k: ch[k] for k in ("no", "title", "dur", "from", "part", "lead")}, **ch.get("data", {})}
    await page.add_init_script(f"Object.assign(window, {json.dumps(data, ensure_ascii=False)});")
    await page.goto((HERE / ch.get("page", "chapter.html")).as_uri())
    await page.evaluate("Promise.all([document.fonts.ready, ...[...document.images].map(i => i.decode())])")
    if errors:
        raise RuntimeError(f"الفصل {ch['no']}: {errors}")
    return page, errors


async def capture(cdp) -> dict:
    for attempt in range(6):
        try:
            return await cdp.send("Page.captureScreenshot", {"format": "jpeg", "quality": 92, "optimizeForSpeed": True})
        except Error:                                      # الصفحة لسه مااترسمتش (أول لقطة)
            if attempt == 5:
                raise
            await asyncio.sleep(.3)


async def shoot(chromium, ch: dict, frames: list[int], out: Path) -> None:
    browser = await chromium.launch(channel="chrome", args=["--disable-gpu"])   # متصفح لكل عامل: الرسم في متصفح واحد بيمشي بالدور
    page, errors = await open_page(browser, ch)
    cdp = await page.context.new_cdp_session(page)
    pipe = subprocess.Popen(
        ["ffmpeg", "-y", "-v", "error", "-f", "image2pipe", "-framerate", str(FPS), "-c:v", "mjpeg", "-i", "-", "-c:v", "libx264",
         "-preset", "veryfast", "-crf", "18", "-threads", "1", "-pix_fmt", "yuv420p", "-r", str(FPS), str(out)], stdin=subprocess.PIPE)
    for n in frames:
        moved = await page.evaluate("t => { seek(t); const now = document.body.innerHTML, was = window.last; window.last = now; return now !== was; }",
                                    n / FPS - ch["lead"])
        if moved:                                              # مفيش حاجة اتحركت ← نفس اللقطة اللي قبلها
            shot = await capture(cdp)
            image = base64.b64decode(shot["data"])
        await asyncio.to_thread(pipe.stdin.write, image)
    pipe.stdin.close()
    if await asyncio.to_thread(pipe.wait) or errors:
        raise RuntimeError(f"{out.name}: {errors}")
    await browser.close()


def sound(ch: dict, music_at: float) -> list[str]:
    """صوت الفصل + الموسيقى (بتكمّل من مكانها في الفيديو كله) وبتنزل لوحدها تحت الكلام."""
    return ["-i", str(ch["audio"]), "-ss", f"{music_at:.3f}", "-i", str(HERE / "out" / "music.wav"), "-filter_complex",
            f"[A:a]loudnorm=I=-16:TP=-1.5:LRA=11,aresample=48000,aformat=channel_layouts=stereo,adelay={round(ch['lead'] * 1000)}:all=1,"
            f"aresample=async=1:first_pts=0,apad,asplit[v][k];[B:a]aresample=48000,volume={MUSIC}[m];"
            "[m][k]sidechaincompress=threshold=0.02:ratio=5:attack=120:release=900[d];[v][d]amix=2:duration=longest:normalize=0,"
            "alimiter=limit=0.9:level=false[out]"]


def frames_of(ch: dict) -> int:
    return round((ch["lead"] + ch["dur"] + TAIL) * FPS)


def music_at(no: str, only: list[str] | None = None) -> float:
    return sum(frames_of(c) for n, c in chapters().items() if n < no and (only is None or n in only)) / FPS


def join(out: str, only: list[str]) -> None:
    """الصورة بتتنسخ زي ما هي، والصوت مسار واحد متصل: كل فصل بطول لقطاته بالظبط ← مفيش فرق بيتراكم."""
    everything = chapters()
    names = only or list(everything)
    files = [OUT / f"{no}.mp4" for no in names]
    (OUT / "list.txt").write_text("".join(f"file '{f.as_posix()}'\n" for f in files), encoding="utf-8")

    def pcm(no: str) -> bytes:
        size = frames_of(everything[no]) * 48000 // FPS * 4          # ستريو 16 بت
        args = [a.replace("[A:a]", "[0:a]").replace("[B:a]", "[1:a]") for a in sound(everything[no], music_at(no, names))]
        raw = subprocess.run(["ffmpeg", "-v", "error", *args, "-map", "[out]", "-t", f"{frames_of(everything[no]) / FPS + .1:.3f}",
                              "-ac", "2", "-ar", "48000", "-f", "s16le", "-"], check=True, capture_output=True).stdout
        return raw[:size].ljust(size, b"\0")
    with ThreadPoolExecutor(6) as pool:
        (OUT / "sound.pcm").write_bytes(b"".join(pool.map(pcm, names)))
    length = sum(frames_of(everything[no]) for no in names) / FPS
    run("ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(OUT / "list.txt"), "-f", "s16le", "-ar", "48000", "-ac", "2",
        "-i", str(OUT / "sound.pcm"), "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-af", f"afade=t=in:d=1.5,afade=t=out:st={length - 3:.2f}:d=3",
        "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", out)
    (OUT / "sound.pcm").unlink()
    print(len(files), "فصل ·", f"{seconds(Path(out)) / 60:.2f} دقيقة")


async def video(chromium, ch: dict) -> None:
    total = frames_of(ch)
    images = len({s[k] for s in json.loads((WORK / "steps" / f"{ch['no']}.json").read_text(encoding="utf-8")) for k in ("shot", "after")})
    workers = max(4, min(WORKERS, 260 // max(images, 1)))              # كل صورة ~12 ميجا في كل متصفح ← الفصل المليان صور بعمال أقل
    with tempfile.TemporaryDirectory() as tmp:
        size = -(-total // workers)
        parts = [(Path(tmp) / f"{i}.mp4", list(range(i * size, min(total, (i + 1) * size)))) for i in range(workers)]
        await asyncio.gather(*(shoot(chromium, ch, f, o) for o, f in parts))
        listing = Path(tmp) / "list.txt"
        listing.write_text("".join(f"file '{o.as_posix()}'\n" for o, _ in parts), encoding="utf-8")
        run("ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(listing), "-c:v", "copy", str(OUT / f"{ch['no']}.mp4"))
    print(f"✔ {ch['no']} {ch['title']}: {total / FPS:.1f} ث", flush=True)


async def stills(browser, ch: dict, at: list[float]) -> None:
    page, _ = await open_page(browser, ch)
    folder = OUT / "stills"
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob(f"{ch['no']}_*"):
        old.unlink()
    if not at:
        starts = [p[0][1] for p in ch["cues"]] + [ch["dur"]]
        at = [s + (e - s) * k for s, e in zip(starts, starts[1:]) for k in (.35, .65, .94)]
    for i, t in enumerate(at):
        await page.evaluate("t => seek(t)", t)
        await page.screenshot(type="jpeg", quality=85, path=folder / f"{ch['no']}_{i:02d}.jpg")
    rows = -(-len(at) // 3)
    run("ffmpeg", "-y", "-v", "error", "-i", str(folder / f"{ch['no']}_%02d.jpg"), "-vf", f"scale=640:-1,tile=3x{rows}:padding=6:color=red",
        "-frames:v", "1", "-q:v", "3", str(OUT / f"sheet_{ch['no']}.jpg"))
    print(f"{ch['no']}: {len(at)} صورة")


async def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    mode, *args = sys.argv[1:]
    OUT.mkdir(parents=True, exist_ok=True)
    if mode == "join":
        join(args[0], args[1:])
        return
    everything = chapters()
    at = [float(x) for x in args[1].split(",")] if mode == "stills" and len(args) > 1 and "." in args[1] else []
    async with async_playwright() as p:
        browser = await p.chromium.launch(channel="chrome")
        if mode == "stills":
            bad = await asyncio.gather(*(stills(browser, everything[no], at) for no in (args[:1] if at else args)), return_exceptions=True)
            for e in filter(None, bad):
                print("✖", e)
        else:
            for no in args:
                await video(p.chromium, everything[no])
        await browser.close()


if __name__ == "__main__":
    asyncio.run(main())
