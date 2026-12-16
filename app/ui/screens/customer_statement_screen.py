"""تقريرين «👤 كشف حساب عميل إجمالي» و«👤 كشف حساب عميل تفصيلي» — المرحلة 12 «التقارير» (النموذج 1 في
``mockups/phase12/02_customer_statement.html`` — قرارات المستخدم 2026-12-10).

* **بتفتح على «👥 كل العملاء» وآخر شهرين** — عمود «العميل» في «كل العملاء» بس، واختيار عميل بيطلّع بياناته وحد
  الائتمان · «عليه (مدين)» / «له (دائن)» · العملة = الحركات بالعملة دي بس · «أمر التوريد» عمود وفلتر · شيكات
  الحافظة للعلم.
* الطباعة وحفظ PDF بصلاحيتي العرض والتصدير لكل شاشة. الإجمالي نموذج ١ والتفصيلي نموذج ٤.
* التفصيلي: أعمدة الأكسس (التاريخ · نوع العملية · البيان · الكمية · السعر · القيمة · تحصيل نقدي · تحصيل بشيك /
  بنك · الرصيد التراكمي) و5 كروت.
الشاشة مشتركة مع «🏭 كشف حساب مورد» في :mod:`app.ui.screens.party_statement_screen` · الصلاحيات
``rep.customer_statement.view`` / ``.export`` و``rep.customer_statement_detail.view`` / ``.export``.
"""

from __future__ import annotations

from app.printing.customer import customer_pdf
from app.services.customer_statement_service import CustomerDetailStatementService, CustomerStatementService
from app.ui.common.theme import GREEN
from app.ui.screens.party_statement_screen import (
    DOWN_COLOR,
    UP_COLOR,
    DetailScreenMixin,
    PartyStatementScreen,
    qty_text,
)

__all__ = ["CustomerDetailStatementScreen", "CustomerStatementScreen", "qty_text"]

DEBIT_COLOR, CREDIT_COLOR = UP_COLOR, DOWN_COLOR        # عليه أحمر · له أخضر (النموذج 1)


class CustomerStatementScreen(PartyStatementScreen):
    render_pdf = staticmethod(customer_pdf)
    TARGET = "customer_statement"
    TITLE = "كشف حساب عميل إجمالي"
    ICON = "👤"
    LIST_TITLE = "كشف حساب عميل إجمالي"
    COLUMNS = [("entry_date", "التاريخ"), ("customer_name", "العميل"), ("doc_type_name", "نوع المستند"),
               ("doc_no", "رقم المستند"), ("description", "البيان"), ("project_code", "أمر التوريد"),
               ("debit", "عليه (مدين)"), ("credit", "له (دائن)"), ("balance", "الرصيد")]
    HOLDER = "customer"
    HOLDER_KEY = "customer_id"
    HOLDER_LABEL = "العميل"
    HOLDER_ICON = "👤"
    HOLDERS_TITLE = "العملاء"
    ALL_TEXT = "👥 كل العملاء"
    COUNT_NOUN = "عميل"
    PLACEHOLDER = "اكتب كود العميل أو اسمه…"
    SEARCH_TEXT = "🔍 بحث في البيان / العميل / الرقم / أمر التوريد…"
    IN_TITLE, OUT_TITLE = "عليه", "له"
    MONEY_COLORS = {"debit": DEBIT_COLOR, "credit": CREDIT_COLOR}
    CARDS = (("prev", "رصيد أول المدة", "#2563EB", "#111827", "#FFFFFF"),
             ("debit", "عليه (فواتير وغيرها)", "#DC2626", DEBIT_COLOR, "#FFFFFF"),
             ("credit", "له (تحصيل ومردودات)", "#16A34A", CREDIT_COLOR, "#FFFFFF"),
             ("end", "الرصيد المستحق", GREEN, GREEN, "#E8F5EC"))
    TYPE_HEADERS = ("النوع", "عدد", "عليه", "له")
    TYPE_COLORS = (DEBIT_COLOR, CREDIT_COLOR)
    SHOW_CREDIT = True
    ALL_INFO = ("الرصيد = إجمالي أرصدة العملاء · التحويل من عميل لعميل مابيظهرش (صافيه صفر) · اختار عميل عشان "
                "بياناته وحد الائتمان")
    WHO = ("للعميل", "للعملاء")
    END_SIDES = ("على العملاء", "للعملاء", "عليه", "له")
    CHEQUES_SOURCE = ("العميل", "العملاء")
    CHEQUES_TEXT = ("📄 للعلم: شيكات من {source} لسه في الحافظة / تحت التحصيل = {total} ({listed}{more}) — نزلت "
                    "من الرصيد يوم الاستلام، ولو رجعت بترجع على العميل · الرصيد + الشيكات = {sum}")

    @staticmethod
    def make_service() -> CustomerStatementService:
        return CustomerStatementService()

    @property
    def customer_edit(self):  # noqa: ANN201
        return self.holder_edit

    @property
    def project_combo(self):  # noqa: ANN201
        return self.group_combo


class CustomerDetailStatementScreen(DetailScreenMixin, CustomerStatementScreen):
    """«كشف حساب عميل تفصيلي» — أعمدة الأكسس: الأصناف · تحصيل نقدي · تحصيل بشيك / بنك · الرصيد التراكمي."""

    TARGET = "customer_statement_detail"
    TITLE = "كشف حساب عميل تفصيلي"
    LIST_TITLE = "كشف حساب عميل تفصيلي"
    COLUMNS = [("entry_date", "التاريخ"), ("customer_name", "العميل"), ("doc_type_name", "نوع العملية"),
               ("description", "البيان"), ("qty", "الكمية"), ("price", "السعر"), ("value", "القيمة"),
               ("cash", "تحصيل نقدي"), ("bank", "تحصيل بشيك / بنك"), ("balance", "الرصيد التراكمي")]
    CARDS = (("prev", "رصيد أول المدة", "#2563EB", "#111827", "#FFFFFF"),
             ("value", "القيمة (مبيعات وغيرها)", "#DC2626", DEBIT_COLOR, "#FFFFFF"),
             ("cash", "تحصيل نقدي", "#16A34A", CREDIT_COLOR, "#FFFFFF"),
             ("bank", "تحصيل بشيك / بنك", "#0EA5E9", CREDIT_COLOR, "#FFFFFF"),
             ("end", "الرصيد المستحق", GREEN, GREEN, "#E8F5EC"))
    # العناوين الطويلة على سطرين في الجدول بس (الإكسل بالعنوان كامل في سطر) — عشان الجدول يكفي على 1366.
    HEADER_LINES = {"cash": "تحصيل\nنقدي", "bank": "تحصيل\nبشيك / بنك", "balance": "الرصيد\nالتراكمي"}

    @staticmethod
    def make_service() -> CustomerDetailStatementService:
        return CustomerDetailStatementService()
