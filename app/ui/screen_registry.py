"""ربط مفتاح الشاشة (target_code في permission_registry) بالكلاس اللي بيبنيها.

كل شاشة بتفتح في شباك لوحدها مكبّر. الشاشة اللي لسه مالهاش factory هنا بتظهر في القائمة
(لو ليك صلاحية عليها) وبتقول «لسه بتتبني».
"""

from __future__ import annotations

from typing import Callable

from PySide6.QtWidgets import QWidget

ScreenFactory = Callable[[], QWidget]


def _chart_of_accounts() -> QWidget:
    from app.ui.screens.chart_of_accounts_screen import ChartOfAccountsScreen

    return ChartOfAccountsScreen()


def _default_accounts() -> QWidget:
    from app.ui.screens.default_accounts_screen import DefaultAccountsScreen

    return DefaultAccountsScreen()


def _cost_centers() -> QWidget:
    from app.ui.screens.cost_centers_screen import CostCentersScreen

    return CostCentersScreen()


def _customer_groups() -> QWidget:
    from app.ui.screens.customer_groups_screen import CustomerGroupsScreen

    return CustomerGroupsScreen()


def _supplier_groups() -> QWidget:
    from app.ui.screens.supplier_groups_screen import SupplierGroupsScreen

    return SupplierGroupsScreen()


def _suppliers() -> QWidget:
    from app.ui.screens.suppliers_screen import SuppliersScreen

    return SuppliersScreen()


def _employees() -> QWidget:
    from app.ui.screens.employees_screen import EmployeesScreen

    return EmployeesScreen()


def _partners() -> QWidget:
    from app.ui.screens.partners_screen import PartnersScreen

    return PartnersScreen()


def _treasuries() -> QWidget:
    from app.ui.screens.treasuries_screen import TreasuriesScreen

    return TreasuriesScreen()


def _banks() -> QWidget:
    from app.ui.screens.banks_screen import BanksScreen

    return BanksScreen()


def _cash_transfers() -> QWidget:
    from app.ui.screens.cash_transfers_screen import CashTransfersScreen

    return CashTransfersScreen()


def _custody() -> QWidget:
    from app.ui.screens.custody_screen import CustodyScreen

    return CustodyScreen()


def _partner_transactions() -> QWidget:
    from app.ui.screens.partner_transactions_screen import PartnerTransactionsScreen

    return PartnerTransactionsScreen()


def _customer_receipts() -> QWidget:
    from app.ui.screens.vouchers_screen import ReceiptsScreen

    return ReceiptsScreen()


def _supplier_payments() -> QWidget:
    from app.ui.screens.vouchers_screen import PaymentsScreen

    return PaymentsScreen()


def _customer_cheques() -> QWidget:
    from app.ui.screens.cheques_screen import CustomerChequesScreen

    return CustomerChequesScreen()


def _supplier_cheques() -> QWidget:
    from app.ui.screens.cheques_screen import SupplierChequesScreen

    return SupplierChequesScreen()


def _expenses() -> QWidget:
    from app.ui.screens.expenses_screen import ExpensesScreen

    return ExpensesScreen()


def _fixed_assets() -> QWidget:
    from app.ui.screens.fixed_assets_screen import FixedAssetsScreen

    return FixedAssetsScreen()


def _depreciation() -> QWidget:
    from app.ui.screens.depreciation_screen import DepreciationScreen

    return DepreciationScreen()


def _fx_revaluation() -> QWidget:
    from app.ui.screens.fx_revaluation_screen import FxRevaluationScreen

    return FxRevaluationScreen()


def _asset_disposals() -> QWidget:
    from app.ui.screens.asset_disposals_screen import AssetDisposalsScreen

    return AssetDisposalsScreen()


def _expense_types() -> QWidget:
    from app.ui.screens.expense_types_screen import ExpenseTypesScreen

    return ExpenseTypesScreen()


def _warehouses() -> QWidget:
    from app.ui.screens.warehouses_screen import WarehousesScreen

    return WarehousesScreen()


def _units_brands() -> QWidget:
    from app.ui.screens.units_brands_screen import UnitsBrandsScreen

    return UnitsBrandsScreen()


def _item_categories() -> QWidget:
    from app.ui.screens.item_categories_screen import ItemCategoriesScreen

    return ItemCategoriesScreen()


def _items() -> QWidget:
    from app.ui.screens.items_screen import ItemsScreen

    return ItemsScreen()


def _journal_entries() -> QWidget:
    from app.ui.screens.journal_entries_screen import JournalEntriesScreen

    return JournalEntriesScreen()


def _opening_balances() -> QWidget:
    from app.ui.screens.opening_balances_screen import OpeningBalancesScreen

    return OpeningBalancesScreen()


def _opening_stock() -> QWidget:
    from app.ui.screens.opening_stock_screen import OpeningStockScreen

    return OpeningStockScreen()


def _stock_transfers() -> QWidget:
    from app.ui.screens.stock_transfers_screen import StockTransfersScreen

    return StockTransfersScreen()


def _stock_counts() -> QWidget:
    from app.ui.screens.stock_counts_screen import StockCountsScreen

    return StockCountsScreen()


def _cost_differences() -> QWidget:
    from app.ui.screens.cost_differences_screen import CostDifferencesScreen

    return CostDifferencesScreen()


def _year_closing() -> QWidget:
    from app.ui.screens.year_closing_screen import YearClosingScreen

    return YearClosingScreen()


def _sales_engineers() -> QWidget:
    from app.ui.screens.sales_engineers_screen import SalesEngineersScreen

    return SalesEngineersScreen()


def _engineer_commissions() -> QWidget:
    from app.ui.screens.engineer_commissions_screen import EngineerCommissionsScreen

    return EngineerCommissionsScreen()


def _engineer_payments() -> QWidget:
    from app.ui.screens.engineer_payments_screen import EngineerPaymentsScreen

    return EngineerPaymentsScreen()


def _sales_invoices() -> QWidget:
    from app.ui.screens.sales_invoices_screen import SalesInvoicesScreen

    return SalesInvoicesScreen()


def _sales_returns() -> QWidget:
    from app.ui.screens.sales_returns_screen import SalesReturnsScreen

    return SalesReturnsScreen()


def _fake_dispatches() -> QWidget:
    from app.ui.screens.fake_dispatches_screen import FakeDispatchesScreen

    return FakeDispatchesScreen()


def _purchase_invoices() -> QWidget:
    from app.ui.screens.purchase_invoices_screen import PurchaseInvoicesScreen

    return PurchaseInvoicesScreen()


def _purchase_returns() -> QWidget:
    from app.ui.screens.purchase_returns_screen import PurchaseReturnsScreen

    return PurchaseReturnsScreen()


def _account_statement() -> QWidget:
    from app.ui.screens.account_statement_screen import AccountStatementScreen

    return AccountStatementScreen()


def _treasury_statement() -> QWidget:
    from app.ui.screens.treasury_statement_screen import TreasuryStatementScreen

    return TreasuryStatementScreen()


def _bank_statement() -> QWidget:
    from app.ui.screens.bank_statement_screen import BankStatementScreen

    return BankStatementScreen()


def _customer_statement() -> QWidget:
    from app.ui.screens.customer_statement_screen import CustomerStatementScreen

    return CustomerStatementScreen()


def _customer_statement_detail() -> QWidget:
    from app.ui.screens.customer_statement_screen import CustomerDetailStatementScreen

    return CustomerDetailStatementScreen()


def _supplier_statement() -> QWidget:
    from app.ui.screens.supplier_statement_screen import SupplierStatementScreen

    return SupplierStatementScreen()


def _supplier_statement_detail() -> QWidget:
    from app.ui.screens.supplier_statement_screen import SupplierDetailStatementScreen

    return SupplierDetailStatementScreen()


def _engineer_statement() -> QWidget:
    from app.ui.screens.engineer_statement_screen import EngineerStatementScreen

    return EngineerStatementScreen()


def _purchases_report() -> QWidget:
    from app.ui.screens.purchases_report_screen import PurchasesReportScreen

    return PurchasesReportScreen()


def _project_profitability() -> QWidget:
    from app.ui.screens.project_profitability_screen import ProjectProfitabilityScreen

    return ProjectProfitabilityScreen()


def _engineer_commissions_report() -> QWidget:
    from app.ui.screens.engineer_commissions_report_screen import EngineerCommissionsReportScreen

    return EngineerCommissionsReportScreen()


def _sales_report() -> QWidget:
    from app.ui.screens.sales_report_screen import SalesReportScreen

    return SalesReportScreen()


def _payment_vouchers_report() -> QWidget:
    from app.ui.screens.payment_report_screen import PaymentReportScreen

    return PaymentReportScreen()


def _receipt_vouchers_report() -> QWidget:
    from app.ui.screens.receipt_report_screen import ReceiptReportScreen

    return ReceiptReportScreen()


def _expenses_report() -> QWidget:
    from app.ui.screens.expense_report_screen import ExpenseReportScreen

    return ExpenseReportScreen()


def _income_statement() -> QWidget:
    from app.ui.screens.income_statement_screen import IncomeStatementScreen

    return IncomeStatementScreen()


def _balance_sheet() -> QWidget:
    from app.ui.screens.balance_sheet_screen import BalanceSheetScreen

    return BalanceSheetScreen()


def _item_movement() -> QWidget:
    from app.ui.screens.item_movement_screen import ItemMovementScreen

    return ItemMovementScreen()


def _item_warehouse_balances() -> QWidget:
    from app.ui.screens.item_warehouse_balances_screen import ItemWarehouseBalancesScreen

    return ItemWarehouseBalancesScreen()


def _warehouse_balances() -> QWidget:
    from app.ui.screens.warehouse_balances_screen import WarehouseBalancesScreen

    return WarehouseBalancesScreen()


def _fx_revaluation_report() -> QWidget:
    from app.ui.screens.fx_revaluation_report_screen import FxRevaluationReportScreen

    return FxRevaluationReportScreen()


def _depreciation_report() -> QWidget:
    from app.ui.screens.depreciation_report_screen import DepreciationReportScreen

    return DepreciationReportScreen()


def _stagnant_items() -> QWidget:
    from app.ui.screens.stagnant_items_screen import StagnantItemsScreen

    return StagnantItemsScreen()


def _top_issued_items() -> QWidget:
    from app.ui.screens.top_issued_items_screen import TopIssuedItemsScreen

    return TopIssuedItemsScreen()


def _stock_valuation() -> QWidget:
    from app.ui.screens.stock_valuation_screen import StockValuationScreen

    return StockValuationScreen()


def _stock_transfer_report() -> QWidget:
    from app.ui.screens.stock_transfer_report_screen import StockTransferReportScreen

    return StockTransferReportScreen()


def _warehouse_report() -> QWidget:
    from app.ui.screens.warehouse_report_screen import WarehouseReportScreen

    return WarehouseReportScreen()


def _trial_balance_report() -> QWidget:
    from app.ui.screens.trial_balance_report_screen import TrialBalanceReportScreen

    return TrialBalanceReportScreen()


def _equity_statement() -> QWidget:
    from app.ui.screens.equity_statement_screen import EquityStatementScreen

    return EquityStatementScreen()


def _cash_flow() -> QWidget:
    from app.ui.screens.cash_flow_screen import CashFlowScreen

    return CashFlowScreen()


def _daily_summary() -> QWidget:
    from app.ui.screens.daily_summary_screen import DailySummaryScreen

    return DailySummaryScreen()


def _kpi_dashboard() -> QWidget:
    from app.ui.screens.kpi_dashboard_screen import KpiDashboardScreen

    return KpiDashboardScreen()


def _kpi_map() -> QWidget:
    from app.ui.screens.kpi_map_screen import KpiMapScreen

    return KpiMapScreen()


def _kpi_orders() -> QWidget:
    from app.ui.screens.kpi_orders_screen import KpiOrdersScreen

    return KpiOrdersScreen()


def _vat_return() -> QWidget:
    from app.ui.screens.vat_return_screen import VatReturnScreen

    return VatReturnScreen()


def _control_reconciliation() -> QWidget:
    from app.ui.screens.control_reconciliation_screen import ControlReconciliationScreen

    return ControlReconciliationScreen()


def _debt_aging() -> QWidget:
    from app.ui.screens.debt_aging_screen import DebtAgingScreen

    return DebtAgingScreen()


def _general_ledger() -> QWidget:
    from app.ui.screens.general_ledger_screen import GeneralLedgerScreen

    return GeneralLedgerScreen()


def _trial_balance() -> QWidget:
    from app.ui.screens.trial_balance_screen import TrialBalanceScreen

    return TrialBalanceScreen()


def _customers() -> QWidget:
    from app.ui.screens.customers_screen import CustomersScreen

    return CustomersScreen()


def _projects() -> QWidget:
    from app.ui.screens.projects_screen import ProjectsScreen

    return ProjectsScreen()


def _backup() -> QWidget:
    from app.ui.screens.backup_screen import BackupManagementScreen

    return BackupManagementScreen()


def _company() -> QWidget:
    from app.ui.screens.company_screen import CompanyScreen

    return CompanyScreen()


def _fiscal_years() -> QWidget:
    from app.ui.screens.fiscal_years_screen import FiscalYearsScreen

    return FiscalYearsScreen()


def _currencies() -> QWidget:
    from app.ui.screens.currencies_screen import CurrenciesScreen

    return CurrenciesScreen()


def _tax_codes() -> QWidget:
    from app.ui.screens.tax_codes_screen import TaxCodesScreen

    return TaxCodesScreen()


def _users() -> QWidget:
    from app.ui.screens.users_screen import UsersScreen

    return UsersScreen()


def _roles() -> QWidget:
    from app.ui.screens.roles_screen import RolesScreen

    return RolesScreen()


def _user_permissions() -> QWidget:
    from app.ui.screens.user_permissions_screen import UserPermissionsScreen

    return UserPermissionsScreen()


def _login_logs() -> QWidget:
    from app.ui.screens.login_logs_screen import LoginLogsScreen

    return LoginLogsScreen()


# المفتاح ← دالة بتبني الشاشة (import جوه الدالة عشان فتح البرنامج يفضل سريع).
SCREEN_FACTORIES: dict[str, ScreenFactory] = {
    "chart_of_accounts": _chart_of_accounts,
    "default_accounts": _default_accounts,
    "cost_centers": _cost_centers,
    "journal_entries": _journal_entries,
    "opening_balances": _opening_balances,
    "account_statement": _account_statement,
    "trial_balance": _trial_balance,
    "treasury_statement": _treasury_statement,
    "bank_statement": _bank_statement,
    "customer_statement": _customer_statement,
    "customer_statement_detail": _customer_statement_detail,
    "supplier_statement": _supplier_statement,
    "supplier_statement_detail": _supplier_statement_detail,
    "engineer_statement": _engineer_statement,
    "debt_aging": _debt_aging,
    "daily_summary": _daily_summary,
    "kpi_dashboard": _kpi_dashboard,
    "kpi_map": _kpi_map,
    "kpi_orders": _kpi_orders,
    "vat_return": _vat_return,
    "control_reconciliation": _control_reconciliation,
    "general_ledger": _general_ledger,
    "purchases_report": _purchases_report,
    "sales_report": _sales_report,
    "project_profitability": _project_profitability,
    "engineer_commissions_report": _engineer_commissions_report,
    "payment_vouchers_report": _payment_vouchers_report,
    "receipt_vouchers_report": _receipt_vouchers_report,
    "expenses_report": _expenses_report,
    "income_statement": _income_statement,
    "balance_sheet": _balance_sheet,
    "cash_flow": _cash_flow,
    "equity_statement": _equity_statement,
    "trial_balance_report": _trial_balance_report,
    "warehouse_report": _warehouse_report,
    "item_movement": _item_movement,
    "item_warehouse_balances": _item_warehouse_balances,
    "warehouse_balances": _warehouse_balances,
    "stock_transfer_report": _stock_transfer_report,
    "stock_valuation": _stock_valuation,
    "top_issued_items": _top_issued_items,
    "stagnant_items": _stagnant_items,
    "depreciation_report": _depreciation_report,
    "fx_revaluation_report": _fx_revaluation_report,
    "customer_groups": _customer_groups,
    "customers": _customers,
    "projects": _projects,
    "sales_engineers": _sales_engineers,
    "engineer_commissions": _engineer_commissions,
    "engineer_payments": _engineer_payments,
    "sales_invoices": _sales_invoices,
    "sales_returns": _sales_returns,
    "fake_dispatches": _fake_dispatches,
    "supplier_groups": _supplier_groups,
    "suppliers": _suppliers,
    "purchase_invoices": _purchase_invoices,
    "purchase_returns": _purchase_returns,
    "employees": _employees,
    "custody": _custody,
    "partners": _partners,
    "partner_transactions": _partner_transactions,
    "treasuries": _treasuries,
    "banks": _banks,
    "cash_transfers": _cash_transfers,
    "customer_receipts": _customer_receipts,
    "supplier_payments": _supplier_payments,
    "customer_cheques": _customer_cheques,
    "supplier_cheques": _supplier_cheques,
    "expenses": _expenses,
    "expense_types": _expense_types,
    "fixed_assets": _fixed_assets,
    "depreciation": _depreciation,
    "asset_disposals": _asset_disposals,
    "fx_revaluation": _fx_revaluation,
    "year_closing": _year_closing,
    "warehouses": _warehouses,
    "units_brands": _units_brands,
    "item_categories": _item_categories,
    "items": _items,
    "opening_stock": _opening_stock,
    "stock_transfers": _stock_transfers,
    "stock_counts": _stock_counts,
    "cost_differences": _cost_differences,
    "backup": _backup,
    "company": _company,
    "fiscal_years": _fiscal_years,
    "currencies": _currencies,
    "tax_codes": _tax_codes,
    "users": _users,
    "roles": _roles,
    "user_permissions": _user_permissions,
    "login_logs": _login_logs,
}
