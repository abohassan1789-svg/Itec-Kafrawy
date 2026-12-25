"""ملخص اليوم، نموذج ٥. مؤشرات على اليمين وتفاصيل المصادر المسموح بعرضها فقط."""
from concurrent.futures import CancelledError
from functools import lru_cache

from app.printing.arial import FONTS, LEFT, RIGHT, register, text, wrap
from app.printing.batches import tracked
from app.printing.header import CompanyLogo
from app.printing.landscape import (
    BOTTOM, CARRY_BG, END_BG, GREEN, INK, LINE, MUTED, PALE_RED, RED, STOCK, TABLE_TOP, WHITE, ZEBRA, frame,
)
from app.printing.reports import H, box, render_report
from app.services.daily_summary_service import TITLES

FLOOR = H - BOTTOM
CARD_WIDTH = 158
WEIGHTS = dict(holder=21, code=11, opening=15, received=15, paid=14, balance=16,
               party=7, due_date=13,
               party_name=28, direction_name=11, due_text=19, amount=19)
PARTIES = {"customer": "عميل", "supplier": "مورد"}
MONEY = {"opening", "received", "paid", "balance", "amount"}


def money(n):
    return f"{n:,.2f}"


def signed(n):
    # Keep the minus sign with the digits in mixed Arabic/number labels.
    return "\u200e" + money(n)


def sides_text(sides, money=money):
    """«عليهم (العدد) المبلغ» و«لهم (العدد) المبلغ»."""
    return [f"{s['title']} ({s['count']:,})   {money(s['amount'])}" for s in sides]


def _cards(r):
    if r["allowed"] & {"treasury", "bank"}:
        yield "إجمالي السيولة", r["liquidity"], "صافي الحركة   " + signed(r["change"]), WHITE, STOCK
    for k in ("treasury", "bank", "customer", "supplier", "in", "out"):
        if k not in r["totals"]:
            continue
        title = TITLES[k]
        if k in r["sides"]:
            note = "\n".join(sides_text(r["sides"][k]))
        elif k in ("in", "out"):
            title = "شيكات واردة" if k == "in" else "شيكات صادرة"
            note = f"عدد الشيكات {len(r['rows'][k]):,}"
        else:
            note = f"عدد الحسابات {len(r['rows'][k]):,}"
        color, bg = (RED, PALE_RED) if k in ("supplier", "out") else (
            (GREEN, END_BG) if k in ("treasury", "in") else (STOCK, CARRY_BG))
        yield title, r["totals"][k], note, color, bg


class _Report:
    def __init__(self, pdf, logo, result, demo, cancelled):
        self.pdf, self.logo, self.r, self.demo, self.cancelled = pdf, logo, result, demo, cancelled
        self.wrap_name = lru_cache(maxsize=16384)(lambda name, width: wrap(name, width, 10))
        self.right = RIGHT - CARD_WIDTH - 13
        self.directions = [k for k in ("in", "out") if k in result["allowed"]]

    def sidebar(self):
        y = H - TABLE_TOP
        for label, amount, note, color, bg in _cards(self.r):
            notes = note.split("\n")
            height = 44 + 12*len(notes)
            box(self.pdf, RIGHT-CARD_WIDTH, y, CARD_WIDTH, height, bg)
            box(self.pdf, RIGHT-3, y, 3, height, GREEN if color == WHITE else color)
            lines = [(label, 14, 10, color), (money(amount), 33, 15, color)]
            lines += [(s, 48+12*i, 9.5, WHITE if color == WHITE else MUTED) for i, s in enumerate(notes)]
            for s, offset, size, ink in lines:
                text(self.pdf, RIGHT-10, y-offset, s, size, ink, True, max_width=CARD_WIDTH-17)
            y -= height+6

    def page(self, first=False):
        if not first:
            self.pdf.showPage()
        r = self.r
        status = "الشيكات المفتوحة حتى " + f"{r['until']:%d/%m/%Y}" if self.directions else ""
        if len(self.directions) == 1:
            status += "  •  " + TITLES[self.directions[0]] + " فقط"
        frame(self.pdf, self.logo, self.pdf.getPageNumber()-1, title="ملخص اليوم", demo=self.demo,
              period=f"{r['day']:%d/%m/%Y}   •   آخر تحديث {r['updated']:%H:%M:%S}",
              side=("لوحة المؤشرات", "المبالغ بالجنيه المصري"), status=status,
              scope="حسب صلاحيات العرض  •  القيود المرحّلة حتى اليوم",
              note="الشيكات المفتوحة غير داخلة في السيولة" if self.directions else "")
        self.y = H - TABLE_TOP
        self.sidebar()

    def grid(self, height, shade, merged=False):
        pdf, y = self.pdf, self.y
        width = self.right-LEFT
        if shade != WHITE:
            box(pdf, LEFT, y, width, height, shade)
        pdf.setLineWidth(.65)
        pdf.setStrokeColor(LINE)
        pdf.rect(LEFT, y-height, width, height, fill=0, stroke=1)
        if not merged:
            pdf.lines([(x, y, x, y-height) for x in self.edges[:-1]])
        self.y -= height
        return y-height/2-3.4

    def head(self, continuation=False):
        title = self.title + ("  •  تكملة" if continuation else "")
        text(self.pdf, self.right, self.y-12, title, 11.5, GREEN, True)
        text(self.pdf, LEFT, self.y-12, self.note, 10, STOCK, True, "left", (self.right-LEFT)*.55)
        self.y -= 18
        base = self.grid(21, STOCK)
        for (_, label), x, w in zip(self.cols, self.edges, self.widths):
            text(self.pdf, x+w/2, base, label, 9.6, WHITE, True, "center", w-5)

    def strip(self, label, values, shade=CARRY_BG):
        base = self.grid(19, shade, True)
        text(self.pdf, self.right-5, base, label, 10, STOCK, True, max_width=180)
        if values:
            step = (self.right-LEFT-185)/len(values)
            for i, value in enumerate(values):
                text(self.pdf, LEFT+(i+.5)*step, base, value, 10, STOCK, True, "center", step-6)

    def carry(self, title):
        labels = {"accounts": "الرصيد", "customer": "عملاء", "supplier": "موردون", "in": "وارد", "out": "صادر"}
        self.strip(title, [labels[k]+"  "+signed(v) for k, v in self.running.items()])

    def row(self, record, lines, height, shade, total=False):
        y = self.y
        base = self.grid(height, shade)
        name_x = self.edges[self.name_index]+self.widths[self.name_index]
        for j, line in enumerate(lines):
            text(self.pdf, name_x-4, y-(height-12*len(lines))/2-9-j*12, line, 10, STOCK,
                 total, max_width=self.widths[self.name_index]-8, prepared=True)
        if not record:
            return
        for (k, _), x, w in zip(self.cols, self.edges, self.widths):
            if k not in record or k in ("holder", "party_name"):
                continue
            value, color = record[k], INK
            if k in MONEY:
                value = money(value)
            elif k == "due_date":
                value = value.strftime("%d/%m/%Y")
            elif k == "party":
                value = PARTIES[value]
                color = RED if record[k] == "supplier" else STOCK
            elif k == "direction_name":
                color = GREEN if record["direction"] == "in" else RED
            elif k == "due_text" and record["bucket"] in ("overdue", "today"):
                color = RED if record["bucket"] == "overdue" else STOCK
                box(self.pdf, x+1, y-1, w-2, height-2, PALE_RED if color == RED else "#FFF3D8")
            text(self.pdf, x+w/2, base, str(value), 9.6, GREEN if total else color,
                 total or k in ("balance", "amount"), "center", w-5)

    def section(self, title, note, cols, rows, count, accounts=False):
        self.title, self.note, self.cols = title, note, cols
        self.name_index = next(i for i, (k, _) in enumerate(cols) if k in ("holder", "party_name"))
        scale = (self.right-LEFT)/sum(WEIGHTS[k] for k, _ in cols)
        self.widths = [WEIGHTS[k]*scale for k, _ in cols]
        self.edges = [self.right-sum(self.widths[:i+1]) for i in range(len(cols))]
        self.running = {}
        if not count:
            if self.y-58 < FLOOR:
                self.page()
            self.head()
            self.strip("لا توجد بيانات مطابقة", [], ZEBRA)
        elif self.y-39-18-19 < FLOOR:
            self.page()
        for index, row in enumerate(tracked(rows)):
            if self.cancelled and self.cancelled():
                raise CancelledError
            lines = self.wrap_name(row[cols[self.name_index][0]], self.widths[self.name_index]-8)
            for start in range(0, len(lines), 20):
                chunk = lines[start:start+20]
                height = 12*len(chunk)+6
                reserve = 19 if accounts or index < count-1 or start+len(chunk) < len(lines) else 0
                if not index and not start:
                    if self.y-39-height-reserve < FLOOR:
                        self.page()
                    self.head()
                elif self.y-height-reserve < FLOOR:
                    self.carry("يُرحّل")
                    self.page()
                    self.head(True)
                    self.carry("منقول")
                    if start:
                        ref = row.get("code") or row.get("cheque_no")
                        self.strip(f"تكملة  •  {ref}", [], ZEBRA)
                self.row(None if start else row, chunk, height, ZEBRA if index % 2 else WHITE)
                if not start:
                    key = row.get("party") or row.get("direction") or "accounts"
                    self.running[key] = self.running.get(key, 0) + row.get("balance", row.get("amount"))
        if accounts and count:
            totals = {k: sum(a[k] for a in rows) for k in ("opening", "received", "paid", "balance")}
            self.row(totals, wrap("الإجمالي", self.widths[0]-8, 10, True), 19, END_BG, True)
        self.y -= 10

    def draw(self, columns):
        self.page(first=True)
        r = self.r
        accounts, cheques = columns
        kinds = [k for k in ("treasury", "bank") if k in r["allowed"]]
        if kinds:
            title = "الخزن والبنوك" if len(kinds) == 2 else TITLES[kinds[0]]
            self.section(title, "صافي حركة اليوم   "+signed(r["change"]), accounts,
                         r["accounts"], len(r["accounts"]), True)
        if r["sides"]:
            rows = [row for k in r["sides"] for row in r["rows"][k]]
            title = "أرصدة العملاء والموردين" if len(r["sides"]) == 2 else TITLES[next(iter(r["sides"]))]
            self.section(title, "     ".join(f"{TITLES[k]}   {signed(r['totals'][k])}" for k in r["sides"]),
                         (("party", "النوع"), *accounts), rows, len(rows))
        if self.directions:
            note = "     ".join(f"{TITLES[k]} ({len(r['rows'][k])})   {money(r['totals'][k])}" for k in self.directions)
            self.section(f"الشيكات المفتوحة حتى {r['until']:%d/%m/%Y}", note, cheques, r["cheques"], len(r["cheques"]))


def daily_summary_pdf(result, company, columns, *, demo=False, first_page=None, cancelled=None):
    register()
    logo = CompanyLogo(company)
    count = len(result["accounts"]) + len(result["cheques"]) + sum(len(result["rows"][k]) for k in result["sides"])

    def draw(pdf):
        _Report(pdf, logo, result, demo, cancelled).draw(columns)

    return render_report(draw, count, first_page=first_page, cancelled=cancelled, initial_font=FONTS[0])
