"""Keep the application responsive while waiting for an export, including after app.exec()."""
from concurrent.futures import ThreadPoolExecutor, wait
from time import monotonic, sleep

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QMessageBox

from app.ui.common.loading_splash import LoadingSplash


def run_job(splash, job):
    text = splash.status.text()
    start = monotonic()
    splash.bar.setRange(0, 0)
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(job)
            while not future.done():
                elapsed = int(monotonic() - start)
                if elapsed:
                    splash.status.setText(f"{text}\n{elapsed//60:02d}:{elapsed%60:02d}")
                QApplication.processEvents()
                wait([future], timeout=.04)
            return future.result()
    finally:
        splash.bar.setRange(0, 100)


def automatic_notice(service, kind, user=""):
    when = "عند الفتح" if kind == "startup" else "قبل الإغلاق"
    splash = LoadingSplash(title="نسخة احتياطية " + when)
    splash.setWindowModality(Qt.ApplicationModal)
    try:
        if not service.get_settings().get("backup_on_" + kind):
            return
        splash.show()
        splash.set_step(0, "جاري حفظ نسخة من قاعدة البيانات وفحصها…")
        result = run_job(splash, lambda: service.automatic(kind, user))
        if not result:
            return
        if not result.success:
            raise RuntimeError(result.error_message)
        splash.status.setStyleSheet("color:#137A38; font-weight:700;")
        splash.set_step(100, "تم حفظ النسخة وفحص اكتمال الملف ✓")
        until = monotonic() + 1
        while monotonic() < until:
            QApplication.processEvents()
            sleep(.04)
    except Exception as exc:
        splash.hide()
        QMessageBox.warning(None, "النسخ الاحتياطي", f"تعذّر النسخ {when}.\n{exc}")
    finally:
        splash.close()
