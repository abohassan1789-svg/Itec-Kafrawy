"""كشف الإهلاك بالفئات والأصول ثم مراجعة الأصول المباعة والمستبعدة."""
from concurrent.futures import CancelledError

from app.printing.arial import FONTS, LEFT, RIGHT, WIDTH, grid, register, text, wrap
from app.printing.batches import tracked
from app.printing.header import CompanyLogo
from app.printing.landscape import (
    BOTTOM, CARRY_BG, END_BG, GREEN, INK, LINE, STOCK, TABLE_TOP, WHITE, ZEBRA, Column, cards, frame, table_head,
)
from app.printing.reports import H, box, render_report
from app.services.depreciation_report_service import AMOUNTS, disposal_summary

WEIGHTS = dict(description=26, state=8, method=10, end_cost=12, before=12, charge=11, removed=11,
               accum=12, book=12, exit_date=12, doc=13, cost=12, count=9)
LABELS = dict(state="الحالة", exit_date="تاريخ الخروج", doc="المستند", cost="تكلفة الأصل",
              count="عدد الأصول", description="الفئة", end_cost="تكلفة آخر الفترة", before="مجمّع أول الفترة",
              charge="إهلاك الفترة", removed="مجمّع المستبعد", accum="مجمّع آخر الفترة", book="القيمة الدفترية")
AMBER = "#904C21"
FLOOR = H - BOTTOM


def money(n):
    return f"{n:,.2f}"


class _Report:
    def __init__(self, pdf, result, audit, logo, columns, scope, demo, cancelled):
        self.pdf, self.r, self.audit, self.logo = pdf, result, audit, logo
        self.scope, self.demo, self.cancelled = scope, demo, cancelled
        self.labels = {**LABELS, **dict(columns)}
        self.selected = [k for k, _ in columns]
        self.y = 0

    def page(self, summary=False):
        if self.y:
            self.pdf.showPage()
        r = self.r
        frame(self.pdf, self.logo, self.pdf.getPageNumber()-1, title="تقرير الإهلاك", demo=self.demo,
              period=f"من  {r['first']:%d/%m/%Y}   إلى  {r['last']:%d/%m/%Y}",
              side=("ملخص الاستبعادات" if summary else "حسب الفئة والأصل", "القيم بالجنيه المصري"),
              scope=self.scope + "  •  المستندات المرحّلة فقط", status=f"{len(r['rows']):,} أصل خلال الفترة")
        self.y = H - TABLE_TOP

    def head(self, keys, section=""):
        self.keys = keys
        scale = WIDTH / sum(WEIGHTS[k] for k in keys)
        self.widths = [WEIGHTS[k]*scale for k in keys]
        if section:
            text(self.pdf, RIGHT, self.y-12, section, 12, STOCK, True)
            self.y -= 19
        heads = []
        for k, w in zip(keys, self.widths):
            title = self.labels[k]
            if section and k == "description":
                title = "الأصل" if "doc" in keys else "الفئة"
            color = GREEN if k == "book" else AMBER if k == "removed" and "doc" in keys else STOCK
            heads.append(Column(w, title, bg=color))
        self.y = table_head(self.pdf, self.y, heads, 26, 0, LINE)

    def row(self, record, lines, shade, *, bold=False, merge=1, height=21):
        y, x = self.y, RIGHT
        widths = [sum(self.widths[:merge]), *self.widths[merge:]]
        box(self.pdf, LEFT, y, WIDTH, height, shade)
        for j, (key, width) in enumerate(zip(["description", *self.keys[merge:]], widths)):
            if not j:
                for n, line in enumerate(lines):
                    text(self.pdf, x-5, y-(height-len(lines)*12)/2-9-n*12, line, 10, STOCK if bold else INK,
                         bold, max_width=width-10, prepared=True)
            else:
                value = record.get(key)
                color = GREEN if shade == END_BG or key == "book" else STOCK if bold else INK
                if key == "state" and record.get("exit_date"):
                    color = AMBER
                if key == "book" and not bold:
                    box(self.pdf, x-width, y, width, height, END_BG)
                if value is not None:
                    if key in AMOUNTS or key == "cost":
                        value = money(value)
                    elif key == "exit_date":
                        value = value.strftime("%d/%m/%Y")
                    elif key == "state":
                        value = value or "قائم"
                    text(self.pdf, x-width/2, y-height/2-3.4, str(value), 9.6, color,
                         bold or key == "book", "center", width-6)
            x -= width
        grid(self.pdf, y, height, widths, GREEN if shade == END_BG else LINE)
        self.y -= height

    def band(self, label, record, shade=END_BG, merge=1):
        lines = wrap(label, sum(self.widths[:merge])-10, 10, True)
        self.row(record, lines, shade, bold=True, merge=merge, height=max(22, 12*len(lines)+7))

    def strip(self, labels):
        self.y -= 8
        box(self.pdf, LEFT, self.y, WIDTH, 27, END_BG)
        width = WIDTH/len(labels)
        for i, label in enumerate(labels):
            text(self.pdf, RIGHT-(i+.5)*width, self.y-17, label, 10.5, GREEN, True, "center", width-10)
        self.y -= 27

    def body(self, rows, keys, section="", group=None, reserve=0):
        # Keep a category with its first asset, and leave room for the last total.
        merge = next((i for i, k in enumerate(keys) if k in AMOUNTS), len(keys))
        for index, r in enumerate(tracked(rows)):
            if self.cancelled and self.cancelled():
                raise CancelledError
            lines = wrap(r["description"], self.widths[0]-10, 10)
            tail = reserve if index == len(rows)-1 else 0
            for start in range(0, len(lines), 18):
                chunk = lines[start:start+18]
                height = max(21, len(chunk)*12+7)
                first = index == 0 and not start
                label = group["description"] if group else ""
                group_height = 0
                if first and group:
                    label += f"   •   عدد الأصول {len(rows):,}"
                    group_height = max(22, 12*len(wrap(label, sum(self.widths[:merge])-10, 10, True))+7)
                if self.y-height-tail-group_height < FLOOR:
                    self.page(bool(section))
                    self.head(keys, section)
                    if group and not first:
                        self.band(label+"  •  تكملة", {}, CARRY_BG, len(keys))
                if first and group:
                    self.band(label, group, CARRY_BG, merge)
                self.row({} if start else r, chunk, ZEBRA if index % 2 else WHITE, height=height)

    def main(self):
        self.page()
        t = self.r["totals"]
        self.y = H - cards(self.pdf, TABLE_TOP, [
            (label, [money(t[key])], GREEN if key == "book" else STOCK, END_BG if key == "book" else WHITE)
            for key, label in (("end_cost", "تكلفة آخر الفترة"), ("charge", "إهلاك الفترة"),
                               ("accum", "مجمّع آخر الفترة"), ("book", "القيمة الدفترية"))])
        keys = ["description", "state", *self.selected[1:]]
        self.head(keys)
        if not self.r["rows"]:
            self.band("لا توجد أصول مطابقة للاختيارات", {}, ZEBRA, len(keys))
            return
        groups = self.r["groups"]
        for i, group in enumerate(groups):
            self.body(group["rows"], keys, group=group, reserve=59 if i == len(groups)-1 else 0)
        merge = next((i for i, k in enumerate(keys) if k in AMOUNTS), len(keys))
        self.band("إجمالي كل الفئات", t, merge=merge)
        labels = [f"تكلفة آخر الفترة  {money(t['end_cost'])}", f"يخصم المجمّع  {money(t['accum'])}",
                  f"القيمة الدفترية  {money(t['book'])}"]
        if not self.audit["exits"]:
            labels.append("لا توجد استبعادات")
        self.strip(labels)

    def panel(self, x, title, rows):
        width = (WIDTH-12)/2
        box(self.pdf, x, self.y, width, 107, ZEBRA)
        box(self.pdf, x, self.y, width, 2, STOCK)
        text(self.pdf, x+width-10, self.y-19, title, 12, STOCK, True)
        for i, (label, value) in enumerate(rows):
            y = self.y-38-i*19
            color = GREEN if i == 3 else INK
            text(self.pdf, x+width-10, y, label, 10, color, True)
            text(self.pdf, x+10, y, money(value), 10, color, True, "left", width*.4)

    def summary(self):
        self.page(True)
        t, a = self.r["totals"], self.audit
        self.panel(LEFT+(WIDTH+12)/2, "حركة مجمّع الإهلاك", [
            ("مجمّع أول الفترة", t["before"]), ("يضاف إهلاك الفترة", t["charge"]),
            ("يخصم مجمّع الأصول الخارجة", t["removed"]), ("مجمّع آخر الفترة", t["accum"])])
        self.panel(LEFT, "القيمة الدفترية للأصول القائمة", [
            ("تكلفة الأصول قبل الاستبعادات", a["cost"]), ("تخصم تكلفة الأصول الخارجة", a["out"]["cost"]),
            ("يخصم مجمّع آخر الفترة", t["accum"]), ("القيمة الدفترية آخر الفترة", t["book"])])
        self.y -= 118
        keys = ["description", "state", "exit_date", "doc", "cost", "before", "charge", "removed"]
        title = "الأصول المباعة والمستبعدة خلال الفترة"
        self.head(keys, title)
        self.body(a["exits"], keys, title, reserve=24 if a["active"] else 70)
        self.band("إجمالي الأصول الخارجة", a["out"], "#FFF2E5", 4)
        self.y -= 10
        if a["active"]:
            if self.y-130 < FLOOR:
                self.page(True)
            keys = ["description", "count", "end_cost", "before", "charge", "accum", "book"]
            title = "الأصول القائمة في نهاية الفترة"
            self.head(keys, title)
            self.body(a["active"], keys, title, reserve=59)
            self.band("إجمالي القائم", a["kept"])
        self.strip([f"إهلاك القائم  {money(a['kept']['charge'])}", f"إهلاك الخارج  {money(a['out']['charge'])}",
                    f"إجمالي إهلاك الفترة  {money(t['charge'])}"])


def depreciation_pdf(result, company, shown_columns, *, scope, demo=False, first_page=None, cancelled=None):
    register()
    logo = CompanyLogo(company)
    audit = disposal_summary(result)

    def draw(pdf):
        report = _Report(pdf, result, audit, logo, shown_columns, scope, demo, cancelled)
        report.main()
        if audit["exits"]:
            report.summary()

    count = len(result["rows"]) + len(audit["exits"]) + (len(audit["active"]) if audit["exits"] else 0)
    return render_report(draw, count, first_page=first_page, cancelled=cancelled, initial_font=FONTS[0])
