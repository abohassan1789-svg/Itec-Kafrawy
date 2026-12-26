"""نقطة تشغيل البرنامج.

تسلسل الفتح (الخطة — نفس Hr GAD، القسم 2.9 في ملف 02):
ملف الاتصال موجود وشغال؟ لأ ← شاشة إعداد الاتصال
        ↓
شاشة التحميل ← الاتصال ← تنفيذ سكريبتات القاعدة (migrations)
        ↓
المدير الافتراضي + مزامنة الصلاحيات ← شاشة الدخول ← الواجهة الرئيسية (مكبّرة)
"""

from __future__ import annotations

import datetime as dt
import logging
import sys

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QMessageBox

from app import APP_TITLE
from app.config.paths import resource_root, user_data_dir
from app.config.settings import get_settings
from app.logging_setup import setup_logging
from app.security.session import is_effective_admin

logger = logging.getLogger(__name__)

SUPERUSER_NOTICE = ("⚠ تنبيه للمدير: الاتصال بقاعدة البيانات بحساب مسؤول PostgreSQL — "
                    "يلزم تجهيز حساب تشغيل محدود قبل التسليم.")
APP_ICON = resource_root() / "app" / "assets" / "app_icon.ico"


def _set_windows_app_id() -> None:
    """من غيرها ويندوز بيعرض لوجو بايثون في شريط المهام (البرنامج بيشتغل بـ pythonw)."""
    if sys.platform == "win32":
        try:
            import ctypes

            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("AHCODE.ITEC.Accounting")
        except Exception:  # noqa: BLE001 — مجرد شكل
            logger.debug("تعذّر ضبط AppUserModelID", exc_info=True)


def _admin_notices(login, settings) -> list[str]:
    if not is_effective_admin(login.user):
        return []
    notices = []
    if login.default_admin_password:
        notices.append("كلمة مرور المدير لسه الافتراضية. غيّرها لكلمة قوية وفريدة من شاشة المستخدمين "
                       "باختيار حسابك ثم تعديل وكتابة كلمة المرور الجديدة وحفظ.")
    if settings.password_issue == "legacy":
        notices.append("ملف الاتصال يحتوي على كلمة مرور غير مشفّرة. أعد حفظ الإعدادات على ويندوز.")
    return notices


def _login_notice(superuser: bool, today: dt.date) -> str | None:
    """شريط شاشة الدخول: مرة في اليوم للجهاز (قبل الدخول مفيش مستخدم، فالتاريخ في ملف محلي مش في القاعدة)."""
    if not superuser:
        return None
    seen = user_data_dir() / "superuser_notice.txt"
    try:
        if seen.is_file() and seen.read_text(encoding="utf-8").strip() == today.isoformat():
            return None
        seen.parent.mkdir(parents=True, exist_ok=True)
        seen.write_text(today.isoformat(), encoding="utf-8")
    except (OSError, UnicodeError):
        logger.warning("تعذّر حفظ تاريخ تنبيه حساب القاعدة", exc_info=True)
    return SUPERUSER_NOTICE


def run_app() -> int:
    setup_logging(get_settings().log_level)
    logger.info("تشغيل %s", APP_TITLE)

    _set_windows_app_id()
    app = QApplication.instance() or QApplication(sys.argv)
    from app.ui.common import no_wheel
    from app.ui.common.theme import apply_app_theme

    apply_app_theme(app)
    if APP_ICON.exists():                  # لوجو ITEC لكل الشبابيك وشريط المهام
        app.setWindowIcon(QIcon(str(APP_ICON)))
    no_wheel.install(app)

    from PySide6.QtCore import QTimer
    from app.services.attachment_previews import cleanup

    preview_cleanup = QTimer(app)
    preview_cleanup.timeout.connect(cleanup)
    preview_cleanup.start(3600_000)
    QTimer.singleShot(0, cleanup)

    from app.ui.screens.connection_screen import ensure_connection

    if not ensure_connection():
        logger.info("المستخدم قفل شاشة الاتصال من غير حفظ")
        return 0

    from app.database.db import get_db, reset_db
    from app.services.startup_service import prepare_database
    from app.ui.common.loading_splash import LoadingSplash

    reset_db()  # عشان ياخد ملف الاتصال اللي اتحفظ حالاً
    splash = LoadingSplash()
    splash.show()
    app.processEvents()
    from app.services.backup_service import BackupService
    from app.ui.common.backup_notice import automatic_notice, run_job

    result = prepare_database(get_db(), step=splash.set_step, backup_runner=lambda job: run_job(splash, job))
    splash.close()

    if not result.ok:
        QMessageBox.critical(None, "تنبيه قاعدة البيانات", result.message)
        return 1

    from app.services.auth_service import AuthService
    from app.ui.screens.login_screen import LoginWindow

    backups = BackupService(get_db())
    automatic_notice(backups, "startup")
    auth = AuthService(get_db())
    login = LoginWindow(auth, notice=_login_notice(result.superuser, dt.date.today()))
    if login.exec() != LoginWindow.Accepted:
        logger.info("المستخدم قفل شاشة الدخول")
        get_db().close()
        return 0

    from app.ui.main_window import MainWindow, year_closing_alert

    from app.security.session import SESSION
    from app.services.home_cards_service import HomeCardsService
    from app.ui.screens.backup_screen import ask_backup_dir_first_time

    notices = _admin_notices(login, get_db().settings)
    if notices:
        QMessageBox.warning(None, "تنبيه أمان للمدير", "\n\n".join(notices))
    operator = SESSION.username
    if ask_backup_dir_first_time(backups):
        automatic_notice(backups, "startup", operator)
    window = MainWindow(auth, alert_provider=year_closing_alert, cards_service=HomeCardsService(get_db()))
    window.showMaximized()
    from app.ui.common import print_preload

    print_preload.start(window)            # مكتبة الطباعة بعد ما الواجهة تظهر
    code = app.exec()
    auth.logout()          # لو اتقفل بأي طريقة تانية (قفل الجهاز) وقت الخروج يتسجل برضه
    automatic_notice(backups, "shutdown", operator)
    get_db().close()
    return code


def main() -> None:
    sys.exit(run_app())


if __name__ == "__main__":
    main()
