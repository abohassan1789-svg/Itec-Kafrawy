"""أدوات مشتركة للاختبارات."""

from __future__ import annotations


def raw_close_year(db, year_code: str | None = None) -> None:
    """يقفل السنة (أو كل السنين) من غير قيد إقفال — **للاختبارات بس** (اختبارات «السنة المقفولة بتمنع الترحيل»).

    من 0058 مفيش سنة تتقفل من غير «إقفال السنة» (القيد + الترتيب + السنة خلصت + الجديدة موجودة)، والإعداد
    ``core.fiscal_year_raw_lock`` (SET LOCAL جوه نفس الـ transaction) بيعدّي الشروط دي بس — المسودات وفروق التكلفة
    لسه بتمنع زي ما هي.
    """
    with db.atomic() as tx:
        tx.execute("SELECT set_config('core.fiscal_year_raw_lock', 'on', true)")
        tx.execute("UPDATE core.fiscal_years SET status = 'closed', closed_at = now()"
                   + (" WHERE year_code = %s" if year_code else ""), [year_code] if year_code else None)


def check_column_chooser(screen, make_again, single_id, holder_key: str, tmp_path, monkeypatch) -> None:
    """«⚙ الأعمدة» في أي كشف فوق ``CashStatementScreen`` (خزينة · بنك · عميل · مورد — إجمالي وتفصيلي).

    الافتراضي = كل الأعمدة (زي قبل الميزة) · إخفاء وإظهار عمود · «البيان» ثابت · كلام صفوف الرصيد بيتنقل لأول عمود
    ظاهر والـ span محسوب منه · عمود الخزنة / الحساب / الطرف في «الكل» بس جوه اختيار المستخدم · الحفظ للمستخدم
    وشاشة جديدة بتفتح بيه · الإكسل بالأعمدة الظاهرة بس · «↺ الأعمدة الافتراضية».
    ``screen`` لازم يكون فاتح على «الكل»، و``single_id`` حساب / طرف ليه حركة في الفترة الحالية.
    """
    from openpyxl import load_workbook

    keys = [k for k, _t in screen.COLUMNS]
    titles = dict(screen.COLUMNS)
    ms = screen.MONEY_START

    def shown(s=screen) -> list[str]:
        return [keys[c] for c in range(len(keys)) if not s.table.isColumnHidden(c)]

    def check_label_rows(s=screen) -> None:
        anchor = keys.index(s._anchor)
        assert s._anchor == next(k for k in keys[:ms] if k in shown(s))
        others = [r for r, row in enumerate(s.table.rows) if row["kind"] != "line"]
        assert others
        for r in others:
            assert s.table.item(r, anchor).text() == s.table.rows[r]["label"]
            assert s.table.columnSpan(r, anchor) == (ms - anchor if ms - anchor > 1 else 1)

    # الافتراضي: كل الأعمدة · مفيش حاجة محفوظة · «البيان» ثابت · عمود الطرف «في الكل بس»
    assert screen.pref_key == f"{screen.TARGET}.columns" and screen.prefs.get(screen.pref_key) is None
    assert screen.visible_keys == keys and shown() == keys and screen._anchor == "entry_date"
    assert screen.columns_button.menu() is not None and set(screen.column_actions) == set(keys)
    assert "في «الكل» بس" in screen.column_actions[holder_key].text()
    assert not screen.column_actions["description"].isEnabled()
    check_label_rows()
    # إخفاء «التاريخ» ← الكلام على عمود الطرف (في «الكل»)
    screen.column_actions["entry_date"].setChecked(False)
    assert "entry_date" not in shown() and screen._anchor == holder_key
    check_label_rows()
    # حساب / طرف واحد ← عمود الطرف بيستخبى لوحده والكلام بيتنقل للي بعده
    screen.holder_edit.set_value(single_id)
    assert holder_key not in shown() and holder_key in screen.visible_keys
    check_label_rows()
    screen.column_actions["doc_type_name"].setChecked(False)
    assert "doc_type_name" not in shown()
    check_label_rows()
    saved = [k for k in keys if k not in ("entry_date", "doc_type_name")]
    assert screen.prefs.get(screen.pref_key) == saved == screen.visible_keys
    screen.set_column_visible("description", False)                    # ثابت
    assert "description" in shown() and screen.column_actions["description"].isChecked()
    # الإكسل بالأعمدة اللي ظاهرة بس (والكلام في أول عمود)
    target = tmp_path / f"{screen.TARGET}_columns.xlsx"
    monkeypatch.setattr("app.ui.screens.cash_statement_screen.QFileDialog.getSaveFileName",
                        lambda *_a, **_k: (str(target), ""))
    screen.export_excel()
    ws = load_workbook(target).active
    assert [c.value for c in ws[1]] == [titles[k] for k in shown()]
    assert screen.table.rows[0]["kind"] != "line" and ws.cell(2, 1).value == screen.table.rows[0]["label"]
    # شاشة جديدة (جهاز تاني لنفس المستخدم) بتفتح باختياره — وفي «الكل» عمود الطرف راجع
    again = make_again()
    try:
        assert again.visible_keys == saved and shown(again) == saved and again._anchor == holder_key
        check_label_rows(again)
    finally:
        again.close()
        again.deleteLater()
    # إخفاء عمود الطرف بإيد المستخدم ← مستخبي حتى في «الكل» · وإظهاره بيرجّعه
    screen.holder_edit.set_value(0)
    assert holder_key in shown()
    screen.column_actions[holder_key].setChecked(False)
    assert holder_key not in shown() and holder_key not in screen.prefs.get(screen.pref_key)
    check_label_rows()
    screen.column_actions[holder_key].setChecked(True)
    assert holder_key in shown()
    # ↺ الأعمدة الافتراضية
    screen.reset_columns()
    assert screen.visible_keys == keys == shown() and screen.prefs.get(screen.pref_key) == keys
    assert all(a.isChecked() for a in screen.column_actions.values()) and screen._anchor == "entry_date"
    check_label_rows()


def intercept_statement_preview(monkeypatch, check):
    """شغّل حلقة أحداث Qt لحد اكتمال الملف ثم افحص أزرار الإخراج الحقيقية."""
    from PySide6.QtCore import QEventLoop, QTimer
    from app.ui.common.statement_preview import StatementPreview

    def show(dialog):
        loop = QEventLoop()
        timeout = QTimer(dialog)
        timeout.setSingleShot(True)
        timeout.timeout.connect(loop.quit)
        dialog.ready.connect(loop.quit)
        dialog.finished.connect(loop.quit)
        dialog.show()
        try:
            timeout.start(15000)
            if dialog.is_building and not dialog.cancelled.is_set():
                loop.exec()
            assert timeout.isActive() and dialog.output_allowed()
            check(dialog)
        finally:
            timeout.stop()
            dialog.reject()

    monkeypatch.setattr(StatementPreview, "exec", show)


def preview_pages(dlg):
    """نص صفحات المعاينة بعد ما الملف يكمل، وبعدين تقفل."""
    from tests.test_statement_preview import wait_for

    try:
        wait_for(lambda: not dlg.is_building or dlg.cancelled.is_set())
        assert dlg.output_allowed()
        return [dlg.document.getAllText(i).text() for i in range(dlg.document.pageCount())]
    finally:
        dlg.reject()
        dlg.deleteLater()


def render_pages(screen, db, path, result=None, **changes):
    """يرسم طلب الطباعة اللي الشاشة بتعمله (بنتيجة متعدّلة لو اتبعتت) ويرجّع نص كل صفحة."""
    from PySide6.QtPdf import QPdfDocument
    from app.services.company_service import CompanyService

    req = screen._make_print_request()
    result = result or screen.service.report(**req.filters)
    path.write_bytes(req.render(result, CompanyService(db), req.columns, **{**req.options, **changes}))
    doc = QPdfDocument(screen)
    doc.load(str(path))
    return [doc.getAllText(i).text() for i in range(doc.pageCount())]


def check_print_guards(screen, shown, monkeypatch, tmp_path):
    """زرار «طباعة / PDF»: الإلغاء · الشعار الناقص · سحب الصلاحية قبل الحفظ · العرض والتصدير لازم الاتنين · فشل القراءة.

    shown: القايمة اللي ``messages.show_error`` بيحط فيها نص الخطأ.
    """
    import pytest
    from PySide6.QtWidgets import QFileDialog
    from app.security.session import SESSION
    from app.services.company_service import CompanyService
    from app.services.errors import BusinessError, PermissionDenied
    from tests.test_statement_preview import wait_for

    view, export = f"{screen.service.PERM}.view", f"{screen.service.PERM}.export"
    SESSION.start({"id": SESSION.user_id}, {view, export})
    dlg = screen._make_preview()
    dlg.reject()
    assert dlg.cancelled.is_set() and not dlg.output_allowed()
    dlg.deleteLater()
    with monkeypatch.context() as patch:
        patch.setattr(CompanyService, "get_logo", lambda self: (None, None))
        failed = screen._make_preview()
        wait_for(lambda: failed.cancelled.is_set())
        assert not failed.output_allowed() and "شعار" in shown.pop()
        failed.deleteLater()
    dlg = screen._make_preview()
    try:
        wait_for(lambda: not dlg.is_building)
        assert dlg.output_allowed()
        path = tmp_path / "denied.pdf"
        monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_: (str(path), ""))
        SESSION.reload_permissions({view})
        dlg.save_pdf()
        assert dlg.cancelled.is_set() and not path.exists()
    finally:
        dlg.reject()
        dlg.deleteLater()
    for granted in ({view}, {export}):
        SESSION.reload_permissions(granted)
        screen.update_extra_buttons()
        assert not screen.print_button.isEnabled()
        with pytest.raises(PermissionDenied):
            screen._make_print_request().build(None, lambda: False)
    SESSION.reload_permissions({view, export})

    def fail(*args, **kwargs):
        raise BusinessError("خطأ في القراءة")

    monkeypatch.setattr(screen.service, "report", fail)
    screen.run()
    assert not screen.print_button.isEnabled() and screen.result is None
