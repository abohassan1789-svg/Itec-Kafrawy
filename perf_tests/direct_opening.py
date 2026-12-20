import common

from contextlib import nullcontext
from statistics import median
from unittest.mock import patch
from time import perf_counter

from app.security.session import SESSION
from app.services.opening_balance_service import OpeningBalanceService


class Rollback(Exception):
    pass


def main():
    db = common.open_db()
    user = db.fetch_one("SELECT id, username FROM sec.app_users WHERE is_admin LIMIT 1")
    SESSION.start({**user, "is_admin": True, "full_access": True}, set())
    service = OpeningBalanceService(db)
    measure_operations(db, service)
    for posted in (True, False):
        measure(db, service, posted)
    db.close()


def measure_operations(db, service):
    treasury = service.section_rows("trs")[0]
    samples = {"first post": [], "adjust": [], "reverse": []}
    try:
        with db.atomic() as tx, patch.object(db, "atomic", side_effect=lambda: nullcontext(tx)):
            assert not service.repository.lines(ex=tx) and not service.stock.lines(ex=tx)
            for _ in range(6):
                tx.execute("SAVEPOINT measure_operation")
                head = service._lock(tx)
                _, line = service._apply(tx, {"account_id": treasury["account_id"], "debit": 5000}, 1)
                start = perf_counter()
                service._post(tx, head)
                samples["first post"].append((perf_counter() - start) * 1000)
                version = service.repository.header(ex=tx)["row_version"]
                start = perf_counter()
                service.adjust([{"line_id": line["id"], "old_debit": 5000, "debit": 6500}], version)
                samples["adjust"].append((perf_counter() - start) * 1000)
                start = perf_counter()
                service.unpost()
                samples["reverse"].append((perf_counter() - start) * 1000)
                tx.execute("ROLLBACK TO SAVEPOINT measure_operation")
                tx.execute("RELEASE SAVEPOINT measure_operation")
            raise Rollback
    except Rollback:
        for name, times in samples.items():
            print(name, "first ms", round(times[0], 2), "repeat median ms", round(median(times[1:]), 2))


def measure(db, service, posted):
    treasury = service.section_rows("trs")[0]
    for kind in ("customer", "supplier"):
        party = db.fetch_value(f"SELECT id FROM party.{kind}s WHERE is_active ORDER BY id LIMIT 1")
        timings = []
        for _ in range(6):
            try:
                with db.atomic() as tx:
                    if posted:
                        head = service._lock(tx)
                        assert not service.repository.lines(ex=tx) and not service.stock.lines(ex=tx)
                        service._apply(tx, {"account_id": treasury["account_id"], "debit": 100}, 1)
                        service._post(tx, head)
                    start = perf_counter()
                    service.set_party_balance(tx, kind, party, 5000 if kind == "customer" else 0,
                                              5000 if kind == "supplier" else 0, 0, 0)
                    timings.append((perf_counter() - start) * 1000)
                    raise Rollback
            except Rollback:
                pass
        print("posted" if posted else "draft", kind, "first ms", round(timings[0], 2), "repeat median ms", round(median(timings[1:]), 2))


if __name__ == "__main__":
    main()
