"""تقريرين «👤 كشف حساب عميل إجمالي» و«👤 كشف حساب عميل تفصيلي» — المرحلة 12 «التقارير» (النموذج 1 في
``mockups/phase12/02_customer_statement.html`` — قرارات المستخدم 2026-12-10).

```
┌ [عرض ▶] [تصدير إكسل] [تحديث] [خروج]                                                              ┐
│ العميل [👥 كل العملاء / 1 — شركة النور…] 🔍  أمر التوريد [كل الأوامر ▾]  العملة [▾]  من [..]  إلى [..] │
│ (الشهر ده) (آخر شهرين) (آخر 3 شهور) (من أول السنة) (السنة كلها)  نوع المستند [▾]  بحث [….]  ☐ المسودات │
│ 👤 1  شركة النور للمقاولات — المجموعة · 📞 · السداد 30 يوم · حد الائتمان 5,000 — مستخدم 31%          │
│ ┌ رصيد أول المدة ┐ ┌ عليه ┐ ┌ له ┐ ┌ الرصيد المستحق ┐                                                 │
│ ╔ التاريخ │ (العميل) │ نوع المستند │ رقمه │ البيان │ أمر التوريد │ عليه │ له │ الرصيد ╗ ┌ ملخص بالنوع ┐ │
│ 📄 للعلم: شيكات لسه في الحافظة / تحت التحصيل = …                                                    │
└ N حركة · دبل كليك على السطر = يفتح المستند                              › السابق صفحة 1 من 1 التالي ‹ ┘
```
* **بتفتح على «👥 كل العملاء» وآخر شهرين** (قرار المستخدم 2026-12-10: «العميل مش شرط») — عمود «العميل» بيظهر
  في «كل العملاء» بس، واختيار عميل بيطلّع بياناته وحد الائتمان · العملة = الحركات بالعملة دي بس · «أمر التوريد»
  عمود وفلتر.
* التفصيلي: نفس الشاشة بأعمدة الأكسس (التاريخ · نوع العملية · البيان · الكمية · السعر · القيمة · تحصيل نقدي ·
  تحصيل بشيك / بنك · الرصيد التراكمي) و5 كروت على حسب الأعمدة.
الشاشة مشتركة مع الخزينة والبنك في :mod:`app.ui.screens.cash_statement_screen` · الصلاحيات
``rep.customer_statement.view`` / ``.export`` و``rep.customer_statement_detail.view`` / ``.export``.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout

from app.services.customer_statement_service import CustomerDetailStatementService, CustomerStatementService
from app.ui.common import messages
from app.ui.common.theme import GREEN, TEXT_MUTED
from app.ui.screens.account_statement_screen import _pydate, ltr
from app.ui.screens.cash_statement_screen import (
    ALL_ID,
    IN_COLOR,
    NEG_COLOR,
    OUT_COLOR,
    PERIOD_CHIPS,
    CashStatementScreen,
    money,
)

__all__ = ["CustomerDetailStatementScreen", "CustomerStatementScreen"]

DEBIT_COLOR, CREDIT_COLOR = OUT_COLOR, IN_COLOR        # عليه أحمر · له أخضر (النموذج 1)
CHEQUE_STYLE = ("QLabel { background:#FFFBEB; color:#92400E; border:1px solid #FDE68A; border-radius:6px; "
                "padding:6px 10px; font-weight:700; }")
INFO_OK, INFO_WARN = "#087443", "#B91C1C"


def qty_text(value: Any) -> str:
    if value in (None, ""):
        return ""
    return f"{Decimal(value):,.6f}".rstrip("0").rstrip(".")


class CustomerStatementScreen(CashStatementScreen):
    TARGET = "customer_statement"
    TITLE = "كشف حساب عميل إجمالي"
    ICON = "👤"
    LIST_TITLE = "كشف حساب عميل إجمالي"
    COLUMNS = [("entry_date", "التاريخ"), ("customer_name", "العميل"), ("doc_type_name", "نوع المستند"),
               ("doc_no", "رقم المستند"), ("description", "البيان"), ("project_code", "أمر التوريد"),
               ("debit", "عليه (مدين)"), ("credit", "له (دائن)"), ("balance", "الرصيد")]
    HOLDER_KEY = "customer_id"
    HOLDER_LABEL = "العميل"
    HOLDER_ICON = "👤"
    HOLDERS_TITLE = "العملاء"
    ALL_TEXT = "👥 كل العملاء"
    COUNT_NOUN = "عميل"
    PLACEHOLDER = "اكتب كود العميل أو اسمه…"
    IN_TITLE, OUT_TITLE = "عليه", "له"
    GROUP_KEY = "project_id"                 # «أمر التوريد» مكان فلتر «البنك»
    GROUP_LABEL = "أمر التوريد"
    GROUP_ALL = "كل الأوامر"
    HOLDER_COL = 1                              # «العميل» — في «كل العملاء» بس
    LABEL_SPAN = 6
    MONEY_COLORS = {"debit": DEBIT_COLOR, "credit": CREDIT_COLOR}
    RIGHT_KEYS = ("description",)
    CARDS = (("prev", "رصيد أول المدة", "#2563EB", "#111827", "#FFFFFF"),
             ("debit", "عليه (فواتير وغيرها)", "#DC2626", DEBIT_COLOR, "#FFFFFF"),
             ("credit", "له (تحصيل ومردودات)", "#16A34A", CREDIT_COLOR, "#FFFFFF"),
             ("end", "الرصيد المستحق", GREEN, GREEN, "#E8F5EC"))
    TYPE_HEADERS = ("النوع", "عدد", "عليه", "له")
    TYPE_COLORS = (DEBIT_COLOR, CREDIT_COLOR)
    PERIOD_CHIPS = PERIOD_CHIPS[:1] + (("two", "آخر شهرين"),) + PERIOD_CHIPS[1:]

    @staticmethod
    def make_service() -> CustomerStatementService:
        return CustomerStatementService()

    @property
    def customer_edit(self):  # noqa: ANN201
        return self.holder_edit

    @property
    def project_combo(self):  # noqa: ANN201
        return self.group_combo

    # ---- البناء ------------------------------------------------------------
    def _build_header(self) -> QFrame:
        card = super()._build_header()
        self.info_label = QLabel("")
        self.info_label.setTextFormat(Qt.RichText)
        self.info_label.setStyleSheet("font-weight:700;")
        self.info_label.setWordWrap(True)
        card.layout().addWidget(self.info_label)
        return card

    def _build_footer(self) -> QVBoxLayout:
        box = QVBoxLayout()
        box.setSpacing(6)
        self.cheques_label = QLabel("")
        self.cheques_label.setStyleSheet(CHEQUE_STYLE)
        self.cheques_label.setWordWrap(True)
        self.cheques_label.hide()
        box.addWidget(self.cheques_label)
        footer: QHBoxLayout = super()._build_footer()
        box.addLayout(footer)
        return box

    def add_list_filters(self, layout: QVBoxLayout) -> None:
        super().add_list_filters(layout)
        self.find_edit.setPlaceholderText("🔍 بحث في البيان / العميل / الرقم / أمر التوريد…")

    # ---- الاختيارات والفلاتر -------------------------------------------------------
    def _load_choices(self) -> None:
        try:
            self._holders = self.service.holders()
        except Exception as exc:  # noqa: BLE001
            messages.show_error(self, "تعذّر تحميل العملاء", exc)
            self._holders = []
        self._fill_holders(self.holder_edit.currentData())
        self._load_customer_choices()

    def _fill_holders(self, keep: Any) -> None:
        rows = [(ALL_ID, "0", self.ALL_TEXT)]
        for h in self._holders:
            text = f"{h['code']} — {h['name']}"
            if h["currency_code"] != "EGP":
                text += f" ({h['currency_code']})"
            if not h.get("is_active", True):
                text += self.INACTIVE_TEXT
            rows.append((int(h["id"]), str(h["code"]), text))
        ids = [r[0] for r in rows]
        self.holder_edit.blockSignals(True)
        self.holder_edit.set_items(rows, keep if keep in ids else ALL_ID)
        self.holder_edit.blockSignals(False)

    def _load_customer_choices(self) -> None:
        """عملات الحركات وأوامر التوريد (بتوع العميل — أو كل العملاء) — بيتغيّروا مع العميل."""
        cid = self.holder_edit.currentData() or None
        keep_cur, keep_prj = self.currency_combo.currentData(), self.group_combo.currentData()
        try:
            currencies = self.service.currencies(cid)
            projects = self.service.projects(cid)
        except Exception as exc:  # noqa: BLE001
            messages.show_error(self, "تعذّر تحميل بيانات العميل", exc)
            currencies, projects = [], []
        for combo, all_text, items, keep in (
                (self.currency_combo, "كل العملات", [(c, c) for c in currencies], keep_cur),
                (self.group_combo, self.GROUP_ALL, [(int(p["id"]), f"{p['code']} — {p['name']}") for p in projects],
                 keep_prj)):
            combo.blockSignals(True)
            combo.clear()
            combo.addItem(all_text, None)
            for value, text in items:
                combo.addItem(text, value)
            index = combo.findData(keep) if keep is not None else 0
            combo.setCurrentIndex(max(0, index))
            combo.blockSignals(False)

    def _lookup_columns(self) -> list[tuple[str, str]]:
        return [("code", "الكود"), ("name", "العميل"), ("group", "المجموعة"), ("currency", "العملة")]

    def _lookup_row(self, h: dict) -> dict:
        return super()._lookup_row(h) | {"group": h.get("group_name") or ""}

    def _find_holder(self) -> None:
        from app.ui.dialogs.lookup_dialog import LookupDialog

        rows = [{"id": ALL_ID, "code": "—", "name": self.ALL_TEXT, "group": "الكل", "currency": "الكل"}]
        dialog = LookupDialog(self.HOLDERS_TITLE, self._lookup_columns(),
                              rows + [self._lookup_row(h) for h in self._holders], parent=self)
        if dialog.exec() and dialog.selected_id is not None:
            self.holder_edit.set_value(dialog.selected_id)

    def _on_holder(self, value: Any) -> None:
        if value is not None:
            self._load_customer_choices()
            self.run()

    def _on_currency(self, _index: int) -> None:
        self.run()

    def filters(self) -> dict[str, Any]:
        value = self.holder_edit.currentData()
        return {"customer_id": int(value) if value else None, "currency": self.currency_combo.currentData(),
                "project_id": self.group_combo.currentData(),
                "date_from": _pydate(self.from_edit.date()), "date_to": _pydate(self.to_edit.date()),
                "include_drafts": self.drafts_check.isChecked(), "source_type": self.type_combo.currentData(),
                "search": self.find_edit.text().strip()}

    def refresh_screen(self) -> None:
        keep = self.holder_edit.currentData()
        self._load_choices()
        self._fill_holders(keep)
        self._load_customer_choices()
        self.refresh_list()

    # ---- البيانات ----------------------------------------------------------
    def format_cell(self, key: str, value: Any, row: dict) -> str:
        if row.get("kind") == "line" and key in ("project_code", "customer_name"):
            return value or ""
        return super().format_cell(key, value, row)

    def _update_header(self) -> None:
        res = self.result
        if res is None:
            self.title_label.setText(f"{self.HOLDER_ICON} {self.TITLE}")
            self.summary_label.setText("")
            self.info_label.setText("")
            self.count_label.setText("")
            self.cheques_label.hide()
            self._update_paging()
            return
        c = res["customer"]
        title = self.ALL_TEXT if c is None else f"{self.HOLDER_ICON} {ltr(c['code'])}  {c['name']}"
        if res.get("currency"):
            title += f"  — حركات عملة {res['currency']} بس"
        if res.get("project_id"):
            title += f"  — أمر التوريد {self.group_combo.currentText().split(' — ')[0]}"
        self.title_label.setText(title)
        state = "شامل المسودات" if res["include_drafts"] else "المرحّل بس"
        self.summary_label.setText(
            f"من {ltr(res['date_from'].strftime('%d-%m-%Y'))} إلى {ltr(res['date_to'].strftime('%d-%m-%Y'))} · "
            f"{state} · الأرصدة بالجنيه زي دفتر الأستاذ")
        if c is None:
            self.info_label.setText(
                f"<span style='color:{TEXT_MUTED}'>الرصيد = إجمالي أرصدة العملاء · التحويل من عميل لعميل مابيظهرش "
                "(صافيه صفر) · اختار عميل عشان بياناته وحد الائتمان</span>")
            self._update_footer(res, "للعملاء")
            return
        parts = [f"المجموعة: {c.get('group_name') or '—'}"]
        if c.get("mobile"):
            parts.append(f"📞 {ltr(c['mobile'])}")
        parts.append(f"السداد: {c.get('payment_terms_days') or 0} يوم")
        if c["currency_code"] != "EGP":
            parts.append(f"عملة العميل {c['currency_code']} — الأرقام بالجنيه")
        text = " · ".join(parts)
        if res["credit_limit"]:
            used = res["credit_used"]
            color = INFO_WARN if used > 100 else INFO_OK
            warn = " — ⚠ متجاوز" if used > 100 else ""
            limit, pct = ltr(f"{res['credit_limit']:,.2f}"), ltr(f"{used:,.0f}%")
            text += f" · <span style='color:{color}'>حد الائتمان {limit} — مستخدم {pct}{warn}</span>"
        else:
            text += f" · <span style='color:{TEXT_MUTED}'>من غير حد ائتمان</span>"
        self.info_label.setText(text)
        self._update_footer(res, "للعميل")

    def _update_footer(self, res: dict[str, Any], who: str) -> None:
        """سطر عدد الحركات (أو «مفيش حركة» وتاريخ آخر حركة) + الشيكات اللي في الحافظة."""
        shown = f"{res['shown']:,} من {res['lines']:,} حركة (فلتر)" if res["filtered"] else f"{res['lines']:,} حركة"
        if not res["lines"] and not res["filtered"]:
            last = res.get("last_move")
            hint = (f"آخر حركة {ltr(last.strftime('%d-%m-%Y'))} — غيّر «من» / «إلى»" if last
                    else "مفيش حركات مترحّلة خالص")
            self.count_label.setText(f"⚠ مفيش حركة {who} في الفترة دي · {hint}")
        else:
            self.count_label.setText(f"{shown} في الفترة · دبل كليك على السطر = يفتح المستند")
        if res["cheques"]:
            listed = " · ".join(f"شيك {ch['cheque_no']} {ch.get('bank_name') or ''} يستحق "
                                f"{ch['due_date'].strftime('%d-%m-%Y')} {ch['status_name']}"
                                + (f" ({ch['customer_name']})" if res["is_all"] else "")
                                for ch in res["cheques"][:5])
            more = f" · و{len(res['cheques']) - 5} كمان" if len(res["cheques"]) > 5 else ""
            source = "العملاء" if res["is_all"] else "العميل"
            self.cheques_label.setText(
                f"📄 للعلم: شيكات من {source} لسه في الحافظة / تحت التحصيل = {res['cheques_total']:,.2f} "
                f"({listed}{more}) — نزلت من الرصيد يوم الاستلام، ولو رجعت بترجع على العميل · الرصيد + الشيكات = "
                f"{res['end'] + res['cheques_total']:,.2f}")
            self.cheques_label.show()
        else:
            self.cheques_label.hide()
        self._update_paging()

    def _card_note(self, key: str, res: dict[str, Any]) -> str:
        if key == "end":
            side = ("على العملاء" if res["end"] >= 0 else "للعملاء") if res["is_all"] else (
                "عليه" if res["end"] >= 0 else "له")
            return f"في {res['date_to'].strftime('%d-%m-%Y')} — {side}"
        return super()._card_note(key, res)


class CustomerDetailStatementScreen(CustomerStatementScreen):
    """«كشف حساب عميل تفصيلي» — أعمدة الأكسس: الأصناف · تحصيل نقدي · تحصيل بشيك / بنك · الرصيد التراكمي."""

    TARGET = "customer_statement_detail"
    TITLE = "كشف حساب عميل تفصيلي"
    LIST_TITLE = "كشف حساب عميل تفصيلي"
    COLUMNS = [("entry_date", "التاريخ"), ("customer_name", "العميل"), ("doc_type_name", "نوع العملية"),
               ("description", "البيان"), ("qty", "الكمية"), ("price", "السعر"), ("value", "القيمة"),
               ("cash", "تحصيل نقدي"), ("bank", "تحصيل بشيك / بنك"), ("balance", "الرصيد التراكمي")]
    LABEL_SPAN = 6
    MONEY_COLORS = {"value": DEBIT_COLOR, "cash": CREDIT_COLOR, "bank": CREDIT_COLOR}
    CARDS = (("prev", "رصيد أول المدة", "#2563EB", "#111827", "#FFFFFF"),
             ("value", "القيمة (مبيعات وغيرها)", "#DC2626", DEBIT_COLOR, "#FFFFFF"),
             ("cash", "تحصيل نقدي", "#16A34A", CREDIT_COLOR, "#FFFFFF"),
             ("bank", "تحصيل بشيك / بنك", "#0EA5E9", CREDIT_COLOR, "#FFFFFF"),
             ("end", "الرصيد المستحق", GREEN, GREEN, "#E8F5EC"))

    # العناوين الطويلة على سطرين في الجدول بس (الإكسل بالعنوان كامل في سطر) — عشان الجدول يكفي على 1366.
    HEADER_LINES = {"cash": "تحصيل\nنقدي", "bank": "تحصيل\nبشيك / بنك", "balance": "الرصيد\nالتراكمي"}

    @staticmethod
    def make_service() -> CustomerDetailStatementService:
        return CustomerDetailStatementService()

    def _wrap_table(self) -> None:
        super()._wrap_table()
        for c, (key, _title) in enumerate(self.COLUMNS):
            if key in self.HEADER_LINES:
                self.table.horizontalHeaderItem(c).setText(self.HEADER_LINES[key])

    def format_cell(self, key: str, value: Any, row: dict) -> str:
        kind = row.get("kind")
        if kind == "total" and key in ("value", "cash", "bank"):
            return f"{Decimal(row[key]):,.2f}"
        if kind == "line":
            if key == "qty":
                return qty_text(value)
            if key in ("price", "value", "cash", "bank"):
                text = money(value)
                return "\u200e" + text if text and Decimal(value) < 0 else text      # السالب على الشمال (RTL)
        return super().format_cell(key, value, row)

    def _paint_line(self, r: int, row: dict) -> None:
        col = {key: c for c, (key, _t) in enumerate(self.COLUMNS)}
        if not row.get("first"):                       # سطور الصنف التانية: التاريخ والعميل والنوع باهتين
            for key in ("entry_date", "customer_name", "doc_type_name"):
                item = self.table.item(r, col[key])
                if item is not None:
                    item.setForeground(QBrush(QColor(TEXT_MUTED)))
        doc = self.table.item(r, col["doc_type_name"])
        if doc is not None:
            doc.setToolTip(f"{row.get('doc_no') or ''}  {row.get('project_code') or ''}".strip())
        if row.get("source_type") in ("sales_invoice", "sales_return") and not row.get("is_item"):
            desc = self.table.item(r, col["description"])
            if desc is not None:
                desc.setForeground(QBrush(QColor(TEXT_MUTED)))
        for key in ("value", "cash", "bank"):
            item = self.table.item(r, col[key])
            if item is not None and item.text().startswith("\u200e"):
                item.setForeground(QBrush(QColor(NEG_COLOR)))

    def _card_note(self, key: str, res: dict[str, Any]) -> str:
        if key in ("value", "cash", "bank"):
            return f"{res[f'{key}_count']:,} حركة"
        return super()._card_note(key, res)
