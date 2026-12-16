"""تقريرين «🏭 كشف حساب مورد إجمالي» و«🏭 كشف حساب مورد تفصيلي» — المرحلة 12 «التقارير» (قرار المستخدم
2026-12-10: «زي تصميم كشف حساب عميل» — من غير نماذج).

* **بتفتح على «🏭 كل الموردين» وآخر شهرين** — عمود «المورد» في «كل الموردين» بس، واختيار مورد بيطلّع بياناته
  (المجموعة · الموبايل · مدة السداد) · «له (دائن)» = علينا للمورد (فواتير الشراء…) · «عليه (مدين)» = دفعنا
  (سداد · مرتجع · شيكات صادرة) · **«الرصيد المستحق للمورد»** موجب لما يبقى علينا (= «X دائن» في دفتر الأستاذ) ·
  العملة = الحركات بالعملة دي بس · «أمر التوريد» عمود وفلتر · الشيكات الصادرة اللي لسه ماتصرفتش للعلم.
* الطباعة بنفس تصميم العميل ١ و٤ وبصلاحيات العرض والتصدير الخاصة بكل كشف مورد.
* التفصيلي: أعمدة الأكسس (التاريخ · نوع العملية · البيان · الكمية · السعر · القيمة · سداد نقدي · سداد بشيك / بنك
  · الرصيد التراكمي) و5 كروت.
الشاشة مشتركة مع «👤 كشف حساب عميل» في :mod:`app.ui.screens.party_statement_screen` · الصلاحيات
``rep.supplier_statement.view`` / ``.export`` و``rep.supplier_statement_detail.view`` / ``.export``.
"""

from __future__ import annotations

from app.printing.supplier import supplier_pdf
from app.services.supplier_statement_service import SupplierDetailStatementService, SupplierStatementService
from app.ui.common.theme import GREEN
from app.ui.screens.party_statement_screen import DOWN_COLOR, UP_COLOR, DetailScreenMixin, PartyStatementScreen

__all__ = ["SupplierDetailStatementScreen", "SupplierStatementScreen"]

CREDIT_COLOR, DEBIT_COLOR = UP_COLOR, DOWN_COLOR        # له (علينا) أحمر · عليه (دفعنا) أخضر


class SupplierStatementScreen(PartyStatementScreen):
    render_pdf = staticmethod(supplier_pdf)
    TARGET = "supplier_statement"
    TITLE = "كشف حساب مورد إجمالي"
    ICON = "🏭"
    LIST_TITLE = "كشف حساب مورد إجمالي"
    COLUMNS = [("entry_date", "التاريخ"), ("supplier_name", "المورد"), ("doc_type_name", "نوع المستند"),
               ("doc_no", "رقم المستند"), ("description", "البيان"), ("project_code", "أمر التوريد"),
               ("credit", "له (دائن)"), ("debit", "عليه (مدين)"), ("balance", "الرصيد")]
    HOLDER = "supplier"
    HOLDER_KEY = "supplier_id"
    HOLDER_LABEL = "المورد"
    HOLDER_ICON = "🏭"
    HOLDERS_TITLE = "الموردين"
    ALL_TEXT = "🏭 كل الموردين"
    COUNT_NOUN = "مورد"
    PLACEHOLDER = "اكتب كود المورد أو اسمه…"
    SEARCH_TEXT = "🔍 بحث في البيان / المورد / الرقم / أمر التوريد…"
    IN_TITLE, OUT_TITLE = "عليه", "له"
    MONEY_COLORS = {"credit": CREDIT_COLOR, "debit": DEBIT_COLOR}
    CARDS = (("prev", "رصيد أول المدة", "#2563EB", "#111827", "#FFFFFF"),
             ("credit", "له (فواتير وغيرها)", "#DC2626", CREDIT_COLOR, "#FFFFFF"),
             ("debit", "عليه (سداد ومردودات)", "#16A34A", DEBIT_COLOR, "#FFFFFF"),
             ("end", "الرصيد المستحق للمورد", GREEN, GREEN, "#E8F5EC"))
    TYPE_HEADERS = ("النوع", "عدد", "له", "عليه")
    TYPE_KEYS = ("credit", "debit")
    TYPE_COLORS = (CREDIT_COLOR, DEBIT_COLOR)
    SHOW_CREDIT = False
    ALL_INFO = ("الرصيد = إجمالي المستحق للموردين (زي دفتر الأستاذ — دائن) · التحويل من مورد لمورد مابيظهرش "
                "(صافيه صفر) · اختار مورد عشان بياناته")
    WHO = ("للمورد", "للموردين")
    END_SIDES = ("للموردين", "على الموردين", "له", "عليه")
    CHEQUES_SOURCE = ("للمورد", "للموردين")
    CHEQUES_TEXT = ("📄 للعلم: شيكات صادرة {source} لسه ماتصرفتش من البنك = {total} ({listed}{more}) — نزلت من "
                    "الرصيد يوم الإصدار · الرصيد + الشيكات = {sum}")

    @staticmethod
    def make_service() -> SupplierStatementService:
        return SupplierStatementService()

    @property
    def supplier_edit(self):  # noqa: ANN201
        return self.holder_edit

    @property
    def project_combo(self):  # noqa: ANN201
        return self.group_combo


class SupplierDetailStatementScreen(DetailScreenMixin, SupplierStatementScreen):
    """«كشف حساب مورد تفصيلي» — أعمدة الأكسس: الأصناف · سداد نقدي · سداد بشيك / بنك · الرصيد التراكمي."""

    TARGET = "supplier_statement_detail"
    TITLE = "كشف حساب مورد تفصيلي"
    LIST_TITLE = "كشف حساب مورد تفصيلي"
    COLUMNS = [("entry_date", "التاريخ"), ("supplier_name", "المورد"), ("doc_type_name", "نوع العملية"),
               ("description", "البيان"), ("qty", "الكمية"), ("price", "السعر"), ("value", "القيمة"),
               ("cash", "سداد نقدي"), ("bank", "سداد بشيك / بنك"), ("balance", "الرصيد التراكمي")]
    CARDS = (("prev", "رصيد أول المدة", "#2563EB", "#111827", "#FFFFFF"),
             ("value", "القيمة (مشتريات وغيرها)", "#DC2626", CREDIT_COLOR, "#FFFFFF"),
             ("cash", "سداد نقدي", "#16A34A", DEBIT_COLOR, "#FFFFFF"),
             ("bank", "سداد بشيك / بنك", "#0EA5E9", DEBIT_COLOR, "#FFFFFF"),
             ("end", "الرصيد المستحق للمورد", GREEN, GREEN, "#E8F5EC"))
    HEADER_LINES = {"cash": "سداد\nنقدي", "bank": "سداد\nبشيك / بنك", "balance": "الرصيد\nالتراكمي"}

    @staticmethod
    def make_service() -> SupplierDetailStatementService:
        return SupplierDetailStatementService()
