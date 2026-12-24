"""طباعة التقارير التي ترجع خدمتها كل الصفوف في طلب report واحد."""
from app.printing.statement_job import StatementRequest
from app.ui.common import messages
from app.ui.common.statement_preview import StatementPreview
from app.ui.screens.stock_report_base import StockReportBase


class PrintableReport(StockReportBase):
    def add_toolbar_buttons(self, layout):
        super().add_toolbar_buttons(layout)
        self.print_button = self._button("طباعة / PDF", "primary", self.preview_report)
        layout.addWidget(self.print_button)

    def _order_toolbar(self):
        super()._order_toolbar()
        self.run_button.parentWidget().layout().insertWidget(1, self.print_button)

    def _print_scope(self, filters):
        return ()

    def _print_options(self, filters):
        return {}

    def _print_loader(self):
        return type(self.service).report

    def _make_preview(self):
        service = type(self.service)
        filters = self.filters()
        request = StatementRequest(
            settings=self.service.db.settings, service_type=service, load=self._print_loader(),
            filters=filters, columns=tuple(self.shown_columns()), render=type(self).render_pdf,
            options=self._print_options(filters), scope_permissions=self._print_scope(filters),
        )
        return StatementPreview(self, self.TITLE, request)

    def _clear_result(self):
        super()._clear_result()
        self._enable_output(False)

    def _enable_output(self, count):
        enabled = bool(count) and self.can("view") and self.can("export")
        self.export_button.setEnabled(enabled)
        self.print_button.setEnabled(enabled)

    def preview_report(self):
        if not self._allowed() or not self.can("export") or not self.result["rows"]:
            return
        try:
            preview = self._make_preview()
            try:
                preview.exec()
            finally:
                preview.deleteLater()
        except Exception as exc:
            messages.show_error(self, f"تعذّرت معاينة {self.TITLE}", exc)
