"""طباعة تقارير الشاشات بالأعمدة والفلاتر المختارة وقت الضغط."""
from PySide6.QtWidgets import QHBoxLayout

from app.printing.statement_job import StatementRequest
from app.printing.voucher_report import source_label
from app.services.errors import BusinessError
from app.ui.common import messages
from app.ui.common.statement_preview import StatementPreview


class ReportPrintMixin:
    def add_toolbar_buttons(self, layout: QHBoxLayout) -> None:
        self.run_button = self._button("عرض ▶", "primary", self.run)
        self.run_button.setToolTip("يعرض التقرير بالفلاتر اللي فوق")
        layout.addWidget(self.run_button)
        self.print_button = self._button("طباعة / PDF", "primary", self.preview_report)
        layout.addWidget(self.print_button)
        layout.addWidget(self.make_columns_button())

    def _order_toolbar(self) -> None:
        """عرض ▶ · طباعة · تصدير إكسل · ⚙ الأعمدة · تحديث · خروج."""
        layout = self.run_button.parentWidget().layout()
        buttons = (self.run_button, self.print_button, self.export_button, self.columns_button,
                   self.refresh_button, self.exit_button)
        for button in buttons:
            layout.removeWidget(button)
        for i, button in enumerate(buttons):
            layout.insertWidget(i, button)

    def update_extra_buttons(self) -> None:
        self.print_button.setEnabled(self.result is not None and self.can("view") and self.can("export"))

    def _make_preview(self):
        return StatementPreview(self, self.TITLE, self._make_print_request())

    def preview_report(self) -> None:
        self.update_extra_buttons()
        if not self.print_button.isEnabled():
            return
        try:
            preview = self._make_preview()
            try:
                preview.exec()
            finally:
                preview.deleteLater()
        except Exception as exc:  # noqa: BLE001
            messages.show_error(self, f"تعذّرت معاينة {self.TITLE}", exc)


class PagedReportPrintMixin(ReportPrintMixin):
    def _make_print_request(self) -> StatementRequest:
        filters = self.filters()
        dimensions = self._print_dimensions(filters)
        service = type(self.service)
        return StatementRequest(
            settings=self.service.db.settings, service_type=service, load=service.report,
            filters=dict(filters, page=1, page_size=None), columns=tuple(self.shown_columns()),
            render=self.render_pdf,
            options=dict(dimensions=tuple(dimensions), cards=self.print_cards, draft_bg=self.print_draft_bg),
        )


class TradeReportPrintMixin(PagedReportPrintMixin):
    def _print_dimensions(self, filters):
        for label, edit in (self._print_party(), ("الصنف", self.item_edit),
                            ("الفئة", self.category_edit), ("أمر التوريد", self.project_edit)):
            if edit.currentData() is None:
                raise BusinessError(f"راجع اختيار {label} قبل الطباعة. اختار قيمة من القائمة أو اختار الكل.")
        dimensions = []
        for key, label, edit in (("item_id", "الصنف", self.item_edit), ("category_id", "الفئة", self.category_edit),
                                 ("project_id", "أمر التوريد", self.project_edit)):
            if filters[key]:
                dimensions.append(f"{label} {edit.text()}")
        for combo in (self.warehouse_combo, self.kind_combo, self.stock_combo, self.pay_combo):
            if combo.currentData():
                dimensions.append(combo.currentText())
        return dimensions


class VoucherReportPrintMixin(PagedReportPrintMixin):
    def _print_dimensions(self, filters):
        for label, edit in (self._print_party(), ("أمر التوريد", self.project_edit)):
            if edit.currentData() is None:
                raise BusinessError(f"راجع اختيار {label} قبل الطباعة. اختار قيمة من القائمة أو اختار الكل.")
        dimensions = []
        if self.source_combo.currentData():
            kind = "treasury" if filters["treasury_id"] else "bank"
            dimensions.append(source_label(kind, self.source_combo.currentText().lstrip("💵🏦 ")))
        elif filters["source_kind"]:
            dimensions.append("الخزائن" if filters["source_kind"] == "treasury" else "البنوك")
        if filters["currency_code"]:
            dimensions.append("العملة " + filters["currency_code"])
        if filters["project_id"]:
            dimensions.append("أمر التوريد " + self.project_edit.text())
        if filters.get("with_advance"):
            dimensions.append("سندات بها دفعة مقدمة")
        if filters.get("with_vat"):
            dimensions.append("مصروفات عليها ض.ق.م")
        return dimensions
