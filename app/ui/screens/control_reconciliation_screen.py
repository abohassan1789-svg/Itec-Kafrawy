"""مطابقة حسابات الرقابة · النموذج الأول «ملخص الحسابات»."""
import csv
from datetime import datetime, timedelta
from decimal import Decimal

from PySide6.QtCore import QSignalBlocker, Qt, QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QFileDialog, QHBoxLayout, QHeaderView, QLabel,
    QLineEdit, QPushButton, QTabWidget, QVBoxLayout, QWidget,
)

from app.printing.control_reconciliation import reconciliation_pdf
from app.printing.statement_job import displayed_report
from app.security.session import SESSION
from app.services.control_reconciliation_service import STATES, ControlReconciliationService
from app.services.errors import BusinessError, PermissionDenied
from app.services.warehouse_report_service import PAGE_SIZE
from app.ui.common import messages
from app.ui.common.data_table import DataTable
from app.ui.common.date_edit import DateEdit
from app.ui.common.theme import GREEN
from app.ui.screens.account_statement_screen import CHIP_STYLE, _pydate, _qdate, ltr
from app.ui.screens.printable_report import PrintableReport
from app.ui.screens.stock_report_base import NAVY, RED, qty
from app.ui.screens.valuation_report_base import fill_sheet, fill_table

MOVES = [("entry_date", "التاريخ"), ("entry_no", "القيد"), ("source_no", "المستند"), ("holder", "الربط"),
         ("detail", "حركة التفصيلي"), ("amount", "حركة الأستاذ"), ("change", "تغيّر الفرق"),
         ("running", "الفرق التراكمي")]
DAILY = [MOVES[0], ("description", "مستندات المخزون / البيان"), *MOVES[4:]]
BALANCES = [("holder", "الطرف / الخزينة"), ("balance", "الرصيد")]
STOCK = [("item", "الصنف"), ("warehouse", "المخزن"), ("kind", "النوع"), ("unit", "الوحدة"),
         ("qty", "الكمية"), ("cost", "سعر التكلفة"), ("value", "التقييم")]
JOURNAL = [("code", "الحساب"), *MOVES[:3], ("description", "البيان"), ("debit", "مدين"), ("credit", "دائن"),
           ("amount", "الأثر على الرصيد")]
COLORS = {"gap": (RED, "#FFF0F1"), "review": ("#8A5000", "#FFF6DD"), "ok": (GREEN, "#E7F7EC"),
          "rounding": (NAVY, "#F1F5F9")}


def sections(row):
    stock = row["kind"] == "inventory"
    return [("حركة الفرق اليومية" if stock else "حركة الفرق", DAILY if stock else MOVES, row["movements"]),
            ("تقييم المخزون" if stock else "الأرصدة التفصيلية", STOCK if stock else BALANCES, row["balances"]),
            ("سطور الأستاذ", JOURNAL, row["lines"])]


def total_row(r):
    return dict(total=True, item="مجموع الفروق المطلقة", gap=r["absolute"], note=f"{r['issues']} للمراجعة")


def write_excel(path, result, columns):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment
    from openpyxl.utils import get_column_letter

    book = Workbook()
    sheet = book.active
    sheet.title = "ملخص المطابقة"
    fill_sheet(sheet, columns, [*result["rows"], total_row(result)])
    for index, (key, _) in enumerate(columns, 1):
        if key == "note":
            sheet.column_dimensions[get_column_letter(index)].width = 54
            for n in range(2, len(result["rows"]) + 2):
                sheet.cell(n, index).alignment = Alignment(wrap_text=True, vertical="center")
    sheet.append([])
    sheet.append(["حتى نهاية يوم", result["day"]])
    sheet.append(["بالجنيه المصري", "التفصيلي − الأستاذ"])
    if result.get("summary_only"):
        sheet.append(["ملخص العرض فقط • أعد العرض لتصدير التفاصيل الحالية"])
        book.save(path)
        return
    if result.get("viewed_only"):
        sheet.append(["تفاصيل الحسابات المفتوحة فقط • باقي الحسابات في الملخص"])
    if result.get("detail_note"):
        sheet.append([result["detail_note"]])
    sheets = {}
    for row in result.get("detail_rows", result["rows"]):
        for title, headers, records in sections(row):
            if not records:
                continue
            _, items = sheets.setdefault(title, (headers, []))
            items.extend(dict(record, control=row["item"]) for record in records)
    for title, (headers, items) in sheets.items():
        tab = book.create_sheet(title)
        fill_sheet(tab, [("control", "حساب الرقابة"), *headers], items)
        tab.column_dimensions["A"].width = 42
    book.save(path)


def write_csv(path, result, columns):
    def safe(value):
        if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
            return "'" + value
        return value

    with open(path, "w", encoding="utf-8-sig", newline="") as out:
        writer = csv.writer(out)
        writer.writerow(["حتى", *[title for _, title in columns]])
        for row in result["rows"]:
            writer.writerow([result["day"], *[safe(row[k]) for k, _ in columns]])


def format_cell(key, value, row):
    if value is None:
        return ""
    if key == "entry_date":
        return value.strftime("%d/%m/%Y")
    if key in ("qty", "cost"):
        return ltr(qty(value))
    return ltr(f"{value:,.2f}") if isinstance(value, Decimal) else str(value)


def detail_guard(screen, tabs, dialog, label, *required):
    def check_access():
        if screen.can_view_now(*required):
            return True
        for i in range(tabs.count()):
            page = tabs.widget(i)
            page.records = []
            page.table.set_rows([])
            page.count.clear()
        label.clear()
        dialog.reject()
        screen._clear_result()
        return False
    return check_access


class DetailPage(QWidget):
    """عرض التفاصيل على صفحات من نفس النتيجة، من غير إعادة استعلام عند التنقل."""

    def __init__(self, headers, records, check_access):
        super().__init__()
        self.check_access = check_access
        self.records = records
        self.page = 1
        layout = QVBoxLayout(self)
        self.table = DataTable(headers, formatter=format_cell)
        layout.addWidget(self.table)
        bar = QHBoxLayout()
        self.only = QCheckBox("الحركات اللي غيّرت الفرق فقط")
        self.only.setVisible(any(key == "change" for key, _ in headers))
        self.only.toggled.connect(lambda: self.show_page(1))
        bar.addWidget(self.only)
        self.count = QLabel()
        bar.addWidget(self.count, 1)
        self.prev, self.next = QPushButton("السابق"), QPushButton("التالي")
        self.prev.clicked.connect(lambda: self.show_page(self.page-1))
        self.next.clicked.connect(lambda: self.show_page(self.page+1))
        for b in (self.prev, self.next):
            b.setStyleSheet(CHIP_STYLE)
            bar.addWidget(b)
        layout.addLayout(bar)
        self._render(1)

    def show_page(self, page):
        if self.check_access():
            self._render(page)

    def _render(self, page):
        rows = [r for r in self.records if r["change"]] if self.only.isChecked() else self.records
        self.page = page
        start = (page-1)*PAGE_SIZE
        self.prev.setEnabled(page > 1)
        self.next.setEnabled(start+PAGE_SIZE < len(rows))
        self.count.setText(f"{len(rows)} سطر  •  صفحة {page}" if rows else "مفيش سطور مطابقة")
        fill_table(self.table, rows[start:start+PAGE_SIZE])
        header = self.table.horizontalHeader()
        header.setMinimumSectionSize(80)
        for j, (key, _) in enumerate(self.table.columns):
            stretch = key in ("description", "holder", "item")
            header.setSectionResizeMode(j, QHeaderView.Stretch if stretch else QHeaderView.ResizeToContents)
            if key in ("change", "running"):
                for i, row in enumerate(self.table.rows):
                    if row[key]:
                        self.table.item(i, j).setForeground(QColor(RED))
        self.table.scrollToTop()


class ControlReconciliationScreen(PrintableReport):
    render_pdf = staticmethod(reconciliation_pdf)
    TARGET = "control_reconciliation"
    TITLE = "مطابقة حسابات الرقابة"
    ICON = "⚖"
    LIST_TITLE = "الأرصدة حتى نهاية اليوم بالجنيه  •  الفرق = التفصيلي − الأستاذ  •  القيود المرحّلة فقط"
    COLUMNS = [("item", "حساب الرقابة"), ("group", "القسم"), ("side", "الطبيعة"),
               ("detail", "التفصيلي"), ("ledger", "الأستاذ"), ("gap", "الفرق"),
               ("status", "الحالة"), ("note", "الملاحظة")]
    LOCKED_COLUMNS = ("item", "gap", "status")
    MONEY_START = 3
    CARDS = (("count", "الحسابات المعروضة", NAVY), ("matched", "مطابق", GREEN),
             ("issues", "محتاج مراجعة", RED), ("absolute", "مجموع الفروق المطلقة", NAVY))
    format_cell = staticmethod(format_cell)

    def __init__(self, service=None, parent=None, prefs=None, today=None):
        super().__init__(service or ControlReconciliationService(), parent, prefs, today)

    def _print_loader(self):
        if not self._allowed(export=True):
            raise BusinessError("أعد عرض المطابقة قبل الطباعة.")
        return displayed_report(self.result)

    def _print_scope(self, filters):
        if filters["group"] not in (None, "inventory"):
            return ()
        code = self.service.SHOW_COST
        return ((code, SESSION.can(code)),)

    def _print_options(self, filters):
        group = self.group_combo.currentText()
        if filters["group"] is None and not SESSION.can(self.service.SHOW_COST):
            group = "كل الأقسام عدا المخزون"
        return dict(group=group, status=self.status_combo.currentText(), keyword=filters["keyword"].strip(),
                    colors=COLORS.copy())

    def add_list_filters(self, layout):
        filters = QHBoxLayout()
        self.date_edit = DateEdit(_qdate(self.today))
        self.date_edit.setDisplayFormat("dd/MM/yyyy")
        self.date_edit.setCalendarPopup(True)
        self.date_edit.setKeyboardTracking(False)
        self.date_edit.setLayoutDirection(Qt.LeftToRight)
        self.date_edit.dateChanged.connect(self.run)
        self.date_edit.rejectedDate.connect(lambda _: self.run())
        self.group_combo = QComboBox()
        self.status_combo = QComboBox()
        self.status_combo.addItem("كل الحالات", None)
        self.status_combo.addItem("محتاج مراجعة", "issues")
        for key, label in STATES.items():
            self.status_combo.addItem(label, key)
        for label, widget in (("حتى", self.date_edit), ("القسم", self.group_combo), ("الحالة", self.status_combo)):
            filters.addWidget(QLabel(label))
            filters.addWidget(widget, 1)
        self.group_combo.currentIndexChanged.connect(self.run)
        self.status_combo.currentIndexChanged.connect(self.run)
        self.query = QLineEdit()
        self.query.setClearButtonEnabled(True)
        self.query.setPlaceholderText("رقم الحساب أو اسمه…")
        self.timer = QTimer(self, interval=260, singleShot=True)
        self.timer.timeout.connect(self.run)
        self.query.textChanged.connect(self._search)
        self.query.returnPressed.connect(self.run)
        filters.addWidget(self.query, 2)
        reset = QPushButton("إعادة ضبط")
        reset.setStyleSheet(CHIP_STYLE)
        reset.clicked.connect(self.reset)
        filters.addWidget(reset)
        layout.insertLayout(0, filters)
        shortcuts = QHBoxLayout()
        for text, day in (("اليوم", self.today), ("آخر الشهر السابق", self.today.replace(day=1)-timedelta(days=1)),
                          ("آخر السنة السابقة", self.today.replace(month=1, day=1)-timedelta(days=1))):
            b = QPushButton(text)
            b.setStyleSheet(CHIP_STYLE)
            b.clicked.connect(lambda checked=False, d=day: self.date_edit.setDate(_qdate(d)))
            shortcuts.addWidget(b)
        self.scope_note = QLabel()
        shortcuts.addWidget(self.scope_note, 1)
        layout.insertLayout(1, shortcuts)
        layout.insertLayout(2, self._cards_row(self.CARDS))

    def _configure_table(self):
        self.table.verticalHeader().setDefaultSectionSize(35)
        self.table.cellClicked.connect(self._details)
        self.export_button.setToolTip("إكسل للملخص والتفاصيل أو CSV للملخص • كل الصفحات")
        self.card_titles["absolute"].setToolTip("مجموع قيمة فرق كل حساب بدون إشارته")
        self.check = QLabel()
        self.check.setAlignment(Qt.AlignCenter)
        layout = self.table.parentWidget().layout()
        layout.insertWidget(layout.indexOf(self.table)+1, self.check)

    def open_lookup(self):
        self.query.setFocus()
        self.query.selectAll()

    def _clear_result(self):
        self._viewed = {}
        super()._clear_result()
        self.check.hide()
        self.check.clear()

    def _search(self):
        if self._ready:
            self._clear_result()
            self.timer.start()

    def refresh_screen(self):
        if not self.same_viewer():
            self._clear_result()
            return
        try:
            groups = self.service.groups()
        except PermissionDenied:
            self._clear_result()
            return
        current = self.group_combo.currentData()
        with QSignalBlocker(self.group_combo):
            self.group_combo.clear()
            self.group_combo.addItem("كل الأقسام", None)
            for key, label in groups.items():
                self.group_combo.addItem(label, key)
            self.group_combo.setCurrentIndex(max(0, self.group_combo.findData(current)))
        self.scope_note.setText("الأطراف والخزائن حسب الربط بالقيود  •  المخزون لكل المخازن الحقيقية"
                                if "inventory" in groups else "المخزون مخفي لعدم وجود صلاحية إظهار التكلفة")
        self.run()

    def reset(self):
        self._ready = False
        self.query.clear()
        self.date_edit.setDate(_qdate(self.today))
        self.group_combo.setCurrentIndex(0)
        self.status_combo.setCurrentIndex(0)
        self._ready = True
        self.run()

    def filters(self):
        return dict(day=_pydate(self.date_edit.date()), group=self.group_combo.currentData(),
                    status=self.status_combo.currentData(), keyword=self.query.text())

    def run(self):
        if not self._ready:
            return
        self.timer.stop()
        if not self.same_viewer():
            self._clear_result()
            return
        if self.date_edit.date_error:
            self._clear_result()
            self.count_label.setText(self.date_edit.date_error)
            return
        self._viewed = {}
        self.shown_filters = self.filters()
        try:
            self.result = self.service.report(**self.shown_filters)
            self.shown_scope = self._print_scope(self.shown_filters)
        except Exception as exc:
            self._clear_result()
            messages.show_error(self, "تعذّر عرض المطابقة", exc)
            return
        self.page = 1
        self.refresh_list()

    def _allowed(self, export=False):
        if not self.result:
            return False
        if not self.same_viewer():
            self._clear_result()
            return False
        try:
            self.service.require_access(stock=self.result["stock"], export=export)
            if self.filters() != self.shown_filters or self.shown_scope != self._print_scope(self.shown_filters):
                self._clear_result()
                self.count_label.setText("تغيّر نطاق المطابقة. أعد العرض.")
                return False
        except PermissionDenied:
            self._clear_result()
            return False
        return True

    def refresh_list(self):
        if not self._ready or not self._allowed():
            return
        r = self.result
        count = r["count"]
        pages = max(1, (count+PAGE_SIZE-1)//PAGE_SIZE)
        self.page = min(pages, max(1, self.page))
        start = (self.page-1)*PAGE_SIZE
        rows = r["rows"][start:start+PAGE_SIZE]
        self.previous.setEnabled(self.page > 1)
        self.next_button.setEnabled(self.page < pages)
        self._enable_output(count)
        self._apply_columns()
        fill_table(self.table, [*rows, total_row(r)] if rows else [])
        header = self.table.horizontalHeader()
        header.setMinimumSectionSize(75)
        note_col = self.column_keys().index("note")
        header.setSectionResizeMode(note_col, QHeaderView.Fixed)
        header.resizeSection(note_col, 285)
        self.table.setWordWrap(True)
        self.table.verticalHeader().setMinimumSectionSize(35)
        self.table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        for i, row in enumerate(self.table.rows):
            for j, (key, _) in enumerate(self.COLUMNS):
                cell = self.table.item(i, j)
                if row.get("total"):
                    cell.setBackground(QColor(NAVY))
                    cell.setForeground(QColor("white"))
                elif key in ("gap", "status"):
                    color, bg = COLORS[row["state"]]
                    cell.setForeground(QColor(color))
                    cell.setBackground(QColor(bg))
                elif key in ("detail", "ledger"):
                    cell.setForeground(QColor("#19569A"))
        for key, label in self.cards.items():
            label.setText(f"{r[key]:,.2f}" if key == "absolute" else str(r[key]))
        self.check.setVisible(bool(count))
        color, bg = COLORS["review" if r["issues"] else "ok"]
        self.check.setStyleSheet(f"background:{bg};color:{color};padding:6px;font-weight:bold;")
        self.check.setText(f"فروق مالية {r['gaps']}   •   تنبيهات ربط بصافي صفر {r['warnings']}      |      "
                           f"موجبة {ltr(format(r['positive'], ',.2f'))}   •   سالبة {ltr(format(r['negative'], ',.2f'))}")
        self.count_label.setText(f"صفحة {self.page} من {pages}  •  الإجماليات لكل الصفحات  •  اضغط على الحساب أو المبلغ للتفاصيل"
                                 if count else "مفيش حسابات عليها حركة مطابقة للفلاتر.")

    @staticmethod
    def _same_summary(shown, detailed):
        # Only summaries are loaded on opening. Compare every displayed field,
        # including the note and account code, before attaching fresh drill-downs.
        return {k: v for k, v in shown.items() if k != "account_id"} == {
            k: v for k, v in detailed.items() if k not in ("lines", "movements")}

    def _details(self, index, column):
        if not self._allowed():
            return
        row = self.table.rows[index]
        if row.get("total"):
            return
        shown = row
        key = (shown["kind"], shown["account_id"])
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:                                      # السطور بتتسحب للحساب ده بس، وقت ما المستخدم يطلبها
            row = self._viewed[key][0] if key in self._viewed else self.service.details(self.result["day"], row)
            error = None
        except Exception as exc:
            error = exc
        finally:
            QApplication.restoreOverrideCursor()
        if error:
            messages.show_error(self, "تعذّر عرض التفاصيل", error)
            return
        if not row:
            messages.info(self, self.TITLE, "الحساب مابقاش عليه حركة. اعرض المطابقة من جديد.")
            return
        if not self._allowed() or not self._same_summary(shown, row):
            messages.info(self, self.TITLE, "تغيّرت بيانات المطابقة. أعد العرض قبل فتح التفاصيل.")
            return
        if key not in self._viewed:
            self._viewed[key] = (row, datetime.now().astimezone())
        dialog = QDialog(self)
        dialog.setWindowTitle(f"{row['item']}  •  حتى {self.result['day']:%d/%m/%Y}")
        dialog.resize(min(1230, self.width()), min(590, self.height()))
        layout = QVBoxLayout(dialog)
        label = QLabel(f"التفصيلي {ltr(format(row['detail'], ',.2f'))}    −    الأستاذ {ltr(format(row['ledger'], ',.2f'))}"
                       f"    =    الفرق {ltr(format(row['gap'], ',.2f'))} ج.م     •     {row['status']}")
        color, bg = COLORS[row["state"]]
        label.setStyleSheet(f"color:{color};background:{bg};font-weight:bold;padding:10px;")
        layout.addWidget(label)
        tabs = QTabWidget()
        required = (self.service.SHOW_COST,) if row["kind"] == "inventory" else ()

        check_access = detail_guard(self, tabs, dialog, label, *required)
        for title, headers, records in sections(row):
            tabs.addTab(DetailPage(headers, records, check_access), title)
        tabs.currentChanged.connect(lambda _index: check_access())
        layout.addWidget(tabs, 1)
        hint = ("حركة المخزون بالقيمة اليومية، وأي فرق عن تقييم الرصيد بيظهر في آخر سطر."
                if row["kind"] == "inventory" else "الحركات بإشارة طبيعة الحساب")
        note = QLabel()
        note.setTextFormat(Qt.PlainText)
        note.setWordWrap(True)
        note.setText(row["note"] + "  •  " + hint)
        layout.addWidget(note)
        close = QPushButton("إغلاق")
        close.setStyleSheet(CHIP_STYLE)
        close.clicked.connect(dialog.accept)
        layout.addWidget(close, 0, Qt.AlignLeft)
        dialog.exec()
        dialog.deleteLater()

    def _excel_snapshot(self, shown, owner):
        """Keep opened details until refresh. Never combine two conflicting snapshots."""
        viewed = [self._viewed.get((row["kind"], row["account_id"])) for row in shown["rows"]]
        cached = [item[0] for item in viewed if item]
        if len(cached) != len(viewed):
            full = self.service.report(**self.shown_filters, details=True)
            if not self._allowed(export=True) or self.result is not shown:
                return None
            pairs = list(zip(shown["rows"], full["rows"]))
            same = len(pairs) == len(viewed) == len(full["rows"]) and all(
                self._same_summary(a, b) for a, b in pairs)
            if same and all(not item or item[0] == row for item, row in zip(viewed, full["rows"])):
                return dict(full, detail_note=f"تفاصيل مطابقة للعرض وقت التصدير {datetime.now().astimezone():%Y-%m-%d %H:%M:%S %z}")
            offer = "الملخص وتفاصيل الحسابات المفتوحة فقط" if cached else "الملخص المعروض فقط بدون أوراق التفاصيل"
            if not messages.ask_yes_no(self, self.TITLE, "تغيّرت بيانات المطابقة. أعد العرض لتصدير التفاصيل الحالية.\n"
                                        f"هل تريد حفظ {offer}؟"):
                return None
            if owner != self.export_owner() or self.result is not shown or not self._allowed(export=True):
                return None
            if not cached:
                return dict(shown, summary_only=True)
        times = [item[1] for item in viewed if item]
        note = f"تفاصيل محفوظة وقت العرض من {min(times):%Y-%m-%d %H:%M:%S %z} إلى {max(times):%Y-%m-%d %H:%M:%S %z}"
        return dict(shown, detail_rows=cached, viewed_only=len(cached) < len(viewed), detail_note=note)

    def export_excel(self):
        owner = self.export_owner()
        if not self._allowed() or not self.can("export") or not self.result["count"]:
            return
        r = self.result
        path, selected = QFileDialog.getSaveFileName(self, "تصدير المطابقة", f"{self.TITLE} {r['day']}",
                                                    "Excel (*.xlsx);;CSV (*.csv)")
        if not path or owner != self.export_owner() or self.result is not r or not self._allowed(export=True):
            return
        try:
            as_csv = path.lower().endswith(".csv") or (selected.startswith("CSV") and not path.lower().endswith(".xlsx"))
            ext = ".csv" if as_csv else ".xlsx"
            writer = write_csv if as_csv else write_excel
            if not as_csv:
                r = self._excel_snapshot(r, owner)
                if r is None:
                    return
            target = path if path.lower().endswith(ext) else path + ext
            with self.export_file(target, owner, needs_cost=r["stock"]) as staged:
                writer(str(staged), r, self.shown_columns())
        except Exception as exc:
            messages.show_error(self, "تعذّر التصدير", exc)
            return
        messages.info(self, "مطابقة حسابات الرقابة", "اتصدّرت كل الصفحات حسب الفلاتر.")
