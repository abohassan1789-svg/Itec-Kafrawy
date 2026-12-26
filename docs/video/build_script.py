"""سكريبت فيديو شرح استخدام البرنامج: من script.txt لملف Word للقراءة وملف نص للكلام لوحده.

التشغيل (من جذر المشروع):  py -3.11 docs/video/build_script.py
script.txt:  # فصل | الموسيقى   ·   @ مشهد | الشاشة   ·   ف: فصحى   ·   ع: عامية   ·   ح: الحركة على الشاشة مع
الجملة اللي قبلها   ·   إ: الإحساس   ·   و: وقفة بالثواني.
كل اسم بين «» في الحركة لازم يكون مكتوب في البرنامج نفسه، وإلا بيتطبع كتحذير.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

from docx import Document
from docx.enum.section import WD_ORIENT
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
WORDS_PER_MINUTE = 90            # سرعة الراوي في الفيديو الأول: 2,049 كلمة في 22:45
MARKS = re.compile("[\u064B-\u0652\u0670]")
NOT_IN_APP = {"الضياء", "المخزن الرئيسي", "الواحة"}      # كلام بيتكتب في الخانة أو نبرة، مش اسم زرار
GREEN, BLUE, GRAY = "146C36", "1D4ED8", "5B6470"


def load(name: str = "script.txt") -> list[dict]:
    chapters: list[dict] = []
    for n, raw in enumerate((HERE / name).read_text(encoding="utf-8").splitlines(), 1):
        if not raw.strip():
            continue
        head, text = raw[:1], raw[2:].strip()
        if head == "#":
            title, music = (x.strip() for x in text.split("|"))
            chapters.append({"title": title, "music": music, "scenes": []})
        elif head == "@":
            title, screen = (x.strip() for x in text.split("|"))
            chapters[-1]["scenes"].append({"title": title, "screen": screen, "mood": "", "pause": 0, "lines": []})
        elif raw[1:2] == ":" and head in "فعحإو":
            scene = chapters[-1]["scenes"][-1]
            if head in "فع":
                scene["lines"].append({"kind": head, "text": text, "cue": ""})
            elif head == "ح":
                scene["lines"][-1]["cue"] = text
            elif head == "إ":
                scene["mood"] = text
            else:
                scene["pause"] = int(text)
        else:
            sys.exit(f"سطر {n} مش مفهوم: {raw[:40]}")
    return chapters


def dashboard() -> dict[str, dict]:
    """ريلز الداشبورد: كل «#» في dashboard.txt ريل باسم d1 و d2…"""
    return {f"d{n}": reel for n, reel in enumerate(load("dashboard.txt"), 1)}


def seconds(scene: dict) -> float:
    return sum(len(x["text"].split()) for x in scene["lines"]) * 60 / WORDS_PER_MINUTE + scene["pause"]


def clock(value: float) -> str:
    return f"{int(value) // 60:02d}:{int(value) % 60:02d}"


def check(chapters: list[dict]) -> int:
    source = "\n".join(p.read_text(encoding="utf-8") for p in (ROOT / "app").rglob("*.py"))
    bad = 0
    for ch in chapters:
        for sc in ch["scenes"]:
            for line in sc["lines"]:
                if not line["cue"]:
                    bad += 1
                    print(f"من غير حركة: {sc['title']}")
                for name in re.findall("«([^»]+)»", line["cue"]):
                    if name not in NOT_IN_APP and f'"{name}' not in source and f"{name}\"" not in source:
                        bad += 1
                        print(f"مش في البرنامج: «{name}» ({sc['title']})")
                for word in line["text"].split():
                    if len(re.sub("[^ء-ي]", "", word)) > 2 and not MARKS.search(word):
                        bad += 1
                        print(f"من غير تشكيل: {word} ({sc['title']})")
    return bad


def rtl(par, align="start"):
    pr = par._p.get_or_add_pPr()
    pr.append(OxmlElement("w:bidi"))
    jc = OxmlElement("w:jc")
    jc.set(qn("w:val"), align)
    pr.append(jc)
    par.paragraph_format.space_after = Pt(3)
    return par


def write(par, text, size=11, bold=False, color=None):
    run = par.add_run(text)
    run.font.size, run.font.bold = Pt(size), bold
    if color:
        run.font.color.rgb = RGBColor.from_string(color)
    pr = run._r.get_or_add_rPr()
    fonts = pr.find(qn("w:rFonts"))
    if fonts is None:
        fonts = OxmlElement("w:rFonts")
        pr.insert(0, fonts)
    for key in ("ascii", "hAnsi", "cs"):
        fonts.set(qn(f"w:{key}"), "Arial")
    if bold:
        pr.append(OxmlElement("w:bCs"))
    size_cs = OxmlElement("w:szCs")
    size_cs.set(qn("w:val"), str(int(size * 2)))
    pr.append(size_cs)
    pr.append(OxmlElement("w:rtl"))
    return run


def fill(cell, color):
    shade = OxmlElement("w:shd")
    shade.set(qn("w:val"), "clear")
    shade.set(qn("w:fill"), color)
    cell._tc.get_or_add_tcPr().append(shade)


def table(doc, widths, header):
    tb = doc.add_table(rows=1, cols=len(widths))
    tb.style, tb.alignment, tb.autofit = "Table Grid", WD_TABLE_ALIGNMENT.CENTER, False
    tb._tbl.tblPr.append(OxmlElement("w:bidiVisual"))
    repeat = OxmlElement("w:tblHeader")
    tb.rows[0]._tr.get_or_add_trPr().append(repeat)
    for cell, width, text in zip(tb.rows[0].cells, widths, header):
        cell.width = Cm(width)
        fill(cell, GREEN)
        write(rtl(cell.paragraphs[0]), text, 10, True, "FFFFFF")
    return tb


def add_row(tb, widths):
    row = tb.add_row()
    row._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
    for cell, width in zip(row.cells, widths):
        cell.width = Cm(width)
    return row.cells


def heading(doc, text, level, size, color):
    par = rtl(doc.add_heading(level=level))
    par.paragraph_format.keep_with_next = True
    write(par, text, size, True, color)
    return par


def build_docx(chapters: list[dict], path: Path, total: float, words: int) -> None:
    doc = Document()
    page = doc.sections[0]
    page.orientation, page.page_width, page.page_height = WD_ORIENT.LANDSCAPE, Cm(29.7), Cm(21)
    page.left_margin = page.right_margin = Cm(1.6)
    page.top_margin = page.bottom_margin = Cm(1.4)

    heading(doc, "سكريبت فيديو شرح استخدام برنامج A-H CODE", 0, 22, GREEN)
    write(rtl(doc.add_paragraph()), f"المدة المتوقعة {clock(total)} دقيقة · {words:,} كلمة · "
          f"{len(chapters)} فصول · {sum(len(c['scenes']) for c in chapters)} مشهدًا", 12, True)
    for text in (
        "طريقة القراءة: كل صف جملة منطوقة، وأمامها ما يظهر على الشاشة ومكان المؤشر في نفس اللحظة.",
        "الأسود = فصحى (نبذة الشاشة وفائدتها) · الأزرق = عامية (خطوات الشغل). الراوي واحد، والانتقال بينهما طبيعي.",
        "النطق: الشدّة تُضغط بوضوح (المُسَوَّدَة، يُرَحِّل، المُوَرِّد) · الحاء في «ترحيل» ليست هاء · القاف في الفصحى صريحة، "
        "وفي العامية همزة خفيفة (نُقَفْ، دِقِيقَة) ما عدا الكلمات الرسمية · الجيم مصرية في الجزأين · الفاصلة نفس قصير، والنقطة وقفة كاملة.",
        "الموسيقى: هادئة وبدون غناء، أخفض من الصوت بوضوح، وترتفع فقط في الثواني الصامتة بين الفصول.",
        "التصوير: على شركة تجريبية جديدة وبيانات وهمية. الأرقام في السكريبت مترابطة من أول مشهد لآخر مشهد، فلا تُغيَّر واحدة وحدها.",
    ):
        write(rtl(doc.add_paragraph()), text, 11)
    widths = (1.6, 12.4, 6.2, 6.2)
    tb = table(doc, (1.6, 12.4, 12.4), ("البداية", "الفصل", "المشاهد"))
    at = 0.0
    for i, ch in enumerate(chapters, 1):
        cells = add_row(tb, (1.6, 12.4, 12.4))
        write(rtl(cells[0].paragraphs[0]), clock(at), 10)
        write(rtl(cells[1].paragraphs[0]), f"{i}. {ch['title']}", 10, True)
        write(rtl(cells[2].paragraphs[0]), " · ".join(s["title"] for s in ch["scenes"]), 9, color=GRAY)
        at += sum(map(seconds, ch["scenes"]))

    at, number = 0.0, 0
    for i, ch in enumerate(chapters, 1):
        head = heading(doc, f"الفصل {i}: {ch['title']}", 1, 17, GREEN)
        head.paragraph_format.page_break_before = True
        write(rtl(doc.add_paragraph()), f"🎵 الموسيقى: {ch['music']}", 10, color=GRAY).font.italic = False
        for sc in ch["scenes"]:
            number += 1
            heading(doc, f"مشهد {number} — {sc['title']}", 2, 13, "111827")
            info = rtl(doc.add_paragraph())
            info.paragraph_format.keep_with_next = True
            write(info, f"⏱ {clock(at)}   ·   🖥 الشاشة: {sc['screen']}   ·   🎭 الإحساس: {sc['mood']}", 10, color=GRAY)
            tb = table(doc, (15.4, 11.0), ("🎙 الكلام المنطوق", "👆 الحركة على الشاشة"))
            for line in sc["lines"]:
                cells = add_row(tb, (15.4, 11.0))
                write(rtl(cells[0].paragraphs[0]), line["text"], 14, color=BLUE if line["kind"] == "ع" else "111827")
                write(rtl(cells[1].paragraphs[0]), line["cue"], 10.5)
            write(rtl(doc.add_paragraph()), f"⏸ وقفة {sc['pause']} ث", 9, color=GRAY)
            at += seconds(sc)
    doc.save(path)


def main() -> None:
    chapters = load()
    bad = check(chapters)
    scenes = [s for c in chapters for s in c["scenes"]]
    words = sum(len(x["text"].split()) for s in scenes for x in s["lines"])
    total = sum(map(seconds, scenes))
    build_docx(chapters, HERE / "سكريبت_فيديو_شرح_البرنامج.docx", total, words)
    text = "\n\n".join(f"## {i:02d} | {c['title']}\n\n" + "\n\n".join(
        " ".join(x["text"] for x in s["lines"]) for s in c["scenes"]) for i, c in enumerate(chapters, 1))
    (HERE / "الكلام_المنطوق_فقط.txt").write_text(text + "\n", encoding="utf-8")
    print(f"{words} كلمة · {clock(total)} · {len(scenes)} مشهد · ملاحظات {bad}")
    for c in chapters:
        print(clock(sum(map(seconds, c["scenes"]))), c["title"])


if __name__ == "__main__":
    main()
