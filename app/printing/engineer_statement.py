"""طباعة «كشف حساب مهندسي المبيعات» · النموذج 1 (mockups/phase12/printing/engineer-statement.html)، وكل كلام الورقة بالعربية الفصحى."""
from app.printing.arial import GREEN, INK, LIGHT, MUTED, RED, RIGHT, WIDTH, grid, text, wrap
from app.printing.engineer_report import EngineerReport, line, ltr
from app.printing.reports import box
from app.printing.trade_report import detail_pdf
from app.services.engineer_statement_service import (
    EVERYONE, balance_column, balance_text, balance_title, card_notes, cell_text, engineer_info, engineers_text, ledger_check, moves_text,
    opening_text,
)
from app.services.posting_service import fmt

BLUE, ORANGE = "#19569A", "#9A3412"


class _Layout:
    title = "كشف حساب مهندسي المبيعات"
    money = ("due", "paid", "balance")


class _Statement(EngineerReport):
    subtitle = "كشف حساب"
    main_amount = "balance"
    carried_in, carried_out = "رصيد منقول من الصفحة السابقة", "رصيد منقول إلى الصفحة التالية"
    bold = ("balance",)
    flowing = ("engineer", "description")
    detail_color = MUTED
    kinds_height = 43            # ملخص النوع والمسافة اللي قبله
    weights = {"entry_date": 60, "engineer": 86, "kind": 72, "number": 84, "description": 248, "due": 72, "paid": 72, "balance": 88}

    def _heading(self, result):
        return result["engineer"]["name_ar"] if result["engineer"] else EVERYONE

    def _reference(self, row):
        return row["move"]["number"]

    def _prepare(self, result, _dimensions):
        self.line_height, self.row_pad = 11, 4                       # ارتفاع صف النموذج
        self.line_count = len(result["rows"]) - 1                    # آخر صف هو الإجمالي
        self.moves = moves_text(self.line_count) if self.line_count else ""
        self.empty_message = "لا توجد حركات خلال الفترة"
        whom = [] if result["engineer"] or not result["engineers"] else [engineers_text(result["engineers"])]
        self.count = "  •  ".join([*whom, f"{self.moves} خلال الفترة" if self.moves else self.empty_message])
        scope = ["بالجنيه المصري", "الحركات المرحّلة فقط", *(engineer_info(result, ltr) if result["engineer"] else ())]
        self.scope = wrap(line("  •  ".join(scope)), WIDTH - 230, 10, True)
        self.carry["balance"] = result["opening"]
        self.values = {"opening": balance_text(result["opening"]), "due": fmt(result["due"]), "paid": fmt(result["paid"]),
                       "balance": fmt(abs(result["balance"]))}
        notes = card_notes(result)
        self.cards = [(key, (balance_title(result) if key == "balance" else label) + (f" ({notes[key]})" if notes[key] else ""), color, color,
                       LIGHT if key == "balance" else "white") for key, label, color in self.cards]
        equation, verdict, same = ledger_check(result, lambda value: ltr(value) + "\u200f")     # المعادلة تتقري من اليمين زي الشاشة
        self.notes = wrap(line(f"{equation}  •  {verdict}"), WIDTH - 20, 10, True)
        if not same:
            self.note_style = ("#FEF2F2", "#FECACA", RED)

    def _header(self, continued=None):
        top = super()._header(continued)
        return top if self.page > 1 else self._total(top, opening_text(self.r), {"balance": self.r["opening"]}, "carry")

    def _add_to_carry(self, row):
        super()._add_to_carry(row)
        self.carry["balance"] = row["balance"]                       # رصيد جاري، مش مجموع

    def _total_label(self, _row):
        return f"الإجمالي ({self.moves})" if self.moves else "الإجمالي"

    def _total_amount(self, key, values):
        return "" if key not in values else balance_text(values[key]) if key == "balance" else fmt(values[key])

    def _text(self, key, row):
        return cell_text(key, row["move"], ltr)

    def _color(self, key, row):
        if key in ("due", "paid"):
            return MUTED if not row[key] else BLUE if key == "paid" else RED if row[key] < 0 else GREEN
        if key == "balance" and row["balance"] < 0:
            return RED
        return ORANGE if key == "kind" and row["move"]["kind"] == "deduction" else INK

    def _empty(self, y):
        super()._empty(y)
        self._finish(y - 30)

    def _after_totals(self, y):
        """ملخص حسب النوع: خانة لكل نوع بعدده وقيمته."""
        y -= 7
        height, caption = self.kinds_height - 7, 104
        items = self.r["summary"]
        width = (WIDTH - caption) / len(items)
        box(self.pdf, RIGHT - caption, y, caption, height, LIGHT)
        text(self.pdf, RIGHT - 9, y - height / 2 - 4, "ملخص حسب النوع", 10.5, GREEN, True, max_width=caption - 16)
        x = RIGHT - caption
        for item in items:
            color = MUTED if not item["value"] else BLUE if item["paid"] else RED if item["value"] < 0 else GREEN
            text(self.pdf, x - 9, y - 14, f"{item['title']} ({item['count']:,})", 9.5, MUTED, True, max_width=width - 16)
            text(self.pdf, x - 9, y - 29, fmt(item["value"]), 11.5, color, True, max_width=width - 16)
            x -= width
        grid(self.pdf, y, height, [caption, *[width] * len(items)])
        return y - height


def statement_pdf(result, company, shown_columns, *, cards, demo=False, first_page=None, cancelled=None):
    columns = tuple((key, balance_column(result) if key == "balance" else label) for key, label in shown_columns)
    # ``kind`` عند الطباعة نوع الصف، ونوع الحركة نفسها في ``move``.
    rows = [dict(kind="line", doc_id=i, is_draft=False, move=row, due=row["due"], paid=row["paid"], balance=row["balance"])
            for i, row in enumerate(result["rows"])]
    rows.append(dict(kind="grand", due=result["due"], paid=result["paid"], balance=result["balance"]))
    return detail_pdf(dict(result, rows=rows, include_drafts=False), company, columns, report_type=_Statement, layout=_Layout,
                      cards=cards, draft_bg=None, demo=demo, first_page=first_page, cancelled=cancelled)
