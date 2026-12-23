"""طباعة «صرف نسب مهندسين المبيعات» · النموذج 1 «زي طباعة الربحية» (mockups/phase12/printing/engineer-commissions-report.html)."""
from app.printing.arial import GREEN, INK, LIGHT, MUTED, RED, WIDTH, wrap
from app.printing.engineer_report import EngineerReport, ltr
from app.printing.trade_report import BLUE, detail_pdf
from app.services.engineer_commission_report_service import cell_text
from app.services.posting_service import fmt

ORANGE = "#9A3412"
UNDER = ("commission_date", "customer")          # سطر تاني في خانة اللي قبلهم، زي الشاشة


class _Layout:
    title = "صرف نسب مهندسين المبيعات"
    money = ("revenue", "cost", "profit", "rate", "value", "settled")     # النسبة بينهم من غير إجمالي


class _CommissionReport(EngineerReport):
    subtitle = "تقرير الصرف"
    main_amount = "value"
    bold = ("order", "value")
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
        order = f"أمر التوريد {ltr(result['order'])}" if result["order"] else "كل أوامر التوريد"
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

    def _text(self, key, row):
        return cell_text(key, row, self.shown, ltr)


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
