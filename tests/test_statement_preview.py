"""اختبارات طباعة كشوف الحساب من شاشة مفتوحة مع عامل وواجهة Qt حقيقيين وقاعدة مؤقتة."""

import os
import re
from threading import Event, get_ident

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QDate, QEventLoop, QSize, QTimer
from PySide6.QtGui import QPdfWriter
from PySide6.QtPdf import QPdfDocument
from PySide6.QtWidgets import QApplication, QFileDialog

from app.printing import statement_job
from app.security.session import SESSION
from app.services.auth_service import AuthService, DEFAULT_ADMIN_USERNAME
from app.services.company_service import CompanyService
from app.services.bank_statement_service import BankStatementService
from app.services.treasury_statement_service import TreasuryStatementService
from app.services.customer_statement_service import CustomerDetailStatementService, CustomerStatementService
from app.services.supplier_statement_service import SupplierDetailStatementService, SupplierStatementService
from app.services.errors import BusinessError
from app.ui.common import messages
from app.ui.common.report_preview import print_document
from app.ui.common.statement_preview import _pool
from app.ui.screens.bank_statement_screen import BankStatementScreen
from app.ui.screens.treasury_statement_screen import TreasuryStatementScreen
from app.ui.screens.customer_statement_screen import CustomerDetailStatementScreen, CustomerStatementScreen
from app.ui.screens.supplier_statement_screen import SupplierDetailStatementScreen, SupplierStatementScreen
from tests.test_bank_statement import entry as cash_entry
from tests.test_customer_statement import entry as customer_entry
from tests.test_supplier_statement import entry as supplier_entry


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def wait_for(condition):
    loop = QEventLoop()
    poll = QTimer()
    poll.timeout.connect(lambda: loop.quit() if condition() else None)
    deadline = QTimer()
    deadline.setSingleShot(True)
    deadline.timeout.connect(loop.quit)
    poll.start(5)
    deadline.start(10000)
    if not condition():
        loop.exec()
    poll.stop()
    deadline.stop()
    assert condition(), "انتهت مهلة انتظار المعاينة"


def add_movement(db, cls, day, description, amount):
    if cls is BankStatementScreen or cls is TreasuryStatementScreen:
        account = "110201" if cls is BankStatementScreen else "110101"
        cash_entry(db, day, description, [(account, amount, 0), ("4101", 0, amount)])
    elif cls.HOLDER == "supplier":
        party = db.fetch_value("SELECT id FROM party.suppliers ORDER BY id LIMIT 1")
        supplier_entry(db, day, description, [("1105", amount, 0), ("2101", 0, amount, party)])
    else:
        party = db.fetch_value("SELECT id FROM party.customers ORDER BY id LIMIT 1")
        customer_entry(db, day, description, [("1103", amount, 0, party), ("4101", 0, amount)])


@pytest.fixture
def opened(app, temp_db, monkeypatch):
    temp_db.execute("INSERT INTO core.fiscal_years (year_code, start_date, end_date) VALUES "
                    "('2026', '2026-01-01', '2026-12-31')")
    SESSION.clear()
    CompanyService(temp_db).seed_logo()
    AuthService(temp_db).seed_admin()
    uid = temp_db.fetch_value("SELECT id FROM sec.app_users WHERE username = %s", [DEFAULT_ADMIN_USERNAME])
    dialogs, screens, errors = [], [], []
    monkeypatch.setattr(messages, "show_error", lambda _p, _t, exc: errors.append(exc))
    monkeypatch.setattr(messages, "warn", lambda _p, _t, msg: errors.append(msg))

    def make(cls):
        service_type = {
            CustomerStatementScreen: CustomerStatementService, CustomerDetailStatementScreen: CustomerDetailStatementService,
            SupplierStatementScreen: SupplierStatementService, SupplierDetailStatementScreen: SupplierDetailStatementService,
            BankStatementScreen: BankStatementService, TreasuryStatementScreen: TreasuryStatementService,
        }[cls]
        for i in range(46):
            add_movement(temp_db, cls, "2026-07-02", f"اختبار الحركة رقم TEST-{i:03d}", 5)
        SESSION.start({"id": uid, "username": "test"}, {service_type.PERM + ".view", service_type.PERM + ".export"})
        screen = cls(service_type(temp_db))
        screens.append(screen)
        screen.from_edit.setDate(QDate(2026, 1, 1))
        screen.to_edit.setDate(QDate(2026, 12, 31))
        screen.show()
        app.processEvents()
        assert screen.result["shown"] == 46, errors
        return screen

    def launch(screen):
        dialog = screen._make_preview()
        dialogs.append(dialog)
        dialog.show()
        return dialog

    yield make, launch, errors
    for d in dialogs:
        d.close()
        d.deleteLater()
    assert _pool().waitForDone(10000)
    for s in screens:
        s.close()
        s.deleteLater()
    app.processEvents()
    SESSION.clear()


@pytest.mark.parametrize("cls", [CustomerStatementScreen, CustomerDetailStatementScreen,
                                  SupplierStatementScreen, SupplierDetailStatementScreen,
                                  TreasuryStatementScreen, BankStatementScreen])
def test_progressive_preview_one_snapshot(opened, cls, monkeypatch, tmp_path):
    make, launch, errors = opened
    screen = make(cls)
    ui_thread = get_ident()
    calls, connections, clicks = [], [], []
    ready_to_finish = Event()
    svc = type(screen.service)
    original_statement = svc.statement
    original_render = cls.render_pdf

    def fetch(self, *args, **kw):
        if kw.get("page_size", 1) is None:
            calls.append((get_ident(), kw))
            connections.append(self.db)
        return original_statement(self, *args, **kw)

    def render(*args, first_page, **kw):
        def first(data):
            first_page(data)
            assert ready_to_finish.wait(8)
        return original_render(*args, first_page=first, **kw)

    monkeypatch.setattr(svc, "statement", fetch)
    monkeypatch.setattr(cls, "render_pdf", staticmethod(render))
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_a: (clicks.append(True) or str(tmp_path / "all.pdf"), ""))
    screen.run()
    assert not calls
    dlg = launch(screen)
    try:
        wait_for(lambda: dlg.document.pageCount() == 1 or errors)
        assert not errors and dlg.is_building and dlg.data is None
        assert not any(b.isEnabled() for b in dlg.output_buttons)
        dlg.save_pdf()
        dlg.print_report()
        assert not clicks
        assert len(calls) == 1 and calls[0][0] != ui_thread
        assert connections[0] is not screen.service.db
        first = dlg.document.render(0, QSize(1060, 750))
        assert not first.isNull()
        # تغيّر البيانات بعد تجهيز أول صفحة لا يؤثر على بقية الصفحات أو الإجماليات.
        db = screen.service.db
        add_movement(db, cls, "2026-08-12", "LATE-CHANGE", 30)
        tick = []
        QTimer.singleShot(10, lambda: tick.append(get_ident()))
        wait_for(lambda: bool(tick))
        assert tick == [ui_thread]
    finally:
        ready_to_finish.set()
    wait_for(lambda: not dlg.is_building or errors)
    assert not errors and dlg.document.pageCount() > 1 and len(calls) == 1
    assert connections[0]._conn is None
    assert first == dlg.document.render(0, QSize(1060, 750))
    assert all(b.isEnabled() for b in dlg.output_buttons)
    full = " ".join(dlg.document.getAllText(i).text() for i in range(dlg.document.pageCount()))
    # Qt يعيد ترتيب الرقم والبادئة عند استخراج النص من سطر عربي.
    full = re.sub(r"-(\d{3})TEST", r"TEST-\1", full)
    assert all(full.count(f"TEST-{i:03d}") == 1 for i in range(46))
    assert "LATE-CHANGE" not in full and "230.00" in full
    dlg.save_pdf()
    assert (tmp_path / "all.pdf").read_bytes() == dlg.data
    writer = QPdfWriter(str(tmp_path / "printed.pdf"))
    writer.setResolution(120)
    print_document(dlg.document, writer)
    del writer
    printed = QPdfDocument(dlg)
    printed.load(str(tmp_path / "printed.pdf"))
    assert printed.pageCount() == dlg.document.pageCount()
    printed.close()
    dlg.close()
    screen.run()
    assert screen.result["end"] == 260


@pytest.mark.parametrize("case", ["reopen", "error", "revoke"])
def test_cancel_fail_and_reopen(opened, monkeypatch, case):
    make, launch, errors = opened
    screen = make(SupplierDetailStatementScreen)
    resume = Event()
    build = statement_job.StatementRequest.build

    def build_with_gate(self, first_page, cancelled):
        def first(data):
            first_page(data)
            assert resume.wait(8)
            if case == "error":
                raise BusinessError("فشل اختباري")
        return build(self, first, cancelled)

    monkeypatch.setattr(statement_job.StatementRequest, "build", build_with_gate)
    old = launch(screen)
    try:
        wait_for(lambda: old.document.pageCount() == 1 or errors)
        assert not errors
        if case == "reopen":
            old.close()
            assert old.cancelled.is_set()
            screen.find_edit.setText("TEST-022")
            screen.run()
            new = launch(screen)
        if case == "revoke":
            SESSION.reload_permissions({screen.service.PERM + ".view"})
    finally:
        resume.set()
    if case == "reopen":
        wait_for(lambda: not new.is_building or errors)
        assert not errors and old.data is None and new.document.pageCount() == 1
        content = re.sub(r"-(\d{3})TEST", r"TEST-\1", new.document.getAllText(0).text())
        assert "TEST-022" in content and "TEST-021" not in content
        SESSION.clear()
        assert not new.output_allowed() and not new.isVisible()
    else:
        wait_for(lambda: bool(errors))
        assert len(errors) == 1 and not old.isVisible() and old.data is None
        assert not old.output_allowed()
        if case == "error":
            monkeypatch.setattr(statement_job.StatementRequest, "build", build)
            fresh = launch(screen)
            wait_for(lambda: not fresh.is_building or len(errors) > 1)
            assert len(errors) == 1 and fresh.output_allowed()


def test_closed_while_fetching_discards_the_result_and_releases_connection(opened, monkeypatch):
    make, launch, errors = opened
    screen = make(CustomerStatementScreen)
    started, resume = Event(), Event()
    connections = []
    original = type(screen.service).statement

    def slow(self, *args, **kwargs):
        if kwargs.get("page_size", 1) is None:
            connections.append(self.db)
            if not started.is_set():
                self.db.connection()
                started.set()
                assert resume.wait(8)
        return original(self, *args, **kwargs)

    monkeypatch.setattr(type(screen.service), "statement", slow)
    first = launch(screen)
    try:
        wait_for(started.is_set)
        first.reject()
        assert first.cancelled.is_set() and not first.data
        screen.find_edit.setText("TEST-013")
        screen.run()
        latest = launch(screen)
        assert not latest.output_allowed()
    finally:
        resume.set()
    wait_for(lambda: not latest.is_building or errors)
    assert not errors and first.document.pageCount() == 0
    assert latest.document.pageCount() == 1 and latest.output_allowed()
    assert len(connections) == 2 and connections[0] is not connections[1]
    assert all(db._conn is None for db in connections)


def test_missing_logo_never_enables_output(opened, temp_db):
    make, launch, errors = opened
    screen = make(CustomerDetailStatementScreen)
    temp_db.execute("UPDATE core.company_settings SET logo=NULL")
    dialog = launch(screen)
    wait_for(lambda: bool(errors))
    assert len(errors) == 1 and isinstance(errors[0], BusinessError)
    assert not dialog.isVisible() and not dialog.output_allowed() and dialog.data is None
    # محاكاة تهيئة الشعار في مرحلة التشغيل قبل الدخول مع إعادة الجلسة بعد نجاحها.
    user, allowed = SESSION.user, SESSION.allowed_codes
    SESSION.clear()
    assert CompanyService(temp_db).seed_logo()
    SESSION.start(user, set(allowed))
    new = launch(screen)
    wait_for(lambda: not new.is_building or len(errors) > 1)
    assert new.output_allowed() and len(errors) == 1
