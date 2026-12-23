"""ملف «خطة تنفيذ المتبقي ومهندسين المبيعات» — بيتولّد مع الخطة الكبيرة من build_plan.py.

البنود وحالتها من plan_data.json (مفيش تكرار)، والشرح والأسئلة من remaining_plan.json.
"""
from __future__ import annotations

import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
HTML_FILE = HERE / "remaining_plan.html"
PDF_FILE = HERE / "خطة_تنفيذ_المتبقي_ومهندسين_المبيعات.pdf"
POSTPONED = ("تم تخطّيه", "اتأجّلت")            # أول الملاحظة على البند

CSS = """
@page { size:A4; margin:12mm 11mm 14mm; @bottom-center { content:"A-H CODE  ·  صفحة " counter(page) " من " counter(pages);
  font-family:'Segoe UI',Tahoma,sans-serif; font-size:8.5pt; color:#64748B; } }
* { box-sizing:border-box; -webkit-print-color-adjust:exact; print-color-adjust:exact; }
body { margin:0; font-family:'Segoe UI',Tahoma,Arial,sans-serif; color:#111827; font-size:10.5pt; line-height:1.6; }
.cover { background:#137A38; color:#fff; border-radius:10px; padding:16px 20px; }
h1 { margin:0 0 4px; font-size:20pt; } .cover p { margin:0; }
h2 { font-size:14pt; color:#0F6B30; border-bottom:2px solid #137A38; padding-bottom:3px; margin:20px 0 8px; break-after:avoid; }
h3 { font-size:11.5pt; color:#0F766E; margin:14px 0 4px; break-after:avoid; }
.page { break-before:page; margin-top:0; }
p { margin:4px 0 8px; } .muted { color:#475569; }
.flow { display:flex; gap:22px; margin:10px 0; }
.step { flex:1; border:1.5px solid #0D9488; border-radius:8px; padding:8px 10px; position:relative; background:#F0FDFA; }
.step b { display:block; color:#0F766E; } .step span { font-size:9.5pt; }
.step:not(:last-child)::after { content:"←"; position:absolute; left:-19px; top:50%; transform:translateY(-50%); color:#0D9488; font-size:15pt; line-height:1; }
.callout { background:#FFF7ED; border:1px solid #FED7AA; color:#7C2D12; border-radius:8px; padding:7px 12px; break-inside:avoid; }
ul,ol { margin:4px 0; padding-right:22px; } li { margin-bottom:4px; break-inside:avoid; }
table { width:100%; border-collapse:collapse; margin:6px 0; }
thead { display:table-header-group; } tr { break-inside:avoid; }
th { background:#0F766E; color:#fff; text-align:right; padding:5px 8px; font-size:9.5pt; }
td { border:1px solid #D9E2EC; padding:5px 8px; vertical-align:top; }
td.n { white-space:nowrap; font-weight:700; }
.name { font-weight:700; } .d { font-size:9.5pt; color:#334155; } .needs { font-size:9.5pt; color:#9A3412; }
.q { border:1px solid #D9E2EC; border-radius:8px; padding:7px 12px; margin:7px 0; break-inside:avoid; }
.q b.t { display:block; } .q .a { color:#0F6B30; }
.chip { display:inline-block; border:1px solid; border-radius:99px; padding:0 8px; font-size:8.5pt; font-weight:700; white-space:nowrap; }
.chip-date { margin-right:5px; } .st { width:128px; text-align:center; }
.ltr { direction:ltr; unicode-bidi:isolate; } .nw { white-space:nowrap; }
"""


def build(data: dict, rich, chip, print_pdf) -> int:  # noqa: ANN001 - دوال build_plan
    """بيكتب الـ HTML والـ PDF، وبيرجّع عدد البنود الباقية."""
    text = json.loads((HERE / "remaining_plan.json").read_text(encoding="utf-8"))
    phase = next(ph for ph in data["phases"] if ph["id"] == text["engineers_phase"])

    def bullets(rows: list[str], tag: str = "ul") -> str:
        return f"<{tag}>" + "".join(f"<li>{rich(row)}</li>" for row in rows) + f"</{tag}>"

    def table(head: list[str], rows: list[list[str]]) -> str:
        return ("<table><thead><tr>" + "".join(f"<th>{rich(h)}</th>" for h in head) + "</tr></thead><tbody>"
                + "".join("<tr>" + "".join(f'<td class="{"n" if i == len(row) - 1 else ""}">{rich(cell)}</td>'
                                           for i, cell in enumerate(row)) + "</tr>" for row in rows) + "</tbody></table>")

    def items(rows: list[dict]) -> str:
        out = ['<table><thead><tr><th>البند</th><th class="st">الحالة</th></tr></thead><tbody>']
        for it in rows:
            extra = "".join(f'<div class="{cls}">{head}{rich(it[key])}</div>' for key, cls, head in (
                ("detail", "d", ""), ("note", "d", "<b>ملاحظة:</b> "), ("needs", "needs", "<b>محتاج منك:</b> ")) if it.get(key))
            out.append(f'<tr><td><div class="name">{rich(it["name"])}</div>{extra}</td>'
                       f'<td class="st">{chip(it["status"], it.get("date", ""))}</td></tr>')
        return "".join(out) + "</tbody></table>"

    left, postponed = [], []
    for ph in data["phases"]:
        rows = [it for it in ph["items"] if it["status"] != "done" and ph is not phase]
        later = [it for it in rows if it.get("note", "").startswith(POSTPONED)]
        postponed += later
        if now := [it for it in rows if it not in later]:
            left.append((ph, now))
    count = sum(len(rows) for _ph, rows in left) + sum(it["status"] != "done" for it in phase["items"])

    flow = "".join(f'<div class="step"><b>{i}. {rich(s["title"])}</b><span>{rich(s["text"])}</span></div>'
                   for i, s in enumerate(text["flow"], 1))
    questions = "".join(f'<div class="q"><b class="t">{i}. {rich(q["q"])}</b><div class="a"><b>الاقتراح:</b> {rich(q["a"])}</div>'
                        f'<div class="d">{rich(q["why"])}</div></div>' for i, q in enumerate(text["questions"], 1))
    rest = "".join(f'<h3>المرحلة {ph["id"]}: {rich(ph["title"])}</h3>{items(rows)}' for ph, rows in left)
    HTML_FILE.write_text(f"""<!doctype html>
<html lang="ar" dir="rtl"><head><meta charset="utf-8"><title>{text["title"]}</title><style>{CSS}</style></head><body>
<div class="cover"><h1>{text["title"]}</h1><p>{rich(text["intro"])}</p><p>آخر تحديث: {data["updated"]} · البنود الباقية: {count}</p></div>
<h2>{text["engineers_title"]}</h2><div class="flow">{flow}</div><div class="callout">{rich(text["flow_note"])}</div>
<h2>{text["decisions_title"]}</h2>{bullets(text["decisions"])}
<h2>{text["order_title"]}</h2>{bullets(text["order"], "ol")}
<h2 class="page">{text["questions_title"]}</h2><p class="muted">{rich(text["questions_intro"])}</p>{questions}
<h2>{text["suggestions_title"]}</h2>{bullets(text["suggestions"])}
<h2 class="page">{text["example_title"]}</h2><p>{rich(text["example_intro"])}</p>{table(text["example_head"], text["example"])}
<h2>{text["entries_title"]}</h2>{table(text["entries_head"], text["entries"])}<p class="muted">{rich(text["entries_note"])}</p>
<h2>{text["effects_title"]}</h2>{bullets(text["effects"])}
<h2 class="page">مراحل تنفيذ {rich(phase["title"])}</h2>{items(phase["items"])}
<h2 class="page">{text["remaining_title"]}</h2><p class="muted">{rich(text["remaining_intro"])}</p>{rest}
<h2 class="page">{text["postponed_title"]}</h2><p class="muted">{rich(text["postponed_intro"])}</p>{items(postponed)}
</body></html>
""", encoding="utf-8")
    print_pdf(HTML_FILE, PDF_FILE)
    return count
