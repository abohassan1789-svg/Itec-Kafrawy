"""يجمّع نتايج القياس (bench_stage*.json) في جدول واحد: results/report.md

    py -3.11 perf_tests/make_report.py
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
RESULTS = HERE / "results"
STAGE_LABEL = {1: "10 آلاف", 2: "100 ألف", 3: "مليون"}

# السبب المحتمل بعد قراءة خطة التنفيذ (EXPLAIN ANALYZE) لكل بند بطيء أو مقبول
AVG = ("بيدوّر على آخر متوسط تكلفة لكل صنف بقراية وترتيب كل حركات المخزن من أول يوم (2 مليون حركة — DISTINCT ON) — "
       "مع إن فيه جدول تكلفة جاهز (inv.item_costs)")
BILLS = ("بيجمع سطور كل فواتير البيع الآجلة من أول يوم (1.2 مليون سطر) عشان المتبقي — حتى الفواتير المسددة من سنين")
CUST_ALL = ("رصيد متراكم (Window) لحركات كل العملاء: 603 ألف سطر مربوطين بجدول القيود كله + فرز على الديسك "
            "(الشاشة بتفتح على «الكل»)")
VOUCH = "بيجهّز كل سندات الفترة بتخصيصاتها وبعدين يعرض أول 1000 بس (count(*) OVER) — والإجماليات بتعيد نفس الشغل"
CAUSES = {
    "دفتر الأستاذ (كل الحسابات) — 5 سنين":
        "بيحسب الرصيد المتراكم (Window) لكل سطور القيود في الفترة (3.5 مليون) وبعدين يعرض صفحة 1000 بس · بحث عن نوع "
        "المستند واسم الطرف سطر بسطر · فرز على الديسك",
    "تقرير المبيعات — 5 سنين":
        "بيقرا كل سطور البيع في الفترة (1.2 مليون) ويربطها بحركات المخزن عشان التكلفة · والإجماليات بتعيد نفس الشغل مرة تانية",
    "تقرير المبيعات — 5 سنين بحث «كابل»":
        "نفس تقرير المبيعات + البحث بيتعمل بعد تجميع كل السطور (مفيش فهرس نصي على الاسم)",
    "تقرير المشتريات — 5 سنين": "نفس سبب تقرير المبيعات: 647 ألف سطر بيتقروا مرتين (الصفحة والإجماليات)",
    "purchases_report": "نفس تقرير المشتريات على آخر شهرين",
    "sales_report": "نفس تقرير المبيعات على آخر شهرين (قراية جدول حركات المخزن كله عشان التكلفة)",
    "التدفقات النقدية — 5 سنين": "استعلام فرعي بيتنفذ لكل سطر نقدية + جدول الحسابات بيتقري من الأول لكل سطر · فرز على الديسك",
    "cash_flow": "نفس سبب «التدفقات النقدية» على السنة الحالية بس (90 ألف سطر)",
    "مطابقة حسابات الرقابة":
        "بيسحب كل سطور حسابات الرقابة من أول يوم للبرنامج ويقارن في Python · وبيدوّر على متوسط التكلفة في كل حركات المخزن",
    "control_reconciliation": "نفس «مطابقة حسابات الرقابة» (الشاشة بتشغّل التقرير أوتوماتيك وهي بتفتح)",
    "ميزان المراجعة (تقرير) — 5 سنين":
        "شرط ربط العملاء (IS NOT DISTINCT FROM) بيخلّي القاعدة تقارن كل عميل بكل عميل: 99 مليون مقارنة لـ 10 آلاف عميل. "
        "اتجرّب تعديل سطر واحد (قراءة بس): من 18 ث لحوالي 1 ث بنفس النتيجة",
    "trial_balance_report": "نفس «ميزان المراجعة (تقرير)»: 99 مليون مقارنة بسبب شرط الربط — حله سطر واحد",
    "trial_balance": "بيجمع كل سطور القيود من أول يوم (3.5 مليون) — طبيعي للحجم ده",
    "balance_sheet": "بيجمع كل سطور القيود من أول يوم (3.5 مليون) — طبيعي للحجم ده",
    "equity_statement": "بيقرا ويرتّب مليون سطر قيد عشان حسابات الأرباح والشركاء + فرز على الديسك",
    "كشف حساب كل العملاء — 5 سنين": CUST_ALL,
    "customer_statement": CUST_ALL,
    "customer_statement_detail": CUST_ALL,
    "كشف حساب كل الموردين — 5 سنين": "رصيد متراكم (Window) لحركات كل الموردين (266 ألف سطر) + فرز على الديسك",
    "supplier_statement": "نفس كشف كل الموردين على الفترة الافتراضية (الشاشة بتفتح على «الكل»)",
    "supplier_statement_detail": "نفس كشف كل الموردين على الفترة الافتراضية (الشاشة بتفتح على «الكل»)",
    "treasury_statement": "بيجمع كل حركات الخزن من أول يوم عشان رصيد أول المدة + رسم 1000 صف في الجدول",
    "bank_statement": "بيجمع كل حركات البنوك من أول يوم عشان رصيد أول المدة + فرز على الديسك",
    "الأصناف الراكدة": "بيقرا كل حركات المخزن من أول يوم (2 مليون) ويعمل Window + فرز على الديسك عشان آخر حركة لكل صنف",
    "stagnant_items": "نفس «الأصناف الراكدة» (بتشتغل أوتوماتيك وهي بتفتح)",
    "تقييم المخزون": AVG, "stock_valuation": AVG,
    "أرصدة مخزن (الرئيسي) — كل الأصناف": AVG, "warehouse_balances": AVG,
    "item_movement": "بتفتح على ملخص كل الأصناف فبتقرا كل حركات المخزن (2 مليون) — لكن حركة صنف واحد 25 مللي بس",
    "أرصدة الأصناف في كل المخازن": "بيجمع كل حركات المخزن من أول يوم (2 مليون) بدل جدول الأرصدة الجاهز (inv.stock_balances)",
    "item_warehouse_balances": "بيجمع كل حركات المخزن من أول يوم (2 مليون) بدل جدول الأرصدة الجاهز (inv.stock_balances)",
    "warehouse_report": "بيجمع كل حركات المخزن (2 مليون) + فرز على الديسك",
    "تقرير المخزن (إجماليات الحركة) — 5 سنين": "بيجمع كل حركات المخزن (2 مليون) + فرز على الديسك",
    "أعمار الديون (العملاء)": BILLS, "debt_aging": BILLS,
    "أعمار الديون (الموردين)": "نفس الفكرة على فواتير الشراء: 647 ألف سطر من أول يوم",
    "ملخص اليوم": "جواه أعمار الديون: " + BILLS, "daily_summary": "جواه أعمار الديون: " + BILLS,
    "تقرير سندات القبض — 5 سنين": VOUCH, "تقرير سندات الصرف — 5 سنين": VOUCH, "تقرير المصروفات — 5 سنين": VOUCH,
    "general_ledger": "بيفتح على كل الحسابات في الفترة الافتراضية (نفس استعلام دفتر الأستاذ التقيل)",
    "opening_stock": "الاستعلامات سريعة — الوقت في تجهيز 14,901 صنف في الواجهة",
    "purchase_returns": "الاستعلامات سريعة (78 استعلام) — الوقت في تجهيز قوايم 14,901 صنف في الواجهة",
    "projects": "الاستعلامات سريعة — الوقت في تجهيز قايمة 10 آلاف عميل في الواجهة",
    "cost_differences": "بيقارن حركات المخزن بقيود المخزون من أول يوم",
    "year_closing": "فحوصات قبل الإقفال على كل حركات السنة (36 استعلام)",
    "فاتورة بيع بتاريخ قديم (2022) لأكتر صنف حركة":
        "إعادة حساب تكلفة كل حركات الصنف اللي بعد التاريخ: UPDATE لكل حركة لوحدها (5655 استعلام لـ 6002 حركة)",
}


def titles() -> dict[str, str]:
    try:
        text = (HERE.parent / "app" / "services" / "permission_registry.py").read_text(encoding="utf-8")
        return dict(re.findall(r'Target\("([a-z_]+)", "([^"]+)"', text))
    except OSError:
        return {}


def cause(row: dict) -> str:
    """السبب المحتمل من القياس نفسه (وقت SQL مقابل الإجمالي · خطة التنفيذ · عدد الاستعلامات)."""
    if row.get("error"):
        why = "عدّى حد الـ 30 ثانية والبرنامج لغاه" if "QueryCanceled" in row["error"] else row["error"][:120]
        return f"فشل ({why}) — {CAUSES.get(row['name'], '')}"
    if row["verdict"] == "سريع":
        return ""
    if row["name"] in CAUSES:
        return CAUSES[row["name"]]
    secs, sql = row.get("secs") or 0, row.get("sql_secs")
    out = []
    if sql is not None and secs and sql < 0.4 * secs:
        out.append(f"معظم الوقت في البرنامج/رسم الجدول مش في القاعدة (SQL {sql:.2f}ث من {secs:.2f}ث)")
    if (row.get("n_queries") or 0) > 60:
        out.append(f"عدد استعلامات كبير ({row['n_queries']}) — احتمال N+1")
    ex = row.get("explain") or {}
    for s in ex.get("seq_scans", [])[:2]:
        out.append(f"Seq Scan على {s['rel']} ({s['rows']:,} صف) — مفيش فهرس مناسب للفلتر")
    for d in ex.get("disk_sorts", [])[:1]:
        out.append("فرز على الديسك (الذاكرة work_mem مش كفاية)")
    heavy = (ex.get("heavy") or [None])[0]
    if heavy and not ex.get("seq_scans"):
        rel = f" على {heavy['rel']}" if heavy.get("rel") else ""
        out.append(f"أتقل خطوة: {heavy['type']}{rel} ({heavy['rows']:,} صف · {heavy['own_ms']:,} مللي)")
    if not out and row.get("top_sql"):
        out.append("استعلام تقيل: " + row["top_sql"][0]["sql"][:80] + "…")
    return " · ".join(out)


def main() -> None:
    names = titles()
    stages = {}
    for f in sorted(RESULTS.glob("bench_stage*.json")):
        d = json.loads(f.read_text(encoding="utf-8"))
        stages[int(d["stage"])] = d
    if not stages:
        sys.exit("مفيش نتايج.")
    order = sorted(stages)
    last = order[-1]
    keys: list[tuple[str, str]] = []
    data: dict[tuple[str, str], dict[int, dict]] = {}
    for st in order:
        for r in stages[st]["rows"]:
            k = (r["kind"], r["name"])
            if k not in data:
                keys.append(k)
                data[k] = {}
            data[k][st] = r

    lines = ["# تقرير اختبار الأداء — قاعدة erp_perf_test (بيانات وهمية)", ""]
    lines.append("| المرحلة | المستندات | سطور القيود | حركات المخزن | العملاء | الأصناف | حجم القاعدة |")
    lines.append("|---|---|---|---|---|---|---|")
    for st in order:
        c = stages[st]["counts"]
        lines.append(f"| {STAGE_LABEL.get(st, st)} | {c['documents']:,} | {c['journal_lines']:,} | "
                     f"{c['stock_movements']:,} | {c['customers']:,} | {c['items']:,} | {c['db_size']} |")
    lines += ["", "الحكم: فتح شاشة سريع < 1ث · مقبول < 3ث · بحث / حفظ سريع < 0.5ث · مقبول < 1.5ث · "
              "تقرير سريع < 2ث · مقبول < 5ث · غير كده بطيء.", ""]
    head = "| النوع | الشاشة / التقرير | عدد السجلات | " + " | ".join(
        f"الوقت ({STAGE_LABEL.get(s, s)})" for s in order) + " | الحكم | السبب المحتمل لو بطيء |"
    lines += [head, "|" + "---|" * (5 + len(order))]
    rank = {"فشل": 0, "بطيء": 1, "مقبول": 2, "سريع": 3}
    keys.sort(key=lambda k: (rank.get(data[k].get(last, {}).get("verdict", "سريع"), 3),
                             -(data[k].get(last, {}).get("secs") or 0)))
    for k in keys:
        per = data[k]
        r = per.get(last) or per[max(per)]
        name = names.get(k[1], k[1]) if k[0] == "فتح شاشة" else k[1]
        recs = r.get("records")
        times = " | ".join(f"{per[s]['secs']:.3f}ث" if s in per and per[s].get("secs") is not None
                           else ("فشل" if s in per else "—") for s in order)
        mark = {"سريع": "🟢 سريع", "مقبول": "🟡 مقبول", "بطيء": "🔴 بطيء", "فشل": "⛔ فشل"}[r["verdict"]]
        lines.append(f"| {k[0]} | {name} | {recs if recs is not None else ''} | {times} | {mark} | {cause(r)} |")
    out = RESULTS / "report.md"
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"اتكتب {out}")


if __name__ == "__main__":
    main()
