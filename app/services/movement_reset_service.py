"""مسح كل الحركات من القاعدة قبل نقل الأكسس من جديد بسعر التكلفة المختار (المرحلتين 6 و10 من خطة البيع بسعر التكلفة).

* كل جدول في القاعدة مكتوب هنا: **بيفضل** (``KEEP``) أو **بيتمسح** (``WIPE``). جدول جديد مش مكتوب ← الأداة بتقف.
* المسح transaction واحدة: الجداول بتتقفل وتتفضّى، السنين المقفولة بتتفتح، والترقيم بيبدأ من 1 (كل مستنداته اتمسحت).
  بعدها **كل الـ FK بتتفحص**، ولو سطر واحد بيشاور على حاجة اتمسحت كل حاجة بترجع. وسطر في سجل التعديلات.
* القاعدة الأساسية (``DBITEC`` واللي في ملف الاتصال) مابتتمسحش من غير **نسخة احتياطية منها من نفس اليوم** (ملف
  ``pg_dump -Fc``)، والملف بيتقري كله الأول: النسخة المقطوعة أولها سليم بس مابترجعش.
"""

from __future__ import annotations

import datetime as dt
import os
import re
import subprocess
from pathlib import Path
from typing import Any

from app.config.connection_config import DEFAULT_DB_NAME
from app.config.settings import get_settings
from app.database.db import Database, Executor, get_db
from app.repositories.movement_reset_repository import MovementResetRepository
from app.security.session import SESSION
from app.services.audit_service import AuditService
from app.services.backup_service import pg_tool
from app.services.errors import BusinessError, PermissionDenied

# المستخدمين والصلاحيات · الشركة والإعدادات والترقيم · الدليل والقواعد · الأصناف والمخازن · الأطراف وأوامر التوريد والبنوك
KEEP = (
    "sec.app_users", "sec.audit_log", "sec.permissions", "sec.role_permissions", "sec.roles", "sec.user_login_logs",
    "sec.user_permissions", "sec.user_prefs",
    "core.app_info", "core.company_settings", "core.currencies", "core.document_types", "core.exchange_rates",
    "core.fiscal_periods", "core.fiscal_years", "core.schema_migrations",
    "acc.account_roles", "acc.accounts", "acc.asset_categories", "acc.cost_centers", "acc.default_accounts",
    "acc.posting_doc_types", "acc.posting_rules", "acc.project_numbering", "acc.projects", "acc.tax_codes",
    "party.customer_groups", "party.customers", "party.employees", "party.partners", "party.sales_engineers",
    "party.supplier_groups", "party.suppliers",
    "inv.item_brands", "inv.item_categories", "inv.item_units", "inv.items", "inv.stock_doc_types", "inv.units",
    "inv.warehouses",
    "cash.bank_accounts", "cash.banks", "cash.cheque_transitions", "cash.treasuries",
    "exp.expense_types", "purch.return_reasons", "sales.return_reasons",
)
WIPE = (
    "acc.cash_balance_moves", "acc.journal_lines", "acc.journal_entries", "acc.year_end_closings", "acc.opening_balance_lines",
    "acc.opening_balances", "acc.profit_distribution_lines", "acc.profit_distributions",
    "acc.depreciation_lines", "acc.depreciation_runs", "acc.depreciation_free_numbers", "acc.asset_disposal_lines",
    "acc.asset_disposals", "acc.asset_disposal_free_numbers", "acc.fixed_asset_attachments", "acc.fixed_assets",
    "acc.fx_revaluation_lines", "acc.fx_revaluation_rates", "acc.fx_revaluations", "acc.fx_revaluation_free_numbers",
    "sales.sales_return_lines", "sales.sales_returns", "sales.sales_invoice_lines", "sales.sales_invoices",
    "sales.fake_dispatch_lines", "sales.fake_dispatches", "sales.engineer_commission_adjustments",
    "sales.engineer_commissions",
    "purch.purchase_return_lines", "purch.purchase_returns", "purch.purchase_invoice_lines", "purch.purchase_invoices",
    "cash.receipt_allocations", "cash.customer_receipts", "cash.voucher_allocations", "cash.supplier_payments",
    "cash.cheque_events", "cash.cheques", "cash.cash_transfers", "cash.custody_settlement_links",
    "cash.custody_settlement_lines", "cash.custody_settlements", "cash.custody_disbursements",
    "cash.partner_transactions", "cash.engineer_payments",
    "exp.expense_allocations", "exp.expenses",
    "inv.cost_adjustment_lines", "inv.cost_adjustments", "inv.stock_movements", "inv.stock_balances", "inv.stock_layers",
    "inv.item_costs", "inv.stock_recompute_requests", "inv.opening_stock_lines", "inv.stock_transfer_lines",
    "inv.stock_transfers", "inv.stock_count_line_costs", "inv.stock_count_lines", "inv.stock_counts",
    "core.document_sequences",
)


class MovementResetService:
    def __init__(self, db: Database | None = None, repository: MovementResetRepository | None = None,
                 protected: str | None = None) -> None:
        self.db = db or get_db()
        self.repo = repository or MovementResetRepository()
        self.audit = AuditService(self.db)
        self.protected = {n.lower() for n in (protected or get_settings().db_name, DEFAULT_DB_NAME)}      # قاعدة الشغل

    def preview(self) -> dict[str, Any]:
        """اللي هيفضل واللي هيتمسح بالعدد — من غير أي كتابة."""
        self._admin()
        with self.db.atomic() as tx:
            tx.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            return self._view(tx)

    def reset(self, backup: Path | None = None, drop_trial: bool = False,
              drop_accounts: list[str] | None = None) -> dict[str, Any]:
        """المسح نفسه ← نفس بيانات ``preview`` (اللي كان موجود). ``drop_trial`` = ومعاه العملاء والموردين والمهندسين
        اللي اتضافوا من البرنامج (أوامر التوريد بتفضل من غير المهندس) · ``drop_accounts`` = أكواد حسابات تجريبية. الاتنين بطلب
        صريح بس: بعد التشغيل الفعلي ممكن يكونوا حقيقيين."""
        self._admin()
        name = self.db.settings.db_name
        if name.lower() in self.protected:
            self._check_backup(backup, name)
        with self.db.atomic() as tx:
            tx.execute("SET LOCAL statement_timeout = 0")
            view = self._view(tx)
            for code in drop_accounts or ():
                if not self.repo.deletable_account(tx, code):
                    raise BusinessError(f"الحساب «{code}» مايتمسحش: مش موجود أو رئيسي أو أساسي في البرنامج.")
            self.repo.wipe(tx, list(view["wipe"]), drop_trial, drop_accounts or [])
            broken = self.repo.orphans(tx)
            if broken:
                raise BusinessError("المسح اترجع كله: فيه سطور بتشاور على سجلات اتمسحت — " + " · ".join(broken[:10]))
            self.audit.record(tx, action="delete", entity="core.fiscal_years", entity_id=0, entity_label="مسح الحركات",
                              record_label="مسح كل الحركات قبل نقل الأكسس من جديد",
                              extra={"wiped": view["wipe"], "local": view["local"], "reopened": view["closed_years"],
                                     "parties": view["parties"] if drop_trial else [], "accounts": drop_accounts or []})
        return view

    @staticmethod
    def _admin() -> None:
        if not SESSION.is_authenticated or not SESSION.is_admin:
            raise PermissionDenied("مسح الحركات لمدير النظام بس.")

    def _view(self, ex: Executor) -> dict[str, Any]:
        tables = self.repo.tables(ex)
        unknown = sorted(tables - {*KEEP, *WIPE})
        if unknown:
            raise BusinessError("جداول مش مكتوب بتفضل ولا بتتمسح: " + " · ".join(unknown))
        return {"keep": {t: self.repo.count(ex, t) for t in KEEP if t in tables},
                "wipe": {t: self.repo.count(ex, t) for t in WIPE if t in tables},       # قبل 0080 مفيش stock_layers
                "local": self.repo.local_documents(ex), "parties": self.repo.local_parties(ex),
                "closed_years": self.repo.closed_years(ex)}

    @staticmethod
    def _check_backup(backup: Path | None, db_name: str) -> None:
        need = f"مسح «{db_name}» محتاج نسخة احتياطية منها من النهارده (pg_dump -Fc)"
        if backup is None or not Path(backup).is_file():
            raise BusinessError(f"{need} — اكتب مسارها.")

        def restore(*options: str) -> subprocess.CompletedProcess:
            return subprocess.run([pg_tool("pg_restore"), *options, str(backup)], capture_output=True, text=True,
                                  encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL,
                                  env={**os.environ, "LC_MESSAGES": "C"},
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))

        done = restore("--list")
        made = re.search(r"^; Archive created at (\d{4}-\d\d-\d\d)", done.stdout, re.M)
        name = re.search(r"^;\s+dbname: (.+?)\s*$", done.stdout, re.M)
        if done.returncode or not made or not name:
            raise BusinessError(f"{need} — الملف ده مش نسخة pg_dump سليمة.")
        if made[1] != dt.date.today().isoformat() or name[1] != db_name:
            raise BusinessError(f"{need} — الملف ده نسخة «{name[1]}» بتاريخ {made[1]}.")
        if restore("--file", os.devnull).returncode:                    # بيقرا بيانات كل الجداول من غير ما يكتبها
            raise BusinessError(f"{need} — الملف ده ناقص أو تالف.")
