"""الصفحة الرئيسية — زي Hr GAD: لوجو الشركة (ITEC) في النص، و«A-H CODE / للحلول البرمجية» +
رقم التواصل في كبسولة خضرا صغير تحت على الشمال. الصفحة نفسها مابتقراش أي بيانات.

* **كروت الأرصدة** فوق الشعار (2026-12-26): ``HomeCards`` بتحسبها في الخلفية للي عنده صلاحيتها بس.

* **شريط تنبيه أصفر فوق** (المرحلة 10 — «إقفال السنة» النموذج 10): «السنة 2026 خلصت من 20 يوم ولسه مااتقفلتش» +
  زرار يفتح الشاشة — الواجهة الرئيسية هي اللي بتحدد النص (``set_alert``) للي عنده الصلاحية بس.
"""

from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QPainter, QPixmap
from PySide6.QtWidgets import (
    QBoxLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from app.config.paths import company_logo_path
from app.ui.common.home_cards import HomeCards
from app.ui.common.theme import BG_CONTENT, GREEN, TEXT_MUTED

COMPANY_LOGO = company_logo_path()
BRAND = "A-H CODE"
TAGLINE = "للحلول البرمجية"
PHONE = "01123746868"


class LogoView(QWidget):
    """اللوجو بيصغر/يكبر مع الشباك ومحافظ على شكله، وأقصى حاجة مقاسه الأصلي × 1.25."""

    MAX_SCALE = 1.25

    def __init__(self, pixmap: QPixmap, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._pixmap = pixmap
        self._scaled: QPixmap | None = None
        self.setObjectName("homeLogo")
        self.setMinimumSize(120, 100)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def target_rect(self) -> QRect:
        size = self._pixmap.size().scaled(self.size(), Qt.KeepAspectRatio)
        max_w = int(self._pixmap.width() * self.MAX_SCALE)
        if size.width() > max_w:
            size = self._pixmap.size() * self.MAX_SCALE
        x = (self.width() - size.width()) // 2
        y = (self.height() - size.height()) // 2
        return QRect(x, y, size.width(), size.height())

    def paintEvent(self, event) -> None:  # noqa: ANN001, N802 - Qt API
        rect = self.target_rect()
        if self._scaled is None or self._scaled.size() != rect.size():
            self._scaled = self._pixmap.scaled(rect.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation)
        QPainter(self).drawPixmap(rect.topLeft(), self._scaled)


class HomePage(QWidget):
    def __init__(self, parent: QWidget | None = None, cards: HomeCards | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("homePage")
        self.setLayoutDirection(Qt.RightToLeft)
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setStyleSheet(f"QWidget#homePage {{ background:{BG_CONTENT}; }}")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 24, 24, 18)
        outer.setSpacing(8)

        self.alert = QFrame()
        self.alert.setObjectName("homeAlert")
        self.alert.setStyleSheet("QFrame#homeAlert { background:#FFFBEB; border:1px solid #FCD34D; "
                                 "border-right:5px solid #F59E0B; border-radius:10px; }")
        alert_row = QHBoxLayout(self.alert)
        alert_row.setContentsMargins(14, 8, 14, 8)
        alert_row.setSpacing(10)
        self.alert_text = QLabel("")
        self.alert_text.setWordWrap(True)
        self.alert_text.setStyleSheet("color:#92400E; font-size:14px; font-weight:800; background:transparent;")
        self.alert_button = QPushButton("")
        self.alert_button.setCursor(Qt.PointingHandCursor)
        self.alert_button.setStyleSheet(f"QPushButton {{ background:{GREEN}; color:#FFFFFF; border:none; "
                                        "border-radius:8px; padding:6px 14px; font-weight:800; }")
        alert_row.addWidget(self.alert_text, 1)
        alert_row.addWidget(self.alert_button)
        self.alert.hide()
        self._alert_slot: Callable[[], None] | None = None
        self.alert_button.clicked.connect(self._alert_clicked)
        outer.addWidget(self.alert)
        self.cards = cards
        if cards is not None:
            outer.addWidget(cards)

        pixmap = QPixmap(str(COMPANY_LOGO))
        self.logo_view: LogoView | None = None
        if not pixmap.isNull():
            self.logo_view = LogoView(pixmap)
            outer.addWidget(self.logo_view, 1)
        else:  # الصورة مش موجودة ← الصفحة تفضل شغالة من غير لوجو
            outer.addStretch(1)

        # «A-H CODE» صغير تحت على الشمال (الشمال الحقيقي حتى تحت RTL ← AlignAbsolute).
        self.brand_block = QWidget()
        self.brand_block.setObjectName("brandBlock")
        block = QVBoxLayout(self.brand_block)
        block.setContentsMargins(0, 0, 0, 0)
        block.setSpacing(4)
        title = QLabel(BRAND)
        title.setAlignment(Qt.AlignCenter)
        title.setStyleSheet("color:#0F172A; font-size:18px; font-weight:900; letter-spacing:2px; background:transparent;")
        tagline = QLabel(TAGLINE)
        tagline.setAlignment(Qt.AlignCenter)
        tagline.setStyleSheet(f"color:{TEXT_MUTED}; font-size:16px; font-weight:700; background:transparent;")
        block.addWidget(title)
        block.addWidget(tagline)
        block.addWidget(self._phone_pill(), 0, Qt.AlignHCenter)
        outer.addWidget(self.brand_block, 0, Qt.AlignLeft | Qt.AlignAbsolute | Qt.AlignBottom)

    def set_alert(self, text: str | None, button_text: str = "", on_click: Callable[[], None] | None = None) -> None:
        """شريط التنبيه الأصفر فوق (``None`` = يتخبّى)."""
        self._alert_slot = on_click
        if not text:
            self.alert.hide()
            return
        self.alert_text.setText(text)
        self.alert_button.setText(button_text)
        self.alert_button.setVisible(bool(button_text and on_click))
        self.alert.show()

    def _alert_clicked(self) -> None:
        if self._alert_slot is not None:
            self._alert_slot()

    @staticmethod
    def _phone_pill() -> QWidget:
        pill = QFrame()
        pill.setObjectName("phonePill")
        pill.setStyleSheet(f"QFrame#phonePill {{ background:{GREEN}; border-radius:14px; }}")
        pill.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        pill.setLayoutDirection(Qt.LeftToRight)       # الأيقونة ثم الرقم من الشمال لليمين
        row = QHBoxLayout(pill)
        row.setContentsMargins(12, 5, 12, 5)
        row.setSpacing(6)
        row.setDirection(QBoxLayout.LeftToRight)
        for text in ("📞", PHONE):
            label = QLabel(text)
            label.setStyleSheet("color:#FFFFFF; font-size:16px; font-weight:800; background:transparent;")
            row.addWidget(label)
        return pill
