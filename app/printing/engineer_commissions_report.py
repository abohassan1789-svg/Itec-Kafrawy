"""طباعة «صرف نسب مهندسين المبيعات» · النموذج 1 «زي طباعة الربحية» (mockups/phase12/printing/engineer-commissions-report.html)."""
from app.printing.arial import GREEN, INK, LIGHT, MUTED, RED, WIDTH, wrap
from app.printing.trade_report import BLUE, DetailReport, detail_pdf
from app.services.engineer_commission_report_service import cell_text
from app.services.posting_service import fmt

ORANGE = "#9A3412"
UNDER = ("commission_date", "customer")          # سطر تاني في خانة اللي قبلهم، زي الشاشة


class _Layout:
    title = "صرف نسب مهندسين المبيعات"
    money = ("revenue", "cost", "profit", "rate", "value", "settled")     # النسبة بينهم من غير إجمالي


def _ltr(value):
    return f"\u200e{value}\u200e"


def _line(value):
    plain = value.replace("\u200e", "")
    return plain if plain.isascii() else "\u200f" + value     # السطر اللي بيبدأ بكود لاتيني يفضل من اليمين


class _CommissionReport(DetailReport):
    subtitle = "تقرير الصرف"
    main_amount = "value"
    compact = True
    weights = {"number": 82, "engineer": 84, "order": 155, "period": 74, "revenue": 74, "cost": 74, "profit": 74, "rate": 54,
               "value": 99, "settled": 68}

    def _heading(self, result):
        return result["engineer"] or "كل المهندسين"

    def _reference(self, row):
        return row["number"]

    def _prepare(self, result, shown):
        self.shown = shown
        self.line_count = result["lines"]
        self.empty_message = "مفيش نسب اتصرفت بالفلاتر المختارة"
        self.count = f"{result['commissions']:,} حركة  /  {result['engineers']:,} مهندس  /  {result['orders']:,} أمر"
        order = f"أمر التوريد {_ltr(result['order'])}" if result["order"] else "كل أوامر التوريد"
        self.scope = wrap(f"بالجنيه المصري  •  حسب تاريخ الصرف  •  الحركات المترحّلة  •  {order}", WIDTH - 230, 10, True)
        self.values = {key: fmt(result[key]) for key, *_ in self.cards}
        notes = {"profit": " (قبل قيمة النسب)", "value": f" (بعد خصم {fmt(result['deducted'])})" if result["deducted"] else ""}
        self.cards = [(key, label + notes.get(key, ""), color, RED if result[key] < 0 else color, LIGHT if key == "value" else "white")
                      for key, label, color in self.cards]
        note = "القيمة = النسبة × إيراد المبيعات أو ربح الفترة حسب أمر التوريد."
        if "settled" in self.widths:
            note += "  المسدد بالدفعات والخصومات لحد النهارده، موزّع على الأقدم الأول."
        self.notes = wrap(note, WIDTH - 20, 10, True)

    def _total_label(self, row):
        return f"الإجمالي ({self.line_count:,} سطر)"

    def _total_amount(self, key, values):
        return "" if key == "rate" else super()._total_amount(key, values)

    def _color(self, key, row):
        if key == "order":
            return BLUE
        if key in ("revenue", "cost", "profit", "value") and (row[key] or 0) < 0:
            return RED
        if key == "value":
            return GREEN if row["value"] else MUTED
        if key == "settled" and (row["value"] < 0 or row["full"]):
            return GREEN if row["full"] else ORANGE
        return INK

    def _cells(self, row, first):
        cells = []
        for key, width in self.widths.items():
            bold = key in ("order", "value")

            def fit(value, size):
                value = _line(value)
                # الأرقام والتواريخ سطر واحد (بتصغر لو أعرض من العمود)، والأسماء بتتلف.
                return [value] if value.isascii() and key != "engineer" else self.wrap(value, width - 2 * self.pad, size, bold)

            main, *under = cell_text(key, row, self.shown, _ltr).split("\n")
            cells.append((fit(main, self.size), self.size, self._color(key, row), bold,
                          [line for text in under for line in fit(text, self.size - .85)]))
        return cells


def commissions_pdf(result, company, shown_columns, *, cards, demo=False, first_page=None, cancelled=None):
    columns = tuple(col for col in shown_columns if col[0] not in UNDER)
    count = len(result["rows"])
    # سطر الخصم بيتلوّن زي المرتجع. النسبة مالهاش إجمالي ولا منقول.
    rows = [dict(row, kind="line", doc_id=i, is_draft=False, is_return=row["value"] < 0, rate=None) for i, row in enumerate(result["rows"])]
    if rows:
        rows.append(dict(result, kind="grand", rate=None))
    return detail_pdf(dict(result, rows=rows, lines=count, include_drafts=False), company, columns, report_type=_CommissionReport,
                      layout=_Layout, cards=cards, draft_bg=None, dimensions=[key for key, _ in shown_columns], demo=demo,
                      first_page=first_page, cancelled=cancelled)
