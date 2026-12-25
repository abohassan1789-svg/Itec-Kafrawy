"""توقيت كل كلمة في صوت الفصول: asr/<فصل>.json = [كلمة، بداية، نهاية] (faster-whisper على كارت الشاشة).

VOICE_DIR=<فولدر ملفات الصوت>  py -3.11 docs/video/render/asr.py
"""
import importlib.util
import json
import os
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
for name in ("nvidia.cublas", "nvidia.cudnn"):
    spec = importlib.util.find_spec(name)
    for base in spec.submodule_search_locations if spec else ():
        folder = Path(base) / "bin"
        if folder.is_dir():
            os.environ["PATH"] = f"{folder}{os.pathsep}{os.environ['PATH']}"
            os.add_dll_directory(str(folder))

from faster_whisper import BatchedInferencePipeline, WhisperModel  # noqa: E402

VOICE = Path(os.environ["VOICE_DIR"])
OUT = Path(__file__).resolve().parent / "asr"
OUT.mkdir(exist_ok=True)
model = BatchedInferencePipeline(WhisperModel("large-v3", device="cuda", compute_type="int8_float16"))
for f in sorted(VOICE.glob("*.wav")):
    segments, _ = model.transcribe(str(f), language="ar", batch_size=8, beam_size=1, word_timestamps=True)
    words = [(w.word.strip(), round(w.start, 2), round(w.end, 2)) for s in segments for w in s.words]
    (OUT / f"{f.name[:2]}.json").write_text(json.dumps(words, ensure_ascii=False), encoding="utf-8")
    print(f.name[:2], len(words))
