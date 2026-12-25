from datetime import timedelta
from decimal import Decimal

import pymupdf
import pytest
from PySide6.QtGui import QPdfWriter
from PySide6.QtWidgets import QFileDialog

from app.printing.daily_summary import CARD_WIDTH
from app.printing.landscape import BOTTOM
from app.repositories.party_statement_repository import PartyStatementRepository
from app.security.session import SESSION
from app.services.company_service import CompanyService
from app.services.daily_summary_service import DailySummaryPrintService, DailySummaryService, SOURCES
from app.services.errors import PermissionDenied
from app.services.permission_registry import find_target
from app.ui.screens import daily_summary_screen as ui
from tests.helpers import preview_pages
from tests.test_daily_summary import D3, env, qapp, receipt, seed_cheques, sell
from tests.test_statement_preview import wait_for

BASE = {"dashboard.daily_summary.view", "dashboard.daily_summary.export"}


@pytest.fixture
def opened(env, qapp, monkeypatch):
    db = env["db"]
    CompanyService(db).seed_logo()
    seed_cheques(db)
    iid, _ = sell(env, [(env["item"], "10", "100")], due=D3)
    sell(env, [(env["item"], "1", "200")], due=D3+timedelta(days=1))
    env["rv"].save_draft(None, receipt(env, "150.75", [(iid, "150.75")]), post=True)
    env["rv"].save_draft(None, receipt(env, "300", cust=env["cust2"]), post=True)
    service = DailySummaryService(db)
    summary = service.summary
    monkeypatch.setattr(service, "summary", lambda: summary(D3))
    monkeypatch.setattr(ui, "PAGE_SIZE", 2)
    s = ui.DailySummaryScreen(service)
    s.setAttribute(ui.Qt.WA_DontShowOnScreen)
    s.resize(1024, 650)
    s.show()
    qapp.processEvents()
    try:
        yield s
    finally:
        s.close()
        s.deleteLater()
        qapp.processEvents()


def test_model_and_filter(opened, env):
    s = opened
    assert s.print_button.isEnabled() and s.width() <= 1024
    assert "export" in find_target("dashboard", "daily_summary").actions
    s.cheques.next.click()
    dlg = s._make_preview()
    s.filters["out"].click()
    full = "".join(preview_pages(dlg))
    for label in ("ملخص اليوم", "إجمالي السيولة", "رصيد العملاء", "رصيد الموردين", "أرصدة العملاء والموردين",
                  "1,217.25", "شيكات واردة", "40,000.00", "4,000.00", "عميل", "مورد", "شيكات صادرة", "بعد 3 أيام"):
        assert label in full, full
    assert "customer" not in full and "supplier" not in full and "فاتورة" not in full
    r = s.result
    for party in ("customer", "supplier"):
        for amount in (r["totals"][party], *(x["amount"] for x in r["sides"][party] if x["count"])):
            assert f"{amount:,.2f}" in full, (party, amount, full)
    out = "".join(preview_pages(s._make_preview()))
    assert "شيكات واردة" not in out and "40,000.00" not in out and "شيكات صادرة" in out
    s.filters["in"].click()
    inc = "".join(preview_pages(s._make_preview()))
    assert "شيكات صادرة" not in inc and "شيكات واردة" in inc
    r = DailySummaryPrintService(env["db"]).report(D3)
    assert r["totals"] == s.result["totals"] and r["sides"] == s.result["sides"]
    assert r["rows"]["customer"] == s.result["rows"]["customer"] and r["rows"]["supplier"] == s.result["rows"]["supplier"]


def test_side_cards_stay_above_the_footer(opened, env):
    """السبع بطاقات كلها ظاهرة: آخر بطاقة ماتنزلش على سطر التذييل."""
    r = DailySummaryPrintService(env["db"]).report(D3)
    columns = tuple(ui.ACCOUNT_COLUMNS), tuple(ui.CHEQUE_COLUMNS)
    with pymupdf.open(stream=ui.daily_summary_pdf(r, CompanyService(env["db"]), columns), filetype="pdf") as pdf:
        cards = [d["rect"] for d in pdf[0].get_drawings() if abs(d["rect"].width - CARD_WIDTH) < 1]
    assert len(cards) == 7 and max(c.y1 for c in cards) <= BOTTOM
    assert all(a.y1 < b.y0 for a, b in zip(cards, cards[1:]))


def test_limited_scope_and_revocation(opened, monkeypatch, tmp_path):
    s = opened
    user = {"id": SESSION.user_id}
    SESSION.start(user, BASE | {SOURCES["treasury"]})
    s.refresh_screen()
    monkeypatch.setattr(PartyStatementRepository, "balances", lambda *a: pytest.fail("hidden balances"))
    text = "".join(preview_pages(s._make_preview()))
    assert "رصيد الخزن" in text and "رصيد البنوك" not in text and "شيكات" not in text
    assert "1,217.25" not in text and "رصيد الموردين" not in text and "عليهم" not in text
    req = s._make_print_request()
    dlg = s._make_preview()
    try:
        wait_for(lambda: not dlg.is_building)
        saved = tmp_path/"denied.pdf"
        monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_: (str(saved), ""))
        SESSION.reload_permissions(BASE | {SOURCES["bank"]})
        with pytest.raises(PermissionDenied):
            req.authorize()
        dlg.save_pdf()
        assert dlg.cancelled.is_set() and not saved.exists()
    finally:
        dlg.reject()
        dlg.deleteLater()
    for grants in (BASE, {DailySummaryService.PERM, SOURCES["treasury"]},
                   {"dashboard.daily_summary.export", SOURCES["bank"]}):
        SESSION.reload_permissions(grants)
        s.refresh_screen()
        assert not s.print_button.isEnabled()
        with pytest.raises(PermissionDenied):
            req.build(None, lambda: False)


def test_empty_section_and_failure(opened, env, monkeypatch):
    db = env["db"]
    with pytest.raises(PermissionDenied):
        DailySummaryPrintService(db).report(D3, "bogus")
    SESSION.start({"id": SESSION.user_id}, BASE | {SOURCES["out"]})
    opened.refresh_screen()
    monkeypatch.setattr("app.repositories.cheque_repository.ChequeRepository.due_cheques", lambda *a: [])
    text, = preview_pages(opened._make_preview())
    assert "لا توجد بيانات مطابقة" in text and "إجمالي السيولة" not in text
    monkeypatch.setattr(CompanyService, "get_logo", lambda *a: (None, None))
    failed = opened._make_preview()
    wait_for(lambda: failed.cancelled.is_set())
    assert not failed.output_allowed() and "شعار" in env["shown"].pop()
    failed.deleteLater()


def test_long_batches_cancel_and_saved_output(opened, env, monkeypatch, tmp_path):
    r = DailySummaryPrintService(env["db"]).report(D3)
    item = r["rows"]["customer"][0]
    assert item["balance"] == Decimal("1217.25")
    r["rows"]["customer"] = [dict(item, holder="شركة التوريدات " * (215 if i==1 else 1), code=f"C-{i:05}")
                             for i in range(410)]
    r["totals"]["customer"] = Decimal("1217.25")*410
    for part in ("rows", "totals", "sides"):
        r[part].pop("supplier")
    calls = []
    def load(self, **kw):
        calls.append(kw)
        return r
    monkeypatch.setattr(DailySummaryPrintService, "report", load)
    dlg = opened._make_preview()
    paths = []
    def device(n):
        paths.append(tmp_path/f"part{n}.pdf")
        writer = QPdfWriter(str(paths[-1]))
        writer.setResolution(96)
        return writer
    try:
        dlg.start_print(device)
        wait_for(lambda: not dlg.factory and not dlg.is_building)
        assert len(calls)==1 and dlg.sent==dlg.pages and len(paths)>=3
        assert dlg.done_rows == dlg.total_rows == 410+len(r["accounts"])+len(r["cheques"])
        assert "تكملة" in dlg.document.getAllText(1).text()
        path = tmp_path/"all.pdf"
        monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_: (str(path), ""))
        dlg.save_pdf()
        with pymupdf.open(path) as pdf, pymupdf.open(dlg.store.parts[0][0]) as first:
            assert len(pdf)==dlg.pages and first[0].get_pixmap().samples == pdf[0].get_pixmap().samples
            assert all(p.get_images() and 841 < p.rect.width < 843 for p in pdf)
            content = "".join(p.get_text() for p in pdf)
            # Count only the balance column. The same sum can appear in the carry strips.
            assert sum(1 for page in pdf for x, _, _, _, value, *_ in page.get_text("words")
                       if x < 100 and value == "1,217.25") == 410
            assert all(x["code"] in content for x in r["rows"]["customer"])
        for part, (_, count, _) in zip(paths, dlg.parts, strict=True):
            with pymupdf.open(part) as printed:
                assert len(printed)==count
        paths.clear()
        dlg.start_print(device)
        dlg.send_page()
        assert dlg.sent==1
        dlg.stop.click()
        assert dlg.cancelled.is_set() and not dlg.pump.isActive() and len(paths)==1
    finally:
        dlg.reject()
        dlg.deleteLater()
