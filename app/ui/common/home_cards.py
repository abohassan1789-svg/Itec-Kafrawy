"""صف كروت الأرصدة فوق شعار الواجهة الرئيسية (نموذج 1 — اختيار المستخدم 2026-12-26).

* الحساب في الخلفية باتصال لوحده (``KpiFeed``) ← الواجهة بتفتح على طول والأرقام بتيجي بعدها.
* التحديث: ``refresh`` (الفتح · «الرئيسية» · الرجوع من شاشة) و``refresh_if_stale`` (الرجوع للشباك بعد ``STALE_SECONDS``).
* وقت التحديث الرقم القديم بيفضل ظاهر، ولو التحديث فشل بيتشال ← مفيش رقم قديم كأنه حالي.
* الكارت اللي صلاحيته اتشالت بيختفي، ومن غير أي صلاحية الصف كله مخفي والصفحة زي ما كانت.
"""
from __future__ import annotations

import logging
from time import monotonic
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QBoxLayout, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from app.services import permission_registry as registry
from app.services.home_cards_service import CARDS, MODULE, HomeCardsService
from app.ui.common import messages
from app.ui.common.kpi_feed import KpiFeed
from app.ui.common.theme import BORDER_CARD, RED_DARK, TEXT, TEXT_MUTED

logger = logging.getLogger(__name__)
COLORS = {"suppliers_due": RED_DARK, "customers_due": "#19569A", "employees_custody": "#9A5B00"}
STALE_SECONDS = 60
NUMBER_SIZES = (28, 24, 21, 18, 15)              # الرقم الكبير بيصغر لحد ما يبان كله في الشباك الضيق
MARGINS = 2 * (12 + 1)                          # هوامش الكارت وحدوده
FAILED = "تعذّر تحميل الرصيد. اضغط لإعادة المحاولة."


def amount(value: Any) -> str:
    return f"⁦{value:,.2f}⁩"


class BalanceCard(QPushButton):
    def __init__(self, key: str) -> None:
        super().__init__()
        target = registry.find_target(MODULE, key)
        self.title, self.color = target.name_ar, COLORS[key]
        color = self.color
        self.setCursor(Qt.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setStyleSheet(
            f"QPushButton {{ background:#FFFFFF; border:1px solid {BORDER_CARD}; border-top:4px solid {color}; "
            f"border-radius:12px; }} QPushButton:hover, QPushButton:focus {{ border-color:{color}; }}")
        box = QVBoxLayout(self)
        box.setContentsMargins(12, 10, 12, 10)
        box.setSpacing(2)
        self.sides_row = QBoxLayout(QBoxLayout.LeftToRight)
        self.sides_row.setSpacing(4)
        self.number = self._label("…", color, NUMBER_SIZES[0], 900)
        self.captions = [self._label("", TEXT_MUTED, 14, 700) for _ in range(2)]
        box.addWidget(self._label(f"{target.icon}  {self.title}", TEXT, 16, 800), 0, Qt.AlignCenter)
        box.addWidget(self.number, 0, Qt.AlignCenter)
        box.addLayout(self.sides_row)
        self.sides_row.addStretch(1)
        for caption in self.captions:
            self.sides_row.addWidget(caption, 0, Qt.AlignCenter)
        self.sides_row.addStretch(1)
        self.setAccessibleName(self.title)

    @staticmethod
    def _label(text: str, color: str, size: int, weight: int) -> QLabel:
        label = QLabel(text)
        label.setTextFormat(Qt.PlainText)
        label.setAttribute(Qt.WA_TransparentForMouseEvents)
        label.setAlignment(Qt.AlignCenter)
        label.setStyleSheet(BalanceCard._style(color, size, weight))
        return label

    @staticmethod
    def _style(color: str, size: int, weight: int) -> str:
        return f"color:{color}; font-size:{size}px; font-weight:{weight}; background:transparent;"

    def fit_number(self, width: int) -> None:
        for size in NUMBER_SIZES:
            self.number.setStyleSheet(self._style(self.color, size, 900))
            self.number.ensurePolished()
            if self.number.sizeHint().width() + MARGINS <= width:
                return

    def show_data(self, data: dict[str, Any]) -> None:
        self.number.setText(f"{amount(data['total'])} ج.م")
        for caption, side in zip(self.captions, data["sides"], strict=True):
            caption.setText(f"{side['title']}: {amount(side['amount'])} ({side['count']:,})")
            caption.show()
        self.setAccessibleName(f"{self.title} {data['total']:,.2f}")

    def show_failure(self) -> None:
        self.number.setText("—")
        self.captions[0].setText(FAILED)
        self.captions[1].hide()
        self.setAccessibleName(f"{self.title} — {FAILED}")

    def needs_two_lines(self, width: int) -> bool:
        captions = [c.sizeHint().width() for c in self.captions if not c.isHidden()]
        return sum(captions) + 16 + MARGINS > width           # 16 = المسافة بين الاتجاهين

    def set_two_lines(self, two: bool) -> None:
        self.sides_row.setDirection(QBoxLayout.TopToBottom if two else QBoxLayout.LeftToRight)
        self.sides_row.setSpacing(0 if two else 16)

    def sizeHint(self):  # noqa: ANN201, N802 - Qt: مقاس الزرار من اللي جواه مش من نصه
        return self.layout().sizeHint()

    def minimumSizeHint(self):  # noqa: ANN201, N802 - Qt
        return self.layout().minimumSize()


class HomeCards(QWidget):
    def __init__(self, service: HomeCardsService, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.service = service
        self.cards: dict[str, BalanceCard] = {}
        self.data: dict[str, dict[str, Any]] = {}
        self.dialog: QWidget | None = None
        self._got: set[str] = set()
        self._loaded: float | None = None
        self._row = QHBoxLayout(self)
        self._row.setContentsMargins(0, 0, 0, 0)
        self._row.setSpacing(14)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.feed = KpiFeed(service, self, pool="home")
        self.feed.result.connect(self._show)
        self.feed.done.connect(self._done)
        self.feed.failed.connect(self._failed)
        self.hide()

    # ---- التحميل -----------------------------------------------------------
    def refresh(self) -> None:
        for key in self.service.allowed():
            self._card(key)
        self._got = set()
        self.feed.start(lambda service: service.cards())

    def refresh_if_stale(self) -> None:
        if not self.feed.running and (self._loaded is None or monotonic() - self._loaded > STALE_SECONDS):
            self.refresh()

    def stop(self) -> None:
        self.feed.stop()
        if self.dialog is not None:
            self.dialog.close()

    def _card(self, key: str) -> BalanceCard:
        card = self.cards.get(key)
        if card is None:
            card = self.cards[key] = BalanceCard(key)
            card.clicked.connect(lambda _c=False, k=key: self.open_details(k))
            order = [k for k in CARDS if k in self.cards]
            self.cards = {k: self.cards[k] for k in order}
            self._row.insertWidget(order.index(key), card, 1)
            self.show()
        return card

    def _show(self, data: dict[str, Any]) -> None:
        self._got.add(data["key"])
        self.data[data["key"]] = data
        self._card(data["key"]).show_data(data)
        self._fit()

    def _done(self) -> None:
        self._loaded = monotonic()
        self._keep(self._got)

    def _keep(self, keys) -> None:  # noqa: ANN001
        for key in [k for k in self.cards if k not in keys]:
            card = self.cards.pop(key)
            self.data.pop(key, None)
            self._row.removeWidget(card)
            card.hide()
            card.deleteLater()
        self.setVisible(bool(self.cards))

    def _failed(self, exc: BaseException) -> None:
        logger.error("تعذّر تحميل كروت الواجهة الرئيسية", exc_info=exc)
        self._loaded = None
        self.data.clear()
        for card in self.cards.values():
            card.show_failure()
        self._fit()

    # ---- الشكل ---------------------------------------------------------------
    def _fit(self) -> None:
        """الاتجاهين في سطر واحد لو العرض يكفي كل الكروت، وإلا كل اتجاه في سطر · والرقم الكبير على قد الكارت."""
        if self.cards:
            width = (self.width() - self._row.spacing() * (len(self.cards) - 1)) // len(self.cards)
            two = any(card.needs_two_lines(width) for card in self.cards.values())
            for card in self.cards.values():
                card.set_two_lines(two)
                card.fit_number(width)

    def resizeEvent(self, event) -> None:  # noqa: ANN001, N802 - Qt
        super().resizeEvent(event)
        self._fit()

    # ---- التفاصيل ------------------------------------------------------------
    def open_details(self, key: str) -> None:
        try:
            allowed = self.service.check()
        except Exception as exc:  # noqa: BLE001
            messages.show_error(self, "تعذّر فتح التفاصيل", exc)
            return
        if key not in allowed:
            self._keep(allowed)
            return
        if key not in self.data:                               # لسه بيتحسب، أو فشل ← محاولة تانية
            if not self.feed.running:
                self.refresh()
            return
        from app.ui.dialogs.home_card_dialog import HomeCardDialog

        self.dialog = HomeCardDialog(self.service, self.data[key], self.window().open_screen, self.window())
        self.dialog.finished.connect(self._details_closed)
        self.dialog.open()

    def _details_closed(self, _result: int = 0) -> None:
        dialog, self.dialog = self.dialog, None
        if dialog is not None:
            dialog.deleteLater()
