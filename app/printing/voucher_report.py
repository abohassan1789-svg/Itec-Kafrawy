"""تقارير السندات والمصروفات. سطر لكل مستند، والإجماليات بالجنيه من خدمة التقرير."""
from dataclasses import dataclass
from functools import partial

from app.printing.arial import INK, RED, WIDTH, wrap
from app.printing.trade_report import BLUE, DetailReport, detail_pdf


def source_label(kind, name):
    prefixes = ("بنك", "البنك") if kind == "bank" else ("خزنة", "خزينة", "الخزنة", "الخزينة")
    if name.startswith(prefixes):
        return name
    return f"{prefixes[0]} · {name}"


@dataclass(frozen=True)
class VoucherLayout:
    title: str
    party: str
    all_parties: str
    amount_color: str
    money: tuple[str, ...] = ("amount", "advance", "fx_diff")


class VoucherReport(DetailReport):
    document_label = "رقم السند"
    subtitle = "تفاصيل السندات"
    noun = "سندات"
    metric = "advance"
    note = "الدفعات المقدمة جزء من إجمالي السندات، وتمثّل المبالغ غير الموزّعة على الفواتير."
    main_amount = "amount"
    weights = {"doc_date": 70, "doc_no": 108, "supplier": 137, "customer": 137, "source": 146,
               "currency": 48, "amount_fc": 78, "fx_rate": 50, "amount": 102, "advance": 79,
               "fx_diff": 70, "invoices": 121, "description": 225, "paper_no": 64, "project": 76}

    def _prepare(self, result, dimensions):
        self.line_count = result["docs"]
        self.empty_message = f"لا توجد {self.noun} مطابقة للفلاتر المختارة"
        if len(self.columns) <= 7:
            self.size, self.row_pad = 10.5, 10
        self.cards = [(key, "دفعات مقدمة غير موزعة" if key == "advance" else title.lstrip("💵🏦 "), bar, fg, bg)
                      for key, title, bar, fg, bg in self.cards]
        self.metric_color = next(fg for key, _, _, fg, _ in self.cards if key == self.metric)
        self.total_label = next(label for key, label, *_ in self.cards if key == "total")
        treasury, bank = result["treasury"], result["bank"]
        self.count = f"{self.noun} {self.line_count:,}  /  خزائن {treasury['docs']:,}  /  بنوك {bank['docs']:,}"
        state = f"ال{self.noun} المرحّلة " + ("والمسودات" if result["include_drafts"] else "فقط")
        scope = ["المبالغ بالجنيه", state, *dimensions]
        if result["search"]:
            scope.append(f"بحث «{result['search']}»")
        self.scope = wrap("  •  ".join(scope), WIDTH - 230, 10, True)
        note = self.note
        if "amount_fc" in self.widths or "fx_rate" in self.widths:
            note += "  المبلغ بالعملة وسعر الصرف للعرض فقط."
        if result["include_drafts"]:
            note += "  الإجماليات تشمل المسودات."
        self.notes = wrap(note, WIDTH - 20, 10, True)
        self.values = {"docs": f"{self.line_count:,}", "treasury": f"{treasury['amount']:,.2f}",
                       "bank": f"{bank['amount']:,.2f}", self.metric: f"{result[self.metric]:,.2f}",
                       "total": f"{result['amount']:,.2f}"}

    def _total_label(self, row):
        return {"total_treasury": "إجمالي الخزائن", "total_bank": "إجمالي البنوك",
                "grand": self.total_label}[row["kind"]]

    def _cells(self, row, first):
        cells = []
        for key, width in self.widths.items():
            size, color = self.size, INK
            available = width - 2 * self.pad
            value = row[key]
            bold = key in self.amounts
            if key == "doc_date":
                lines = [value.strftime("%d/%m/%Y")]
            elif key == "doc_no":
                lines = [value] if value.isascii() else self.wrap(value, available, size)
                if row["is_draft"]:
                    color = "#92400E"
                    if not value.startswith("مسودة"):
                        lines = self.wrap("مسودة", available, size) + lines
            elif key == "source":
                bank = row["source_kind"] == "bank"
                color = BLUE if bank else "#087443"
                lines = self.wrap(source_label(row["source_kind"], row["source_name"]), available, size)
            elif key == "invoices":
                lines = [v for v in value.split(" · ") if v]
            elif key == "fx_rate":
                lines = [value or "–"]
            elif bold or key == "amount_fc":
                lines = [f"{value:,.2f}" if value or key == "amount" else "–"]
                if key == "amount":
                    color = self.layout.amount_color
                elif key == self.metric:
                    color = self.metric_color
                elif value and value < 0:
                    color = RED
            else:
                lines = self.wrap(value, available, size)
            cells.append((lines, size, color, bold, []))
        return cells


payment_pdf = partial(detail_pdf, report_type=VoucherReport,
                      layout=VoucherLayout("تقرير سندات الصرف", "supplier", "كل الموردين", RED))
receipt_pdf = partial(detail_pdf, report_type=VoucherReport,
                      layout=VoucherLayout("تقرير سندات القبض", "customer", "كل العملاء", "#087443"))
