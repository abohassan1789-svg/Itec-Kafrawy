from app.printing.statement_job import StatementRequest
from app.services.errors import BusinessError
from app.ui.common import messages
from app.ui.common.statement_preview import StatementPreview


class InvoicePrintMixin:
    def _print_allowed(self):
        return (self.TARGET == self.PRINT_TARGET and self.mode == "view" and self.current_id is not None
                and self.can("view") and self.can("export"))

    def _make_print_request(self):
        if not self._print_allowed():
            raise BusinessError("افتح مستند محفوظ وتأكد من صلاحية العرض والتصدير.")
        return StatementRequest(
            settings=self.service.db.settings, service_type=self.PRINT_SERVICE,
            load=self.PRINT_SERVICE.invoice, filters=dict(invoice_id=self.current_id, version=self.current_version),
            columns=(), render=self.PRINT_RENDER, options={},
        )

    def _print_title(self):
        return ("فاتورة " if self.current_record["stock_kind"] == "invoice" else "بيان ") + self.PRINT_KIND

    def _make_preview(self):
        title = self._print_title()
        return StatementPreview(self, f"{title} {self.PRINT_SERVICE.label(self.current_record)}", self._make_print_request())

    def preview_invoice(self):
        self.update_extra_buttons()
        if not self._print_allowed():
            return
        try:
            preview = self._make_preview()
            try:
                preview.exec()
            finally:
                preview.deleteLater()
        except Exception as exc:
            messages.show_error(self, "تعذّرت معاينة المستند", exc)
