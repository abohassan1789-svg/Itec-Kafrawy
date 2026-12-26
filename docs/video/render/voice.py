"""صوت ريلز الداشبورد (``../dashboard.txt``) بنفس الراوي والأسلوب بتوع الفيديو ← voice/raw/d1.wav … d5.wav (برّه git).

py -3.11 docs/video/render/voice.py d2 [d1 …]      (GEMINI_API_KEY من متغيرات الجهاز، والنص بيتبعت لخدمة Gemini TTS)
TTS_MODEL=gemini-3.8-flash-lite-tts ← النسخة الأخف بنفس الراوي، لما حد اليوم المجاني (10 طلبات) يخلص (بموافقة المستخدم 2026-12-26).
بعده: VOICE_DIR=docs/video/render/voice/raw asr.py ← align.py d2 ← prep.py d2 (في align و prep: أسماء = ريلز الداشبورد بس).
"""
import base64
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from build_script import dashboard  # noqa: E402

URL = "https://generativelanguage.googleapis.com/v1beta/interactions"
MODEL, VOICE = os.environ.get("TTS_MODEL", "gemini-3.8-flash-tts"), "ar-eg-training-8"
STYLE = ("very calm, reassuring, measured pace, warm professional tone guiding a new client step by step, crisp pronunciation respecting exact "
         "diacritics and shaddas, natural switch between formal Arabic and Egyptian colloquial")
PAUSE = "\n\n<short pause>\n\n"


def speak(text: str) -> bytes:
    payload = {"model": MODEL, "input": [{"type": "user_input", "content": [
        {"type": "text", "text": text, "annotations": [{"type": "speech_metadata", "style": STYLE}]}]}],
        "response_format": {"type": "audio"}, "generation_config": {"speech_config": [{"voice": VOICE}]}}
    request = urllib.request.Request(URL, json.dumps(payload, ensure_ascii=False).encode(), method="POST", headers={
        "x-goog-api-key": os.environ["GEMINI_API_KEY"], "Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=110) as reply:
        body = json.loads(reply.read())
    for step in body.get("steps", []):
        for part in step.get("content", []) if step.get("type") == "model_output" else ():
            if part.get("type") == "audio" and part.get("data"):
                return base64.b64decode(part["data"])
    raise RuntimeError(f"الخدمة ماردتش بصوت: {body.get('status')}")


def main(names: list[str]) -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    folder, reels = HERE / "voice" / "raw", dashboard()
    folder.mkdir(parents=True, exist_ok=True)
    for name in names:
        start, text = time.time(), PAUSE.join(" ".join(line["text"] for line in scene["lines"]) for scene in reels[name]["scenes"])
        try:
            sound = speak(text)
        except urllib.error.HTTPError as exc:
            sys.exit(f"{name}: الخدمة رفضت ({exc.code}) {exc.read().decode(errors='replace')[:300]}")
        (folder / f"{name}.wav").write_bytes(sound)
        print(name, len(sound), "بايت ·", f"{time.time() - start:.0f} ث")


if __name__ == "__main__":
    main(sys.argv[1:])
