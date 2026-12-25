"""أدوات مشتركة للاختبارات."""

from __future__ import annotations


def with_costs(service, data: dict) -> dict:
    """فاتورة بيع وسطورها عليها سعر تكلفة، زي المستخدم اللي بيختار من قايمة الشاشة: السعر اللي عليه أكبر رصيد.

    للاختبارات اللي التكلفة مش موضوعها. ``service`` = ``SalesInvoiceService`` (القايمة نفسها ``cost_layers``)."""
    lines = []
    for ln in data["lines"]:
        if "layer_cost" not in ln:
            rows = service.cost_layers(ln["item_id"], ln.get("warehouse_id") or data["warehouse_id"],
                                       ln.get("stock_kind") or data.get("stock_kind") or "invoice", data["invoice_date"])
            ln = {**ln, "layer_cost": max(rows, key=lambda r: r["qty"])["cost"] if rows else None}
        lines.append(ln)
    return {**data, "lines": lines}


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


def cash_balance_gaps(db) -> list[dict]:
    """كل (خزنة / بنك + عملة) رصيده الجاهز (0087) مش زي دفتر اليومية — لازم فاضية دايماً."""
    return db.fetch_all(
        "WITH cash AS (SELECT account_id FROM cash.treasuries UNION ALL SELECT account_id FROM cash.bank_accounts), "
        "ledger AS (SELECT l.account_id, l.currency_code, sum(l.debit - l.credit) AS amount, "
        " coalesce(sum(sign(l.debit - l.credit) * l.amount_fc), 0) AS fc FROM acc.journal_lines l "
        " JOIN acc.journal_entries e ON e.id = l.entry_id AND e.status = 'posted' JOIN cash USING (account_id) GROUP BY 1, 2), "
        "ready AS (SELECT account_id, currency_code, sum(amount) AS amount, sum(amount_fc) AS fc "
        " FROM acc.cash_balance_moves GROUP BY 1, 2) "
        "SELECT coalesce(l.account_id, r.account_id) AS account_id, l.amount AS ledger, r.amount AS ready, l.fc, r.fc AS ready_fc "
        "FROM ledger l FULL JOIN ready r ON r.account_id = l.account_id AND r.currency_code IS NOT DISTINCT FROM l.currency_code "
        "WHERE (coalesce(l.amount, 0), coalesce(l.fc, 0)) <> (coalesce(r.amount, 0), coalesce(r.fc, 0))")


def run_two_devices(first, second) -> list[str]:
    """جهازين في نفس اللحظة: كل واحد ``(العملية، الكائن، اسم الخطوة)`` ← نتيجة كل واحد («ok» أو الخطأ) بالترتيب.

    كل جهاز بيقف بعد الخطوة (اللي بتاخد القفل) لحد ما التاني يوصل لخطوته — أو ثانية لو التاني مستني القفل (ده المطلوب).
    كده لو ترتيب القفل غلط الـ deadlock بيحصل كل مرة مش بالصدفة.
    """
    import threading

    meet = threading.Barrier(2)
    results = ["", ""]

    def then_meet(fn):
        def run(*args, **kw):
            value = fn(*args, **kw)
            try:
                meet.wait(1)
            except threading.BrokenBarrierError:
                pass
            return value
        return run

    def device(n, job):
        try:
            job()
            results[n] = "ok"
        except Exception as exc:  # noqa: BLE001
            results[n] = f"{type(exc).__name__}: {exc}"

    threads = []
    for n, (job, owner, step) in enumerate((first, second)):
        setattr(owner, step, then_meet(getattr(owner, step)))
        threads.append(threading.Thread(target=device, args=(n, job)))
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    return results


def check_lines_report(service, filters: list[dict], **period) -> None:
    """تقرير المبيعات / المشتريات: الصفحات ورا بعض = التقرير كله، والإجماليات والأعداد = جمع السطور — مع كل فلتر."""
    amounts = ("discount", "net", "vat", "total")
    for kw in filters:
        kw = period | kw
        full = service.report(page_size=None, **kw)
        lines = [r for r in full["rows"] if r["kind"] == "line"]
        assert lines and len(lines) == full["lines"] and full["pages"] == 1, kw
        counted = [r for r in lines if r.get("counted", True)]
        for name in amounts:
            assert full[name] == sum(r[name] for r in counted), (kw, name)
        assert full["docs"] == len({(r["doc_kind"], r["doc_id"]) for r in counted}), kw
        if "cost" in full:
            costed = [r for r in counted if r["cost"] is not None]
            assert full["cost"] == sum(r["cost"] for r in costed), kw
            assert full["profit"] == sum(r["net"] - r["cost"] for r in costed), kw
        assert service.report(page=9, page_size=None, **kw) == full, kw                 # من غير صفحات ← كله برضه
        for size in (1, 2, 3):
            pages = [service.report(page=n, page_size=size, **kw) for n in range(1, -(-len(lines) // size) + 1)]
            assert {p["pages"] for p in pages} == {len(pages)} and [p["page"] for p in pages] == list(
                range(1, len(pages) + 1)), kw
            rows = [{k: v for k, v in r.items() if k != "id"} for p in pages for r in p["rows"]]
            assert rows == [{k: v for k, v in r.items() if k != "id"} for r in full["rows"]], (kw, size)
            assert service.report(page=len(pages) + 1, page_size=size, **kw)["page"] == 1          # اتشالت ← الأولى


def check_custom_plans(db, run) -> None:
    """تكرار التقرير في نفس الجلسة مايحوّلش القاعدة لخطة عامة محفوظة (بتبقى أبطأ بكتير على البيانات الكبيرة)."""
    before = [r["name"] for r in db.fetch_all("SELECT name FROM pg_prepared_statements")]       # بتاعة تجهيز البيانات
    for _ in range(12):
        run()
    plans = db.fetch_all("SELECT generic_plans, custom_plans FROM pg_prepared_statements WHERE name <> ALL(%s) "
                         "AND cardinality(parameter_types) > 0 AND statement ~* '^\\s*(select|with)'", [before])
    assert plans and all(p["generic_plans"] == 0 and p["custom_plans"] > 0 for p in plans)


def check_paged_report(db, report, cases, totals, detail_word) -> None:
    """تقرير بصفحات (سندات / مصروفات): الصفحات ورا بعض = التقرير الكامل بنفس الإجماليات لكل فلتر · التفاصيل
    (``detail_word`` في الاستعلام) بتتجهّز لسطور الصفحة بس، ومع البحث مرة واحدة للإجماليات والصفحة · التكرار بخطط خاصة."""
    import psycopg

    def body(result):
        return [{k: v for k, v in r.items() if k != "id"} for r in result["rows"]]

    check_custom_plans(db, lambda: report(**cases[0]))            # الأول: قبل ما الاستعلامات تتحضّر
    for kw in cases:
        full = report(page_size=None, **kw)
        assert full["pages"] == 1
        rows, page = [], 1
        while True:
            part = report(page_size=2, page=page, **kw)
            assert {k: part[k] for k in totals} == {k: full[k] for k in totals}, kw
            assert part["pages"] == max(1, -(-full["docs"] // 2)), kw
            rows += body(part)
            if page >= part["pages"]:
                break
            page += 1
        assert rows == body(full), kw
    seen: list[str] = []
    real = psycopg.Cursor.execute

    def spy(self, query, params=None, **kw):
        seen.append(" ".join(str(query).split()))
        return real(self, query, params, **kw)

    psycopg.Cursor.execute = spy
    try:
        for kw in cases:
            seen.clear()
            report(page_size=2, page=2, **kw)
            detailed = [q for q in seen if detail_word in q]
            assert not [q for q in seen if "count(*) OVER" in q], kw
            if kw.get("search"):
                assert len(detailed) <= 2 and all("= ANY(" in q for q in detailed[1:]), kw      # مرة للبحث + تفاصيل الصفحة
            else:
                assert len(detailed) <= 1 and all("= ANY(" in q for q in detailed), kw
    finally:
        psycopg.Cursor.execute = real


def random_cash_entries(db, count=120, seed=3) -> None:
    """قيود نقدية وهمية بكل الأشكال: سطرين · تحويل داخلي (وبعمولة) · قيد مركب · كذا سطر نقدية · مسودات · قيود آلية."""
    import datetime as dt
    import random

    rng = random.Random(seed)
    cash, other = ["110101", "110201"], ["4101", "5202", "1202", "2102", "36", "34", "1104"]
    ids = {r["code"]: r["id"] for r in db.fetch_all("SELECT id, code FROM acc.accounts WHERE code = ANY(%s)", [cash + other])}
    sources = [r["code"] for r in db.fetch_all(
        "SELECT code FROM acc.posting_doc_types WHERE code = ANY(%s)",
        [["sales_receipt", "expense", "fx_revaluation", "opening_balance", "fixed_asset", "asset_disposal"]])]
    year = db.fetch_value("SELECT id FROM core.fiscal_years WHERE year_code = '2026'")
    for n in range(count):
        shape = rng.choice(["two", "two", "split", "split", "transfer", "any", "any"])
        if shape == "two":
            amount = rng.randrange(1, 500)
            lines = [(rng.choice(cash), amount), (rng.choice(other + cash), -amount)]
        elif shape == "split":                                   # سطر نقدية قصاده كذا حساب بنفس المبلغ
            parts = [rng.randrange(1, 300) for _ in range(rng.randrange(2, 5))]
            lines = [(rng.choice(cash), sum(parts))] + [(rng.choice(other), -p) for p in parts]
        elif shape == "transfer":                                # تحويل داخلي بعمولة
            amount, fee = rng.randrange(50, 500), rng.choice([0, 0, 5])
            lines = [("110201", -amount - fee), ("110101", amount)] + ([("5202", fee)] if fee else [])
        else:
            lines = [(rng.choice(cash + other), rng.choice([1, -1]) * rng.randrange(1, 400))
                     for _ in range(rng.randrange(2, 7))]
            gap = -sum(a for _c, a in lines)
            if gap:
                lines.append((rng.choice(cash + other), gap))
        if rng.random() < 0.5:
            lines = [(code, -amount) for code, amount in lines]
        rng.shuffle(lines)
        source = rng.choice(sources) if rng.random() < 0.3 else "manual"
        entry = db.fetch_value(
            "INSERT INTO acc.journal_entries(entry_date,fiscal_year_id,description,source_type,source_id,source_no) "
            "VALUES (%s,%s,%s,%s,%s,%s) RETURNING id",
            [dt.date(2026, 4, 1) + dt.timedelta(days=rng.randrange(40)), year, f"حركة {n % 9} بيان",
             source, 1000 + n if source != "manual" else None, f"DOC-{n}" if source != "manual" else None])
        for no, (code, amount) in enumerate(lines, 1):
            db.execute("INSERT INTO acc.journal_lines(entry_id,line_no,account_id,debit,credit,description) "
                       "VALUES (%s,%s,%s,%s,%s,%s)",
                       [entry, no, ids[code], max(amount, 0), max(-amount, 0), rng.choice([None, "", f"سطر {no}"])])
        if n % 8:
            db.execute("UPDATE acc.journal_entries SET status='posted' WHERE id=%s", [entry])


def check_screen_pages(screen, module, monkeypatch, tmp_path, size: int | None = None) -> None:
    """شاشة كشف / تقرير فاتحة على أكتر من صفحة: الأرقام في كل صفحة = أرقام التقرير كله، والرصيد المنقول = آخر رصيد
    في الصفحة اللي قبلها، وتصدير الإكسل من آخر صفحة فيه كل السطور. ``size=None`` = 200 سطر (الافتراضي)."""
    from openpyxl import load_workbook
    from PySide6.QtWidgets import QFileDialog

    if size is not None:
        monkeypatch.setattr(module, "PAGE_SIZE", size)
    size = size or 200
    screen.run()
    read = getattr(screen.service, "statement", None) or screen.service.report
    full = read(page=1, page_size=None, **screen.filters())
    totals = {k: v for k, v in full.items() if k not in ("rows", "page", "pages", "items")}
    pages = screen.result["pages"]
    assert pages > 1 and ("shown" not in full or pages == -(-full["shown"] // size))
    lines, last_balance = [], None
    for page in range(1, pages + 1):
        if page > 1:
            screen._go_page(page)
        result, rows = screen.result, screen.table.rows
        assert result["page"] == page and {k: result[k] for k in totals} == totals
        assert screen.page_label.text() == f"صفحة {page} من {pages}"
        carry = [r["balance"] for r in rows if r["kind"] == "carry"]
        assert carry in ([], [last_balance]) and (page == 1 or last_balance is None or carry)
        shown = [r for r in rows if r["kind"] == "line"]
        if "items" in result:                                  # التفصيلي: الصفحة بالحركات، والفاتورة سطر لكل صنف
            assert len(shown) >= size or page == pages
        else:
            assert len(shown) == size or page == pages
        last_balance = shown[-1].get("balance")
        lines += shown
    whole = [r for r in full["rows"] if r["kind"] == "line"]
    # (``first`` = لون أول سطر في المستند — والمستند المقسوم على صفحتين بيبدأ من جديد في التانية)
    assert [{k: v for k, v in r.items() if k not in ("id", "first")} for r in lines] == [
        {k: v for k, v in r.items() if k not in ("id", "first")} for r in whole]
    target = tmp_path / "all_pages.xlsx"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_a, **_k: (str(target), ""))
    screen.export_excel()                                      # وهي على آخر صفحة
    assert load_workbook(target).active.max_row == len(full["rows"]) + 1
