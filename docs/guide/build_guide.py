"""بناء «دليل الاستخدام» إكسل بنفس هيكل دليل SPMS وبألوان البرنامج (Hr GAD).

المدخلات:
  shots/<key>.png + shots/<key>.json   ← capture.py (الصورة وأماكن الخانات)
  content/<key>.json                   ← شرح الشاشة (الشكل في content/README.md)
  content/_flow.json · _calc.json · _dictionary.json · _messages.json ← الشيتات المرجعية
المخرج: docs/guide/دليل_الاستخدام.xlsx

التشغيل: py -3.11 docs/guide/build_guide.py
"""
from __future__ import annotations

import json
import math
import sys
from io import BytesIO
from pathlib import Path

from openpyxl import Workbook
from openpyxl.drawing.image import Image as XLImage
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
SHOTS, CONTENT, MARKED = HERE / "shots", HERE / "content", HERE / "marked"
OUT = HERE / "دليل_الاستخدام.xlsx"

# ---- الألوان (theme.py) ---------------------------------------------------
DARK, GREEN, RED, NAVY = "0F6B30", "137A38", "DC2626", "203D5C"
TEXT, MUTED, WHITE = "111827", "64748B", "FFFFFF"
ROW_ALT, LABEL_BG, TINT = "F8FAFC", "DDF3E6", "ECFDF3"
EXAMPLE_BG, EXAMPLE_FG = "EFF6FF", "1D4ED8"
LINE = "D9E2EC"

FONT = "Arial"
WIDTHS = {"A": 7, "B": 30, "C": 18, "D": 18, "E": 18, "F": 18, "G": 18, "H": 18}
IMAGE_WIDTH = 1010          # عرض الصورة في الشيت بالبكسل (زي SPMS)
ROW_PX = 20                 # ارتفاع الصف الافتراضي بالبكسل

HOME, FLOW, CALC, DICT, MSGS = "الرئيسية", "مسار المثال", "الأرقام بتتحسب إزاي", "قاموس الأسماء", "رسائل البرنامج"

# ---- مساعدات التنسيق --------------------------------------------------------
_thin = Side(style="thin", color=LINE)
BORDER = Border(left=_thin, right=_thin, top=_thin, bottom=_thin)


def fill(color):
    return PatternFill("solid", fgColor=color)


def put(ws, ref, value, *, bg=None, fg=TEXT, bold=False, size=11, align="right", link=None, border=True):
    """يكتب في خلية (أو مدى مدموج «A1:H1») بالتنسيق."""
    first = ref.split(":")[0]
    if ":" in ref:
        ws.merge_cells(ref)
    cell = ws[first]
    cell.value = value
    if isinstance(value, str) and value.startswith("="):
        cell.data_type = "s"          # نص مش معادلة (openpyxl بيعتبر أي «=» في الأول معادلة)
    cell.font = Font(name=FONT, size=size, bold=bold, color=fg, underline="single" if link and False else None)
    cell.alignment = Alignment(horizontal=align, vertical="center", wrap_text=True, readingOrder=2)
    if bg:
        for row in ws[ref] if ":" in ref else [[cell]]:
            for c in row:
                c.fill = fill(bg)
                if border:
                    c.border = BORDER
    if link:
        cell.hyperlink = f"#'{link}'!A1"
    return cell


def lines_needed(text, width_chars):
    """عدد السطور التقريبي للنص في عرض معيّن (إكسل مابيظبطش الارتفاع للخلايا المدموجة)."""
    total = 0
    for part in str(text).split("\n"):
        total += max(1, math.ceil(len(part) / max(1, width_chars * 1.25)))
    return total


def height(ws, row, *pairs, size=11, minimum=21):
    """ارتفاع الصف على أطول نص. pairs = (النص، عرض الخلايا بالحروف)."""
    per_line = size * 1.32
    need = max(lines_needed(t, w) for t, w in pairs if t is not None) if pairs else 1
    ws.row_dimensions[row].height = max(minimum, need * per_line + 6)


def setup(ws, widths=WIDTHS):
    ws.sheet_view.rightToLeft = True
    ws.sheet_view.showGridLines = False
    for col, w in widths.items():
        ws.column_dimensions[col].width = w


def safe_title(title):
    for ch in '[]:*?/\\':
        title = title.replace(ch, "-")
    return title[:31]


# ---- الصورة بالأرقام ---------------------------------------------------------
def _font(size):
    for name in ("arialbd.ttf", "segoeuib.ttf", "tahomabd.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def _find(shot, ref):
    """(المكان، النوع) للعنصر أو للنص الظاهر «label:…»."""
    if ref.startswith("label:"):
        wanted = ref[6:].strip()
        for lab in shot.get("labels", []):
            if lab["text"].strip() == wanted:
                return lab["rect"], "label"
        for lab in shot.get("labels", []):
            if wanted in lab["text"]:
                return lab["rect"], "label"
        # النصوص اللي فيها وقت التصوير (آخر تعديل · اترحّل بواسطة …) بتتغيّر كل مرة: نقارن من غير الأرقام.
        for lab in shot.get("labels", []):
            if _loose(lab["text"]) == _loose(wanted):
                return lab["rect"], "label"
        return None, None
    for e in shot["elements"]:
        if e["key"] == ref:
            return e["rect"], e["kind"]
    return None, None


FIELDS = ("input", "combo", "text")   # التاريخ (spin) نصه على الشمال، فالدايرة برة


def _loose(text):
    return "".join(ch for ch in text if not (ch.isdigit() or ch in ":/-.\u2066\u2067\u2068\u2069 AMPMصم"))


def display_width(shot):
    """الشاشات الكبيرة بعرض ثابت، والنوافذ الصغيرة (زي الدخول) بحجمها تقريبًا."""
    return min(IMAGE_WIDTH, round(shot["size"][0] / shot.get("ratio", 1.5) * 1.15))


def mark_image(key, shot, marks):
    """يرسم مربع أحمر حوالين كل عنصر ودايرة برقمه وسهم صغير — زي صور SPMS. بيرجّع (المسار، الأبعاد، المفقود)."""
    img = Image.open(SHOTS / f"{key}.png").convert("RGB")
    W, H = img.size
    display = display_width(shot)
    scale = W / display            # بكسل الصورة لكل بكسل ظاهر في الشيت
    r = round(12 * scale)
    pen = max(2, round(1.8 * scale))
    font = _font(round(14 * scale))
    draw = ImageDraw.Draw(img)
    missing, found = [], []
    for number, ref in marks:
        rect, kind = _find(shot, ref)
        if rect is None:
            missing.append(ref)
            continue
        x, y, w, h = rect
        x, y = max(0, x), max(0, y)
        found.append((number, x, y, min(w, W - x - 1), min(h, H - y - 1), kind))
    for _n, x, y, w, h, _k in found:
        draw.rounded_rectangle([x - 2, y - 2, x + w + 2, y + h + 2], radius=round(5 * scale), outline="#DC2626",
                               width=pen)

    # الدايرة برة الخانة ماتغطيش خانة تانية ولا نص ظاهر (رقم أو عنوان).
    obstacles = [(n, x, y, w, h) for n, x, y, w, h, _k in found]
    obstacles += [(None, *lab["rect"]) for lab in shot.get("labels", [])]
    obstacles += [(None, *e["rect"]) for e in shot["elements"]]

    def hits_box(ox, oy, own):
        mine = next((o[1:] for o in obstacles if o[0] == own), None)
        return any(x - r < ox < x + w + r and y - r < oy < y + h + r
                   for n, x, y, w, h in obstacles if n != own and (x, y, w, h) != mine)

    circles = []
    for number, x, y, w, h, kind in found:
        big = w > W * 0.4 and h > H * 0.25
        options = []
        if big:
            options.append((x + w - r * 3, y + r * 2.6, "in"))
        elif kind in FIELDS and w >= 5 * r:
            options.append((x + r + 6, y + h / 2, "in"))      # جوه الخانة على الشمال (النص العربي على اليمين)
        cx = x + w / 2
        options += [(cx, y - r - 6, "up"), (cx, y + h + r + 6, "down"), (x - r - 8, y + h / 2, "left"),
                    (x + w + r + 8, y + h / 2, "right"), (x + w - r - 4, y - r - 4, "up"), (x + r + 4, y - r - 4, "up")]
        inside = [o for o in options if r + 1 <= o[0] <= W - r - 1 and r + 1 <= o[1] <= H - r - 1]
        free = [o for o in inside if all((o[0] - px) ** 2 + (o[1] - py) ** 2 >= (2 * r + 3) ** 2
                                         for px, py in circles)]
        clean = [o for o in free if o[2] == "in" or not hits_box(o[0], o[1], number)]
        ox, oy, side = (clean or free or inside or [(x + w / 2, y + h / 2, "in")])[0]
        tip = {"up": (ox, y - 1), "down": (ox, y + h + 1), "left": (x - 1, oy), "right": (x + w + 1, oy)}.get(side)
        if tip:
            draw.line([ox, oy, *tip], fill="#DC2626", width=pen)
        draw.ellipse([ox - r, oy - r, ox + r, oy + r], fill="#DC2626", outline="white", width=max(1, pen // 2))
        draw.text((ox, oy + 1), str(number), fill="white", font=font, anchor="mm")
        circles.append((ox, oy))
    MARKED.mkdir(exist_ok=True)
    target = round(display * 1.4)
    if img.width > target:
        img = img.resize((target, round(img.height * target / img.width)), Image.LANCZOS)
    path = MARKED / f"{key}.png"
    # ألوان الشاشات محدودة، فـ 256 لون بيصغّر الملف للربع تقريبًا من غير ما النص يبوظ.
    img.quantize(colors=256, method=Image.Quantize.FASTOCTREE, dither=Image.Dither.NONE).save(path, optimize=True)
    return path, img.size, missing


# ---- الشيتات --------------------------------------------------------------
def nav_row(ws, prev_sheet, next_sheet, user):
    put(ws, "A2:B2", "⌂  القائمة الرئيسية", bg=RED, fg=WHITE, bold=True, size=12, align="center", link=HOME)
    if prev_sheet:
        put(ws, "C2:D2", "▶  السابقة", bg=GREEN, fg=WHITE, bold=True, size=12, align="center", link=prev_sheet)
    if next_sheet:
        put(ws, "E2:F2", "التالية  ◀", bg=GREEN, fg=WHITE, bold=True, size=12, align="center", link=next_sheet)
    if user:
        put(ws, "G2:H2", f"المستخدم: {user}", bg=LABEL_BG, fg=DARK, bold=True, size=11, align="center")
    ws.row_dimensions[2].height = 26


def section_title(ws, row, text, color=DARK):
    put(ws, f"A{row}:H{row}", text, bg=color, fg=WHITE, bold=True, size=14)
    ws.row_dimensions[row].height = 26


def screen_sheet(wb, number, sheet, data, shot, prev_sheet, next_sheet):
    ws = wb.create_sheet(sheet)
    setup(ws)
    ws.freeze_panes = "A3"
    put(ws, "A1:H1", f"{number}. {data['title']}", bg=DARK, fg=WHITE, bold=True, size=18)
    ws.row_dimensions[1].height = 34
    nav_row(ws, prev_sheet, next_sheet, data.get("user"))
    put(ws, "A4:H4", data.get("intro", ""), fg=TEXT, size=12, border=False)
    height(ws, 4, (data.get("intro", ""), 150), size=12)
    row = 5
    if data.get("example"):
        put(ws, f"A5:H5", data["example"], bg=EXAMPLE_BG, fg=EXAMPLE_FG, bold=True, size=12)
        height(ws, 5, (data["example"], 150), size=12)
    row = 7

    # الأرقام على الصورة بترتيب الجدول.
    marks, n = [], 0
    for el in data["elements"]:
        if el.get("ref"):
            n += 1
            el["_n"] = n
            marks.append((n, el["ref"]))
    missing = []
    if shot is not None:
        path, (w, h), missing = mark_image(data["key"], shot, marks)
        image = XLImage(str(path))
        shown = display_width(shot)
        image.width, image.height = shown, round(h * shown / w)
        image.anchor = f"A{row}"
        ws.add_image(image)
        row += math.ceil(image.height / ROW_PX) + 2

    section_title(ws, row, "الشاشة دي ليه موجودة؟")
    row += 1
    for label, key in (("ليه موجودة", "why"), ("بياناتها جاية منين", "source"), ("بتأثر على إيه", "affects")):
        put(ws, f"A{row}:B{row}", label, bg=LABEL_BG, fg=DARK, bold=True, size=12)
        put(ws, f"C{row}:H{row}", data.get(key, ""), bg=ROW_ALT, size=11)
        height(ws, row, (data.get(key, ""), 100))
        row += 1
    row += 1

    section_title(ws, row, "كل خانة وكلمة في الشاشة")
    row += 1
    for ref, text in (("A", "السهم"), ("B", "الخانة / الكلمة"), ("C:D", "هي إيه وبتعمل إيه"), ("E:F", "ليه محطوطة"),
                      ("G:H", "بتأثر على إيه")):
        cols = ref.split(":")
        put(ws, f"{cols[0]}{row}:{cols[-1]}{row}" if len(cols) > 1 else f"{ref}{row}", text, bg=GREEN, fg=WHITE,
            bold=True, size=12, align="center")
    ws.row_dimensions[row].height = 24
    row += 1
    for i, el in enumerate(data["elements"]):
        bg = ROW_ALT if i % 2 else WHITE
        if el.get("_n"):
            put(ws, f"A{row}", el["_n"], bg=RED, fg=WHITE, bold=True, size=12, align="center")
        else:
            put(ws, f"A{row}", "•", bg=bg, fg=DARK, bold=True, size=12, align="center")
        put(ws, f"B{row}", el["name"], bg=bg, fg=DARK, bold=True, size=12)
        put(ws, f"C{row}:D{row}", el.get("what", ""), bg=bg, size=11)
        put(ws, f"E{row}:F{row}", el.get("why", ""), bg=bg, size=11)
        put(ws, f"G{row}:H{row}", el.get("affects", ""), bg=bg, size=11)
        height(ws, row, (el["name"], 28), (el.get("what", ""), 34), (el.get("why", ""), 34),
               (el.get("affects", ""), 34))
        row += 1
    row += 1

    if data.get("numbers"):
        section_title(ws, row, "الأرقام اللي في الصورة جت منين؟", NAVY)
        row += 1
        for i, item in enumerate(data["numbers"]):
            put(ws, f"A{row}:B{row}", item["label"], bg=EXAMPLE_BG, fg=NAVY, bold=True, size=12)
            put(ws, f"C{row}:H{row}", item["source"], bg=ROW_ALT if i % 2 else WHITE, size=11)
            height(ws, row, (item["label"], 34), (item["source"], 100))
            row += 1
    ws.sheet_properties.tabColor = GREEN
    return missing


def table_sheet(wb, title, data, next_link=None):
    """الشيتات المرجعية: أقسام، وكل قسم جدول بأعمدة (A:B · C:E · F · G:H) زي SPMS."""
    ws = wb.create_sheet(title)
    setup(ws)
    ws.freeze_panes = "A3"
    put(ws, "A1:H1", data["title"], bg=DARK, fg=WHITE, bold=True, size=18)
    ws.row_dimensions[1].height = 34
    put(ws, "A2:B2", "⌂  القائمة الرئيسية", bg=RED, fg=WHITE, bold=True, size=12, align="center", link=HOME)
    ws.row_dimensions[2].height = 26
    if next_link:
        put(ws, "C2:D2", "أول شاشة  ◀", bg=GREEN, fg=WHITE, bold=True, size=12, align="center", link=next_link)
    if data.get("intro"):
        put(ws, "E2:H2" if next_link else "C2:H2", data["intro"], fg=MUTED, size=11, border=False)
        height(ws, 2, (data["intro"], 72 if next_link else 108), minimum=26)
    row = 4
    spans = data.get("spans", ["A:B", "C:E", "F", "G:H"])
    widths = data.get("widths", [37, 54, 18, 36])
    for section in data["sections"]:
        section_title(ws, row, section["title"])
        row += 1
        if section.get("columns"):
            for span, text in zip(spans, section["columns"]):
                a, b = (span.split(":") + [span])[:2]
                put(ws, f"{a}{row}:{b}{row}" if a != b else f"{a}{row}", text, bg=GREEN, fg=WHITE, bold=True,
                    size=12, align="center")
            ws.row_dimensions[row].height = 24
            row += 1
        for i, values in enumerate(section["rows"]):
            bg = ROW_ALT if i % 2 else WHITE
            if section.get("numbered"):
                put(ws, f"A{row}", i + 1, bg=RED, fg=WHITE, bold=True, size=12, align="center")
                put(ws, f"B{row}:H{row}", values if isinstance(values, str) else values[0], bg=bg, size=12)
                height(ws, row, (values if isinstance(values, str) else values[0], 150), size=12)
            else:
                for j, (span, text) in enumerate(zip(spans, values)):
                    a, b = (span.split(":") + [span])[:2]
                    put(ws, f"{a}{row}:{b}{row}" if a != b else f"{a}{row}", text, bg=bg,
                        fg=DARK if j == 0 else TEXT, bold=j == 0, size=12 if j == 0 else 11)
                height(ws, row, *zip(values, widths))
            row += 1
        row += 1
    return ws


def home_sheet(ws, parts):
    setup(ws, {"A": 2, "B": 34, "C": 2, "D": 34, "E": 2, "F": 34, "G": 2, "H": 34, "I": 2})
    put(ws, "B1:H1", "دليل استخدام برنامج الحسابات — آي تيك كفراوي (A-H CODE)", bg=DARK, fg=WHITE, bold=True, size=22,
        align="center")
    ws.row_dimensions[1].height = 44
    put(ws, "B2:H2", "اضغط على اسم أي شاشة لفتح شرحها بالصورة. للرجوع هنا اضغط «القائمة الرئيسية» أعلى أي ورقة. "
        "الأسماء والأرقام اللي في الصور وهمية للتوضيح.", bg=TINT, fg=DARK, size=12, align="center")
    ws.row_dimensions[2].height = 36
    for col, (text, sheet) in zip("BDFH", ((FLOW, FLOW), (CALC, CALC), (DICT, DICT), (MSGS, MSGS))):
        put(ws, f"{col}4", f"★  {text}", bg=RED, fg=WHITE, bold=True, size=13, align="center", link=sheet)
    ws.row_dimensions[4].height = 30
    row = 6
    for title, screens in parts:
        put(ws, f"B{row}:H{row}", title, bg=GREEN, fg=WHITE, bold=True, size=14)
        ws.row_dimensions[row].height = 28
        row += 2
        for i, (label, sheet) in enumerate(screens):
            col = "BDFH"[i % 4]
            put(ws, f"{col}{row}", label, bg=TINT, fg=DARK, bold=True, size=11, link=sheet)
            ws.row_dimensions[row].height = 30
            if i % 4 == 3 and i != len(screens) - 1:
                row += 2
        row += 2


def build():
    index = json.loads((SHOTS / "index.json").read_text("utf-8"))
    screens = []
    for entry in index:
        path = CONTENT / f"{entry['key']}.json"
        if not path.exists():
            print(f"⚠ مفيش شرح لـ {entry['key']}")
            continue
        data = json.loads(path.read_text("utf-8"))
        data.setdefault("title", entry["title"])
        data["key"] = entry["key"]
        screens.append((entry, data))

    names = [safe_title(f"{i:02d} {d['title']}") for i, (_e, d) in enumerate(screens, 1)]
    wb = Workbook()
    home = wb.active
    home.title = HOME
    for name, title in ((FLOW, "_flow"), (CALC, "_calc"), (DICT, "_dictionary"), (MSGS, "_messages")):
        path = CONTENT / f"{title}.json"
        data = json.loads(path.read_text("utf-8")) if path.exists() else {"title": name, "sections": []}
        table_sheet(wb, name, data, names[0] if name == FLOW and names else None)
    parts, problems = [], []
    for i, ((entry, data), sheet) in enumerate(zip(screens, names), 1):
        shot_path = SHOTS / f"{entry['key']}.json"
        shot = json.loads(shot_path.read_text("utf-8")) if shot_path.exists() else None
        missing = screen_sheet(wb, i, sheet, data, shot, names[i - 2] if i > 1 else FLOW,
                               names[i] if i < len(names) else None)
        if missing:
            problems.append((entry["key"], missing))
        part = entry["section"] + (f" — {entry['group']}" if entry.get("group") else "")
        if not parts or parts[-1][0] != part:
            parts.append((part, []))
        parts[-1][1].append((f"{i}. {data['title']}", sheet))
    home_sheet(home, parts)
    wb.save(OUT)
    for key, refs in problems:
        print(f"⚠ {key}: عناصر مش لاقيها في الصورة: {refs}")
    print(f"✓ {OUT.name}: {len(screens)} شاشة")
    return problems


def check(keys):
    """مراجعة شرح شاشات بعينها: الملف سليم · كل ref موجود في الصورة · العناصر الظاهرة اللي مالهاش شرح.
    بيرسم الصورة بالأرقام في marked/<key>.png للمراجعة بالعين."""
    bad = 0
    for key in keys:
        try:
            data = json.loads((CONTENT / f"{key}.json").read_text("utf-8"))
        except Exception as exc:  # noqa: BLE001
            print(f"✗ {key}: الملف مش سليم: {exc}")
            bad += 1
            continue
        shot = json.loads((SHOTS / f"{key}.json").read_text("utf-8"))
        problems = [f"ناقص «{f}»" for f in ("title", "user", "intro", "example", "why", "source", "affects",
                                             "elements", "numbers") if not data.get(f)]
        for i, el in enumerate(data.get("elements", [])):
            for f in ("name", "what", "why", "affects"):
                if not str(el.get(f, "")).strip():
                    problems.append(f"البند {i + 1} ناقص «{f}»")
        refs = [el["ref"] for el in data.get("elements", []) if el.get("ref")]
        dup = {r for r in refs if refs.count(r) > 1}
        if dup:
            problems.append(f"ref متكرر: {sorted(dup)}")
        marks = list(enumerate(refs, 1))
        _path, _size, missing = mark_image(key, shot, marks)
        if missing:
            problems.append(f"ref مش موجود في الصورة: {missing}")
        covered = set(refs)
        uncovered = [e["key"] for e in shot["elements"] if e["key"] not in covered]
        status = "✗" if problems else "✓"
        bad += bool(problems)
        print(f"{status} {key}: {len(data.get('elements', []))} بند · {len(refs)} رقم على الصورة"
              + ("".join(f"\n   - {p}" for p in problems))
              + (f"\n   · عناصر في الصورة من غير رقم (راجعها): {uncovered}" if uncovered else ""))
    return bad


if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[1] == "--check":
        sys.exit(1 if check(sys.argv[2:]) else 0)
    sys.exit(1 if build() else 0)
