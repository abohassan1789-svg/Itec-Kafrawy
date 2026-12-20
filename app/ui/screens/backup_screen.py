"""إدارة النسخ الاحتياطي المحلية بنفس تصميم شاشة HrGAD المستخدمة في LoaiSalles."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.security.session import SESSION
from app.services.backup_service import DEFAULT_MAX_BACKUPS, BackupService
from app.ui.common import messages
from app.ui.common.loading_splash import LoadingSplash
from app.ui.common.backup_notice import run_job
from app.ui.common.theme import BORDER, GREEN, GREEN_DARK, TEXT

MODULE = "sys"
TARGET = "backup"
TITLE = "إدارة النسخ الاحتياطي"

BG = "#F1F5F9"
CARD_BG = "#FFFFFF"

# أسماء عربية للرموز المخزَّنة.
TYPE_LABELS = {"manual": "يدوي", "startup": "بدء التشغيل", "shutdown": "الإغلاق", "upgrade": "قبل التحديث"}
STATUS_LABELS = {"success": "ناجحة", "failed": "فاشلة"}

# (المفتاح، عنوان العمود)
TABLE_COLUMNS = (
    ("id", "الكود"),
    ("created_at", "التاريخ والوقت"),
    ("backup_type", "النوع"),
    ("file_name", "اسم الملف"),
    ("file_path", "المجلد"),
    ("status", "الحالة"),
    ("error_message", "رسالة الخطأ"),
    ("created_by", "أنشئ بواسطة"),
)


def pick_backup_dir(parent, start):
    return QFileDialog.getExistingDirectory(parent, "اختار مجلد النسخ الاحتياطي", start)


def ask_backup_dir_first_time(service):
    if not SESSION.can("sys.backup.save"):
        return False
    try:
        if service.get_settings():
            return False
        if not messages.ask_yes_no(None, TITLE, "تفعّل النسخ عند كل فتح وإغلاق على الجهاز ده؟\n"
                "اختار مجلد آمن لأن الملفات فيها بيانات الشركة كاملة. تقدر تغيّر الإعدادات من النظام والصلاحيات."):
            service.decline_setup()
            return False
        folder = pick_backup_dir(None, str(Path.home()))
        if folder:
            service.set_backup_dir(folder)
            return True
    except Exception as exc:
        messages.show_error(None, TITLE, exc)
    return False


def _button(text: str, bg: str, hover: str, fg: str = "#FFFFFF") -> QPushButton:
    button = QPushButton(text)
    button.setCursor(Qt.PointingHandCursor)
    button.setFixedHeight(38)
    button.setStyleSheet(
        f"QPushButton {{ background:{bg}; color:{fg}; border:none; border-radius:8px; "
        "font-weight:800; padding:7px 14px; }"
        f"QPushButton:hover {{ background:{hover}; }}"
        "QPushButton:disabled { background:#CBD5E1; color:#F8FAFC; }"
    )
    return button


class BackupManagementScreen(QWidget):
    """النسخ اليدوي، وسجلّ النسخ، وإعدادات النسخ عند الفتح والإغلاق."""

    def __init__(self, service: BackupService | None = None, parent: QWidget | None = None,
                 can=None) -> None:  # noqa: ANN001
        super().__init__(parent)
        self.service = service or BackupService()
        self._can = can or SESSION.can

        self.setWindowTitle(TITLE)
        self.setLayoutDirection(Qt.RightToLeft)
        self.setMinimumSize(1100, 600)
        self.resize(1366, 768)
        self.setStyleSheet(f"BackupManagementScreen {{ background:{BG}; }}")
        self._build_ui()
        self._apply_permissions()
        try:
            self._load_settings()
        except Exception as exc:
            self._error("تعذّر تحميل إعدادات النسخ", exc)
        self.refresh()

    def allowed(self, action: str) -> bool:
        return bool(self._can(f"{MODULE}.{TARGET}.{action}"))

    # ---- البناء ------------------------------------------------------------
    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(20, 16, 20, 20)
        outer.setSpacing(14)
        outer.addWidget(self._build_header())
        outer.addWidget(self._build_toolbar())
        outer.addWidget(self._build_settings_card())
        outer.addWidget(self._build_status_bar())
        outer.addWidget(self._build_table(), 1)

    def _build_header(self) -> QFrame:
        header = QFrame()
        header.setStyleSheet(
            f"QFrame {{ background:{GREEN}; border-radius:12px; }} "
            "QLabel { background:transparent; color:#FFFFFF; }"
        )
        box = QHBoxLayout(header)
        box.setContentsMargins(20, 16, 20, 16)
        icon = QLabel("🗄")
        icon.setFixedSize(54, 54)
        icon.setAlignment(Qt.AlignCenter)
        icon.setStyleSheet(
            "background:rgba(255,255,255,0.16); border:1px solid rgba(255,255,255,0.28); "
            "border-radius:10px; font-size:26px;"
        )
        text_box = QVBoxLayout()
        title = QLabel(TITLE)
        title.setStyleSheet("font-size:26px; font-weight:900;")
        subtitle = QLabel("نسخ SQL كاملة لقاعدة البيانات • الإعدادات والسجل لحساب ويندوز الحالي")
        subtitle.setStyleSheet("font-size:16px; font-weight:700; color:#E8FBEF;")
        text_box.addWidget(title)
        text_box.addWidget(subtitle)
        box.addWidget(icon)
        box.addLayout(text_box, 1)
        return header

    def _build_toolbar(self) -> QFrame:
        bar = QFrame()
        bar.setStyleSheet(f"QFrame {{ background:{CARD_BG}; border:1px solid {BORDER}; border-radius:10px; }}")
        row = QHBoxLayout(bar)
        row.setContentsMargins(10, 8, 10, 8)
        row.setSpacing(7)

        self.backup_button = _button("نسخة احتياطية يدوية", "#1A7A3C", "#166534")
        self.open_folder_button = _button("فتح مجلّد النسخ", GREEN, GREEN_DARK)
        self.change_folder_button = _button("تغيير مجلّد النسخ", "#B45309", "#92400E")
        self.refresh_button = _button("تحديث السجلّ", "#2563EB", "#1D4ED8")
        self.delete_button = _button("حذف النسخة المحدّدة", "#DC2626", "#B91C1C")
        self.exit_button = _button("خروج", "#374151", "#1F2937")

        for button in (self.backup_button, self.open_folder_button, self.change_folder_button,
                       self.refresh_button, self.delete_button):
            row.addWidget(button)
        row.addStretch(1)
        row.addWidget(self.exit_button)

        self.backup_button.clicked.connect(self.manual_backup)
        self.open_folder_button.clicked.connect(self.open_backups_folder)
        self.change_folder_button.clicked.connect(self.change_backup_dir)
        self.refresh_button.clicked.connect(self.refresh)
        self.delete_button.clicked.connect(self.delete_selected)
        self.exit_button.clicked.connect(self.close)
        return bar

    def _build_settings_card(self) -> QFrame:
        card = QFrame()
        card.setStyleSheet(f"QFrame {{ background:{CARD_BG}; border:1px solid {BORDER}; border-radius:10px; }}")
        grid = QGridLayout(card)
        grid.setContentsMargins(14, 12, 14, 12)
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(8)

        heading = QLabel("الإعدادات")
        heading.setStyleSheet(f"color:{GREEN}; font-size:16px; font-weight:900; border:none;")
        grid.addWidget(heading, 0, 0, 1, 4)

        self.startup_checkbox = QCheckBox("إنشاء نسخة احتياطية عند بدء التشغيل")
        self.shutdown_checkbox = QCheckBox("إنشاء نسخة احتياطية عند الإغلاق")
        for box in (self.startup_checkbox, self.shutdown_checkbox):
            box.setStyleSheet(f"font-weight:800; color:{TEXT}; border:none;")
        grid.addWidget(self.startup_checkbox, 1, 0, 1, 2)
        grid.addWidget(self.shutdown_checkbox, 1, 2, 1, 2)

        max_label = QLabel("أقصى عدد لنسخ الفتح والإغلاق (0 = بلا حدّ):")
        max_label.setStyleSheet(f"font-weight:800; color:{TEXT}; border:none;")
        self.max_spin = QSpinBox()
        self.max_spin.setRange(0, 100000)
        self.max_spin.setFixedWidth(120)
        self.max_spin.setStyleSheet(
            f"QSpinBox {{ background:#FFFFFF; border:1px solid {GREEN}; border-radius:8px; "
            f"padding:5px 8px; font-weight:800; color:{TEXT}; }}"
        )
        grid.addWidget(max_label, 2, 0)
        grid.addWidget(self.max_spin, 2, 1)

        self.save_settings_button = _button("حفظ الإعدادات", "#7C3AED", "#6D28D9")
        self.save_settings_button.clicked.connect(self.save_settings)
        grid.addWidget(self.save_settings_button, 2, 3, alignment=Qt.AlignLeft)

        self.folder_label = QLabel("")
        self.folder_label.setStyleSheet("font-weight:800; color:#64748B; border:none;")
        self.folder_label.setWordWrap(True)
        self.folder_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        grid.addWidget(self.folder_label, 3, 0, 1, 4)

        grid.setColumnStretch(2, 1)
        return card

    def _build_status_bar(self) -> QLabel:
        self.status_label = QLabel("")
        self.status_label.setWordWrap(True)
        self.status_label.setStyleSheet(
            "background:transparent; color:#64748B; font-size:16px; font-weight:800; padding:0 4px;"
        )
        return self.status_label

    def _build_table(self) -> QTableWidget:
        self.table = QTableWidget()
        self.table.setColumnCount(len(TABLE_COLUMNS))
        self.table.setHorizontalHeaderLabels([label for _key, label in TABLE_COLUMNS])
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setDefaultSectionSize(56)
        self.table.verticalHeader().setVisible(False)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.Interactive)
        header.setStretchLastSection(True)
        self.table.setStyleSheet(
            "QTableWidget { background:#FFFFFF; alternate-background-color:#F8FAFC; "
            "border:1px solid #E2E8F0; gridline-color:#E5E7EB; font-size:16px; }"
            f"QHeaderView::section {{ background:{GREEN}; color:#FFFFFF; font-weight:900; "
            "border:none; padding:9px 6px; }"
            "QTableWidget::item:selected { background:#DDF3E6; color:#111827; }"
        )
        return self.table

    def _apply_permissions(self) -> None:
        self.backup_button.setEnabled(self.allowed("create"))
        self.open_folder_button.setEnabled(self.allowed("create") or self.allowed("save"))
        self.delete_button.setEnabled(self.allowed("delete"))
        can_save = self.allowed("save")
        for widget in (self.save_settings_button, self.startup_checkbox, self.shutdown_checkbox, self.max_spin,
                       self.change_folder_button):
            widget.setEnabled(can_save)

    # ---- البيانات ----------------------------------------------------------
    def refresh(self) -> None:
        try:
            folder = self.service.get_settings().get("backup_dir") or "اختار مجلد لتفعيل النسخ"
            self.folder_label.setText(f"مجلّد النسخ: {folder}")
            rows = self.service.list_backups()
        except Exception as exc:  # noqa: BLE001
            self._error("تعذّر تحميل سجلّ النسخ الاحتياطي", exc)
            return
        self.table.setRowCount(0)
        for row_index, record in enumerate(rows):
            self.table.insertRow(row_index)
            for col_index, (key, _label) in enumerate(TABLE_COLUMNS):
                item = QTableWidgetItem(self._cell_text(key, record))
                item.setToolTip(str(record.get(key) or item.text()))
                item.setTextAlignment(Qt.AlignCenter)
                if col_index == 0:
                    item.setData(Qt.UserRole, record.get("id"))
                if key == "status":
                    item.setForeground(Qt.GlobalColor.darkGreen if record.get("status") == "success"
                                       else Qt.GlobalColor.red)
                self.table.setItem(row_index, col_index, item)
        self.table.resizeColumnsToContents()
        for i, width in ((3, 385), (4, 208), (6, 160)):
            self.table.setColumnWidth(i, width)
        self._info(f"عدد المحاولات المعروضة: {len(rows)}   •   النسخ اليدوية ونسخ ما قبل التحديث خارج الحدّ التلقائي")

    @staticmethod
    def _cell_text(key: str, record: dict[str, Any]) -> str:
        value = record.get(key)
        if key == "file_name" and value:
            head, _, suffix = value.rpartition("_")
            return "\u200e" + head + "_\n\u200e" + suffix
        if key == "file_path" and value:
            return "\u200e" + str(Path(value).parent)
        if key == "backup_type":
            return TYPE_LABELS.get(value, value or "")
        if key == "status":
            return STATUS_LABELS.get(value, value or "")
        if key == "created_at" and value is not None:
            return "\u200e" + str(value)[:19]
        if key == "created_by":
            name = record.get("created_by_name")
            if name:
                return str(name)
            return "—" if value in (None, "") else str(value)
        return "" if value is None else str(value)

    # ---- الإجراءات ---------------------------------------------------------
    def manual_backup(self) -> None:
        if not self.allowed("create"):
            return
        self.backup_button.setEnabled(False)
        self._info("جارٍ إنشاء نسخة احتياطية…")
        splash = LoadingSplash(self, title="نسخة احتياطية يدوية")
        splash.setWindowModality(Qt.ApplicationModal)
        splash.show()
        splash.set_step(0, "جاري الحفظ وفحص اكتمال الملف…")
        try:
            result = run_job(splash, self.service.manual)
        except Exception as exc:
            splash.hide()
            self._error("تعذّر إنشاء النسخة الاحتياطية", exc)
            return
        finally:
            splash.close()
            splash.deleteLater()
            self.backup_button.setEnabled(self.allowed("create"))
        self.refresh()
        if result.success:
            self._info(f"تمّ إنشاء النسخة الاحتياطية بنجاح: {result.file_name}")
            messages.info(self, "تمّت العملية", f"تمّ إنشاء النسخة الاحتياطية بنجاح:\n{result.file_name}")
        else:
            message = result.error_message or "سبب غير معروف."
            self._warn(f"فشل إنشاء النسخة الاحتياطية: {message}")
            messages.warn(self, "فشل النسخ الاحتياطي", f"تعذّر إنشاء النسخة الاحتياطية.\n\nالسبب:\n{message}")

    def open_backups_folder(self) -> None:
        try:
            if not (self.allowed("save") or self.allowed("create")):
                return
            folder = self.service.get_settings().get("backup_dir")
            if not folder or not Path(folder).is_dir() or not QDesktopServices.openUrl(QUrl.fromLocalFile(folder)):
                self._warn("مجلد النسخ غير متاح.")
                return
            self._info(f"تمّ فتح المجلّد: {folder}")
        except Exception as exc:  # noqa: BLE001
            self._error("تعذّر فتح مجلّد النسخ الاحتياطي", exc)

    def change_backup_dir(self) -> None:
        """يختار المستخدم مجلّدًا آخر لكلّ النسخ القادمة (النسخ السابقة تبقى في مجلّدها القديم)."""
        if not self.allowed("save"):
            return
        folder = pick_backup_dir(self, self.service.backup_dir)
        if not folder:
            return
        try:
            chosen = self.service.set_backup_dir(folder)
        except Exception as exc:  # noqa: BLE001
            self._error("تعذّر تغيير مجلّد النسخ", exc)
            return
        self.refresh()
        self._load_settings()
        self._info(f"مجلّد النسخ الآن: {chosen}")

    def delete_selected(self) -> None:
        if not self.allowed("delete"):
            return
        log_id = self._selected_id()
        if log_id is None:
            self._warn("اختر نسخة احتياطية من الجدول أوّلًا.")
            return
        if not messages.ask_yes_no(self, "تأكيد الحذف",
                                   "هل تريد حذف النسخة الاحتياطية المحدّدة؟\n"
                                   "سيُحذف ملف SQL من مجلّد النسخ ويُحذف سجلّه."):
            return
        try:
            self.service.delete_backup(log_id)
            self.refresh()
            self._info("تمّ حذف النسخة الاحتياطية المحدّدة.")
        except Exception as exc:  # noqa: BLE001
            self._error("تعذّر حذف النسخة الاحتياطية", exc)

    def save_settings(self) -> None:
        if not self.allowed("save"):
            return
        try:
            self.service.save_settings({
                "backup_on_startup": self.startup_checkbox.isChecked(),
                "backup_on_shutdown": self.shutdown_checkbox.isChecked(),
                "max_backups": int(self.max_spin.value()),
            })
            self._info("تمّ حفظ الإعدادات.")
        except Exception as exc:  # noqa: BLE001
            self._error("تعذّر حفظ الإعدادات", exc)

    def _load_settings(self) -> None:
        settings = self.service.get_settings()
        self.startup_checkbox.setChecked(bool(settings.get("backup_on_startup", True)))
        self.shutdown_checkbox.setChecked(bool(settings.get("backup_on_shutdown", True)))
        try:
            self.max_spin.setValue(int(settings.get("max_backups", DEFAULT_MAX_BACKUPS)))
        except (TypeError, ValueError):
            self.max_spin.setValue(DEFAULT_MAX_BACKUPS)

    # ---- مساعدات -----------------------------------------------------------
    def _selected_id(self) -> int | None:
        selected = self.table.selectionModel().selectedRows()
        row = selected[0].row() if selected else self.table.currentRow()
        if row < 0:
            return None
        item = self.table.item(row, 0)
        if item is None:
            return None
        value = item.data(Qt.UserRole)
        try:
            return int(value) if value is not None else None
        except (TypeError, ValueError):
            return None

    def _info(self, message: str) -> None:
        self.status_label.setStyleSheet(
            "background:transparent; color:#087443; font-size:16px; font-weight:800; padding:0 4px;")
        self.status_label.setText(message)

    def _warn(self, message: str) -> None:
        self.status_label.setStyleSheet(
            "background:transparent; color:#B45309; font-size:16px; font-weight:800; padding:0 4px;")
        self.status_label.setText(message)

    def _error(self, title: str, exc: Exception) -> None:
        self.status_label.setStyleSheet(
            "background:transparent; color:#B91C1C; font-size:16px; font-weight:800; padding:0 4px;")
        self.status_label.setText(f"{title}: {messages.error_text(exc)}")
        messages.show_error(self, title, exc)
