"""تقرير الإهلاك · النموذج الأول، إجمالي كل فئة وتحته أصولها."""
import csv
import datetime as dt

from PySide6.QtCore import QLocale, QSignalBlocker, QTimer, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QComboBox, QDialog, QFileDialog, QFrame, QHBoxLayout, QHeaderView,
    QLabel, QPushButton, QVBoxLayout,
)

from app.printing.depreciation_report import depreciation_pdf
from app.printing.statement_job import StatementRequest
from app.ui.common.date_edit import DateEdit
from app.ui.screens.trade_report_print import ReportPrintMixin
from app.services.depreciation_report_service import AMOUNTS, DepreciationReportService
from app.services.depreciation_service import month_name, month_start
from app.services.fixed_asset_service import add_months
from app.ui.common import messages
from app.ui.common.base_screen import BaseScreen
from app.ui.common.column_chooser import ColumnChooserMixin
from app.ui.common.data_table import DataTable
from app.ui.common.theme import BORDER_CARD, GREEN
from app.ui.screens.account_statement_screen import CHIP_STYLE, _pydate, _qdate, ltr

NAVY = "#203D5C"
PAGE_SIZE = 100
DETAIL_COLUMNS = [("booked", "تاريخ المستند"), ("doc_no", "المستند"), ("period", "شهر الإهلاك"),
                  ("activity", "الحركة"), ("amount", "الإهلاك"), ("accum", "المجمّع"), ("book", "الدفترية")]


def write_csv(path, result, columns):
    def safe(value):
        if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
            return "'" + value
        return value

    with open(path, "w", encoding="utf-8-sig", newline="") as out:
        writer = csv.writer(out)
        writer.writerow(["من", "لحد", "الفئة", "الحالة", *[title for _, title in columns]])
        for row in result["rows"]:
            writer.writerow([result["first"], result["last"], safe(row["category"]), row["state"],
                             *[safe(row[key]) for key, _ in columns]])


def write_excel(path, result, columns):
    """كل النتائج حتى لو الفئة مطوية، وإجماليات الفئات في ورقة مستقلة."""
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    assets = wb.active
    assets.title = "الأصول"
    summary = wb.create_sheet("الفئات")
    scope = f"تقرير الإهلاك بالجنيه  •  {result['first']:%d/%m/%Y} — {result['last']:%d/%m/%Y}"

    def fill(sheet, headings, records):
        sheet.sheet_view.rightToLeft = True
        sheet.freeze_panes = "B3"
        sheet.append([scope])
        sheet.merge_cells(start_row=1, end_row=1, start_column=1, end_column=len(headings))
        sheet.append([title for _, title in headings])
        for i, record in enumerate(records, 3):
            for j, (key, _) in enumerate(headings, 1):
                cell = sheet.cell(i, j, record[key])
                if isinstance(record[key], str):
                    cell.data_type = "s"
                else:
                    cell.number_format = "#,##0.00"
        sheet.auto_filter.ref = f"A2:{get_column_letter(len(headings))}{sheet.max_row}"
        sheet.append(["الإجمالي"] + [result["totals"].get(k) for k, _ in headings[1:]])
        for index, color in ((1, "203D5C"), (2, "137A38"), (sheet.max_row, "203D5C")):
            for cell in sheet[index]:
                cell.font = Font(bold=True, color="FFFFFF")
                cell.fill = PatternFill("solid", fgColor=color)
                if index == sheet.max_row:
                    cell.number_format = "#,##0.00"
        for i, (k, _) in enumerate(headings, 1):
            sheet.column_dimensions[get_column_letter(i)].width = 44 if k == "description" else 24

    fill(assets, [("category", "الفئة"), columns[0], ("state", "الحالة"), *columns[1:]], result["rows"])
    fill(summary, [("description", "الفئة"), *[c for c in columns if c[0] in AMOUNTS]], result["groups"])
    wb.save(path)


class DepreciationReportScreen(ReportPrintMixin, ColumnChooserMixin, BaseScreen):
    MODULE = "rep"
    TARGET = "depreciation_report"
    ICON = "📉"
    TITLE = "تقرير الإهلاك"
    LIST_TITLE = "كشف الإهلاك حسب الفئة والأصل  •  المستندات المرحّلة فقط  •  بالجنيه المصري"
    EXIT_LAST = True
    SEARCH_PLACEHOLDER = "ابحث بكود الأصل أو اسمه…"
    COLUMNS = [("description", "الفئة / الأصل"), ("method", "الطريقة"),
               ("end_cost", "تكلفة آخر الفترة"), ("before", "مجمّع أول الفترة"),
               ("charge", "إهلاك الفترة"), ("removed", "مجمّع المستبعد"),
               ("accum", "مجمّع آخر الفترة"), ("book", "القيمة الدفترية")]
    DEFAULT_COLUMNS = ("description", *AMOUNTS)
    MONEY_START = 2

    def __init__(self, service=None, parent=None, prefs=None, today=None):
        self.service = service or DepreciationReportService()
        self.today = today or dt.date.today()
        self.latest = None
        self.result = None
        self.folded = set()
        self.page = 1
        self._ready = False
        self._init_columns(prefs, self.service.db)
        super().__init__(parent)
        self._order_toolbar()
        self.table.setWordWrap(False)
        self.table.verticalHeader().setDefaultSectionSize(35)
        self.table.horizontalHeader().setStyleSheet(
            f"QHeaderView::section {{background:{GREEN};color:white;font-weight:bold;padding:5px;}}")
        self.table.cellClicked.connect(self._click)
        self.export_button.setToolTip("تصدير كل الأصول المطابقة بصيغة إكسل أو CSV")
        self.timer = QTimer(self, interval=250, singleShot=True)
        self.timer.timeout.connect(self.run)
        self.search.textChanged.disconnect(self.refresh_list)
        self.search.textChanged.connect(self._search_changed)
        self.search.returnPressed.connect(self.run)
        self.refresh_screen()

    def build_form(self, box):
        QVBoxLayout(box)

    def arrange_content(self, content, form_box, list_box):
        form_box.hide()
        content.addWidget(list_box, 1)

    def _on_selection(self):
        pass

    def open_lookup(self):
        self.search.setFocus()
        self.search.selectAll()

    def _make_print_request(self):
        service = type(self.service)
        keyword = self.search.text().strip()
        scope = self.category_combo.currentText()
        if keyword:
            scope += f"  •  بحث «{keyword}»"
        return StatementRequest(
            settings=self.service.db.settings, service_type=service, load=service.report,
            filters=dict(date_from=self.result["first"], date_to=self.result["last"],
                         category_id=self.category_combo.currentData(), keyword=keyword),
            columns=tuple(self.shown_columns()), render=depreciation_pdf, options=dict(scope=scope),
        )

    def add_list_filters(self, layout):
        layout.removeWidget(self.search)
        filters = QHBoxLayout()
        layout.addLayout(filters)
        self.from_edit, self.to_edit = DateEdit(), DateEdit()
        for title, edit in (("من", self.from_edit), ("لحد", self.to_edit)):
            edit.setLocale(QLocale("ar_EG"))
            edit.setDisplayFormat("MMMM yyyy")
            edit.setKeyboardTracking(False)
            edit.setCalendarPopup(True)
            edit.dateChanged.connect(self.run)
            filters.addWidget(QLabel(title))
            filters.addWidget(edit, 2)
        self.category_combo = QComboBox()
        self.category_combo.currentIndexChanged.connect(self.run)
        filters.addWidget(QLabel("الفئة"))
        filters.addWidget(self.category_combo, 3)
        filters.addWidget(QLabel("الأصل"))
        filters.addWidget(self.search, 4)
        self.search.setClearButtonEnabled(True)
        tools = QHBoxLayout()
        layout.addLayout(tools)
        self.shortcuts = {}
        for key, text in (("last", "آخر شهر مرحّل"), ("three", "آخر ٣ شهور"), ("year", "من أول السنة")):
            button = QPushButton(text)
            button.setStyleSheet(CHIP_STYLE)
            button.setCheckable(True)
            button.clicked.connect(lambda checked=False, k=key: self._period(k))
            tools.addWidget(button)
            self.shortcuts[key] = button
        reset = QPushButton("إعادة ضبط")
        reset.setStyleSheet(CHIP_STYLE)
        reset.clicked.connect(self.reset)
        tools.addWidget(reset)
        tools.addStretch()
        self.period_note = QLabel()
        tools.addWidget(self.period_note)
        self.fold_button = QPushButton()
        self.fold_button.setStyleSheet(CHIP_STYLE)
        self.fold_button.clicked.connect(self._fold_all)
        tools.addWidget(self.fold_button)

        cards = QHBoxLayout()
        layout.addLayout(cards)
        self.cards = {}
        for key in ("end_cost", "charge", "accum", "book"):
            frame = QFrame()
            frame.setObjectName(key)
            color, bg = (GREEN, "#E7F7EC") if key == "book" else (NAVY, "white")
            frame.setStyleSheet(f"QFrame#{key} {{background:{bg};border:1px solid {BORDER_CARD};"
                                f"border-top:4px solid {color};border-radius:9px;}}")
            box = QVBoxLayout(frame)
            box.setContentsMargins(6, 5, 6, 6)
            box.setSpacing(2)
            caption, value = QLabel(dict(self.COLUMNS)[key]), QLabel("—")
            value.setStyleSheet(f"color:{color};font-size:17px;font-weight:bold;")
            for label in (caption, value):
                label.setAlignment(Qt.AlignCenter)
                box.addWidget(label)
            self.cards[key] = value
            cards.addWidget(frame, 1)
        self.note = QLabel()
        self.note.setAlignment(Qt.AlignCenter)
        self.note.setWordWrap(True)
        self.note.setStyleSheet(f"color:{NAVY};background:#EAF6EF;padding:5px;font-weight:bold;")
        layout.addWidget(self.note)
        self.previous, self.next_button = QPushButton("السابق"), QPushButton("التالي")
        for button, delta in ((self.previous, -1), (self.next_button, 1)):
            button.setStyleSheet(CHIP_STYLE)
            button.clicked.connect(lambda checked=False, d=delta: self._page(d))

    def _build_list_box(self):
        box = super()._build_list_box()
        layout = box.layout()
        layout.removeWidget(self.count_label)
        footer = QHBoxLayout()
        footer.addWidget(self.count_label, 1)
        footer.addWidget(self.previous)
        footer.addWidget(self.next_button)
        layout.addLayout(footer)
        return box

    def refresh_screen(self):
        if not self.same_viewer():
            self._clear()
            return
        initial = not self._ready
        old = self.category_combo.currentData()
        try:
            categories, self.latest = self.service.choices()
            with QSignalBlocker(self.category_combo):
                self.category_combo.clear()
                self.category_combo.addItem("كل الفئات", None)
                for cat in categories:
                    self.category_combo.addItem(cat["name_ar"], cat["id"])
                self.category_combo.setCurrentIndex(max(0, self.category_combo.findData(old)))
        except Exception as exc:
            self._clear()
            messages.show_error(self, "تعذّر تحميل الفئات", exc)
            return
        self._ready = True
        self.shortcuts["last"].setEnabled(self.latest is not None)
        self.period_note.setText("آخر شهر مرحّل  •  " + month_name(self.latest) if self.latest else "لسه مفيش إهلاك مرحّل")
        if initial:
            self._period("three")
        else:
            self.run()

    def _range(self, key):
        end = self.latest or month_start(self.today)
        start = end.replace(month=1) if key == "year" else add_months(end, -2 if key == "three" else 0)
        return start, end

    def _period(self, key):
        start, end = self._range(key)
        with QSignalBlocker(self.from_edit), QSignalBlocker(self.to_edit):
            self.from_edit.setDate(_qdate(start))
            self.to_edit.setDate(_qdate(end))
        self.run()

    def reset(self):
        with QSignalBlocker(self.category_combo), QSignalBlocker(self.search):
            self.category_combo.setCurrentIndex(0)
            self.search.clear()
        self._period("three")

    def _search_changed(self):
        self._clear()
        self.timer.start()

    def _clear(self):
        self.result = None
        self.update_extra_buttons()
        self.table.set_rows([])
        self.note.clear()
        self.count_label.clear()
        for label in self.cards.values():
            label.setText("—")
        for button in (self.previous, self.next_button, self.fold_button, self.export_button):
            button.setEnabled(False)

    def run(self):
        if not self._ready:
            return
        self.timer.stop()
        if not self.same_viewer():
            self._clear()
            return
        start, end = [month_start(_pydate(edit.date())) for edit in (self.from_edit, self.to_edit)]
        for key, button in self.shortcuts.items():
            button.setChecked(button.isEnabled() and (start, end) == self._range(key))
        if start > end:
            self._clear()
            self.note.setText("شهر البداية لازم يكون قبل شهر النهاية أو نفس الشهر.")
            return
        try:
            self.result = self.service.report(start, end, category_id=self.category_combo.currentData(),
                                              keyword=self.search.text())
        except Exception as exc:
            self._clear()
            messages.show_error(self, "تعذّر عرض تقرير الإهلاك", exc)
            return
        self.folded.clear()
        self.page = 1
        self.refresh_list()

    def _access(self):
        if not self.can_view_now():
            self._clear()
        return bool(self.result and self.result["rows"])

    def _page(self, delta):
        self.page += delta
        self.refresh_list()
        self.table.scrollToTop()

    def _fold_all(self):
        if not self._access():
            return
        ids = {g["category_id"] for g in self.result["groups"]}
        self.folded = set() if self.folded == ids else ids
        self.page = 1
        self.refresh_list()

    def _page_rows(self):
        # الفئة المطوية بتحجز سطر واحد. تكرار عنوان فئة ممتدة على صفحتين ما يكررش أصل ولا يغيّر الإجمالي.
        groups = self.result["groups"]
        sizes = [1 if g["category_id"] in self.folded else len(g["rows"]) for g in groups]
        pages = max(1, (sum(sizes) + PAGE_SIZE - 1) // PAGE_SIZE)
        self.page = min(max(1, self.page), pages)
        start = (self.page - 1) * PAGE_SIZE
        offset = 0
        rows = []
        for group, size in zip(groups, sizes):
            first, last = max(0, start-offset), min(size, start+PAGE_SIZE-offset)
            offset += size
            if first >= last:
                continue
            folded = group["category_id"] in self.folded
            title = f"{'◀' if folded else '▼'}  {group['description']}  ({len(group['rows'])})"
            rows.append(dict(group, description=title, group=True))
            if not folded:
                rows.extend(group["rows"][first:last])
        if groups:
            rows.append(dict(self.result["totals"], total=True, description="الإجمالي لكل الصفحات"))
        return rows, pages

    def refresh_list(self):
        if not self._ready or self.result is None:
            return
        if not self.can_view_now():
            self._clear()
            return
        count = len(self.result["rows"])
        groups = len(self.result["groups"])
        rows, pages = self._page_rows()
        self.previous.setEnabled(self.page > 1)
        self.next_button.setEnabled(self.page < pages)
        self.fold_button.setEnabled(bool(count))
        self.fold_button.setText("فتح كل الفئات" if groups and groups == len(self.folded) else "طيّ كل الفئات")
        self.update_extra_buttons()
        self.export_button.setEnabled(bool(count) and self.can("export"))
        self.count_label.setText(f"صفحة {self.page} من {pages}    •    {groups} فئة    •    {count} أصل خلال الفترة"
                                 "    •    اضغط على الفئة لطيّها أو على الأصل لمراجعة مستنداته" if count else "")
        amounts = self.result["totals"]
        for key, label in self.cards.items():
            label.setText(f"{amounts[key]:,.2f}")
        if count:
            self.note.setText(f"تكلفة آخر الفترة  {amounts['end_cost']:,.2f}  −  المجمّع  {amounts['accum']:,.2f}"
                              f"  =  القيمة الدفترية  {amounts['book']:,.2f}")
        else:
            self.note.setText("مفيش أصول مطابقة. غيّر الفترة أو البحث أو اضغط إعادة ضبط.")
        self._apply_columns()
        self.table.set_rows(rows)
        head = self.table.horizontalHeader()
        head.setStretchLastSection(False)
        head.setMinimumSectionSize(108)
        head.setSectionResizeMode(QHeaderView.Stretch)
        head.setSectionResizeMode(0, QHeaderView.Interactive)
        head.resizeSection(0, min(410, max(255, self.table.sizeHintForColumn(0)+16)))
        for i, row in enumerate(rows):
            for j, (key, _) in enumerate(self.COLUMNS):
                cell = self.table.item(i, j)
                cell.setToolTip(cell.text())
                if j == 0:
                    cell.setTextAlignment(Qt.AlignAbsolute | Qt.AlignRight | Qt.AlignVCenter)
                if row.get("total"):
                    bg, fg = NAVY, "white"
                elif row.get("group"):
                    bg, fg = "#E0E8F1", NAVY
                elif key == "book":
                    bg, fg = "#E5F6EB", GREEN
                elif key == "charge":
                    bg, fg = "#EFF5FC", "#194B82"
                elif j == 0:
                    bg, fg = "white", "#19569A"
                else:
                    continue
                cell.setBackground(QColor(bg))
                cell.setForeground(QColor(fg))
                font = cell.font()
                font.setBold(True)
                cell.setFont(font)

    @staticmethod
    def format_cell(key, value, row):
        if value is None:
            return "—" if key == "amount" else ""
        if key in AMOUNTS or key == "amount":
            return ltr(f"{value:,.2f}")
        if key == "booked":
            return value.strftime("%d/%m/%Y")
        if key == "description" and "id" in row:
            return "     " + value + (f"  ·  {row['state']}" if row["state"] else "")
        return str(value)

    def _click(self, index, column):
        if not self._access() or not 0 <= index < len(self.table.rows):
            return
        row = self.table.rows[index]
        if row.get("group"):
            self.folded.symmetric_difference_update({row["category_id"]})
            self.refresh_list()
        elif column == 0 and "id" in row:
            self._details(row)

    def _details(self, row):
        if not self._access():
            return
        dialog = QDialog(self)
        dialog.setWindowTitle(row["description"])
        dialog.resize(970, 480)
        layout = QVBoxLayout(dialog)
        title = QLabel(f"{row['category']}    •    {row['method']}    •    تكلفة الاقتناء  {row['cost']:,.2f}"
                       f"    •    الخردة  {row['salvage']:,.2f}    •    مجمّع أول الفترة  {row['before']:,.2f}")
        title.setTextFormat(Qt.PlainText)
        title.setWordWrap(True)
        title.setStyleSheet(f"color:white;background:{NAVY};font-weight:bold;padding:10px;")
        layout.addWidget(title)
        table = DataTable(DETAIL_COLUMNS, formatter=self.format_cell)
        table.set_rows(row["details"])
        head = table.horizontalHeader()
        head.setStretchLastSection(False)
        head.setSectionResizeMode(QHeaderView.Stretch)
        for col in (1, 3):
            head.setSectionResizeMode(col, QHeaderView.ResizeToContents)
        layout.addWidget(table, 1)
        note = ("المتأخر بيتحسب بتاريخ المستند، وشهر الإهلاك بيوضّح الشهر اللي القسط بيغطّيه."
                if row["details"] else "مفيش حركة إهلاك مرحّلة للأصل في الفترة دي.")
        if row["state"] in ("مباع", "مستبعد"):
            note += f"  خرج الأصل بقيمة دفترية {row['cost']-row['removed']:,.2f} ج.م."
        layout.addWidget(QLabel(note, wordWrap=True))
        footer = QHBoxLayout()
        footer.addWidget(QLabel(f"إهلاك الفترة  {row['charge']:,.2f}    •    مجمّع آخر الفترة  {row['accum']:,.2f}"
                                f"    •    الدفترية  {row['book']:,.2f}"), 1)
        close = QPushButton("إغلاق")
        close.setStyleSheet(CHIP_STYLE)
        close.clicked.connect(dialog.accept)
        footer.addWidget(close)
        layout.addLayout(footer)
        dialog.exec()
        dialog.deleteLater()

    def export_excel(self):
        owner = self.export_owner()
        if not self._access() or not self.can("export"):
            return
        report = self.result
        name = f"{self.TITLE} {report['first']:%Y-%m} - {report['last']:%Y-%m}"
        path, selected = QFileDialog.getSaveFileName(self, "تصدير تقرير الإهلاك", name, "Excel (*.xlsx);;CSV (*.csv)")
        if not path or owner != self.export_owner() or not self._access() or not self.can("export") or report is not self.result:
            return
        try:
            as_csv = path.lower().endswith(".csv") or (selected.startswith("CSV") and not path.lower().endswith(".xlsx"))
            extension = ".csv" if as_csv else ".xlsx"
            if not path.lower().endswith(extension):
                path += extension
            writer = write_csv if as_csv else write_excel
            with self.export_file(path, owner) as staged:
                writer(str(staged), report, self.shown_columns())
        except Exception as exc:
            messages.show_error(self, "تعذّر تصدير تقرير الإهلاك", exc)
            return
        messages.info(self, "تصدير تقرير الإهلاك", "اتصدّرت كل الصفحات." if as_csv else
                      "اتصدّرت كل الصفحات وإجماليات الفئات.")
