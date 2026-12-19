"""تقرير اختبار الأداء بالعربي (HTML لوحده — يفتح في أي متصفح ويتطبع): results/تقرير_اختبار_الأداء.html

    py -3.11 perf_tests/build_html.py
"""

from __future__ import annotations

import datetime as dt
import html
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import make_report as mr  # noqa: E402

RESULTS = HERE / "results"
OUT = RESULTS / "تقرير_اختبار_الأداء.html"
E = html.escape


def load() -> tuple[dict, dict | None]:
    stages = {}
    for f in sorted(RESULTS.glob("bench_stage*.json")):
        d = json.loads(f.read_text(encoding="utf-8"))
        stages[int(d["stage"])] = d
    partial = RESULTS / "counts_stage3_partial.json"
    return stages, json.loads(partial.read_text(encoding="utf-8")) if partial.exists() else None


def badge(v: str) -> str:
    cls = {"سريع": "ok", "مقبول": "mid", "بطيء": "bad", "فشل": "bad"}.get(v, "ok")
    return f'<span class="b {cls}">{E(v)}</span>'


def fmt(s) -> str:
    return "—" if s is None else (f"{s * 1000:.0f} مللي" if s < 1 else f"{s:.1f} ث")


def results_table(stages: dict) -> tuple[str, dict]:
    names = mr.titles()
    order = sorted(stages)
    last = order[-1]
    data: dict = {}
    keys: list = []
    for st in order:
        for r in stages[st]["rows"]:
            k = (r["kind"], r["name"])
            if k not in data:
                keys.append(k)
                data[k] = {}
            data[k][st] = r
    rank = {"فشل": 0, "بطيء": 1, "مقبول": 2, "سريع": 3}
    keys.sort(key=lambda k: (rank.get(data[k].get(last, {}).get("verdict", "سريع"), 3),
                             -(data[k].get(last, {}).get("secs") or 0)))
    tally = {"سريع": 0, "مقبول": 0, "بطيء": 0, "فشل": 0}
    rows = []
    for k in keys:
        per = data[k]
        r = per.get(last) or per[max(per)]
        tally[r["verdict"]] = tally.get(r["verdict"], 0) + 1
        name = names.get(k[1], k[1]) if k[0] == "فتح شاشة" else k[1]
        recs = r.get("records")
        growth = ""
        if 1 in per and last in per and per[1].get("secs") and per[last].get("secs"):
            g = per[last]["secs"] / per[1]["secs"]
            growth = f"×{g:.0f}" if g >= 2 else ""
        cells = "".join(f"<td class='num'>{('فشل' if per[s].get('secs') is None else fmt(per[s]['secs'])) if s in per else '—'}</td>" for s in order)
        rows.append(f"<tr class='{'hot' if r['verdict'] in ('بطيء', 'فشل') else ''}'><td>{E(k[0])}</td>"
                    f"<td>{E(name)}</td><td class='num'>{'' if recs is None else f'{recs:,}'}</td>{cells}"
                    f"<td class='num'>{growth}</td><td>{badge(r['verdict'])}</td><td class='why'>{E(mr.cause(r))}</td></tr>")
    head = "".join(f"<th>الوقت ({mr.STAGE_LABEL.get(s, s)})</th>" for s in order)
    table = (f"<table class='res'><thead><tr><th>النوع</th><th>الشاشة / التقرير</th><th>عدد السجلات</th>{head}"
             f"<th>الزيادة</th><th>الحكم</th><th>السبب المحتمل لو بطيء</th></tr></thead><tbody>{''.join(rows)}"
             "</tbody></table>")
    return table, tally


SAFE, DBCH, CONF = "آمن: كود البرنامج بس", "محتاج تعديل في القاعدة", "إعدادات السيرفر"
# (البند، الأولوية، النوع، المشكلة، الحل، اتجرّب؟)
SUGGESTIONS = [
    ("جهازين بيرحّلوا فاتورة بيع بنفس الصنف في نفس اللحظة", "عالية جداً", SAFE,
     "الفاتورة بتمسك الصنف «قراءة» وهي بتكتب السطور وبعدين تطلبه «تعديل» وقت الترحيل — فجهازين يقفوا لبعض والقاعدة "
     "تلغي واحد منهم برسالة خطأ. فاتورة الشراء والمرتجعات والتحويل فيهم نفس الطريقة في الكود (لسه ماتقاسوش).",
     "مسك العميل ثم الأصناف بالترتيب من أول الحفظ (SalesInvoiceRepository: insert_invoice / replace_lines).",
     "اتجرّب: في أصعب حالة (20 جهاز على نفس 3 أصناف) الفشل من 198 من 200 لصفر"),
    ("ميزان المراجعة (التقرير)", "عالية جداً", SAFE,
     "شرط ربط العملاء بيخلّي القاعدة تقارن كل عميل بكل عميل (99 مليون مقارنة).",
     "تغيير شرط الربط في سطر واحد (trial_balance_report_repository.py سطر 34) لشرط مساواة عادي.",
     "اتجرّب قراءة بس: الاستعلام من 18 ث لحوالي 1 ث — ونفس النتيجة بالظبط"),
    ("دفتر الأستاذ لكل الحسابات", "عالية جداً", SAFE,
     "بيفشل على المليون: بيحسب الرصيد المتراكم لكل سطور الفترة وبعدين يعرض 1000 سطر بس.",
     "رصيد افتتاحي لكل حساب بجمع واحد، وبعدين الصفحة المطلوبة بس · نوع المستند واسم الطرف بعد تقطيع الصفحة · "
     "الشاشة تفتح على حساب واحد بدل «الكل».", ""),
    ("تقرير المبيعات / المشتريات", "عالية جداً", SAFE,
     "المبيعات بتفشل والمشتريات 25 ث: كل سطور الفترة بتتقري مرتين ومربوطة بحركات المخزن عشان التكلفة.",
     "استعلام واحد للصفحة والإجماليات · ربط التكلفة بسطور الصفحة بس · (بعدين لو احتجنا: فهرس للبحث بالاسم — ده تعديل قاعدة).", ""),
    ("التدفقات النقدية", "عالية", SAFE,
     "بتفشل على 5 سنين (و11.7 ث على سنة): استعلام فرعي بيتنفذ لكل سطر نقدية.",
     "حساب «المتاح» مرة واحدة متجمّع · ربط الحسابات بعد التجميع.", ""),
    ("مطابقة حسابات الرقابة", "عالية", SAFE,
     "35 ث وهي بتفتح: بتسحب كل السطور من أول يوم للبرنامج وتقارن في Python.",
     "التجميع والمقارنة في القاعدة ويرجع الفروق بس · ماتشتغلش أوتوماتيك وقت الفتح (زرار «عرض»).", ""),
    ("تقييم المخزون / أرصدة المخازن / الأصناف الراكدة", "عالية", SAFE,
     "من 6 لـ 25 ث: بيقرا كل حركات المخزن من أول يوم عشان آخر متوسط تكلفة أو آخر حركة.",
     "لتاريخ النهارده: من جداول التكلفة والأرصدة الجاهزة · لتاريخ قديم: آخر حركة لكل صنف من الفهرس الموجود.", ""),
    ("أعمار الديون / ملخص اليوم", "عالية", SAFE,
     "10–19 ث: بيجمع سطور كل الفواتير الآجلة من أول يوم عشان المتبقي.",
     "إجمالي الفاتورة من رأس الفاتورة بدل جمع السطور · تأجيل اسم الطرف والتفاصيل لبعد استبعاد المسدد.", ""),
    ("كشوف «كل العملاء / الموردين»", "متوسطة", SAFE,
     "28.8 ث للعملاء و12.6 ث للموردين على 5 سنين (كشف عميل واحد نص ثانية بس).",
     "الأرصدة بجمع واحد والصفحة المطلوبة بس (نفس طريقة دفتر الأستاذ) — الشاشة تفضل تفتح على «الكل» زي ما طلبت.", ""),
    ("عدّاد ترقيم الفواتير (الطابور)", "متوسطة", DBCH,
     "رقم الفاتورة بيتاخد في أول الترحيل والعدّاد بيفضل مقفول لحد آخره — أقصى سرعة للبرنامج كله حوالي 10–45 فاتورة/ث "
     "مهما زادت الأجهزة.",
     "الترحيل برقم مؤقت والرقم الرسمي آخر خطوة. (كنت كاتب قبل كده إنها نقل خطوة بس — الصح إنها محتاجة استثناء صغير في "
     "دالتين حماية: حركات المخزن والقيود.)",
     "اتجرّب: 314 ألف مستند اتولّدوا بيه — السرعة من 33 لـ 95 مستند/ث في المتوسط، والأرقام متسلسلة من غير فجوات"),
    ("فحص رصيد الخزنة وقت الحفظ", "متوسطة", DBCH,
     "المصروف بيجمع كل سطور حساب الخزنة من أول يوم وهي مقفولة: 8 ← 78 ← 147 مللي، وبيكبر مع البيانات.",
     "جدول أرصدة حسابات بيتحدّث جوه نفس عملية الترحيل، أو رصيد آخر سنة مقفولة + حركة السنة.", ""),
    ("الحفظ بتاريخ قديم", "متوسطة", SAFE,
     "4.4 ث لصنف عليه 6 آلاف حركة: كل حركة بتتعدّل في أمر لوحده (5,655 أمر).",
     "تعديل كل الحركات في أمر واحد.", ""),
    ("تقارير السندات والمصروفات", "منخفضة", SAFE,
     "2.8–7.6 ث على 5 سنين: بيجهّز كل السندات وبعدين يعرض 1000.",
     "تقطيع الصفحة الأول وبعدين حساب التخصيصات ليها بس.", ""),
    ("إعدادات PostgreSQL", "منخفضة", CONF,
     "work_mem = 4MB فبيفرز على الديسك في التقارير الكبيرة. (تصحيح: shared_buffers فعلياً 2GB مش 128MB زي ما كان مكتوب.)",
     "work_mem 32MB · effective_cache_size 10GB · random_page_cost 1.1. ملحوظة: السيرفر عليه قواعد تانية فالتغيير بيأثر عليها كمان.", ""),
]

CSS = """
*{box-sizing:border-box}
body{font-family:"Segoe UI",Tahoma,Arial,sans-serif;direction:rtl;margin:0;background:#f4f6f9;color:#1f2937;
 font-size:14px;line-height:1.7}
.wrap{max-width:1200px;margin:0 auto;padding:28px 24px 60px}
header{background:linear-gradient(135deg,#1e3a5f,#2f5d8a);color:#fff;border-radius:14px;padding:26px 30px;
 margin-bottom:22px}
header h1{margin:0 0 6px;font-size:26px}
header p{margin:0;opacity:.9}
h2{font-size:19px;color:#1e3a5f;border-right:5px solid #2f5d8a;padding-right:10px;margin:30px 0 12px}
.card{background:#fff;border-radius:12px;padding:18px 22px;box-shadow:0 1px 3px rgba(0,0,0,.07);margin-bottom:14px}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px}
.kpi{background:#fff;border-radius:12px;padding:14px 16px;box-shadow:0 1px 3px rgba(0,0,0,.07)}
.kpi .v{font-size:22px;font-weight:700;color:#1e3a5f}
.kpi .l{color:#6b7280;font-size:13px}
table{width:100%;border-collapse:collapse;background:#fff;font-size:13px}
th{background:#1e3a5f;color:#fff;padding:8px 6px;font-weight:600;position:sticky;top:0}
td{padding:7px 6px;border-bottom:1px solid #eef0f3;vertical-align:top}
tr:nth-child(even) td{background:#fafbfc}
tr.hot td{background:#fff5f5}
td.num{white-space:nowrap;text-align:center}
td.why{color:#4b5563;font-size:12.5px;max-width:420px}
.b{display:inline-block;padding:1px 10px;border-radius:20px;font-size:12px;font-weight:600;white-space:nowrap}
.b.ok{background:#e7f7ee;color:#137a3e}.b.mid{background:#fff6dd;color:#946200}.b.bad{background:#fde8e8;color:#b42318}
ul{margin:6px 0;padding-right:20px}
.note{background:#eef5ff;border:1px solid #cfe0ff;border-radius:10px;padding:12px 16px}
.warn{background:#fff8eb;border:1px solid #f5d9a6;border-radius:10px;padding:12px 16px}
.ok-box{background:#ecfdf3;border:1px solid #b7ebcb;border-radius:10px;padding:12px 16px}
.small{color:#6b7280;font-size:12.5px}
@media print{body{background:#fff}.card,.kpi{box-shadow:none;border:1px solid #ddd}th{position:static}
 header{-webkit-print-color-adjust:exact;print-color-adjust:exact}}
"""


def devices_rows() -> tuple[str, str]:
    """جدول الأجهزة: الأصلي مقابل الحل · وأصعب حالة."""
    def read(name):
        f = RESULTS / name
        return json.loads(f.read_text(encoding="utf-8")) if f.exists() else []

    def cell(r):
        if not r:
            return "<td class='num'>—</td>" * 3
        bad = f"<b style='color:#b42318'>{r['errors']}</b>" if r["errors"] else "0"
        return (f"<td class='num'>{fmt(r['avg'])}</td><td class='num'>{fmt(r['max'])}</td>"
                f"<td class='num'>{bad} من {r['saves'] + r['errors']}</td>")

    base, late = read("concurrency.json"), read("concurrency_late.json")
    hot = read("concurrency_hot_2.json") + read("concurrency_hot_5_20.json")
    hot_late = read("concurrency_hot_late.json")
    out = ""
    for r in base:
        if r["kind"] == "receipt":
            out += f"<tr><td>سند قبض على نفس الخزنة</td><td class='num'>{r['devices']}</td>{cell(r)}{cell(None)}</tr>"
    for title, old, new in (("فاتورة بيع — أصناف متنوعة", base, late), ("فاتورة بيع — نفس 3 أصناف وعميلين", hot, hot_late)):
        for r in old:
            if r["kind"] == "sale":
                n = next((x for x in new if x["devices"] == r["devices"]), None)
                out += f"<tr><td>{title}</td><td class='num'>{r['devices']}</td>{cell(r)}{cell(n)}</tr>"
    return out


def suggestions_md() -> str:
    out = ["# اقتراحات الإصلاح — من اختبار الأداء على مليون حركة (مش متنفّذة — مستنية موافقتك)", "",
           "> مفيش أي حاجة من دي اتعملت في البرنامج. اللي مكتوب «اتجرّب» اتجرّب على قاعدة الاختبار بس.", ""]
    for i, (t, pr, kind, why, fix, tried) in enumerate(SUGGESTIONS, 1):
        out += [f"## {i}. {t}", f"- **الأولوية:** {pr} · **النوع:** {kind}", f"- **المشكلة:** {why}", f"- **الحل:** {fix}"]
        if tried:
            out.append(f"- **التجربة:** {tried}")
        out.append("")
    return "\n".join(out)


def main() -> None:
    stages, _partial = load()
    table, tally = results_table(stages)
    c1, c2, c3 = (stages[n]["counts"] for n in (1, 2, 3))
    secs = {(r["kind"], r["name"]): r["secs"] for r in stages[3]["rows"]}
    by = {}
    for r in stages[3]["rows"]:
        k = "بحث وفتح مستند" if r["kind"] in ("بحث", "فتح مستند") else r["kind"]
        by.setdefault(k, {}).setdefault(r["verdict"], 0)
        by[k][r["verdict"]] += 1
    kinds = "".join(f"<tr><td>{E(k)}</td>" + "".join(f"<td class='num'>{v.get(x, 0) or '—'}</td>"
                    for x in ("سريع", "مقبول", "بطيء", "فشل")) + "</tr>" for k, v in by.items())

    def stage_row(label, c, took):
        return (f"<tr><td>{label}</td><td class='num'>{c['documents']:,}</td><td class='num'>{c['sales_invoices']:,}</td>"
                f"<td class='num'>{c['journal_lines']:,}</td><td class='num'>{c['stock_movements']:,}</td>"
                f"<td class='num'>{c['customers']:,}</td><td class='num'>{c['items']:,}</td>"
                f"<td class='num'>{c['db_size']}</td><td>{took}</td></tr>")

    stage_rows = (stage_row("المرحلة 1 — 10 آلاف", c1, "3.2 دقيقة") + stage_row("المرحلة 2 — 100 ألف", c2, "19.8 دقيقة")
                  + stage_row("المرحلة 3 — مليون", c3, "على كذا مرة — آخر 314 ألف في 55 دقيقة بعد تجربة الحل"))
    sugg = "".join(
        f"<tr><td>{i}</td><td><b>{E(t)}</b></td><td>{E(pr)}</td><td>{E(kind)}</td><td>{E(why)}</td><td>{E(fix)}"
        + (f"<br><b style='color:#137a3e'>{E(tried)}</b>" if tried else "") + "</td></tr>"
        for i, (t, pr, kind, why, fix, tried) in enumerate(SUGGESTIONS, 1))
    n_safe = sum(1 for x in SUGGESTIONS if x[2] == SAFE)

    doc = f"""<!DOCTYPE html>
<html lang="ar" dir="rtl"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>تقرير اختبار الأداء — A-H CODE</title>
<style>{CSS}</style></head><body><div class="wrap">
<header><h1>تقرير اختبار الأداء على مليون حركة</h1>
<p>برنامج A-H CODE (ITEC) · بيانات وهمية على قاعدة <b>erp_perf_test</b> · {dt.date.today():%Y-%m-%d}</p></header>

<div class="kpis">
 <div class="kpi"><div class="v">{c3['documents']:,}</div><div class="l">مستند وهمي ({c3['journal_lines']:,} سطر قيد)</div></div>
 <div class="kpi"><div class="v" style="color:#137a3e">{tally['سريع']}</div><div class="l">بند سريع من {sum(tally.values())} على المليون</div></div>
 <div class="kpi"><div class="v" style="color:#946200">{tally['مقبول']}</div><div class="l">بند مقبول</div></div>
 <div class="kpi"><div class="v" style="color:#b42318">{tally['بطيء']}</div><div class="l">بند بطيء</div></div>
 <div class="kpi"><div class="v" style="color:#b42318">{tally['فشل']}</div><div class="l">تقارير فشلت (عدّت 30 ثانية)</div></div>
</div>

<h2>1. الخلاصة</h2>
<div class="card"><ul>
<li><b>الشغل اليومي مستحمل المليون:</b> البحث وفتح الفواتير كلهم سريعين (أبطأ بحث ربع ثانية)، وحفظ وترحيل فاتورة البيع
 {fmt(secs[("حفظ", "حفظ وترحيل فاتورة بيع (اليوم)")])} والمصروف {fmt(secs[("حفظ", "حفظ وترحيل مصروف (اليوم)")])}.</li>
<li><b>المشكلة في تقارير «الكل» على فترة طويلة:</b> {tally['فشل']} تقارير بتفشل على 5 سنين — دفتر الأستاذ لكل الحسابات،
 والمبيعات (عادي وبالبحث)، والتدفقات النقدية. ومطابقة حسابات الرقابة وميزان المراجعة والأصناف الراكدة بياخدوا 25–38 ث.</li>
<li><b>الأجهزة المتعددة — أهم نتيجة:</b> لو جهازين أو أكتر رحّلوا فواتير بيع <b>بنفس الأصناف في نفس اللحظة</b>، البرنامج
 ممكن يرفض واحدة منهم بخطأ. بجهازين بس ماحصلش في 20 فاتورة، ومع أصناف متنوعة اترفض 6 من 360، وفي أصعب حالة (20 جهاز على نفس 3 أصناف) اترفضت
 198 من 200. البيانات بتفضل سليمة — الترحيل المرفوض بيترجع كله ومابيسيبش حاجة ناقصة، والمستخدم بيعيد المحاولة.</li>
<li><b>اتجرّب حل للمشكلتين (الطابور والرفض) على قاعدة الاختبار:</b> الرفض بقى صفر، وسرعة 20 جهاز من 10.7 لـ 81.6 فاتورة/ث.
 ماتنقلش للبرنامج.</li>
<li><b>الوضع الحالي عندك مطمّن:</b> قاعدتك الحقيقية فيها حوالي 5 آلاف قيد، وعند 10 آلاف حركة كل الـ 142 بند كانوا سريعين.
 البطء بيبدأ يبان بعد 100 ألف حركة — فالتقارير تتصلّح على مهل، لكن رفض الفواتير ممكن يحصل بأي حجم بيانات، فالأفضل يتصلّح الأول.</li>
</ul>
<table><thead><tr><th>على المليون</th><th>سريع</th><th>مقبول</th><th>بطيء</th><th>فشل</th></tr></thead><tbody>{kinds}</tbody></table>
</div>

<h2>2. الأجهزة المتعددة (1 · 5 · 10 · 20 جهاز في نفس اللحظة)</h2>
<div class="card" style="padding:0;overflow:auto"><table>
<thead><tr><th rowspan="2">الاختبار</th><th rowspan="2">الأجهزة</th><th colspan="3">البرنامج زي ما هو</th><th colspan="3">بعد تجربة الحل</th></tr>
<tr><th>المتوسط</th><th>أبطأ مرة</th><th>اترفض</th><th>المتوسط</th><th>أبطأ مرة</th><th>اترفض</th></tr></thead>
<tbody>{devices_rows()}</tbody></table></div>
<div class="note small"><ul>
<li>كل جهاز بيرحّل 10 مستندات ورا بعض من غير أي وقفة — يعني ضغط أعلى بكتير من موظفين حقيقيين.</li>
<li>الأجهزة هنا 20 برنامج على نفس الكمبيوتر، فالقياس <b>مش شامل تأخير الشبكة</b>. على الشبكة الحقيقية الأوقات هتزيد شوية.</li>
<li>فواتير الاختبار ده على أكتر الأصناف كمية، فالترحيل فيها أبطأ من الفاتورة العادية.</li>
<li>لما كل الأجهزة على نفس الأصناف، الحل بيشيل الرفض لكن الطابور بيفضل (20 جهاز: متوسط 2.3 ث) — طبيعي لأن رصيد الصنف لازم
 يتحسب واحد ورا التاني.</li>
<li>سندات القبض على خزنة واحدة: مفيش رفض، بس الانتظار بيزيد مع الأجهزة (أبطأ مرة 3.8 ث عند 20 جهاز). ماتجرّبش ليها حل.</li>
</ul></div>

<h2>3. اقتراحات الإصلاح (مش متنفّذة — مستنية موافقتك)</h2>
<div class="note small">«آمن» = تعديل في كود البرنامج بس من غير تغيير في هيكل القاعدة، والنتيجة لازم تطلع نفس الأرقام بالظبط ({n_safe} بنود).
اللي مكتوب بالأخضر اتجرّب على قاعدة الاختبار، والباقي لسه اقتراح ماتقاسش أثره.</div>
<div class="card" style="padding:0;overflow:auto"><table><thead><tr><th>#</th><th>البند</th><th>الأولوية</th><th>النوع</th>
<th>المشكلة</th><th>الحل المقترح</th></tr></thead><tbody>{sugg}</tbody></table></div>

<h2>4. النتائج بالتفصيل</h2>
<div class="note small">الحكم على وقت المليون: فتح شاشة سريع أقل من 1 ث · مقبول أقل من 3 ث — البحث والحفظ سريع أقل من 0.5 ث · مقبول أقل من
1.5 ث — التقارير سريع أقل من 2 ث · مقبول أقل من 5 ث — غير كده بطيء. «الزيادة» = الوقت عند المليون ÷ الوقت عند 10 آلاف.
برنامجك كان مفتوح على نفس الجهاز وقت القياس، فالأرقام ممكن تفرق شوية.</div>
<div class="card" style="padding:0;overflow:auto">{table}</div>

<h2>5. اللي اتعمل</h2>
<div class="card">
<p>عملاء وموردين وأصناف كهربا و3 مخازن، وفواتير ومرتجعات وسندات ومصروفات وتحويلات <b>متوزعة على 5 سنين (2022–2026)</b>. كل مستند
اتحفظ واترحّل <b>بخدمات البرنامج نفسها</b>، فالقيود وحركات المخزن والتكلفة وسجل التعديلات طالعين زي البرنامج. آخر 314 ألف مستند
اترحّلوا بتجربة الحل (رقم الفاتورة آخر خطوة) بعد ما اتأكدنا إنها بتكتب نفس البيانات.</p>
<table><thead><tr><th>المرحلة</th><th>المستندات</th><th>فواتير البيع</th><th>سطور القيود</th><th>حركات المخزن</th>
<th>العملاء</th><th>الأصناف</th><th>حجم القاعدة</th><th>وقت التوليد</th></tr></thead><tbody>{stage_rows}</tbody></table>
<p class="small"><b>فحص السلامة على المليون وبعد اختبار الأجهزة ✅:</b> كل القيود متوازنة · مفيش فاتورة من غير قيد أو حركة مخزن · مفيش رصيد
بالسالب · رصيد كل مخزن = مجموع حركاته · أرقام فواتير البيع متسلسلة في الخمس سنين من غير نقص ولا تكرار.</p>
</div>

<h2>6. القواعد اللي اتلتزم بيها</h2>
<div class="ok-box"><ul>
<li>قاعدة الشغل <b>DBITEC ماتلمستش</b> — كل الشغل على erp_perf_test، والسكريبتات بترفض أي قاعدة تانية.</li>
<li><b>مفيش أي تعديل في كود البرنامج</b>، ومفيش commit ولا push.</li>
<li>القياس الأساسي كله على <b>البرنامج زي ما هو</b>. تجربة الحل كانت في فولدر الاختبار، ودالتين الحماية في قاعدة الاختبار رجعوا لأصلهم.</li>
<li>قاعدة الاختبار موجودة ومش هتتمسح غير لما تقول.</li>
</ul></div>
</div></body></html>"""
    OUT.write_text(doc, encoding="utf-8")
    (RESULTS / "suggestions.md").write_text(suggestions_md(), encoding="utf-8")
    print(f"اتكتب {OUT}")


if __name__ == "__main__":
    main()
