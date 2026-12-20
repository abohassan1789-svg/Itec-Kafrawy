"""Two complete exports of erp_perf_test. Discard only this run's temporary files."""
import common

from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from app.security.session import SESSION
from app.services.backup_service import BackupService


def main():
    db = common.open_db()
    SESSION.start({"id": 1, "is_admin": True, "username": "test"}, set())
    try:
        work = Path(__file__).resolve().parents[1] / "build"
        work.mkdir(exist_ok=True)
        with TemporaryDirectory(dir=work) as temp:
            service = BackupService(db, Path(temp))
            assert service.settings.db_name == common.TEST_DB
            service.set_backup_dir(temp)
            for kind in ("startup", "shutdown"):
                start = perf_counter()
                result = service.automatic(kind)
                assert result.success, result.error_message
                print(kind, result.path.stat().st_size, round(perf_counter()-start, 3), flush=True)
            assert len(service.list_backups()) == 2
    finally:
        db.close()


if __name__ == "__main__":
    main()
