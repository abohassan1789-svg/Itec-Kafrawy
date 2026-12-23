"""لوحة المؤشرات ← المؤشرات الإجمالية (النموذج 1): كروت الأرقام وتحتها الرسوم. الفلاتر والحساب والتفاصيل في ``KpiScreen``.

* عدد الأعمدة من عرض الشاشة نفسها (6 · 4 · 3 · 2) من غير سكرول أفقي، وفي الشاشة الضيقة كل رسم بعرضها.
"""
from __future__ import annotations

from PySide6.QtWidgets import QBoxLayout

from app.services.kpi_dashboard_service import CARDS, TRADE_CHART
from app.ui.common.kpi_charts import MonthsPanel, SplitPanel, TopPanel
from app.ui.screens.kpi_screen_base import GAP, LOOK, MARGIN, KpiScreen, rearrange

COLUMNS = (6, 4, 3, 2, 1)
CARD_WIDTH = 255
CHARTS_SIDE = 900                               # أضيق من كده: كل رسم بعرض الشاشة


def columns_for(width: int, card: int = CARD_WIDTH) -> int:
    """أكبر عدد أعمدة بيكفّي عرض الكارت (``card`` بيزيد لو فيه رقم أطول من المعتاد ← أعمدة أقل بدل ما يتقصّ)."""
    return next((n for n in COLUMNS if (width - 2 * MARGIN - (n - 1) * GAP) // n >= card), COLUMNS[-1])


class KpiDashboardScreen(KpiScreen):
    TARGET = "kpi_dashboard"
    TITLE = "لوحة المؤشرات  •  المؤشرات الإجمالية"

    def _build_content(self) -> None:
        """الرسوم بمفاتيح نتايجها: ``trade`` من آخر الطلب، والباقي من كارته."""
        tones = {key: LOOK[key][1] for key in LOOK}
        self.panels = {"trade": MonthsPanel("المبيعات والمشتريات بالشهر", tones), "profits": SplitPanel(
            "توزيع إيراد أوامر التوريد"), "customers": TopPanel("أكبر 5 أرصدة على العملاء", tones["customers"]),
            "suppliers": TopPanel("أكبر 5 أرصدة للموردين", tones["suppliers"])}
        self.chart_rows = []
        for names, stretch in ((("trade", "profits"), (2, 1)), (("customers", "suppliers"), (1, 1))):
            row = QBoxLayout(QBoxLayout.LeftToRight)
            row.setSpacing(12)
            for name, share in zip(names, stretch):
                row.addWidget(self.panels[name], share)
            self.chart_rows.append(row)
            self.body.addLayout(row)

    def _sync_panels(self, keys: tuple[str, ...]) -> None:
        trade = [CARDS[key].title.removeprefix("إجمالي ") for key in TRADE_CHART if key in keys]
        self.panels["trade"].heading.setText(" و".join(trade) + " بالشهر")
        for name, panel in self.panels.items():
            panel.setVisible(bool(trade) if name == "trade" else name in keys)

    def _plan(self, width: int, need: int) -> tuple:
        return min(columns_for(width, max(CARD_WIDTH, need)), max(1, len(self.cards))), width >= CHARTS_SIDE

    def _place_cards(self, plan: tuple) -> None:
        columns, side = plan
        rearrange(self.grid, list(self.cards.values()), columns, fill=True)
        for row in self.chart_rows:
            row.setDirection(QBoxLayout.LeftToRight if side else QBoxLayout.TopToBottom)
