"""ملخص تكلفة وربحية الأوامر بنفس صفحات المشتريات وبطاقات شاشة الربحية."""
from app.printing.arial import GREEN, INK, RED, WIDTH, wrap
from app.printing.trade_report import BLUE, DetailReport, detail_pdf
from app.services.project_profitability_service import BUCKETS, OUTCOMES, profit_margin
from app.services.project_service import STATUS_NAMES


class _Layout:
    title = "تكلفة وربحية أمر التوريد"
    money = (*BUCKETS, "cost", "profit", "margin")


def _margin(value):
    return f"{value:.2%}" if value is not None else "—"


def _amount(key, row):
    value = row[key]
    if key == "margin":
        return _margin(value)
    if key in BUCKETS and not value and not any(line["bucket"] == key for line in row["lines"]):
        return "—"
    return f"{value:,.2f}"


class _OrderReport(DetailReport):
    subtitle = "ربحية الأوامر"
    main_amount = "profit"
    # الزيادة لعمود النسبة من عمود الاسم (بيتلف) والهامش ← المبالغ بمقاسها، وعنوان «نسبة مهندس المبيعات» في سطر واحد.
    weights = {"item": 156, "revenue": 80, "cogs": 75, "buy": 75, "direct": 71,
               "shared": 71, "commission": 88, "cost": 80, "profit": 80, "margin": 54}

    def _heading(self, result):
        return result["customer_label"]

    def _reference(self, row):
        return row["code"]

    def _prepare(self, result, dimensions):
        self.line_count = result["docs"]
        self.empty_message = "لا توجد أوامر توريد عليها حركة مطابقة للفلاتر المختارة"
        self.subtitles = dimensions
        self.carried_buckets = set()
        # الهامش المنقول نسبة الإجماليين، حتى لو أخفى المستخدم عمود الإيراد.
        if "margin" in self.carry:
            del self.carry["margin"]
            self.carry["revenue"] = 0
        counts = result["counts"]
        self.count = (f"أوامر {self.line_count:,}  /  رابح {counts[1]:,}  /  خاسر {counts[-1]:,}"
                      f"  /  تعادل {counts[0]:,}")
        filters = ["بالجنيه المصري", "القيود المرحّلة دون الإقفال", STATUS_NAMES.get(result["status"], "كل الحالات"),
                   OUTCOMES.get(result["outcome"], "كل النتائج"), result["sort_label"]]
        if result.get("engineer") is not None:
            filters.append(f"مهندس المبيعات: {result['engineer_name'] or 'بدون'}")
        if result["keyword"].strip():
            filters.append(f"بحث «{result['keyword'].strip()}»")
        self.scope = wrap("  •  ".join(filters), WIDTH - 230, 10, True)
        if result["profit"] < 0:
            self.grand_style = ("#FEF2F2", RED)
        cards = []
        for key, label, color in self.cards:
            bg = "white"
            if key in ("profit", "margin"):
                bg, color = self.grand_style
            cards.append((key, label, color, color, bg))
        self.cards = cards
        self.values = {k: f"{result[k]:,.2f}" for k in ("revenue", "cost", "profit")}
        self.values["margin"] = _margin(result["margin"])
        note = "ربح الفترة = صافي الإيراد − إجمالي التكلفة."
        if "margin" in self.widths:
            note += "  الهامش = ربح الفترة ÷ صافي الإيراد. يُحسب فقط عندما يكون صافي الإيراد أكبر من صفر."
        self.notes = wrap(note, WIDTH - 20, 10, True)

    def _total_label(self, row):
        return "إجمالي الأوامر"

    def _add_to_carry(self, row):
        super()._add_to_carry(row)
        self.carried_buckets.update(line["bucket"] for line in row["lines"])

    def _total_amount(self, key, values):
        if values is not self.carry:
            return _amount(key, values)
        if key in BUCKETS and key not in self.carried_buckets:
            return "—"
        if key == "margin":
            return _margin(profit_margin(values["profit"], values["revenue"]))
        return super()._total_amount(key, values)

    def _cells(self, row, first):
        cells = []
        for key, width in self.widths.items():
            if key == "item":
                available = width - 2 * self.pad
                name = self.wrap(row["item"], available, self.size, True)
                detail = "  •  ".join(row[k] for k in self.subtitles)
                note = self.wrap(detail, available, self.size - .85, True) if detail else []
                cells.append((name, self.size, BLUE, True, note))
                continue
            value = row[key]
            color = GREEN if key in ("profit", "margin") else INK
            if value is not None and value < 0:
                color = RED
            cells.append(([_amount(key, row)], self.size, color, key in ("cost", "profit", "margin"), []))
        return cells


def profitability_pdf(result, company, shown_columns, *, customer, sort, cards, demo=False,
                      first_page=None, cancelled=None):
    # العميل والحالة يظهران تحت اسم الأمر، بحسب اختيار الأعمدة في الشاشة.
    subtitles = tuple(key for key, _ in shown_columns if key in ("customer", "state"))
    columns = tuple(col for col in shown_columns if col[0] not in subtitles)
    rows = [dict(row, kind="line", doc_id=row["id"], is_draft=False) for row in result["rows"]]
    if rows:
        rows.append(dict(kind="grand", lines=result["lines"], **{key: result[key] for key in _Layout.money}))
    report = dict(result, rows=rows, docs=len(result["rows"]), lines=len(result["rows"]), include_drafts=False,
                  customer_label=customer, sort_label=sort)
    return detail_pdf(report, company, columns, report_type=_OrderReport, layout=_Layout, cards=cards,
                      draft_bg=None, dimensions=subtitles, demo=demo, first_page=first_page, cancelled=cancelled)
