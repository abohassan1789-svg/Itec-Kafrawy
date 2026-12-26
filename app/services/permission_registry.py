"""سجل الشاشات والتقارير والصلاحيات — المصدر الوحيد للقائمة الجانبية ومصفوفة الصلاحيات.

نفس فكرة Hr GAD (docs/02 القسم 3.3):
* كود الصلاحية دايماً ``module.target.action`` (مثلاً ``sys.users.edit``).
* القائمة الجانبية ومصفوفة الصلاحيات **الاتنين** بيتبنوا من ``SECTIONS`` هنا — فأي شاشة جديدة
  بتتضاف هنا مرة واحدة ← تظهر في القائمة، وصلاحياتها تظهر في المصفوفة بعد المزامنة.
* ``module_code`` = id القسم.

أي تعديل في الصفوف الناتجة محتاج migration جديدة لبصمة الدليل (deploy/README.md).
إضافة شاشة جديدة: ضيف ``Target`` في القسم بتاعها. لو الشاشة مش محتاجة كل الإجراءات
(زي سجل الدخول: عرض/تصدير بس). الطباعة بتتضاف لما نعمل الطباعة. حدد ``actions``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

# (الكود، عربي، إنجليزي) — الترتيب = ترتيب أعمدة المصفوفة.
SCREEN_ACTIONS: tuple[tuple[str, str, str], ...] = (
    ("view", "عرض", "View"),
    ("create", "إضافة", "Create"),
    ("edit", "تعديل", "Edit"),
    ("save", "حفظ", "Save"),
    ("delete", "حذف", "Delete"),
    ("delete_all", "حذف الكل", "Delete All"),
    ("approve", "اعتماد", "Approve"),
    ("print", "طباعة", "Print"),
    ("export", "تصدير", "Export"),
    ("import", "استيراد", "Import"),
    ("show_totals", "إظهار الإجماليات", "Show Totals"),
    ("post", "ترحيل", "Post"),
    ("unpost", "إلغاء الترحيل", "Unpost"),
    # «من غير رصيد» (2026-11-23): المستند يقدر يخلّي رصيد المخزون بالسالب (رد المستخدم — صلاحية لكل شاشة لوحدها).
    ("negative", "من غير رصيد", "Without Stock"),
    # «إظهار الدفتري» (2026-11-27 — الجرد): من غيرها المستخدم بيعدّ «أعمى» من غير ما يشوف الرصيد الدفتري والفروق.
    ("show_book", "إظهار الدفتري", "Show Book Qty"),
    # فاتورة البيع (2026-11-28): «تجاوز حد الائتمان» = يرحّل فاتورة آجلة رصيد العميل بعدها أكبر من حده ·
    # «إظهار التكلفة والربح» = يشوف تكلفة البضاعة والربح (من غيرها التكلفة والمتوسط مابيبانوش).
    ("over_credit", "تجاوز حد الائتمان", "Over Credit Limit"),
    ("show_cost", "إظهار التكلفة والربح", "Show Cost & Profit"),
    # إقفال السنة (2026-12-02 — المرحلة 10): «قفل / فتح» القديم بتاع «السنة المالية والفترات» اتشال (قرار المستخدم:
    # مفيش سنة تتقفل من غير قيد إقفال) — والإقفال وإلغاؤه صلاحيتين لوحدهم في شاشة «إقفال السنة».
    ("close", "إقفال السنة", "Close Year"),
    ("reopen", "إلغاء الإقفال", "Reopen Year"),
    # «سجل الأصول الثابتة» (2026-12-06 — رد المستخدم «التعديل بعد الترحيل بصلاحية»): البيانات الإدارية لأصل مرحّل
    # (المسؤول · المكان · المسلسل · الملاحظات · إيقاف الإهلاك) — المالية بإلغاء الترحيل.
    ("edit_posted", "تعديل بعد الترحيل", "Edit Posted"),
)

REPORT_ACTIONS: tuple[tuple[str, str, str], ...] = (
    ("view", "عرض", "View"),
    ("preview", "معاينة", "Preview"),
    ("filter", "تصفية", "Filter"),
    ("print", "طباعة", "Print"),
    ("export", "تصدير", "Export"),
)

# إجراءات حساسة بيتحطلها كلمة سر وقت المنح، والبرنامج بيسأل عليها قبل التنفيذ.
# «إقفال السنة» و«إلغاء الإقفال» حساسين برضه: بيوقفوا / يفتحوا الترحيل في سنة كاملة.
PASSWORD_ACTIONS: tuple[str, ...] = ("delete_all", "show_totals", "close", "reopen")

ACTION_NAMES_AR = {code: ar for code, ar, _en in (*SCREEN_ACTIONS, *REPORT_ACTIONS)}
ACTION_NAMES_EN = {code: en for code, _ar, en in (*SCREEN_ACTIONS, *REPORT_ACTIONS)}

CATEGORY = {"screen": ("الشاشات", "Screens"), "report": ("التقارير", "Reports")}


@dataclass(frozen=True)
class Target:
    """شاشة أو تقرير في القائمة."""

    code: str                      # target_code (مفتاح الشاشة)
    name_ar: str
    name_en: str
    kind: str = "screen"           # screen / report
    actions: tuple[str, ...] = ()  # فاضي = كل إجراءات النوع
    icon: str = ""

    def action_codes(self) -> tuple[str, ...]:
        all_codes = tuple(c for c, _a, _e in (REPORT_ACTIONS if self.kind == "report" else SCREEN_ACTIONS))
        if not self.actions:
            return all_codes
        unknown = set(self.actions) - set(all_codes)
        if unknown:
            raise ValueError(f"إجراءات مش معروفة للشاشة {self.code}: {sorted(unknown)}")
        return tuple(c for c in all_codes if c in self.actions)   # بنفس ترتيب الأعمدة


@dataclass(frozen=True)
class Group:
    title: str | None              # None = من غير عنوان فرعي
    targets: tuple[Target, ...]
    icon: str = ""


@dataclass(frozen=True)
class Section:
    id: str                        # = module_code
    title: str
    title_en: str
    icon: str
    groups: tuple[Group, ...] = field(default_factory=tuple)
    bottom: bool = False           # «النظام والصلاحيات» تحت لوحده في الشريط
    menu: bool = True              # ``False`` = صلاحيات بس من غير قسم في الشريط (كروت الواجهة الرئيسية)

    def targets(self) -> list[Target]:
        return [t for g in self.groups for t in g.targets]


# ---------------------------------------------------------------------------
# الأقسام (نفس ترتيب الشريط الأخضر). الأقسام الفاضية بتتملى في المراحل الجاية.
# ---------------------------------------------------------------------------
SECTIONS: tuple[Section, ...] = (
    Section("acc", "الحسابات", "Accounts", "📒", groups=(
        Group("دليل الحسابات", (
            Target("chart_of_accounts", "شجرة الحسابات", "Chart of Accounts", icon="🌳",
                   actions=("view", "create", "edit", "save", "delete", "export")),
            Target("default_accounts", "الحسابات الافتراضية", "Default Accounts", icon="🔗",
                   actions=("view", "edit", "save", "export")),
            Target("cost_centers", "مراكز التكلفة", "Cost Centers", icon="🎯",
                   actions=("view", "create", "edit", "save", "delete", "export")),
        ), icon="🗂"),
        # القيود اليومية (2026-11-16 — النموذج 1): حفظ مسودة · ترحيل · إلغاء ترحيل بالصلاحية بس · مفيش عكس.
        Group("القيود اليومية", (
            Target("journal_entries", "القيود اليومية", "Journal Entries", icon="📒",
                   actions=("view", "create", "edit", "save", "delete", "export", "post", "unpost")),
            # الأرصدة الافتتاحية (2026-11-17 — النموذج 2): مستند واحد · حفظ مسودة · ترحيل · إلغاء ترحيل بالصلاحية.
            Target("opening_balances", "الأرصدة الافتتاحية", "Opening Balances", icon="🏁",
                   actions=("view", "edit", "save", "export", "post", "unpost", "negative")),
        ), icon="📒"),
        # كشف الحساب ودفتر الأستاذ (2026-11-17 — النموذج 1): شاشة واحدة لكل الكشوف · المرحّل بس · صلاحية واحدة (عرض).
        Group("الكشوف", (
            Target("account_statement", "كشف الحساب ودفتر الأستاذ", "Account Statement & Ledger", icon="📑",
                   actions=("view",)),
            # ميزان المراجعة (2026-11-17 — النموذج 4 «تبويب لكل نوع»): 8 أعمدة · المرحّل بس · صلاحية واحدة (عرض).
            Target("trial_balance", "ميزان المراجعة", "Trial Balance", icon="⚖️", actions=("view",)),
        ), icon="📑"),
        # الشركاء تحت «الحسابات» لأنها حقوق ملكية (31 رأس المال · 32 جاري الشركاء) — 2026-11-14.
        Group("حقوق الملكية", (
            Target("partners", "الشركاء", "Partners", icon="🤝",
                   actions=("view", "create", "edit", "save", "delete", "export")),
            # «حركات الشركاء» (المرحلة 5 — النموذج 1 اختيار المستخدم 2026-11-22): إيداع · سحب · زيادة رأس المال ·
            # توزيع أرباح / خسارة — شاشة واحدة · مسودة + ترحيل + إلغاء ترحيل بالصلاحية.
            Target("partner_transactions", "حركات الشركاء", "Partner Transactions", icon="💰",
                   actions=("view", "create", "edit", "save", "delete", "export", "post", "unpost")),
        ), icon="🤝"),
        # أنواع المصروفات تحت «الحسابات» (رد المستخدم 2026-11-15: مش قسم جديد) — كل نوع مربوط بحساب مصروف.
        Group("المصروفات", (
            # «المصروفات» (المرحلة 9 — النموذج 1 اختيار المستخدم 2026-12-01): مصروف من خزنة / بنك بقيد أوتوماتيك
            # + التحميل على أوامر التوريد · «من غير رصيد» = يرحّل مصروف أكبر من رصيد الخزنة / البنك.
            Target("expenses", "المصروفات", "Expenses", icon="💸",
                   actions=("view", "create", "edit", "save", "delete", "export", "post", "unpost", "negative")),
            Target("expense_types", "أنواع المصروفات", "Expense Types", icon="🧾",
                   actions=("view", "create", "edit", "save", "delete", "export")),
        ), icon="🧾"),
        # «الأصول الثابتة» (المرحلة 10ب — النموذج 1 اختيار المستخدم 2026-12-06): الأصل + قيد الإضافة (نقدي / آجل على
        # مورد / أصل قديم) · «من غير رصيد» = شراء نقدي أكبر من رصيد الخزنة · «تعديل بعد الترحيل» = البيانات الإدارية.
        Group("الأصول الثابتة", (
            Target("fixed_assets", "سجل الأصول الثابتة", "Fixed Assets Register", icon="🏢",
                   actions=("view", "create", "edit", "save", "delete", "export", "post", "unpost", "negative",
                            "edit_posted")),
            # «الإهلاك» (المرحلة 10ب — النموذج 1 اختيار المستخدم 2026-12-07): مستند لكل شهر بالترتيب — «إضافة + حفظ» =
            # حساب الشهر وحفظه مسودة (و«حفظ» لوحدها = إعادة الحساب) · «حذف» = مسح المسودة · «ترحيل» = القيد ·
            # «إلغاء الترحيل» لآخر شهر بس. كشف الإهلاك (الطباعة) اتأجّل لقسم «التقارير».
            Target("depreciation", "الإهلاك", "Depreciation", icon="📉",
                   actions=("view", "create", "save", "delete", "post", "unpost", "export")),
            # «بيع / استبعاد الأصول» (المرحلة 10ب — النموذج 1 اختيار المستخدم 2026-12-09): مستند بكذا أصل (نقدي / آجل /
            # استبعاد) · «إضافة / تعديل + حفظ» = المسودة (و«حفظ» لوحدها = إعادة الحساب) · «ترحيل» = القيد الواحد ·
            # «إلغاء الترحيل» بيرجّع الأصول في الخدمة · «تجاوز حد الائتمان» للبيع الآجل · الطباعة مع «التقارير».
            Target("asset_disposals", "بيع / استبعاد الأصول", "Asset Disposals", icon="🏷️",
                   actions=("view", "create", "edit", "save", "delete", "post", "unpost", "export", "over_credit")),
        ), icon="🏢"),
        # «إقفال السنة» (المرحلة 10 — النموذج 10 اختيار المستخدم 2026-12-02): قيد الإقفال في «الأرباح المحتجزة» + قفل
        # السنة · «إلغاء الإقفال» صلاحية لوحدها بسبب إجباري · الاتنين بكلمة سر الإجراء · الطباعة (التقرير) اتأجّلت.
        Group("إقفال السنة", (
            # «💱 إعادة تقييم العملات» (المرحلة 10ب — النموذج 9 اختيار المستخدم 2026-12-10): أي آخر شهر — قيد تقييم +
            # قيد عكسي أول الشهر الجاي · «إضافة + حفظ» = المسودة (و«حفظ» لوحدها = الأسعار / إعادة الحساب) · «حذف» =
            # مسح المسودة · «إلغاء الترحيل» لآخر شهر بس (بيلغي القيدين) · الكشف (الطباعة) مع «التقارير».
            Target("fx_revaluation", "إعادة تقييم العملات", "FX Revaluation", icon="💱",
                   actions=("view", "create", "save", "delete", "post", "unpost", "export")),
            Target("year_closing", "إقفال السنة", "Year-End Closing", icon="🔒",
                   actions=("view", "close", "reopen", "print")),
        ), icon="🔒"),
    )),
    Section("sales", "المبيعات", "Sales", "🛒", groups=(
        Group("العملاء", (
            Target("customer_groups", "مجموعات العملاء", "Customer Groups", icon="🗂️",
                   actions=("view", "create", "edit", "save", "delete", "export")),
            Target("customers", "العملاء", "Customers", icon="👥",
                   actions=("view", "create", "edit", "save", "delete", "export")),
            # فاتورة البيع / إذن الصرف (2026-11-28 — النموذج 1 «زي فاتورة الشراء وعكسها»): مسودة + ترحيل ·
            # «من غير رصيد» = البيع أكتر من المتاح · «تجاوز حد الائتمان» · «إظهار التكلفة والربح» · الطباعة مع مرحلتها.
            Target("sales_invoices", "فاتورة البيع", "Sales Invoice", icon="🧾",
                   actions=("view", "create", "edit", "save", "delete", "export", "post", "unpost", "negative",
                            "over_credit", "show_cost")),
            # مرتجع المبيعات (2026-11-28 — «هي هي زي مرتجع المشتريات بس للعميل»): الربط بفاتورة البيع اختياري ·
            # البضاعة بترجع بتكلفتها الأصلية · «من غير رصيد» = إلغاء ترحيل مرتجع بضاعته اتباعت تاني.
            Target("sales_returns", "مرتجع المبيعات", "Sales Return", icon="↩️",
                   actions=("view", "create", "edit", "save", "delete", "export", "post", "unpost", "negative")),
            # الصرف الوهمي (2026-11-29 — «زي فاتورة المبيعات في التصميم» · «نفس الأكسس حالياً»): من المخزن الوهمي بس
            # كمية من غير قيد · «من غير رصيد» = الصرف أكتر من رصيد الوهمي · «حوّل لفاتورة بيع» بصلاحية إضافة فاتورة البيع ·
            # «تجاوز حد الائتمان» (2026-12-02) = للإذن اللي متعلّم عليه «التأثير على الحسابات» وآجل.
            Target("fake_dispatches", "الصرف الوهمي", "Virtual Dispatch", icon="📤",
                   actions=("view", "create", "edit", "save", "delete", "export", "post", "unpost", "negative",
                            "over_credit")),
        ), icon="👥"),
        Group("أوامر التوريد", (
            Target("projects", "أوامر التوريد", "Supply Orders", icon="📋",
                   actions=("view", "create", "edit", "save", "delete", "export")),
        ), icon="📋"),
        # مهندسين المبيعات (المرحلة 12ب — النموذج 1 من غير القايمة، اختيار المستخدم 2026-12-23): البحث بنافذة F1 ·
        # رصيد أول المدة بيترحّل مع «حفظ».
        Group("مهندسين المبيعات", (
            Target("sales_engineers", "مهندسين المبيعات", "Sales Engineers", icon="👷",
                   actions=("view", "create", "edit", "save", "delete", "export")),
            # صرف النسب (2026-12-23 — النموذج 4 «زي شاشة المصروفات»): استحقاق على حساب المهندس من غير فلوس ·
            # «حذف» = مسح المسودة أو إلغاء الحركة اللي خدت رقم.
            Target("engineer_commissions", "صرف نسب مهندسين المبيعات", "Engineer Commissions", icon="💼",
                   actions=("view", "create", "edit", "save", "delete", "export", "post", "unpost")),
            # السداد (2026-12-23 — النموذج 1 «زي شاشة صرف النسب»): دفعات من خزنة أو بنك · أكبر من المتبقي أو الخزنة مش
            # مكفية ← تنبيه بس · «حذف» = مسح المسودة أو إلغاء السداد اللي خد رقم.
            Target("engineer_payments", "سداد مهندسين المبيعات", "Engineer Payments", icon="💵",
                   actions=("view", "create", "edit", "save", "delete", "export", "post", "unpost")),
        ), icon="👷"),
    )),
    Section("purch", "المشتريات", "Purchases", "📦", groups=(
        Group("الموردين", (
            Target("supplier_groups", "مجموعات الموردين", "Supplier Groups", icon="🗂️",
                   actions=("view", "create", "edit", "save", "delete", "export")),
            Target("suppliers", "الموردين", "Suppliers", icon="🚚",
                   actions=("view", "create", "edit", "save", "delete", "export")),
            # فاتورة الشراء (2026-11-27 — النموذج 9 «بيانات الفاتورة بتبويبات» بشكل الفاتورة السعودية): مسودة +
            # ترحيل · «من غير رصيد» = إلغاء ترحيل فاتورة بضاعتها اتصرفت (الرصيد هيبقى بالسالب) · الطباعة مع مرحلتها.
            Target("purchase_invoices", "فاتورة الشراء", "Purchase Invoice", icon="🧾",
                   actions=("view", "create", "edit", "save", "delete", "export", "post", "unpost", "negative")),
            # مرتجع المشتريات (2026-11-28 — النموذج 1 «زي فاتورة الشراء»): الربط بالفاتورة اختياري · الخروج بسعر
            # الشراء · «من غير رصيد» = ترجيع بضاعة اتصرفت (الرصيد هيبقى بالسالب) · الطباعة مع مرحلتها.
            Target("purchase_returns", "مرتجع المشتريات", "Purchase Return", icon="↩️",
                   actions=("view", "create", "edit", "save", "delete", "export", "post", "unpost", "negative")),
        ), icon="🚚"),
    )),
    # قسم لوحده (قرار المستخدم 2026-11-11) عشان يتضاف فيه حاجات تانية بعدين.
    Section("hr", "الموظفين", "Employees", "🪪", groups=(
        Group("الموظفين", (
            Target("employees", "الموظفين", "Employees", icon="🪪",
                   actions=("view", "create", "edit", "save", "delete", "export")),
        ), icon="🪪"),
        # «العهد» (المرحلة 5 — رد المستخدم 2026-11-18: مكانها قسم «الموظفين»).
        Group("العهد", (
            Target("custody", "العهد", "Employee Custody", icon="💼",
                   actions=("view", "create", "edit", "save", "delete", "export", "post", "unpost")),
        ), icon="💼"),
    )),
    # «الأصناف + المخازن» زي الأكسس (2026-11-15): المخازن أول زرار — وبعدها الوحدات والماركات والأصناف.
    Section("inv", "المخازن", "Inventory", "🏬", groups=(
        Group("الأصناف + المخازن", (
            Target("warehouses", "المخازن", "Warehouses", icon="🏬",
                   actions=("view", "create", "edit", "save", "delete", "export")),
            # الوحدات والماركات (2026-11-15 — النموذج 1): شاشة واحدة بتبويبين وصلاحية واحدة.
            Target("units_brands", "الوحدات والماركات", "Units & Brands", icon="📏",
                   actions=("view", "create", "edit", "save", "delete", "export")),
            # أنواع الأصناف «الأقسام» (2026-11-16 — النموذج 2 «شجرة»): لحد 5 مستويات + 4 حسابات اختيارية.
            Target("item_categories", "أنواع الأصناف", "Item Categories", icon="🗂️",
                   actions=("view", "create", "edit", "save", "delete", "export")),
            # الأصناف (2026-11-16 — النموذج 3 «كروت أرقام فوق + قائمة وفورم»).
            Target("items", "الأصناف", "Items", icon="📦",
                   actions=("view", "create", "edit", "save", "delete", "export")),
            # بضاعة أول المدة (2026-11-23 — النموذج 4 «زي الإكسل»): بتترحّل مع الأرصدة الافتتاحية.
            Target("opening_stock", "بضاعة أول المدة", "Opening Stock", icon="📥",
                   actions=("view", "edit", "save", "import", "export")),
            # التحويل بين المخازن (2026-11-27 — النموذج 8 «لوحة المراجعة قبل الترحيل»): مسودة + ترحيل ·
            # «من غير رصيد» = يحوّل أكتر من الرصيد (صلاحية الشاشة دي لوحدها).
            Target("stock_transfers", "التحويل بين المخازن", "Stock Transfers", icon="⇄",
                   actions=("view", "create", "edit", "save", "delete", "export", "post", "unpost", "negative")),
            # الجرد والتسويات (2026-11-27 — النموذج 1 «الكلاسيك»): مسودة + ترحيل · «إظهار الدفتري» = يشوف الرصيد
            # الدفتري والفروق (من غيرها جرد أعمى) · «من غير رصيد» = العجز يخلّي يوم بعده بالسالب.
            Target("stock_counts", "الجرد والتسويات", "Stock Counts", icon="🧮",
                   actions=("view", "create", "edit", "save", "delete", "export", "import", "post", "unpost",
                            "negative", "show_book")),
            # فروق التكلفة (2026-11-29 — النموذج 1 + التفاصيل منبثقة): «ترحيل» = قيّد الفروق · «إلغاء الترحيل» = إلغاء
            # قيد الفروق.
            Target("cost_differences", "فروق التكلفة", "Cost Differences", icon="⚖️",
                   actions=("view", "export", "post", "unpost")),
        ), icon="📦"),
    )),
    # «الخزائن والبنوك» (2026-11-15): الخزائن ← البنوك (البنوك وحساباتها — النموذج 7).
    Section("cash", "الخزينة", "Cash & Banks", "💵", groups=(
        Group("الخزائن والبنوك", (
            Target("treasuries", "الخزائن", "Treasuries", icon="💵",
                   actions=("view", "create", "edit", "save", "delete", "export")),
            Target("banks", "البنوك", "Banks", icon="🏦",
                   actions=("view", "create", "edit", "save", "delete", "export")),
            # حركات الخزائن والبنوك (2026-11-17 — النموذج 2 «تبويب لكل نوع»): إيداع · سحب · بين خزنتين · بين بنكين ·
            # مسودة + ترحيل زي السندات (رد المستخدم) · صلاحية واحدة للشاشة.
            Target("cash_transfers", "حركات الخزائن والبنوك", "Cash & Bank Transfers", icon="🔁",
                   actions=("view", "create", "edit", "save", "delete", "export", "post", "unpost")),
        ), icon="💵"),
        # السندات (2026-11-17 — النموذج 5): شاشتين منفصلين وجدولين منفصلين وصلاحية لكل واحدة —
        # «سند القبض للعميل وسند الصرف للمورد» (قرار المستخدم؛ «سند صرف العملاء» القديم اتشال).
        Group("السندات", (
            Target("customer_receipts", "سند قبض", "Receipt Voucher", icon="📥",
                   actions=("view", "create", "edit", "save", "delete", "export", "post", "unpost")),
            Target("supplier_payments", "سند صرف", "Payment Voucher", icon="📤",
                   actions=("view", "create", "edit", "save", "delete", "export", "post", "unpost")),
        ), icon="🧾"),
        # الشيكات (2026-11-17 — النموذج 1 «الكلاسيك» + كارت تنبيهات الاستحقاق): شاشتين زي الأكسس (قرار المستخدم)
        # وجدول واحد من جوه · «ترحيل» = استلام / إصدار وكل خطوة بعده · «إلغاء الترحيل» = «تراجع عن آخر خطوة».
        Group("الشيكات", (
            Target("customer_cheques", "شيكات العملاء", "Customer Cheques", icon="📩",
                   actions=("view", "create", "edit", "save", "delete", "export", "post", "unpost")),
            Target("supplier_cheques", "شيكات الموردين", "Supplier Cheques", icon="📨",
                   actions=("view", "create", "edit", "save", "delete", "export", "post", "unpost")),
        ), icon="🎫"),
    )),
    # التقارير (المرحلة 12 — 2026-12-10): كل تقرير شاشة لوحده وصلاحية لوحده (عرض · تصدير) — الطباعة في الآخر.
    Section("rep", "التقارير", "Reports", "📈", groups=(
        Group("كشوف الحسابات", (
            # كشف حساب خزينة (النموذج 2 من غير الرسم): خزنة أو كل الخزائن · فلتر العملة · المسودات بتشيك بوكس.
            Target("treasury_statement", "كشف حساب خزينة", "Treasury Statement", kind="report", icon="💵",
                   actions=("view", "export")),
            # كشف حساب بنك (نفس تصميم الخزينة): حساب بنكي أو كل الحسابات · فلتر البنك والعملة · المسودات.
            Target("bank_statement", "كشف حساب بنك", "Bank Statement", kind="report", icon="🏦",
                   actions=("view", "export")),
            # كشف حساب عميل (2026-12-10 — قرارات المستخدم): تقريرين كل واحد بصلاحيته — الإجمالي (النموذج 1:
            # عليه / له والرصيد) والتفصيلي (أعمدة الأكسس: الأصناف · تحصيل نقدي · بشيك / بنك) · عميل واحد.
            Target("customer_statement", "كشف حساب عميل إجمالي", "Customer Statement", kind="report", icon="👤",
                   actions=("view", "export")),
            Target("customer_statement_detail", "كشف حساب عميل تفصيلي", "Customer Statement (Detailed)",
                   kind="report", icon="👤", actions=("view", "export")),
            # كشف حساب مورد (2026-12-10 — «زي تصميم كشف حساب عميل»): نفس العميل بالعكس — له (دائن) / عليه (مدين)
            # والرصيد المستحق للمورد · التفصيلي بالأصناف · سداد نقدي · سداد بشيك / بنك · كل الموردين أو مورد.
            Target("supplier_statement", "كشف حساب مورد إجمالي", "Supplier Statement", kind="report", icon="🏭",
                   actions=("view", "export")),
            Target("supplier_statement_detail", "كشف حساب مورد تفصيلي", "Supplier Statement (Detailed)",
                   kind="report", icon="🏭", actions=("view", "export")),
            # كشف حساب المهندسين (2026-12-23 — النموذج 1 «مثل كشف العميل والمورد»، وكلام الشاشة بالفصحى بطلب المستخدم).
            Target("engineer_statement", "كشف حساب مهندسي المبيعات", "Sales Engineer Statement", kind="report", icon="📒",
                   actions=("view", "export")),
            Target("debt_aging", "أعمار الديون", "Debt Aging", kind="report", icon="⏱",
                   actions=("view", "export")),
            Target("control_reconciliation", "مطابقة حسابات الرقابة", "Control Account Reconciliation",
                   kind="report", icon="⚖", actions=("view", "export")),
            # دفتر الأستاذ (2026-12-10 — النموذج 1 «حساب ورا حساب»): كل الدليل أو حساب / كذا حساب · مستوى التجميع
            # (الفرعي أو 1–4) · فلاتر مركز التكلفة وأمر التوريد والطرف · «⚙ الأعمدة» بتتحفظ للمستخدم.
            Target("general_ledger", "دفتر الأستاذ", "General Ledger", kind="report", icon="📒",
                   actions=("view", "export")),
        ), icon="📑"),
        Group("المشتريات والمبيعات", (
            # تقرير المشتريات (2026-12-11 — النموذج 1 «سطر لكل صنف» زي الأكسس): المرتجع في نفس التقرير بالسالب ·
            # فلاتر المورد · الصنف · الفئة · المخزن · أمر التوريد · النوع · فاتورة / بيان · نقدي / آجل ·
            # ☑ من غير رقم إلكتروني · «⚙ الأعمدة».
            Target("purchases_report", "تقرير المشتريات", "Purchases Report", kind="report", icon="🧾",
                   actions=("view", "export")),
            # تقرير المبيعات (2026-12-11 — «زي تقرير المشتريات»): العميل بدل المورد · المرتجع بالسالب · الصرف الوهمي
            # المأثّر على الحسابات داخل والباقي بـ ☑ «الصرف الوهمي» (مش داخل في الصافي) · التكلفة والربح من «⚙ الأعمدة».
            Target("sales_report", "تقرير المبيعات", "Sales Report", kind="report", icon="📊",
                   actions=("view", "export")),
            Target("vat_return", "إقرار ضريبة القيمة المضافة", "Monthly VAT Return",
                   kind="report", icon="🧾", actions=("view", "export")),
            Target("project_profitability", "تكلفة وربحية أمر التوريد", "Supply Order Profitability",
                   kind="report", icon="📈", actions=("view", "export")),
            # تقرير صرف النسب (2026-12-23 — النموذج 1 بتعديل المستخدم): سطر لكل مهندس في الحركة · بتاريخ الصرف.
            Target("engineer_commissions_report", "تقرير صرف نسب مهندسين المبيعات", "Engineer Commissions Report",
                   kind="report", icon="💼", actions=("view", "export")),
        ), icon="🛒"),
        Group("الخزينة والسندات", (
            # تقرير سندات الصرف (2026-12-11 — النموذج 1 «سطر لكل سند»): السندات بس (مفيش شيكات ولا فواتير نقدي) ·
            # فلاتر المورد · صرف من · الخزنة / البنك · العملة · أمر التوريد · ☑ فيها دفعة مقدمة · «⚙ الأعمدة».
            Target("payment_vouchers_report", "تقرير سندات الصرف", "Payment Vouchers Report", kind="report",
                   icon="💸", actions=("view", "export")),
            # تقرير سندات القبض (2026-12-13 — «زي تصميم تقرير سندات الصرف»): العميل بدل المورد · «قبض في» بدل «صرف من»
            # · السندات بس (مفيش شيكات عملاء ولا فواتير بيع نقدي) · فرق العملة الموجب = مكسب.
            Target("receipt_vouchers_report", "تقرير سندات القبض", "Receipt Vouchers Report", kind="report",
                   icon="💰", actions=("view", "export")),
            # تقرير المصروفات (2026-12-13 — «زي تصميم تقرير السندات»): سطر لكل مصروف · النوع بدل المورد (الرئيسي
            # بيجيب اللي تحته) · صرف من · الخزنة / البنك · العملة · أمر التوريد · ☑ عليها ض.ق.م · «⚙ الأعمدة».
            Target("expenses_report", "تقرير المصروفات", "Expenses Report", kind="report",
                   icon="💳", actions=("view", "export")),
        ), icon="🏦"),
        Group("القوائم المالية", (
            # قائمة الدخل (2026-12-13 — النموذج 1 «القايمة الكلاسيكية»): صافي المبيعات ← مجمل الربح ← ربح التشغيل ←
            # صافي الربح (قبل الضرايب) من التصنيف في الدليل · من دفتر اليومية من غير قيد الإقفال (= ميزان المراجعة) ·
            # فلاتر مركز التكلفة وأمر التوريد · مستوى التفصيل · % من صافي المبيعات · فروق العملة المحققة وغير المحققة.
            Target("income_statement", "قائمة الدخل", "Income Statement", kind="report", icon="📊",
                   actions=("view", "export")),
            # الميزانية العمومية (2026-12-13 — النموذج 3 «جنب بعض»): الأصول يمين · الخصوم وحقوق الملكية شمال · في تاريخ
            # (آخر الشهر ده) · المتداول / غير المتداول من التصنيف · صافي ربح السنة سطر لوحده (= قائمة الدخل) · ☑ بعد
            # الإقفال · مطابقة لميزان المراجعة · النسب المالية · مفيش فلتر مركز تكلفة ولا أمر توريد.
            Target("balance_sheet", "الميزانية العمومية", "Balance Sheet", kind="report", icon="🏛",
                   actions=("view", "export")),
            Target("cash_flow", "قائمة التدفقات النقدية", "Cash Flow Statement", kind="report", icon="💧",
                   actions=("view", "export")),
            Target("equity_statement", "قائمة التغيرات في حقوق الملكية", "Statement of Changes in Equity",
                   kind="report", icon="🤝", actions=("view", "export")),
            Target("trial_balance_report", "ميزان المراجعة (تقرير)", "Trial Balance Report",
                   kind="report", icon="⚖️", actions=("view", "export")),
        ), icon="📑"),
        Group("تقارير المخزون", (
            Target("warehouse_report", "تقرير المخزن", "Warehouse Movement Summary",
                   kind="report", icon="📦", actions=("view", "export")),
            Target("item_movement", "حركة الصنف", "Item Movement Card",
                   kind="report", icon="📋", actions=("view", "export")),
            Target("item_warehouse_balances", "أرصدة الأصناف في كل المخازن", "Item Balances Across Warehouses",
                   kind="report", icon="📊", actions=("view", "export")),
            Target("warehouse_balances", "أرصدة مخزن", "Warehouse Balances",
                   kind="report", icon="🏬", actions=("view", "export")),
            Target("stock_transfer_report", "حركة التحويلات بين المخازن", "Stock Transfer Report",
                   kind="report", icon="⇄", actions=("view", "export")),
            Target("stock_valuation", "تقييم المخزون", "Stock Valuation",
                   kind="report", icon="📦", actions=("view", "export")),
            Target("top_issued_items", "أعلى الأصناف صرفاً", "Top Issued Items",
                   kind="report", icon="📦", actions=("view", "export")),
            Target("stagnant_items", "الأصناف الراكدة", "Stagnant Items",
                   kind="report", icon="📦", actions=("view", "export")),
        ), icon="📦"),
        Group("تقارير الأصول", (
            Target("depreciation_report", "تقرير الإهلاك", "Depreciation Report",
                   kind="report", icon="📉", actions=("view", "export")),
        ), icon="📉"),
        Group("تقارير العملات", (
            Target("fx_revaluation_report", "كشف إعادة تقييم العملات", "FX Revaluation Report",
                   kind="report", icon="💱", actions=("view", "export")),
        ), icon="💱"),
    )),
    # كروت الأرصدة في الواجهة الرئيسية (2026-12-26): كل كارت بصلاحية لوحده، ومن غيرها مايظهرش ورقمه مايتحسبش.
    Section("home", "الرئيسية", "Home", "🏠", menu=False, groups=(
        Group("كروت الأرصدة", (
            Target("suppliers_due", "مستحقات الموردين", "Suppliers Due", icon="🏭", actions=("view",)),
            Target("customers_due", "مستحقاتنا لدى العملاء", "Customers Due", icon="👥", actions=("view",)),
            Target("employees_custody", "عهد الموظفين", "Employees Custody", icon="💼", actions=("view",)),
        ), icon="💳"),
    )),
    Section("dashboard", "لوحة المؤشرات", "Dashboard", "📊", groups=(
        Group(None, (
            Target("daily_summary", "ملخص اليوم", "Daily Summary", icon="📊", actions=("view", "export")),
            Target("kpi_dashboard", "المؤشرات الإجمالية", "KPI Overview", icon="📈", actions=("view",)),
            Target("kpi_map", "خريطة البضاعة والنقدية", "Goods & Cash Map", icon="🗺️", actions=("view",)),
            Target("kpi_orders", "أوامر التوريد والمهندسون", "Orders & Engineers", icon="📋", actions=("view",)),
        )),
    )),
    Section("sys", "النظام والصلاحيات", "System & Security", "🔐", bottom=True, groups=(
        Group("الإعدادات العامة", (
            Target("backup", "النسخ الاحتياطي", "Database Backup", icon="🗄",
                   actions=("view", "create", "save", "delete")),
            Target("company", "بيانات الشركة", "Company Info", icon="🏢",
                   actions=("view", "edit", "save")),
            Target("fiscal_years", "السنة المالية والفترات", "Fiscal Years & Periods", icon="📅",
                   actions=("view", "create", "edit", "save", "delete", "export")),
            Target("currencies", "العملات وأسعار الصرف", "Currencies & Exchange Rates", icon="💱",
                   actions=("view", "create", "edit", "save", "delete", "export")),
            Target("tax_codes", "أكواد الضريبة", "Tax Codes", icon="🧾",
                   actions=("view", "create", "edit", "save", "delete", "export")),
        ), icon="⚙"),
        Group("المستخدمين والصلاحيات", (
            Target("users", "المستخدمين", "Users", icon="👥",
                   actions=("view", "create", "edit", "save", "export")),
            Target("roles", "مجموعات الصلاحيات", "Permission Groups", icon="🛡",
                   actions=("view", "create", "edit", "save", "delete", "export")),
            Target("user_permissions", "صلاحيات المستخدم", "User Permissions", icon="🔑",
                   actions=("view", "edit", "save", "export")),
        ), icon="👥"),
        Group("السجلات", (
            Target("login_logs", "سجل الدخول", "Login Log", icon="🕘",
                   actions=("view", "export")),
        ), icon="🕘"),
    )),
)


def section(section_id: str) -> Section:
    for s in SECTIONS:
        if s.id == section_id:
            return s
    raise KeyError(section_id)


def find_target(module_code: str, target_code: str) -> Target:
    for t in section(module_code).targets():
        if t.code == target_code:
            return t
    raise KeyError(f"{module_code}.{target_code}")


def permission_code(module_code: str, target_code: str, action: str) -> str:
    return f"{module_code}.{target_code}.{action}"


def build_permission_rows() -> list[dict[str, Any]]:
    """كل صفوف جدول ``sec.permissions`` المتوقعة، بترتيب القائمة."""
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    order = 0
    for s in SECTIONS:
        for t in s.targets():
            cat_ar, cat_en = CATEGORY[t.kind]
            for action in t.action_codes():
                code = permission_code(s.id, t.code, action)
                if code in seen:
                    raise ValueError(f"كود صلاحية متكرر في السجل: {code}")
                seen.add(code)
                order += 1
                rows.append({
                    "permission_code": code,
                    "permission_type": t.kind,
                    "module_code": s.id,
                    "module_name_ar": s.title,
                    "module_name_en": s.title_en,
                    "category_ar": cat_ar,
                    "category_en": cat_en,
                    "target_code": t.code,
                    "target_name_ar": t.name_ar,
                    "target_name_en": t.name_en,
                    "action_code": action,
                    "action_name_ar": ACTION_NAMES_AR[action],
                    "action_name_en": ACTION_NAMES_EN[action],
                    "sort_order": order,
                })
    return rows
